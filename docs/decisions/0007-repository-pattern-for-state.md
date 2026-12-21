---
title: "ADR-0007: Use Repository Pattern for State Management"
description: "Abstract state database access behind repository classes"
audience:
  - contributors
tags:
  - adr
---

# 1. Use Repository Pattern for State Management

**Date:** 2025-12-01
**Status:** Accepted

## Context
The state management system needs to handle complex CRUD operations for deployments, resources, and events. We need to support multiple backend databases (SQLite for local dev, PostgreSQL for production teams) and ensure that the core business logic is decoupled from specific database implementation details (SQLAlchemy sessions, queries).

## Decision
We will use the **Repository Pattern** to abstract data access logic.

- **`DeploymentRepository`**: Handles all deployment-related queries.
- **`ResourceRepository`**: Handles all resource state tracking queries.
- **`StateManager`**: Acts as the Unit of Work / Facade over these repositories.

## Consequences
**Positive:**
- **Testability:** Repositories can be easily mocked for unit tests without spinning up a real database.
- **Decoupling:** Business logic (Orchestrators) doesn't need to import SQLAlchemy models or know about session management.
- **Flexibility:** Switching ORMs or database backends in the future is confined to the repository layer.

**Negative:**
- **Boilerplate:** Requires writing wrapper methods for every query instead of using the ORM directly in business logic.

## Related Issues
- [#1175](https://github.com/endavis/infrafoundry/issues/1175): `state prune` deletes an environment's rows through `StateManager` in one transaction.
- [#1203](https://github.com/endavis/infrafoundry/issues/1203): `state rename-env` renames an environment's rows through `StateManager` in one transaction.
- [#2049](https://github.com/endavis/infrafoundry/issues/2049): `state prune-history` deletes old history through `StateManager` in one transaction, keeping what current readers use.
- [#1423](https://github.com/endavis/infrafoundry/issues/1423): `state reconcile` appends `ACTIVE` rows over stale `PLANNED` rows through `StateManager` in one transaction.

- [#1762](https://github.com/endavis/infrafoundry/issues/1762): `state copy-db` copies the state database to another backend with SQLAlchemy Core in one transaction ([ADR-0048](0048-state-database-moves-between-backends-by-a-core-copy-command.md)); `StateManager()` reads `INFRAFOUNDRY_STATE_CONNECTION`.

## Alternatives Considered
- **Active Record Pattern:** Rejected because it couples business logic tightly to the database schema.
- **Direct SQLAlchemy Usage:** Rejected because it makes unit testing difficult and leaks database concerns into the Orchestrator layer.
