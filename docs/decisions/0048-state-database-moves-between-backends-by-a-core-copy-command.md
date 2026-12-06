---
title: "ADR-0048: State database moves between backends by a Core copy command"
description: "The state database moves between backends by a SQLAlchemy Core copy command that runs in one transaction and verifies the result."
date: 2026-12-06
audience:
  - contributors
tags:
  - adr
---

# ADR-0048: State database moves between backends by a Core copy command

## Status
Accepted

## Context
The state database is SQLite by default, and the PostgreSQL backend that ADR-0007 anticipates had no way to take existing deployment history, resources, locks and audit entries along (#1762). The repository has no schema migration tool. The command that moves data must not switch backends by itself, must leave the old database intact, and must leave a target either complete or untouched.

## Decision
- `foundry state copy-db --to <url>` copies every table of the current state database into another backend with SQLAlchemy Core: it walks `Base.metadata.sorted_tables`, reads in id order in batches and inserts with explicit ids. Core was chosen over Alembic (no migration history exists to build on) and pgloader (an extra external tool that does not know the models or the audit checksum).
- The whole copy runs in one target transaction. A failed run leaves the target untouched; `--force` empties a non-empty target inside the same transaction.
- The copy is verified afterwards: row counts per table, and every audit entry is re-checked on the target. Entries failing only on the target block; entries that already failed on the source are warnings.
- The command is named `copy-db`, not `migrate`: `state backend migrate` already means the Terraform state backend, and the command does not change schemas. It only prints the `INFRAFOUNDRY_STATE_BACKEND` and `INFRAFOUNDRY_STATE_CONNECTION` lines to set, with the password masked.
- The PostgreSQL driver is the optional `postgres` extra (psycopg 3), so URLs take the form `postgresql+psycopg://user:password@db.example.com:5432/infrafoundry`. A plain `postgresql://` URL needs psycopg2, which is not installed.
- `StateManager()` without a connection string uses `INFRAFOUNDRY_STATE_CONNECTION` when it is set, so setting the printed variables takes effect for every command.

## Rationale
Core inserts with explicit ids keep every id, so rows that reference each other by id (dependencies, events, locks) stay valid without remapping. One transaction makes the failure mode simple: nothing to clean up. A separate verification step catches silent loss, and re-checking the audit checksums shows the tamper-detection data survived the move.

## Consequences
**Positive:** existing history moves to PostgreSQL without manual steps; the source is never modified; a failed copy needs no cleanup.

**Negative:** one large transaction on big databases; PostgreSQL-only behaviour (sequence reset, string lengths) is tested through statement capture, not against a live server.

## Documentation
- [State Management: Moving the State Database to PostgreSQL](../architecture/state-management.md#moving-the-state-database-to-postgresql)
- [CLI reference: `state copy-db`](../usage/cli-reference.md#state-copy-db)

## Related Issues
- [#1762](https://github.com/endavis/infrafoundry/issues/1762): migrate the state database from SQLite to PostgreSQL.
- Builds on [ADR-0007](0007-repository-pattern-for-state.md).
