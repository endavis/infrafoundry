---
title: "Health Checks"
description: "Read-only checks that record whether each provider instance is reachable and accepts its credentials"
audience:
  - users
tags:
  - usage
---

# Health Checks

## Overview

`foundry health check` runs read-only checks against an environment and records the results in the state database. `foundry health status` shows what was recorded. Nothing is changed on any device: a check only probes and reads. The checks are a pluggable list; the first built-in one is `connectivity`.

[`infra doctor`](validation.md) validates a configuration before a change. A health check answers a different question: is the infrastructure reachable now, and did that change since the last run?

## Commands

```bash
foundry health check --env prod                      # run every check, record, print
foundry health check --env prod --checks connectivity --json
foundry health check --env prod --due-only --unattended   # what a timer runs
foundry health status --env prod                     # latest result per target
foundry health status --env prod --history 20        # the last 20 recorded results
```

- `check` accepts `--env`, `--checks` (comma-separated names; default all), `--due-only`, `--unattended` and `--json`. It exits 1 when any result is a failure or a notification could not be delivered, and 2 for an unknown check name.
- `status` accepts `--env`, `--json` and `--history N` (N of 1 or more). It reads the state database only and probes nothing.

## Statuses

| Status | Meaning | Failure |
|--------|---------|---------|
| `ok` | The target is reachable and accepts the credentials | no |
| `offline` | The endpoint did not answer: name did not resolve, connection refused, timed out, no route | yes, unless expected |
| `auth_failed` | The endpoint answered and refused the credentials (HTTP 401 or 403, or an authentication error) | yes |
| `host_key_changed` | An SSH host-key check failed | yes |
| `error` | Anything else, including a check that crashed | yes |
| `skipped` | Not checked: a lock is held, or the provider has no connectivity hook | no |

## The connectivity check

One result per provider instance, in two steps:

1. A provider with a `reachability_endpoint` hook (OpenWrt) is probed with a TCP connect, the same probe that skips [transient devices](../providers/openwrt.md#transient-devices). An unreachable endpoint is `offline` and the second step is not run.
2. The provider's `infra doctor` connectivity hook runs into a fresh report. Failed error results are classified by, in order: a structured `health_status` hint (set by the shared API connectivity validator for 401, 403, timeouts and connection errors), an SSH host-key failure, authentication wording, offline wording; anything else is `error`. When several results fail, the worst wins: `host_key_changed`, `auth_failed`, `offline`, then `error`. A provider that does not use the shared validator is classified from its message text only.

## Transient devices

An instance marked `transient: true` that is offline is stored as `offline` with `expected: true`. It is shown as expected and does not fail the run. A non-transient instance that is offline fails.

## Scheduling

`foundry health check --due-only --unattended` is meant to run from a timer. One timer that fires every five minutes gives every check its own cadence, because `--due-only` runs only the checks whose interval has elapsed. A systemd user service and timer:

```ini
# ~/.config/systemd/user/foundry-health.service
[Unit]
Description=InfraFoundry health check (prod)
# OnFailure=foundry-health-alert.service   # optional: runs when the preflight itself fails

[Service]
Type=oneshot
ExecStart=%h/bin/foundry health check --env prod --due-only --unattended
```

```ini
# ~/.config/systemd/user/foundry-health.timer
[Unit]
Description=Run the InfraFoundry health check every 5 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
```

```bash
systemctl --user enable --now foundry-health.timer
loginctl enable-linger "$USER"      # keep the user timer running without a login session
```

The unit fails (exit 1) when a check fails, when a notification could not be delivered and when the unattended preflight refuses to run. InfraFoundry does not install the timer: it would write outside the repository and depend on the host's init system.

## Cadence

Each check can have an interval in `settings.yaml`:

```yaml
health:
  checks:
    connectivity:
      interval: 5m     # 60s or longer: a number and s, m, h or d
```

With `--due-only`, a check runs when its interval has elapsed since its newest recorded result in this environment. It gets 30 seconds of grace, so a 5-minute timer does not slip to 10 minutes. A check with no interval, or one that never ran, is always due. When no check is due the command prints "No check is due", records nothing and exits 0. Without `--due-only` the intervals are ignored. A name under `health.checks` that is not a known check is an error (exit 2).

## Notifications

A status change is sent to every notifier in `health.notify`. A notifier can also receive orchestration events (drift, policy, plan, apply and destroy outcomes) by listing them under `events:`; see [Notifications](../configuration/notifications.md). A change is a result whose status differs from the last recorded non-`skipped` status of the same target, where at least one side is a failure: `ok` to `offline` notifies, so does the recovery back to `ok`, and so does `offline` to `auth_failed`. An expected offline transient device never notifies, `skipped` never does, and a target seen for the first time notifies only when it is failing. Every `health check` run notifies, manual ones included, because a manual run records the new status and the change would otherwise be lost.

```yaml
health:
  notify:
    - name: phone
      type: ntfy
      url: https://ntfy.example.com/infra-health
      token: secret://sops/health/ntfy_token
    - name: chat
      type: webhook
      url: https://hooks.example.com/services/abc
      headers:
        X-Api-Key: secret://sops/health/hook_key
      timeout: 10          # seconds, 1 to 60
      events: [drift_detected, apply_failed]   # optional: orchestration events, none by default
```

`url`, `token` (ntfy only) and each `headers` value may be a whole `secret://` URI (env, sops or bitwarden). They are resolved before any check runs, so a bad URI fails at once. The resolved URL must be `http://` or `https://`. Error messages name the notifier and the URI, or the host of the URL, and never a resolved value.

- **webhook:** one JSON POST per change: `source` (`infrafoundry`), `event` (`health.transition`), `environment`, `check`, `provider`, `resource`, `old_status` (`null` for a new target), `new_status`, `expected`, `message`, `checked_at` and `run_id`.
- **ntfy:** a POST to the topic URL with the scrubbed message as body and the headers `Title`, `Priority` (`high` for a failure, `default` for a recovery), `Tags` and, with a token, `Authorization: Bearer`. These header names follow the ntfy documentation; they were not checked against a live server.

A change that was muted, or whose delivery failed, is not sent again later: the next run compares against the status it recorded. A failed delivery prints an error and makes the run exit 1. `health.notify` replaces the deprecated `notifications` block of `settings.yaml`, which was ignored.

## Muting

`health.mute` silences changes while a rule is active. A muted change is still recorded and is printed as muted; it is not sent.

```yaml
health:
  mute:
    - target: "fw-*"                       # glob on the provider, or on provider/resource
      check: connectivity                  # optional, an exact check name
      until: 2026-01-01T06:00:00+00:00     # must carry a timezone offset
      reason: planned maintenance
    - target: openwrt@office
      daily: "23:00-02:00"                 # HH:MM-HH:MM in host local time, may wrap midnight
```

`target` and `check` are optional and an omitted one matches everything. Every rule needs `until` or `daily`, so there is no permanent silence. A rule with both is active while either holds.

## Unattended runs

`--unattended` makes the command fail at once, with exit 1, instead of waiting for a person. It checks in two phases: the SOPS age key before anything is decrypted, then the secret backends once the environment has loaded.

| Backend | Unattended |
|---------|------------|
| `secret://env/` | works |
| `secret://sops/` with an age key on disk (`envs/<env>/age.key`, `SOPS_AGE_KEY_FILE`, the config repository's `secrets/age.key`, `SOPS_AGE_KEY` or the default `keys.txt`) | works |
| `secret://bitwarden/` with the bootstrap credentials in the environment or in sops, and `bw` on `PATH` | works: every `bw` call passes `--nointeraction` |
| A passphrase-protected age identity | does not: it needs an interactive unlock, and the preflight refuses it |

The error reads `Unattended run cannot continue: <problem>. An unattended run never prompts; see the Unattended runs section of the health checks docs.`

## Read-only rule and locking

The engine never acquires or releases a deployment lock; its only write is one batch insert into its own table. A check that declares `needs_lock` is recorded as `skipped` while another process holds a live lock on the environment. The built-in `connectivity` check does not need the lock, so it runs during an apply.

## Storage

Results are appended to the `health_check_results` table (run id, environment, check, provider, resource, status, expected, message, time). `status` is a plain string, so a new status needs no schema change. The table is created by the normal state initialization on SQLite and PostgreSQL, and `state copy-db` copies it. `state prune` deletes an environment's rows, `state prune-history` the old ones beyond the newest result per target, and `state rename-env` moves them to the new name. Messages are scrubbed before they are stored or printed: URL credentials are removed, the values of secret-looking environment variables are masked, and a message is capped at 500 characters.

## JSON shape

```json
{
  "environment": "prod",
  "run_id": "3f2c...",
  "failed": false,
  "results": [
    {
      "run_id": "3f2c...",
      "environment": "prod",
      "check": "connectivity",
      "provider": "openwrt@office",
      "resource": null,
      "status": "offline",
      "expected": true,
      "message": "offline: connection timed out (transient, expected)",
      "checked_at": "2026-01-01T12:00:00+00:00"
    }
  ],
  "transitions": [
    {
      "check": "connectivity",
      "provider": "fw-prod",
      "resource": null,
      "old_status": "ok",
      "new_status": "offline",
      "expected": false,
      "muted": false
    }
  ],
  "notify_errors": []
}
```

`status --json` prints the same object without `run_id`, `failed`, `transitions` and `notify_errors`.

## Related

- [ADR-0052](../decisions/0052-health-checks-are-read-only-checks-recorded-in-a-state-table.md)
- [ADR-0054](../decisions/0054-health-notifications-fire-on-transitions-derived-from-recorded-results.md)
- [Validation and Pre-Flight Checks](validation.md)
