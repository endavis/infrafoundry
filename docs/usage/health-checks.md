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
foundry health status --env prod                     # latest result per target
foundry health status --env prod --history 20        # the last 20 recorded results
```

- `check` accepts `--env`, `--checks` (comma-separated names; default all) and `--json`. It exits 1 when any result is a failure, and 2 for an unknown check name.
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

## Read-only rule and locking

The engine never acquires or releases a deployment lock; its only write is one batch insert into its own table. A check that declares `needs_lock` is recorded as `skipped` while another process holds a live lock on the environment. The built-in `connectivity` check does not need the lock, so it runs during an apply.

## Storage

Results are appended to the `health_check_results` table (run id, environment, check, provider, resource, status, expected, message, time). `status` is a plain string, so a new status needs no schema change. The table is created by the normal state initialization on SQLite and PostgreSQL, and `state copy-db` copies it. `state prune` deletes an environment's rows and `state rename-env` moves them to the new name. Messages are scrubbed before they are stored or printed: URL credentials are removed, the values of secret-looking environment variables are masked, and a message is capped at 500 characters.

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
  ]
}
```

`status --json` prints the same object without `run_id` and `failed`.

## Related

- [ADR-0052](../decisions/0052-health-checks-are-read-only-checks-recorded-in-a-state-table.md)
- [Validation and Pre-Flight Checks](validation.md)
