---
title: "ADR-0055: Orchestration events notify through health.notify notifiers"
description: Orchestration events go to the health.notify notifiers through an opt-in events list, and the unused notifications block is deprecated
date: 2026-12-10
audience:
  - contributors
tags:
  - adr
---

# ADR-0055: Orchestration events notify through health.notify notifiers

## Status

Accepted

## Context

The `notifications:` block of an environment's `settings.yaml` was parsed but never used: the Orchestrator built a `NotificationManager` from a path that nothing passed, so its channel list was always empty and a configured channel received nothing, silently. The slack and webhook notifiers behind it used `requests`, swallowed delivery failures, did not resolve `secret://` values and had no ntfy support. ADR-0054 had already added the `health.notify` notifiers (webhook and ntfy) with `secret://` resolution and redacted delivery errors, and decided on a separate list instead of `notifications.channels` because the old path was not wired. Two notifier configurations that look alike but behave differently is the failure to avoid (#1895).

## Decision

Orchestration events are delivered through the `health.notify` notifiers.

- A notifier gets a new optional `events:` list (drift_detected, policy_violation, policy_check_failed, plan_failed, after_apply, apply_failed, after_destroy, destroy_failed). The default is empty, so a notifier receives health transitions only until it opts in. The key stays `health.notify` so existing configs keep working.
- An `EventNotifier` subscribes to those events. It resolves an environment's opted-in notifiers on the first matching event and caches them. Nothing is resolved for an environment without an opted-in notifier.
- Payloads are whitelisted (counts, names, scrubbed one-line messages); raw plan output and apply results are never forwarded.
- A setup or delivery failure prints a warning and never raises, so a notification problem cannot change the result of a plan, apply or drift run.
- Events marked `automated` (the remediator's re-emitted copies) are skipped, so each drift or apply is sent once. `health.mute` does not apply to events.
- The `notifications:` block is deprecated: it still loads, and loading it and `config doctor` warn and point to `health.notify`. It is not mapped automatically: Slack has no matching notifier type, channel `config` is untyped, the `levels` filter has no counterpart, and a silent mapping would send events that were never sent before.
- `NotificationManager` and the slack and webhook notifiers (`core/notifications/`) are removed.

## Rationale

One notifier configuration serves health transitions and orchestration events, and it reuses delivery code that is tested, resolves secrets, redacts URLs in errors and uses the standard library. Making `events:` opt-in leaves every existing `health.notify` entry unchanged. Wiring the old path up would have kept two notifier stacks, one of them untested for delivery failures.

## Consequences

- Users of the dead `notifications:` block must migrate by hand; the docs show a before and after.
- Slack and Discord incoming webhooks are not supported directly; a generic webhook or ntfy topic is.
- The public `Orchestrator` constructor keeps `notifications_config` as an ignored, deprecated keyword.

## Related

- Issue #1895
- ADR-0054 (health notifications fire on transitions); extended by this ADR
- Documentation: [Notifications](../configuration/notifications.md), [Health Checks](../usage/health-checks.md)
