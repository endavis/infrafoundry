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

**Amended:** 2026-12-21 (#2083) — what was approved is what is applied, or the run stops; `--auto-approve` is not covered, see "What was approved is what is applied"
**Amended:** 2026-12-21 (#2080) — `infra apply` plans first, prints the plan and asks afterwards, see "Apply asks after the plan"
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

`infra apply` used to confirm before it planned, so the operator approved a change they had not seen. It now plans first (this validation, the policy check and every runner's plan), prints the plan, and then asks `Do you want to continue?`; `Orchestrator.apply` takes a keyword-only `approve` callback that it runs after the plan and before the apply, the way `infra rollback to` does. InfraFoundry runs its plan step once, and the environment lock keeps other InfraFoundry runs out from the plan to the end of the apply. What the lock cannot stop is a change made elsewhere, for example in a device's web interface, or an edit to the configuration while the question waits; see "What was approved is what is applied" for how the apply is held to the plan that was shown. `--auto-approve` asks nothing. The question is always asked once the plan step returned without an error, also when nothing was planned (every provider skipped as offline); the output then says so above it, and a refusal runs no hook and no handler. A type that waits for earlier changes (an OPNsense type deferred until the firmware update) is called out above it. A refusal, Ctrl-C or end of input releases the environment lock and applies nothing: no handler runs and no run is left in progress. Callers without `approve` (drift remediation, library use) behave as before. A plan error stops the run before any question.

### What was approved is what is applied

Since #2083 an apply or rollback in which the operator answered the question applies the plan that was shown, or stops. The apply used to plan a second time (Terraform without a saved plan file, each OPNsense manager against the live device) and to read the configuration again, so the operator could approve one change and get another.

One in-memory object, `ApprovedRun` (`core/approved_plan.py`), exists only for such a run. It holds a random per-run key, what was approved per provider and runner, and whether this run has already changed something. The key is never stored, logged or printed; fingerprints are HMAC-SHA256 under it, so a changed secret changes the fingerprint without the value appearing anywhere.

- **Terraform and OpenTofu:** the plan step runs `plan -out=<file>` and the apply runs that file. Terraform itself refuses a saved plan whose state moved ("Saved plan is stale"); the run then stops with a hint and nothing was applied by Terraform. The file holds secret values in clear text, so it lives in `<output_dir>/<env>/.approved-plan/` (mode 0700, file mode 0600, a `.gitignore` with `*`) and is removed in a `finally` after success, failure, a refusal, an exception and Ctrl-C. A leftover of a killed run is removed by the next answered run, which is safe because the environment lock is held. Only a directory made by this feature is removed, and a link is never followed.
- **Direct runners (OPNsense, MikroTik, QNAP, ONTAP, AIQUM, OpenMediaVault, Proxmox corosync and OVA power, OpenWrt):** a stored list of changes could overwrite something newer, so the runner plans again, read-only, just before its provider is applied and compares a fingerprint of what it would write with the approved one. The fingerprint covers desired values and the printed changes, never raw live rows, which carry counters and status that change on their own. No runner's `apply` changed.
- **Configuration:** a keyed digest of `envs/<env>`, the top-level files of `envs/` and the blueprints directory is taken before the plan and compared after every yes. A difference stops the run. Saving a file with the same content, and editor swap and backup files, are not a change.
- **Why one flag decides stop or ask:** once an earlier provider was applied, a difference in a later one may come from that apply or from outside, and the two cannot be told apart reliably. Before anything was applied by this run (`run_changed` false) a difference stops the run before that provider's first write and the command exits non-zero (`PlanChangedError`, IF-RUNNER-005). After that the new plan is shown and the question is asked again; a no stops there (`ApplyDeclinedError`), the providers already applied stay applied, the message names the applied and the not applied providers, the deployment row is `FAILED` with that message and the command exits 0, like a no at the first question. A `before_apply` hook or handler that ran also sets the flag, so a hook that prepares a device does not make every answered run stop. A Terraform provider planned after something was applied is planned again with output references resolved strictly and compared; an equal plan applies the new file, a different one asks.
- **`--auto-approve` is not covered:** nobody saw a plan, so the run compares again and applies the current result, as before, with no second plan, no plan file and no digest. Drift remediation and library calls without `approve` are the same.
- **`infra rollback to`** gets the same guarantee when it asks (always without a recorded commit, and without `--auto-approve` with one). A rollback that only passed the recorded-commit check asked nobody and is not covered.

Exceptions the documentation states:

- A direct runner is checked by one more read-only plan just before its provider, and its `apply` then computes its own diff as before: a device change in the moments between that check and the write is not caught. An answered run reads each direct device once more; for OpenWrt that is one more Ansible check pass.
- AIQUM reads its password from the secret store only when it writes: a change made only in an external secret backend during the question is not detected. A change in a file under `envs/<env>` is.
- Host, Ansible, PyInfra and Pulumi runners and third-party runners without a fingerprint; hooks, handlers, owed reloads, the HA sync and the deferred-resource retry; OPNsense types that wait for the firmware update (the plan already names them) are not covered.
- `infra destroy` asks its own question and shows no runner plan; `infra move-package` and `certs issue` or `certs renew` do not call the apply.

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
- Issue #2083: apply the approved plan, or stop when it is out of date
- Issue #2143: a plan that lists `prerequisites` (OpenWrt ucode module packages) is installed after the first yes; the provider is then planned again and the operator is asked a second time ([ADR-0062](0062-openwrt-ucode-modules-are-installed-by-apply-from-the-devices-own-feeds-when-a-setting-allows-it.md))

## Related Documentation

- [Validation](../usage/validation.md)
- [Implementing providers](../development/implementing-providers.md)
- [CLI reference: `infra apply`](../usage/cli-reference.md#infra-apply)
- [CLI reference: `infra rollback`](../usage/cli-reference.md#infra-rollback)
- [Errors: IF-RUNNER-005](../reference/errors.md#if-runner-005-plan-changed-since-approval)
