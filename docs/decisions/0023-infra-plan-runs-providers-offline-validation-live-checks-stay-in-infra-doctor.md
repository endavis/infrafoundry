---
title: "ADR-0023: infra plan runs providers' offline validation; live checks stay in infra doctor"
description: Plan and apply run each provider's network-free validation, and live checks stay in infra doctor
date: 2026-11-16
audience:
  - contributors
tags:
  - adr
---

# ADR-0023: infra plan runs providers' offline validation; live checks stay in infra doctor

**Amended:** 2026-12-21 (#2080) — `infra apply` plans first, prints the plan and asks afterwards (the apply still compares with the live state again), see "Apply asks after the plan"
**Amended:** 2026-11-17 (#1450) — offline validation and doctor run once per provider batch, so each firewall of an environment is validated on its own with `[<name>] `-prefixed results; the CARP pair check is doctor-only, see ADR-0024

## Status
Accepted

## Context
`infra plan` and `infra apply` ran no provider validation. Errors a validator already knew how to find, such as a bad `terraform_secrets` reference or a malformed `tailscale:` block, surfaced only in `infra doctor`, or after generation or a runner had started. Issue #1433 asks for plan to run them. `validate_references` cannot be called as is: it reaches the network for most providers (OPNsense makes four live GETs and returns early without credentials, Proxmox builds an API client, the host provider probes every host over SSH), and a host that Proxmox creates earlier in the same apply cannot be reached at plan time.

## Decision
Split validation into an offline part, run on plan, and a live part, kept in doctor.

- **Contract:** an optional, runtime-checkable `ValidatesOffline` protocol in `core/protocols.py` with `validate_offline(resources, reference_resources, env_config, report)`. It must make no network or subprocess calls and checks a subset of `validate_references`. `ProviderBase` does not change, and each provider's `validate_references` calls its offline part, so doctor runs the same checks.
- **Where it runs:** `PlanOrchestrator.plan` runs one pass over the provider batches after the provider and resource filters and the policy check, and before any hook, state write or runner call. `apply` inherits it through `plan`.
- **Result:** warnings are printed and the plan continues. Errors raise `ConfigValidationError` (IF-VALIDATION-007), mark the deployment FAILED and emit `PLAN_FAILED`. A validator that crashes becomes an error (#2012), because a validation that did not run has not shown the configuration valid. The same holds in `infra doctor`: a crashed connectivity or reference validation fails the provider and the command exits 1. Exception text is scrubbed of credentials before it is stored or printed.
- **Doctor-only:** `validate_connectivity`, every live reference check and the host SSH probe. OPNsense endpoint support is not repeated, because its runner's plan already checks it.

### Apply asks after the plan

`infra apply` used to confirm before it planned, so the operator approved a change they had not seen. It now plans first (this validation, the policy check and every runner's plan), prints the plan, and then asks `Do you want to continue?`; `Orchestrator.apply` takes a keyword-only `approve` callback that it runs after the plan and before the apply, the way `infra rollback to` does. InfraFoundry runs its plan step once, and the environment lock keeps other InfraFoundry runs out from the plan to the end of the apply. The apply is not a replay of the shown plan: Terraform plans again (no saved plan file), each OPNsense manager computes its diff against the live device again, and the apply reads the configuration again, so a change made outside InfraFoundry while the question waits can change what is applied. `--auto-approve` asks nothing. The question is always asked once the plan step returned without an error, also when nothing was planned (every provider skipped as offline); the output then says so above it, and a refusal runs no hook and no handler. A type that waits for earlier changes (an OPNsense type deferred until the firmware update) is called out above it. A refusal, Ctrl-C or end of input releases the environment lock and applies nothing: no handler runs and no run is left in progress. Callers without `approve` (drift remediation, rollback, library use) behave as before. A plan error stops the run before any question.

## Rationale
New provider validation must be placed deliberately: network-free checks go in `validate_offline`, live ones stay in `validate_references`. A false-positive error in an offline validator blocks plan and apply, so it is a validator bug to fix, not something to bypass.

Alternatives rejected:

- **Calling `validate_references` on plan.** It adds API calls, runs OPNsense endpoint support twice, and the host SSH probe would fail every first apply.
- **A `--skip-validation` flag.** The checks are deterministic config checks that doctor already treats as errors, and a flag would change the CLI signature.

## Related Issues

- Issue #1433: run provider validation as part of infra plan
- Issue #1435: wire Kubernetes validation into doctor and plan
- Issue #2012: a crashing validator fails doctor and blocks plan instead of passing silently
- Issue #1133: validate references against resources outside a filter
- Issue #2080: apply plans first and asks after showing the plan

## Related Documentation

- [Validation](../usage/validation.md)
- [Implementing providers](../development/implementing-providers.md)
- [CLI reference: `infra apply`](../usage/cli-reference.md#infra-apply)
