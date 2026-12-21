---
title: "ADR-0002: State locking via deployment_locks table"
description: "Serialize apply and destroy per environment with a uniquely indexed deployment_locks table"
audience:
  - contributors
tags:
  - adr
---

# ADR-0002: State locking via deployment_locks table

## Status

Accepted

## Context

`StateManager` coordinates deployment history, resource tracking, and events for every `infra apply` / `infra destroy`, but it has no mutual-exclusion mechanism across concurrent runs. When two operators (or two CI jobs) kick off an apply against the same environment simultaneously, both runs race on resource creation, state updates, and Terraform backend writes. The outcome is corrupted InfraFoundry state, duplicated resources, and unpredictable infrastructure drift.

Terraform backends provide their own lock for the generated `.tfstate` files, but InfraFoundry's own state DB, event log, and multi-runner workflow sit *outside* that lock - so relying on it is insufficient. See `docs/architecture/state-management.md` for the wider state model.

We need a correctness primitive that:
- Works against both SQLite (default) and PostgreSQL.
- Fails fast by default so operators see contention instead of silent waits.
- Has a stale-lock recovery path for crashed processes.
- Leaves `plan` unlocked (CI plan jobs should never queue behind an apply).
- Offers an audited escape hatch for emergencies.

Addresses #246. One holder at a time: #2046 (part of #2008). Held through the confirmation: #2080.

## Decision

Introduce a `deployment_locks` table with a unique index on `environment`. Wrap `Orchestrator.apply()` and `Orchestrator.destroy()` in a context manager (`environment_lock`) that:

1. Inserts a lock row keyed by `environment`. The unique constraint is the atomic primitive - exactly one writer wins.
2. Records `locked_by` (`user@host:pid`), `acquired_at`, and `expires_at` (TTL-based, default 1 hour).
3. On contention, immediately raises `LockAcquisitionError` (default `--lock-timeout 0`). Operators can opt into blocking waits with `--lock-timeout <seconds>`.
4. Recovers automatically from expired locks: the next acquirer updates the row in place rather than refusing. The takeover is one conditional `UPDATE` that repeats the values it read (compare-and-swap) and checks the row count, so of two runs that find the same expired row only one wins; the other ends as "locked" (#2046).
5. Always releases in `finally`, even on exception. The release deletes only the row this run acquired (`locked_by` and the `acquired_at` that `acquire` returned). If the lock expired and another run took it over, that run's row is left alone and a warning is logged; a row that is already gone is not an error. Only `infra unlock --force` deletes another holder's row (#2046).
6. Emits `LOCK_ACQUIRED` / `LOCK_RELEASED` / `LOCK_TIMEOUT` / `LOCK_HEARTBEAT_FAILED` events through the existing `EventManager`.

A background heartbeat thread started by `environment_lock` auto-extends the lock every `ttl/3` seconds while the holding process is alive, so a long-running apply never self-evicts. Because the heartbeat decouples "how long can an apply run" from "how long must we wait before considering a crashed holder dead", the default TTL was lowered from 1 hour to **10 minutes** (600 s). Heartbeat failures (DB hiccup, row taken over after a prior expiry) are logged and emitted as `LOCK_HEARTBEAT_FAILED` but do **not** abort the in-flight apply — aborting on a transient failure is worse than continuing under a ticking TTL.

Management surface:
- `foundry infra unlock --env <name>` refuses active locks, releases expired ones.
- `foundry infra unlock --env <name> --force` force-releases (with confirm prompt unless `--yes`).
- `foundry infra unlock --list` shows all current locks.
- `INFRAFOUNDRY_SKIP_LOCK=1` environment variable bypasses locking entirely, with a loud warning. Used only in emergencies when the state DB is inaccessible.

`infra apply` holds the lock from its plan through the confirmation question to the apply (#2080), because it plans first, shows the plan, and then asks (see ADR-0023). A refusal, Ctrl-C or end of input at the question releases the lock like any other exit, and nothing is applied. This is the order `infra rollback to` already used. The standalone `plan` command stays unlocked.

`plan` is intentionally **not** locked - it only reads state and generates files, so running it in parallel with an active apply on the same env is safe and useful.

Schema change is delivered through `Base.metadata.create_all()` - the existing initialization path. No Alembic migration is introduced; the broader Alembic tracking work is scoped to #196.

## Consequences

**Positive**

- Concurrent applies/destroys on the same environment now fail fast with a clear, actionable error message (`foundry infra unlock --env <name>`).
- `plan` stays lock-free, preserving CI preview workflows.
- Works identically on SQLite and PostgreSQL - both honor the unique constraint.
- Stale lock recovery means a crashed apply does not permanently block future runs (at worst, the next operator waits for `lock_ttl` seconds or uses `--force`).
- All lock transitions are observable via the existing event system.

**Negative / trade-offs**

- TTL-based recovery introduces a time window where a truly alive but slow process may have its lock taken over. With the heartbeat in place the default TTL is 10 minutes — small enough for fast crash recovery, and the heartbeat keeps live applies from self-evicting. Operators can still raise `--lock-ttl` if their environment has sustained DB connectivity issues that block heartbeats.
- The lock is advisory from Terraform's perspective - if someone runs `terraform apply` directly against the same generated files while a foundry apply holds the lock, the direct invocation is not blocked. See feedback `feedback_use_infra_not_terraform.md` for the mitigating user contract.
- Requires manual intervention (`unlock --force`) when a process dies holding a lock and TTL has not yet expired.
- `INFRAFOUNDRY_SKIP_LOCK` exists and can be abused; this is an accepted trade-off for emergencies.

**Follow-ups (resolved)**

- Lock heartbeat / TTL extension during long applies — delivered in #498. See the "Decision" section above and `docs/architecture/state-management.md` (section "Heartbeat").

- `infra rollback to` takes the same lock, held from the plan through the confirmation to the apply (#2026). Its configuration check counts untracked files that git does not ignore as uncommitted, because the loader reads them like committed ones.

- The lock is held by every command that changes an environment's state or infrastructure, not only `apply` and `destroy` (#2046). The list below is the decision; a new command that changes state takes the lock.

  | Command | Lock | Why |
  | :--- | :--- | :--- |
  | `infra apply`, `infra destroy` | yes | The original scope. |
  | `infra rollback to` | yes | Plans and applies (#2026). |
  | `infra drift remediate` | yes, through `apply` | It calls `apply` for the remediation; the command takes no second lock of its own, which would deadlock on it. |
  | `infra reset` | yes | Wipes a component on the device. |
  | `infra move-package` | yes, both environments, in name order; not with `--dry-run` | Moves files, Terraform state and state rows between two environments. |
  | `state prune`, `state rename-env`, `state reconcile` | yes, around the write; not with `--dry-run` | They rewrite the state rows an apply reads and writes. The early "unexpired lock" refusal stays so a held lock is reported before the prompts. `rename-env` leaves its own lock row under the old name until it is released; `prune` may delete it, which the release accepts. |
  | `state prune-history` | yes, every affected environment in name order, around the write; not with `--dry-run` | It deletes old rows of the tables an apply reads and writes (#2049). |
  | `state backend migrate` | yes, not with `--dry-run` | Moves Terraform state. |
  | `certs issue`, `certs renew` | yes | They install certificates on devices. `renew` is unattended: it takes no lock when nothing is due and exits `75` when the lock is held. |
  | `provider openwrt upgrade`, `provider mikrotik upgrade`, `provider qnap upgrade` | yes | Firmware changes. |
  | `provider kubernetes restore`, `provider kubernetes backup` | yes | They change a workload's volume or its backups. |
  | `infra plan` | no | Decided above. |
  | `infra unlock` | no | It manages the lock; `--force` is the one way to delete another holder's row. |
  | `state copy-db` | no | It refuses while any unexpired lock exists, which covers every environment at once. |
  | `health check` | no | Read-only; checks that need the lock are skipped, with a note, while another run holds it. |
  | `secrets rotate`, `host-keys`, `migrate`, `set`; `config set`, `config migrate`, `config create`, `config new` | no | They edit the configuration repository or a secret backend, not the state database or the infrastructure; git is the protection there. |
  | `infra drift detect`, `drift history`, `deployed`, `history`, `list`, `status`, `test`, `security`, `doctor`, `collect`, `analyze`, `state init`, `backup`, `list`, `resources`, `audit`, `deps`, `policy`, `provider proxmox export`, `provider proxmox dump` | no | Read-only, or they change only the local machine. |

  Commands that take the lock never call `apply` or `destroy` inside it (the lock is not re-entrant: a second acquire in the same environment fails). A command that spans two environments takes both locks in name order.

**Out of scope (follow-ups)**

- Distributed coordination backends (Redis, etcd).
- Locking `plan`.
- Alembic migrations (tracked separately under #196).

## Implementation

See `docs/architecture/state-management.md` (section "InfraFoundry-level locking") for the user-facing description and the `src/infrafoundry/core/state/lock_repository.py`, `lock_context.py`, and `src/infrafoundry/cli/commands/infra/unlock.py` modules for the code.
