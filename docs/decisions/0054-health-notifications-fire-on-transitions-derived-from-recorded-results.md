---
title: "ADR-0054: Health notifications fire on transitions derived from recorded results"
description: Health notifications fire when a status changes, derived from the recorded results table with no new state.
date: 2026-12-10
audience:
  - contributors
tags:
  - adr
---

# ADR-0054: Health notifications fire on transitions derived from recorded results

## Status
Accepted

## Context
Issue #1756 turns the health engine of ADR-0052 into something a timer can run: a per-check cadence, notifications when a status changes, mute rules and a run that never prompts. The decisions below were made against what the code has: result rows are immutable, the project has no migration tool (`create_all` creates a new table but not a new column), and the generic `notifications.channels` path takes untyped config, resolves no `secret://` values and has no ntfy support.

## Decision
- **Transitions come from the recorded results.** Before a run, `HealthStore.last_known()` reads the newest non-`skipped` row per (check, provider, resource). A change notifies when the status differs and at least one side is a failure. A new target notifies only when it is failing. `skipped` and an expected transient offline never notify. No new table and no new column.
- **No resend.** A change that was muted, or whose delivery failed, is not sent again later, because the next run compares against the status it recorded. A failed delivery prints an error and fails the run (exit 1).
- **A separate `health.notify` list** of webhook and ntfy notifiers in `settings.yaml`, not `notifications.channels`. `url`, `token` and header values may be whole `secret://` URIs, resolved before any check runs; the resolved URL must be http(s). HTTP uses the standard library, so there is no new dependency.
- **Cadence with one timer:** `health.checks.<name>.interval` (minimum 1m) plus `--due-only`, which runs the checks whose interval has elapsed since their newest recorded row, with 30 seconds of grace. A timer unit is documented, not installed.
- **Mute rules:** `health.mute` entries with an optional `target` glob and `check`, and a required `until` (timezone-aware) or `daily` window in host local time. There is no permanent silence. A muted change is recorded and printed, not sent.
- **Unattended preflight:** `--unattended` checks for an age key before any SOPS decryption and refuses a passphrase-protected identity, then checks that `bw` and the bootstrap credentials are available. It exits 1 with a message instead of prompting.

## Rationale
Deriving changes from the immutable results table keeps the schema stable and needs no state of its own; the cost is the no-resend rule, which is documented. A separate, typed notifier list gives `secret://` resolution, ntfy and honest failure reporting without changing a path the rest of the code uses.

## Consequences
- A muted or undelivered change is lost to the notifiers; the recorded history and `health status` still show it.
- The ntfy header names follow its documentation and were not checked against a live server.
- A new notifier type needs a request builder in `core/health/notify.py`.

## Related
- Issue #1756; related #1755, #1760
- ADR-0052
- Extended by ADR-0055 (#1895): orchestration events use the same notifiers
- Documentation: [Health Checks](../usage/health-checks.md)
