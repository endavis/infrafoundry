---
title: "Pluggable Runner System"
description: "How runners execute generated configs and how new tools plug in without core changes"
audience:
  - contributors
tags:
  - architecture
---

# Pluggable Runner System

## Overview

InfraFoundry runners execute generated configs (Terraform, Ansible, etc.). The runner system is pluggable so new tools can be added without modifying core orchestration.

## Audience and Prerequisites

- **Audience:** Contributors adding or extending runners.
- **Prereqs:** Python familiarity, understanding of provider outputs, and access to `core/runners`.

## When to Use This

- Integrating a new infrastructure tool.
- Customizing execution behavior for existing tools.
- Inspecting built-in Terraform/Ansible runner capabilities.

## Quick Start

1. Explore built-ins:
   ```bash
   ls src/infrafoundry/core/runners
   ```
2. Implement a custom runner extending `BaseRunner`.
3. Register it (auto-registration in `__init__.py` or manual `register_runner`).

## Architecture Details

- **Layout:**
  ```
  src/infrafoundry/core/
    runners/
      base_runner.py
      terraform_runner.py
      ansible_runner.py
      pyinfra_runner.py
      pulumi_runner.py (experimental)
      runner_registry.py
    protocols.py      # Runner capability protocols
    result_types.py   # TypedDict result types
  ```

- **Protocol-Based Architecture (ISP Compliance):**

  Runners implement only the protocols they support, following the Interface Segregation Principle:

  ```python
  @runtime_checkable
  class Plannable(Protocol):
      """Runners that can generate execution plans."""
      def plan(self, provider: ProviderBase, **kwargs) -> PlanResult: ...

  @runtime_checkable
  class Applyable(Protocol):
      """Runners that can apply infrastructure changes."""
      def apply(self, provider: ProviderBase, auto_approve: bool = True, **kwargs) -> ApplyResult: ...

  @runtime_checkable
  class Destroyable(Protocol):
      """Runners that can destroy infrastructure."""
      def destroy(self, provider: ProviderBase, auto_approve: bool = True, **kwargs) -> DestroyResult: ...

  @runtime_checkable
  class DriftDetectable(Protocol):
      """Runners that can detect configuration drift."""
      def parse_plan_for_drift(self, plan_result: PlanResult) -> DriftInfo: ...

  @runtime_checkable
  class StateAware(Protocol):
      """Runners that track infrastructure state."""
      def get_resource_ids(self, provider: ProviderBase) -> dict[str, str]: ...
  ```

- **BaseRunner contract:** `tool_name`, `is_available`, `initialize` (required for all runners). Additional capabilities implemented via protocols.

- **Built-ins:**
  - **TerraformRunner**: Implements all 5 protocols (Plannable, Applyable, Destroyable, StateAware, DriftDetectable)
  - **AnsibleRunner**: Implements 2 protocols (Plannable, Applyable) - no destroy, state, or drift support
  - **PyInfraRunner**: Implements 2 protocols (Plannable, Applyable)
  - **PulumiRunner**: Implements all 5 protocols (experimental, requires `INFRA_ENABLE_EXPERIMENTAL=1`)
  - **ProxmoxCorosyncRunner**: Implements 4 protocols (Plannable, Applyable, Destroyable, DriftDetectable) - direct runner for the Proxmox `corosync` resource, run next to Terraform. Plans against the Proxmox API and adds links by editing `corosync.conf` over SSH; additive unless a link is opted in to a re-address or removal, and destroy never removes a link. See [Corosync links](../providers/proxmox.md#corosync-links). Runs at priority `-10`.
  - **ProxmoxNodeNetworkRunner**: Implements 4 protocols (Plannable, Applyable, Destroyable, DriftDetectable) - direct runner for the Proxmox `node_vlan` resource. Through the Proxmox API it stages the changes of one node, reloads once, verifies, and only then goes to the next node. Runs at priority `-20`, and is registered after the other Proxmox runners and Terraform, so that destroy removes the interfaces after their users. See [Node VLAN interfaces](../providers/proxmox.md#node-vlan-interfaces).
  - **ProxmoxOvaPowerRunner**: Implements 3 protocols (Plannable, Applyable, Destroyable); deliberately not DriftDetectable. Starts stopped OVA and disk-image VMs through the Proxmox API, and shuts one down only on `started: false`. Runs at priority `-10`, before Terraform. See [Power state](../providers/proxmox.md#power-state).
  - **ProxmoxNodeAddressRunner**: Implements 4 protocols (Plannable, Applyable, Destroyable, DriftDetectable) - direct runner for the Proxmox `node_address` resource. It writes the node's line of `/etc/hosts` through the Proxmox API and restarts `pve-cluster` and `pveproxy` over SSH, one node at a time; destroy changes nothing. It shares its base class with `ProxmoxNodeNetworkRunner`. See [Node address](../providers/proxmox.md#node-address). Runs at priority `-5`.
  - **ProxmoxBackupRunner**: Implements 4 protocols (Plannable, Applyable, Destroyable, DriftDetectable) - direct runner for the `backup` key of Proxmox VMs and containers. Through the Proxmox API it creates one backup job per guest with a `backup:` block, and for `backup: false` adds the guest to the exclude list of hand-made jobs that cover all guests. Destroy deletes the job of a destroyed guest and never touches backups. Runs at priority `10`, after Terraform, and is registered after the Terraform and OpenTofu runners, because destroy walks the registry in registration order. Drift detection merges the results of all direct runners of a provider, so backup drift is reported next to corosync drift. See [Guest backups](../providers/proxmox.md#guest-backups).
  - **ProxmoxStorageRunner**: Implements 3 protocols (Plannable, Applyable, Destroyable); not DriftDetectable. Before Terraform it refuses a replacement or removal of an NFS or CIFS storage that guests use, disables the old entry and unmounts it on the nodes; on destroy it only refuses. Runs at priority `-10`. See [Storage](../providers/proxmox.md#storage).
  - **ProxmoxStorageVerifyRunner**: Implements 3 protocols (Plannable, Applyable, Destroyable); not DriftDetectable. After Terraform it checks the new mounts, and on destroy unmounts the removed storages. Runs at priority `20` and is registered after the Terraform and OpenTofu runners. See [Storage](../providers/proxmox.md#storage).
  - **OmvRpcRunner**: Implements 5 protocols (Plannable, Applyable, Destroyable, StateAware, DriftDetectable) - direct runner for the OpenMediaVault `nfs_share` resource over the web UI's JSON-RPC API. It refuses to write while the NAS holds pending changes and deploys once per run. See [NFS access](../providers/omv.md#nfs-access). Runs at priority `-10`.
  - **OPNsenseDirectRunner**: Implements 5 protocols (Plannable, Applyable, Destroyable, StateAware, DriftDetectable; drift is the counts of a read-only, add-only plan, see the [drift guide](../guides/drift-detection.md#opnsense-and-the-other-direct-api-providers)) - direct-API runner for OPNsense components migrated under [ADR-0014](../decisions/0014-opnsense-direct-api-apply-mechanism.md). Does not call any external binary; availability gates on the `opnsense_openapi` Python package being importable. Runs at priority `-10` so direct-API resources resolve before terraform-managed ones in the same env.

- **Type-Safe Results:**

  All protocol methods return TypedDict types for IDE autocomplete and mypy validation:
  - `PlanResult` - Plan operation results
  - `ApplyResult` - Apply operation results with resource counts
  - `DestroyResult` - Destroy operation results
  - `DriftInfo` - Drift detection information

- **Registry:** `register_runner`, `get_runner`, `create_runner` manage discovery and instantiation.

## Validation and Checks

- Ensure `is_available` verifies tool presence.
- Return structured dicts for runner results (success flags, messages).
- Keep outputs deterministic for CI (avoid interactive prompts).

## Examples

- **Custom runner implementing only needed protocols:**
  ```python
  from infrafoundry.core.runners.base_runner import BaseRunner
  from infrafoundry.core.result_types import PlanResult, ApplyResult
  from infrafoundry.core.provider import ProviderBase
  import shutil

  class CustomRunner(BaseRunner):
      """Custom runner implementing only Plannable and Applyable protocols."""

      @property
      def tool_name(self) -> str:
          return "mycustomtool"

      def is_available(self) -> bool:
          return shutil.which("mycustomtool") is not None

      def initialize(self, working_dir: Path, **kwargs: Any) -> dict[str, Any]:
          """Initialize the tool in working directory."""
          return {"success": True}

      # Implement Plannable protocol
      def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
          """Generate execution plan."""
          # Your plan logic here
          return {
              "success": True,
              "has_changes": False,
              "changes_summary": "No changes detected"
          }

      # Implement Applyable protocol
      def apply(self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any) -> ApplyResult:
          """Apply infrastructure changes."""
          # Your apply logic here
          return {
              "success": True,
              "resources_created": 0,
              "resources_updated": 0,
              "resources_deleted": 0
          }

      # Note: This runner does NOT implement Destroyable, StateAware, or DriftDetectable
      # Code using this runner should check capabilities:
      #   if isinstance(runner, Plannable):
      #       runner.plan(provider)
  ```

- **Register manually:**
  ```python
  from infrafoundry.core.runners import register_runner
  register_runner(CustomRunner)
  ```

- **Usage with capability checking:**
  ```python
  from infrafoundry.core.protocols import Plannable, Destroyable

  runner = runner_registry.create_runner("mycustomtool")

  # Always check capabilities before use
  if isinstance(runner, Plannable):
      result = runner.plan(provider)
      print(f"Plan success: {result['success']}")

  if isinstance(runner, Destroyable):
      # This won't execute for CustomRunner
      runner.destroy(provider, auto_approve=True)
  else:
      print("Runner does not support destroy operation")
  ```

## Related Documentation

- [Orchestrator Architecture](orchestrator-architecture.md)
- [Architecture Overview](overview.md)
- [Runners Overview](../runners/overview.md)

## Troubleshooting

- **Symptom:** Runner not found. **Fix:** Register via `register_runner` or import in `__init__.py`.
- **Symptom:** Availability check failing. **Fix:** Verify `is_available` logic and tool installation.
- **Symptom:** Execution output missing. **Fix:** Return structured dict with `success`, `message`, and any artifacts; ensure runner writes logs to console or files as needed.

---

Last updated: 2025-12-04 (Protocol-based refactoring - Issue #48 / PR #77)


---
[Back to Table of Contents](../index.md)
