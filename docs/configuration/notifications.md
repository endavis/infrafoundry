---
title: "Notifications Guide"
description: "Send drift, policy, plan, apply and destroy events to webhooks and ntfy through health.notify"
audience:
  - users
tags:
  - configuration
---

# Notifications Guide

## Overview

InfraFoundry sends orchestration events (drift detected, policy violations, plan, apply and destroy outcomes) to the notifiers in `health.notify`: webhooks and [ntfy](https://ntfy.sh) topics. The same notifier configuration also carries [health check](../usage/health-checks.md) status changes, so one list serves both. See [ADR-0055](../decisions/0055-orchestration-events-notify-through-healthnotify-notifiers.md).

A notifier receives health status changes always. It receives orchestration events only for the names in its `events:` list; with no `events:` it gets none.

## Audience and Prerequisites

- **Audience:** Operators who want deployment and drift alerts; platform teams integrating InfraFoundry events into chat and ops tools.
- **Prereqs:** Access to the config repo and a webhook or ntfy topic URL.

## Quick Start

Add a notifier with an `events:` list to `envs/<env>/settings.yaml`:

```yaml
health:
  notify:
    - name: ops
      type: webhook
      url: secret://sops/health/hook_url
      events:
        - drift_detected
        - after_apply
        - apply_failed
    - name: phone
      type: ntfy
      url: https://ntfy.example.com/infra
      token: secret://sops/health/ntfy_token
      events:
        - policy_violation
        - plan_failed
```

Then run an operation that emits a matching event:

```bash
foundry infra apply --env prod
foundry infra drift detect --env prod
```

## Supported Events

| Event | Sent when | Severity |
|-------|-----------|----------|
| `drift_detected` | Drift detection finds changes in a provider | warning |
| `policy_violation` | A policy reports an error or warning | error for `level: error`, otherwise warning |
| `policy_check_failed` | A policy check ends with errors | error |
| `plan_failed` | A plan fails | error |
| `after_apply` | An apply completes | info |
| `apply_failed` | An apply fails | error |
| `after_destroy` | A destroy completes | info |
| `destroy_failed` | A destroy fails | error |

An unknown name, or a duplicate, is rejected when the settings load.

## Payloads

Payloads never carry secrets, raw tool output (such as the Terraform plan text) or apply results. They hold counts, names and one-line messages, scrubbed of URL credentials.

- **webhook:** one JSON POST per event with `source` (`infrafoundry`), `event`, `environment`, `severity` (`info`, `warning` or `error`), `title`, `message`, `details` and `occurred_at` (ISO 8601, UTC). `details` holds the whitelisted fields of the event: for drift the provider (or `providers`) and the `to_add`, `to_change` and `to_destroy` counts; for a policy violation the `policy`, `resource` and `level`; for a failed policy check the `errors` and `warnings` counts; for apply and destroy the `deployment_id` and the provider names; for a failure the `deployment_id` and a scrubbed `error`.
- **ntfy:** a POST to the topic URL with the message as body and the headers `Title` (`[<env>] <title>`), `Priority` (`high` for an error, `default` otherwise), `Tags` (`x`, `warning` or `white_check_mark`) and, with a token, `Authorization: Bearer`.

`url`, `token` and each `headers` value may be a whole `secret://` URI. Secrets are resolved on the first matching event of an environment, and only for notifiers that list `events:`.

## Behavior

- **Failures never fail a run.** A bad `secret://` URI or an unreachable endpoint prints a warning (and, during an apply, adds it to the warnings panel). The result and exit code of the plan, apply or drift run do not change. A setup failure disables event notifications for that environment for the rest of the process.
- **Remediation duplicates are skipped.** Automated drift remediation re-emits `drift_detected` and `after_apply` with an `automated` flag after the detector and the apply have already sent them. The notifier skips those copies. `notify_on_drift` and `notify_on_remediation` in `drift_remediation` control only the remediator's own handler events.
- **Mutes do not apply.** `health.mute` matches a health `check` and `target`, which events do not have, so it never silences an event.

## Validation and Checks

- `foundry config doctor` warns about a deprecated `notifications:` block (see below).
- Run `foundry infra plan --env <env>` or a drift detection and watch the target for the message.

## Deprecated: `notifications:` and `notifications.yaml`

The `notifications:` block in `settings.yaml` and the `notifications.yaml` file described by earlier versions of this page are deprecated and ignored. Nothing ever read `notifications.yaml`, and the block was parsed but never delivered anywhere. Loading an environment that has the block logs a warning, and `foundry config doctor` reports it as a warning.

There is no automatic mapping: Slack channels have no matching notifier type, channel `config` was untyped (`webhook_url` or `url`), the `levels` filter has no counterpart, and mapping silently would start sending events that were never sent before. Migrate by hand:

```yaml
# Before: ignored
notifications:
  channels:
    - name: ops-webhook
      type: webhook
      config:
        webhook_url: https://hooks.example.com/infra
      events:
        - drift_detected
        - policy_violation
```

```yaml
# After
health:
  notify:
    - name: ops-webhook
      type: webhook
      url: https://hooks.example.com/infra
      events:
        - drift_detected
        - policy_violation
```

## Related Documentation

- [Health Checks](../usage/health-checks.md)
- [Drift Detection](../guides/drift-detection.md)
- [Drift Remediation](../guides/drift-remediation.md)
- [Configuration Guide](overview.md)
- [Architecture: Event System](../development/event-system.md)

## Troubleshooting

- **Symptom:** No messages delivered. **Fix:** Check that the notifier lists the event in `events:`; a notifier without `events:` gets health changes only.
- **Symptom:** "event notifications disabled for <env>". **Fix:** The message names the notifier and the `secret://` URI that failed to resolve, or the URL scheme that is not `http(s)`.
- **Symptom:** "event notification failed". **Fix:** The line names the notifier and the host. Check that the endpoint is reachable and accepts the request.

---

Last updated: 2026-12-10


---
[Back to Table of Contents](../index.md)
