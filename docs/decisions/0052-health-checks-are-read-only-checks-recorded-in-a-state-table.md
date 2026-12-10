---
title: "ADR-0052: Health checks are read-only checks recorded in a state table"
description: Health checks only probe and read, and append their results to a health_check_results table in the state database.
date: 2026-12-09
audience:
  - contributors
tags:
  - adr
---

# ADR-0052: Health checks are read-only checks recorded in a state table

## Status
Accepted

## Context
`infra doctor` validates a configuration before a change, but nothing records whether the infrastructure is reachable now or when that changed. Issue #1755 adds a health engine for that. The decisions below were made against what the code already has: #1753 classifies only "offline" (a failed TCP connect), authentication and host-key failures happen after the connect (ADR-0046), and the project has no migration tool: new tables come from `StateManager.initialize()` (`create_all` plus `ensure_indexes`).

## Decision
- **Storage:** an append-only `health_check_results` table in the state database, created by the existing initialization on SQLite and PostgreSQL. No new dependency (no alembic). Rows are never updated, except that `state rename-env` rewrites `environment` (#1874).
- **Status is a String column, not an enum**, so a new status needs no schema change. The vocabulary is `ok`, `offline`, `auth_failed`, `host_key_changed`, `error` and `skipped`.
- **Failure rule:** `offline`, `auth_failed`, `host_key_changed` and `error` fail the run, unless the result is `expected`. An offline `transient: true` instance is stored as `offline` with `expected` set. `skipped` never fails. `health check` exits 1 on any failure.
- **Read-only:** a check only probes and reads. The engine's one write is one batch insert into its own table.
- **No locking:** `deployment_locks` allows one exclusive lock per environment, so a shared lock needs a lock-table change that is out of scope. Checks declare `needs_lock`; the engine never takes a lock and records such a check as `skipped`, with a note, while another process holds a live lock.
- **Connectivity check:** it reuses the #1753 probe and `is_transient` for instances with a `reachability_endpoint` hook, then runs the provider's `infra doctor` connectivity hook (ADR-0023) into a fresh report. Failed error results are classified by a structured `details["health_status"]` hint (added additively to the shared connectivity validator), then an SSH host-key failure, authentication wording, offline wording, else `error`. The worst status wins. Providers that do not use the shared validator are classified from message text, a stated limitation.
- **Scrubbing:** messages lose URL credentials, have secret-looking environment values masked and are capped before they are printed or stored.

## Rationale
Reusing the doctor hooks avoids a second set of per-provider connectivity code. A String status and an append-only table keep the schema stable and the history complete. Skipping instead of locking keeps a health check from blocking, or being blocked by, an apply.

## Consequences
- `state prune` deletes the table's rows (a provider prune matches `provider` exactly) and `state rename-env` moves them to the new name (#1874).
- Classification of providers outside the shared validator depends on message wording.

## Related
- Issue #1755; related #1753, #1760, #1874
- [ADR-0054](0054-health-notifications-fire-on-transitions-derived-from-recorded-results.md) (notifications and scheduling built on these results, #1756)
- ADR-0046, ADR-0023
- Documentation: [Health Checks](../usage/health-checks.md)
