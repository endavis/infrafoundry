---
title: "Orchestrator Architecture"
description: "The orchestrator as a thin coordinator and the workflow classes that do the work"
audience:
  - contributors
tags:
  - architecture
---

# Orchestrator Architecture

## Overview

The Orchestrator is a thin coordinator that wires providers, runners, policy checks, drift detection, state, events, and notifications. Dedicated workflow classes handle plan/apply/destroy/rollback/status while the Orchestrator focuses on delegation and ordering.

## Audience and Prerequisites

- **Audience:** Contributors extending orchestration workflows or debugging execution order.
- **Prereqs:** Understanding of InfraFoundry providers, runners, and state/event systems.

## When to Use This

- Tracing how plan/apply/destroy invoke helpers.
- Adding new workflow steps or hooks.
- Ensuring providers are registered and grouped correctly.

## Quick Start

1. Run a workflow to see orchestration in action:
   ```bash
   foundry infra plan --env dev
   foundry infra apply --env dev
   foundry infra destroy --env dev
   ```
2. Inspect generated artifacts and events to verify order and outputs.

## Architecture Details

- **Delegation pattern:** Top-level Orchestrator is a facade; workflow classes (`Validation/Plan/Apply/Destroy/Rollback/Drift/Status` orchestrators in `core/orchestrator_workflows.py`) implement steps.
- **Helpers coordinated:**
  - ConfigManager (resource loading/validation). It memoizes `load_environment` and `get_all_resources_all_providers` per instance and returns deep copies; it offers `clear_cache()` and `cache_stats()`. `load_environment` also shares its result between managers in the same process (callers that build `ConfigManager(config_dir)` per call decrypt once per run). The shared entry is keyed by config dir, environment and the `SOPS_*`, `AGE*` and `INFRAFOUNDRY_*` environment variables, and is reused only while the name, inode, mtime and size of the files in the base and environment directories are unchanged, so an edit or a new file is always seen. A manager with a custom secret provider never shares. Entries live in memory only; `clear_cache()` empties them as well. The per-instance caches are not invalidated when files change.
  - PolicyEngine (pre-deployment checks)
  - Dependency graph builder (ordering)
  - Provider credential mapping (credentials flow via `TF_VAR_*` env vars)
  - Providers (render Terraform/Ansible)
  - Runners via DeploymentExecutor (IaC runner execution; Ansible is not run by plan or apply, see the note after the workflow outline)
  - StateManager (deployments/resources/events)
  - EventManager (BEFORE/AFTER/FAILED events across lifecycle)
  - EventNotifier (subscribed to events; delivers to `health.notify` notifiers)
- **Workflow outline:**
  1. Create deployment record; emit BEFORE event.
  2. Load/validate resources; check policies; group by provider.
  3. Track resources in state; render IaC configuration; credentials passed via `TF_VAR_*` env vars.
  4. Execute via runners; update state; emit AFTER or FAILED events.
- **Provider registry:** Providers registered once; grouped resources dispatched per provider.

!!! note "Ansible is not part of plan or apply"
    Only runners whose `is_iac_runner` property is true generate configuration and run during plan, apply and destroy (`_regenerate_iac_configs` in `src/infrafoundry/core/orchestrator_workflows.py` and the runner loop in `src/infrafoundry/core/deployment_executor.py`). Terraform, OpenTofu and the OPNsense direct runner return true. `AnsibleRunner` inherits `BaseRunner.is_iac_runner = False` (`src/infrafoundry/core/runners/base_runner.py`), so `infra plan` and `infra apply` do not call `generate_ansible` or run `ansible-playbook`.

## Workflow Sequence Diagrams

The following sequence diagrams illustrate the interaction flow between components during key workflows.

### Plan Workflow

```mermaid
sequenceDiagram
    actor User
    participant CLI
    participant Orchestrator
    participant PlanOrchestrator
    participant StateManager
    participant EventManager
    participant ConfigManager
    participant PolicyEngine
    participant Provider
    participant Runner

    User->>CLI: infra plan --env dev
    CLI->>Orchestrator: plan(env_name, dry_run, resource_filter)
    Orchestrator->>PlanOrchestrator: plan(env_name, dry_run, resource_filter, enforce_policies)

    PlanOrchestrator->>StateManager: create_deployment(env, "plan", user, dry_run, metadata)
    StateManager-->>PlanOrchestrator: deployment_id

    PlanOrchestrator->>EventManager: emit_event(BEFORE_PLAN, env, data)
    EventManager-->>PlanOrchestrator: event emitted

    PlanOrchestrator->>ConfigManager: load_resources(env_name)
    ConfigManager-->>PlanOrchestrator: all_resources, resources_by_provider

    alt has policies
        PlanOrchestrator->>PolicyEngine: check_policies(env, resources, enforce)
        PolicyEngine-->>PlanOrchestrator: policy results
    end

    loop for each provider
        PlanOrchestrator->>PlanOrchestrator: validate_resources(provider_resources)

        PlanOrchestrator->>StateManager: get_managed_resources(env, provider)
        Note over PlanOrchestrator,StateManager: Only resources not yet managed get a PLANNED row (#1417)
        PlanOrchestrator->>StateManager: track_resource(deployment_id, env, provider, resource, PLANNED)
        StateManager-->>PlanOrchestrator: tracked_resource

        PlanOrchestrator->>EventManager: emit_event(RESOURCE_PLANNED, env, resource_data)

        alt not dry_run
            PlanOrchestrator->>Provider: set_environment(env_name)
            PlanOrchestrator->>Provider: ensure_directories()

            Note over PlanOrchestrator,Runner: Credentials passed via TF_VAR_* env vars

            loop for each IaC runner (is_iac_runner is true)
                PlanOrchestrator->>Provider: generate_{tool}(resources)
                Provider-->>PlanOrchestrator: config generated

                Note over PlanOrchestrator,Runner: Check if isinstance(runner, Plannable)
                PlanOrchestrator->>Runner: plan(provider)
                Runner-->>PlanOrchestrator: PlanResult
            end
        end
    end

    PlanOrchestrator->>StateManager: update_deployment_status(deployment_id, COMPLETED)
    PlanOrchestrator->>EventManager: emit_event(AFTER_PLAN, env, results)

    PlanOrchestrator-->>Orchestrator: results
    Orchestrator-->>CLI: results
    CLI-->>User: plan output displayed
```

### Apply Workflow

```mermaid
sequenceDiagram
    actor User
    participant CLI
    participant Orchestrator
    participant ApplyOrchestrator
    participant StateManager
    participant EventManager
    participant ConfigManager
    participant Provider
    participant Runner

    User->>CLI: infra apply --env dev
    CLI->>Orchestrator: apply(env_name, resource_filter, auto_approve, parallel, max_workers)
    Orchestrator->>ApplyOrchestrator: apply(env_name, resource_filter, auto_approve, parallel, max_workers)

    ApplyOrchestrator->>StateManager: create_deployment(env, "apply", user, False, metadata)
    StateManager-->>ApplyOrchestrator: deployment_id

    ApplyOrchestrator->>EventManager: emit_event(BEFORE_APPLY, env, data)
    EventManager-->>ApplyOrchestrator: event emitted

    ApplyOrchestrator->>ConfigManager: load_resources(env_name)
    ConfigManager-->>ApplyOrchestrator: all_resources, resources_by_provider

    ApplyOrchestrator->>StateManager: update_deployment_rollback_data(deployment_id, snapshot)
    StateManager-->>ApplyOrchestrator: rollback data stored

    alt parallel and multiple providers
        ApplyOrchestrator->>ApplyOrchestrator: apply_parallel(env, deployment_id, resources, filter, approve, workers)
        Note over ApplyOrchestrator: Parallel execution with ThreadPoolExecutor
    else serial execution
        ApplyOrchestrator->>ApplyOrchestrator: apply_serial(env, deployment_id, resources, filter, approve)

        loop for each provider
            ApplyOrchestrator->>Provider: set_environment(env_name)
            ApplyOrchestrator->>Provider: ensure_directories()

            ApplyOrchestrator->>StateManager: track_resource(deployment_id, env, provider, resource, APPLYING)
            StateManager-->>ApplyOrchestrator: tracked_resource

            ApplyOrchestrator->>EventManager: emit_event(RESOURCE_APPLYING, env, resource_data)

            Note over ApplyOrchestrator,Runner: Credentials passed via TF_VAR_* env vars

            loop for each IaC runner (is_iac_runner is true)
                ApplyOrchestrator->>Provider: generate_{tool}(resources)
                Provider-->>ApplyOrchestrator: config generated

                Note over ApplyOrchestrator,Runner: Check if isinstance(runner, Applyable)
                ApplyOrchestrator->>Runner: apply(provider, auto_approve)
                Runner-->>ApplyOrchestrator: ApplyResult
            end

            ApplyOrchestrator->>StateManager: update_resource_state(resource_id, DEPLOYED)
            ApplyOrchestrator->>EventManager: emit_event(RESOURCE_DEPLOYED, env, resource_data)
        end
    end

    ApplyOrchestrator->>StateManager: update_deployment_status(deployment_id, COMPLETED)
    ApplyOrchestrator->>EventManager: emit_event(AFTER_APPLY, env, results)

    ApplyOrchestrator-->>Orchestrator: results
    Orchestrator-->>CLI: results
    CLI-->>User: apply output displayed
```

### Rollback Workflow

The configuration repository must already be checked out at the commit the deployment recorded. The check runs before the lock, the plan or any deployment row; the confirmation comes after the plan, under the same environment lock the apply uses (#2026).

```mermaid
sequenceDiagram
    actor User
    participant CLI
    participant Orchestrator
    participant RollbackOrchestrator
    participant StateManager
    participant ApplyOrchestrator
    participant Runner

    User->>CLI: infra rollback to 123
    CLI->>StateManager: get_deployment_by_id(123) (environment, for its credentials)
    CLI->>Orchestrator: rollback(deployment_id, auto_approve, confirm_callback, lock_timeout, lock_ttl)
    Orchestrator->>RollbackOrchestrator: rollback(...)

    RollbackOrchestrator->>StateManager: get_deployment_by_id(deployment_id)
    StateManager-->>RollbackOrchestrator: deployment (rollback_data, commit_sha)

    RollbackOrchestrator->>RollbackOrchestrator: require_checkout(commit_sha, git HEAD and uncommitted changes, untracked included)
    alt wrong commit, uncommitted changes or unreadable
        RollbackOrchestrator-->>CLI: RollbackError naming the commit and git checkout
    end

    RollbackOrchestrator->>Orchestrator: _locked_rollback_apply(env, deployment_id, approve)
    Orchestrator->>StateManager: acquire environment lock
    Orchestrator->>Orchestrator: plan(env) shows the plan

    Orchestrator->>RollbackOrchestrator: approve()
    RollbackOrchestrator->>User: confirm (always when no commit was recorded)
    User-->>RollbackOrchestrator: yes / no
    RollbackOrchestrator->>RollbackOrchestrator: require_checkout again

    alt declined
        RollbackOrchestrator-->>CLI: Rollback cancelled (lock released, no deployment row)
    end

    Orchestrator->>ApplyOrchestrator: apply(env, auto_approve=True, parallel=False, rollback_from=123)
    ApplyOrchestrator->>StateManager: create_deployment(env, "apply", commit_sha, metadata rollback_from/rollback)
    ApplyOrchestrator->>Runner: apply per provider
    ApplyOrchestrator->>StateManager: update_deployment_status(COMPLETED or FAILED)
    ApplyOrchestrator-->>Orchestrator: results
    Orchestrator->>StateManager: release environment lock
    Orchestrator-->>CLI: results
    CLI-->>User: Rollback completed
```

## Validation and Checks

- Use `foundry infra doctor --env <env>` before workflows.
- Check state updates with `foundry infra history`/`foundry infra status`.
- Review event emissions (notifications/logs) to ensure hooks fire.

## Examples

- **Dependency grouping concept:**
  ```python
  resources_by_provider = group_resources(resources)
  for provider_name, items in resources_by_provider.items():
      provider = providers[provider_name]
      provider.generate_terraform(items)
      deployment_executor.execute(provider_name, items)
  ```
- **Event emission concept:**
  ```python
  event_manager.emit_event(EventType.BEFORE_APPLY, environment=env, data={...})
  ```

## Related Documentation

- [Infrastructure Architecture](ARCHITECTURE.md)
- [Pluggable Runners](pluggable-runners.md)
- [Architecture Overview](overview.md)
- [State Management](state-management.md)
- [Notifications Guide](../configuration/notifications.md)

## Troubleshooting

- **Symptom:** Providers not executed. **Fix:** Ensure provider registration and resource grouping; check resource `provider` fields.
- **Symptom:** Events/notifications missing. **Fix:** Verify subscribers are registered; run with higher log level.
- **Symptom:** State not updated. **Fix:** Confirm database backend connectivity and that workflow calls StateManager methods.

---

Last updated: 2026-03-18


---
[Back to Table of Contents](../index.md)
