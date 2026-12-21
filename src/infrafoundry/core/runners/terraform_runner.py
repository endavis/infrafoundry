"""Terraform runner implementation."""

import json
import logging
import os
import re
import subprocess  # nosec B404  # required for running terraform
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any, cast, override

from rich.console import Console
from rich.markup import escape

from infrafoundry.core.approved_plan import plan_fingerprint
from infrafoundry.core.backend_keys import read_recorded_backend
from infrafoundry.core.exceptions import (
    EmptyTerraformStateError,
    FilteredDestroyRefusedError,
    OrphanedResourceConflictError,
    TerraformError,
)
from infrafoundry.core.managed_set import ReleasedResource
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.result_types import (
    ApplyResult,
    BaseResult,
    DestroyResult,
    DriftInfo,
    PlanResult,
    failed_drift_info,
)
from infrafoundry.core.runners import (
    terraform_empty_state,
    terraform_guest_addresses,
    terraform_orphans,
)
from infrafoundry.core.runners.base_runner import SKIPPED_PLAN_SUMMARY, BaseRunner
from infrafoundry.core.ssh_options import host_key_hint
from infrafoundry.core.terraform_outputs import resolve_output_refs
from infrafoundry.core.types import ResourceOutcome

logger = logging.getLogger(__name__)


# Terraform's plan summary line. The import count is present only when an import is
# pending: ``Plan: 1 to import, 4 to add, 1 to change, 0 to destroy.``
_PLAN_LINE_RE = re.compile(
    r"Plan: (?:(\d+) to import, )?(\d+) to add, (\d+) to change, (\d+) to destroy"
)
# Terraform's refusal of a saved plan whose state moved since (#2083).
_STALE_PLAN_MARKER = "Saved plan is stale"
_STALE_PLAN_HINT = (
    "Nothing was applied by Terraform: the state changed after the plan was shown. "
    "Run the command again to see the new plan."
)
# Actions of a plan entry that write nothing; they stay out of a plan's fingerprint.
_UNCHANGED_ACTIONS: tuple[list[str], ...] = ([], ["no-op"], ["read"])
# Per-resource header lines of a plan that delete or replace a resource (#1771).
# Deposed-object lines (``# addr (deposed object ...) will be destroyed``) do not match.
_PLANNED_DELETE_RE = re.compile(
    r"^\s*#\s+(?P<addr>[^\s(]+)\s+"
    r"(?:is tainted, so must be replaced|must be replaced|will be replaced|will be destroyed)\b",
    re.MULTILINE,
)
# Prefixes the provider templates put before a resource's terraform name (``ova_vm_<name>``,
# ``ova_vm_spec_<name>``, ...). Only these tie a terraform name to an InfraFoundry resource;
# any other trailing match would claim a different resource ending in the same words (#1856).
_TEMPLATE_NAME_PREFIXES = (
    "ova_vm_spec_",
    "ova_vm_onboot_",
    "ova_vm_",
    "ovf_",
    "template_customize_",
    "template_build_",
    "template_",
    "cloud_image_",
    "cloud_init_user_data_",
    "cloud_init_network_data_",
)

_SDN_OBJECT_TYPE = re.compile(r"^proxmox_sdn_(zone|vnet)")
_SDN_APPLY_ADDRESS = "proxmox_sdn_applier.apply"
_SDN_APPLIER_ADDRESSES = (_SDN_APPLY_ADDRESS, "proxmox_sdn_applier.finalize")


class TerraformRunner(BaseRunner):
    """Handles Terraform command execution and state management."""

    def __init__(self, console: Console | None = None) -> None:
        """Initialize Terraform runner.

        Args:
            console: Rich console for output (creates default if None)
        """
        super().__init__(console)

    @property
    @override
    def tool_name(self) -> str:
        """Return the name of the tool."""
        return "terraform"

    @property
    @override
    def priority(self) -> int:
        """Terraform must run first to provision resources."""
        return 0

    @property
    @override
    def is_iac_runner(self) -> bool:
        """Terraform is an IaC provisioner."""
        return True

    @override
    def is_available(self) -> bool:
        """Check if Terraform is installed."""
        try:
            _ = self.tool_path
            return True
        except FileNotFoundError:
            return False

    @override
    def initialize(self, working_dir: Path, **kwargs: Any) -> dict[str, Any]:
        """Initialize Terraform in the working directory.

        Args:
            working_dir: Directory to initialize
            **kwargs: Additional terraform init options:
                - reconfigure (bool): Force reconfiguration of backend
                - migrate_state (bool): Migrate state to new backend
                - force_copy (bool): Copy state without prompting (with migrate_state)
                - upgrade (bool): Upgrade provider plugins

        Returns:
            Dict with initialization results
        """
        if not self.is_available():
            return {"success": False, "error": "terraform command not found"}

        # Check if backend configuration exists
        backend_file = working_dir / "backend.tf"
        has_backend = backend_file.exists()

        # Check if already initialized
        is_initialized = (working_dir / ".terraform").exists()

        # Determine if we need to reinitialize for backend changes
        reconfigure = kwargs.get("reconfigure", False)
        migrate_state = kwargs.get("migrate_state", False)
        upgrade = kwargs.get("upgrade", False)

        # Refuse a silent backend switch: backend.tf is rendered but the working state is
        # still local and holds resources. `terraform init -reconfigure` would leave that
        # state behind and the next apply would recreate everything (#1794).
        recorded = self.recorded_backend_type(working_dir)
        if has_backend and recorded in (None, "local") and not (reconfigure or migrate_state):
            refusal = self._refuse_local_state(working_dir)
            if refusal is not None:
                return refusal

        # If already initialized, sniff the recorded backend to detect a swap so we can
        # preemptively add -reconfigure (terraform would otherwise error on the first
        # re-init after a swap): a backend.tf with local recorded state (or no backend.tf with
        # with local recorded state, or no backend.tf with a remote recorded backend.
        backend_swapped = (has_backend and recorded == "local") or (
            not has_backend and recorded and recorded != "local"
        )
        if is_initialized and not (reconfigure or migrate_state or upgrade) and backend_swapped:
            reconfigure = True
            self.console.print("[yellow]Backend configuration changed, reconfiguring...[/yellow]")

        # Always run terraform init. It's idempotent for unchanged configs
        # and cheap (~100ms no-op). Running it unconditionally avoids a
        # class of stale-lock / stale-.terraform bugs that arose when we
        # trusted .terraform/ presence as proof of consistency. See #524.
        cmd = [self.tool_path, "init", "-input=false"]
        if reconfigure:
            cmd.append("-reconfigure")
        if migrate_state:
            cmd.append("-migrate-state")
            if kwargs.get("force_copy", False):
                cmd.append("-force-copy")
        if upgrade:
            cmd.append("-upgrade")

        try:
            if reconfigure:
                msg = "Reconfiguring Terraform backend..."
            elif migrate_state:
                msg = "Migrating Terraform state..."
            elif is_initialized:
                msg = "Refreshing Terraform init..."
            else:
                msg = "Initializing Terraform..."
            self.console.print(f"[dim]{msg}[/dim]")

            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                cmd,
                cwd=working_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
            )
            return {"success": True, "output": result.stdout}
        except subprocess.CalledProcessError as e:
            return {"success": False, "error": str(e), "output": e.stderr}

    @staticmethod
    def recorded_backend_type(working_dir: Path) -> str | None:
        """Return the backend type Terraform recorded for a working directory.

        Args:
            working_dir: Terraform working directory.

        Returns:
            ``backend.type`` from ``.terraform/terraform.tfstate``, or ``None`` when the
            file is missing, unreadable or records no backend.
        """
        backend = read_recorded_backend(working_dir)
        if backend is None:
            return None
        backend_type = backend.get("type")
        return backend_type if isinstance(backend_type, str) else None

    @staticmethod
    def local_state_addresses(working_dir: Path) -> list[str]:
        """List the resource addresses held by the local ``terraform.tfstate``.

        Args:
            working_dir: Terraform working directory.

        Returns:
            Sorted ``terraform state list`` style addresses; empty when the file is
            missing or empty.

        Raises:
            TerraformError: If the file is not valid state JSON.
        """
        state_file = working_dir / "terraform.tfstate"
        try:
            text = state_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError as e:
            raise TerraformError(f"Cannot read {state_file}: {e}") from e
        if not text.strip():
            return []
        try:
            data = json.loads(text)
        except ValueError as e:
            raise TerraformError(f"Local state {state_file} is not valid JSON: {e}") from e
        resources = data.get("resources") if isinstance(data, dict) else None
        if not isinstance(resources, list):
            return []
        addresses: list[str] = []
        for res in resources:
            if not isinstance(res, dict):
                continue
            base = ""
            if res.get("module"):
                base += f"{res['module']}."
            if res.get("mode") == "data":
                base += "data."
            base += f"{res.get('type', '')}.{res.get('name', '')}"
            instances = res.get("instances")
            if not isinstance(instances, list):
                continue
            for inst in instances:
                key = inst.get("index_key") if isinstance(inst, dict) else None
                if isinstance(key, bool) or key is None:
                    addresses.append(base)
                elif isinstance(key, int):
                    addresses.append(f"{base}[{key}]")
                else:
                    addresses.append(f'{base}["{key}"]')
        return sorted(addresses)

    def _refuse_local_state(self, working_dir: Path) -> dict[str, Any] | None:
        """Return a failure result when the local state holds resources, else ``None``."""
        try:
            addresses = self.local_state_addresses(working_dir)
            problem = f"holds {len(addresses)} resource(s)" if addresses else None
        except TerraformError as e:
            problem = f"cannot be read ({e})"
        if problem is None:
            return None
        env = working_dir.parent.parent.name
        msg = (
            f"{working_dir} renders a remote backend, but its local terraform.tfstate "
            f"{problem}. Running terraform init would leave that state behind and the "
            f"next apply would recreate the resources. Move it first with: "
            f"foundry state backend migrate --env {env}"
        )
        logger.error(msg)
        return {"success": False, "error": msg, "output": ""}

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Generate Terraform execution plan.

        Args:
            provider: Provider instance
            **kwargs: Additional terraform plan options:
                - target_resources: List of resource names to target with -target
                - report_orphans: When true, warn about state no package declares and
                  refuse a new resource whose VM id an orphan still holds (#1459)
                - env_name: Environment name used in remediation messages
                - managed_resources: The environment's managed rows by type. An empty
                  Terraform state while they are recorded refuses the run (#2028)
                - plan_key: Per-run key (#2083). With it the result carries a
                  ``fingerprint`` of what an apply would change.
                - plan_out: File to save the plan to (#2083). Needs ``plan_key``. The result
                  carries it as ``plan_file`` for ``apply(plan_file=...)``.
                - strict_outputs: Resolve ``outputs.<provider>.<output>`` references as an
                  apply does, failing when one cannot be read (#2083). Without it the plan
                  of a provider with such references is not saved: its values may be
                  placeholders.

        Returns:
            Plan result
        """
        target_resources = kwargs.get("target_resources")
        # Every field PlanResult adds to BaseResult is NotRequired.
        result = cast(
            PlanResult,
            self._run_terraform(
                provider,
                "plan",
                target_resources=target_resources,
                report_orphans=bool(kwargs.get("report_orphans", False)),
                env_name=kwargs.get("env_name"),
                managed_resources=kwargs.get("managed_resources"),
                plan_key=kwargs.get("plan_key"),
                plan_out=kwargs.get("plan_out"),
                strict_outputs=bool(kwargs.get("strict_outputs", False)),
            ),
        )
        if result.get("success") and not result.get("skipped"):
            try:
                addresses = self.parse_planned_deletes(result.get("output", "") or "")
                address_to_name = self._build_address_to_name_map(
                    provider.terraform_dir,
                    kwargs.get("resource_names") or target_resources,
                )
                result["planned_deletes"] = [
                    ResourceOutcome(
                        address=address,
                        action="delete",
                        resource_name=self._name_for_address(address, address_to_name),
                    ).to_dict()
                    for address in addresses
                ]
            except OSError as e:
                logger.debug("Could not map planned deletes to resource names: %s", e)
        return result

    @staticmethod
    def _name_for_address(address: str, address_to_name: dict[str, str]) -> str:
        """Map a plan address (index suffix allowed) to an InfraFoundry resource name."""
        base = re.sub(r"\[[^\]]*\]$", "", address)
        name = address_to_name.get(base, "")
        if name:
            return name
        return base.rsplit(".", 1)[-1].replace("_", "-")

    @staticmethod
    def parse_planned_deletes(output: str) -> list[str]:
        """Return the addresses a plan deletes or replaces, de-duplicated, in order.

        Args:
            output: Captured ``terraform plan`` stdout (ANSI codes allowed).

        Returns:
            Resource addresses from ``must be replaced``, ``will be replaced`` and
            ``will be destroyed`` header lines.
        """
        clean = re.sub(r"\x1b\[[0-9;]*m", "", output)
        seen: dict[str, None] = {}
        for match in _PLANNED_DELETE_RE.finditer(clean):
            seen.setdefault(match.group("addr"), None)
        return list(seen)

    def apply(
        self, provider: ProviderBase, auto_approve: bool = False, **kwargs: Any
    ) -> ApplyResult:
        """Apply Terraform configuration.

        Args:
            provider: Provider instance
            auto_approve: Pass ``-auto-approve`` to terraform (default: False)
            **kwargs: Options including target_resources, parallelism and
                resource_names (every resource being applied, used to map
                prefixed terraform addresses back to their names) and
                managed_resources (the environment's managed rows by type) and plan_file
                (a plan saved by :meth:`plan`, #2083: it is applied as it is, so no target,
                replacement or state check is built again; Terraform refuses it when its
                state changed since)

        Returns:
            Apply result, with ``resource_outcomes`` and, for managed rows the apply
            deleted, ``released_resources``
        """
        target_resources = kwargs.get("target_resources")
        parallelism = kwargs.get("parallelism")
        managed_resources = kwargs.get("managed_resources")
        result = cast(
            ApplyResult,
            self._run_terraform(
                provider,
                "apply",
                auto_approve=auto_approve,
                target_resources=target_resources,
                parallelism=parallelism,
                resource_names=kwargs.get("resource_names"),
                env_name=kwargs.get("env_name"),
                managed_resources=managed_resources,
                plan_file=kwargs.get("plan_file"),
            ),
        )
        if result.get("success") and managed_resources and not target_resources:
            released = self._released_resources(
                provider.terraform_dir,
                provider,
                managed_resources,
                cast(list[ResourceOutcome], result.get("resource_outcomes") or []),
            )
            if released:
                result["released_resources"] = released
        return result

    def _released_resources(
        self,
        tf_dir: Path,
        provider: ProviderBase,
        managed_resources: Mapping[str, list[ResourceConfig]],
        outcomes: list[ResourceOutcome],
    ) -> list[ReleasedResource]:
        """Return the managed rows an unfiltered apply deleted and no block declares any more.

        The executor records them as ``DELETED``, so a later run with an empty state does not
        take them for resources it would create again (#2028). A row that is still declared,
        or whose address was deleted and created in the same apply (a replacement), stays.
        A filtered apply deletes nothing undeclared, so it never gets here.
        """
        type_map: object = provider.get_terraform_resource_types()
        if not isinstance(type_map, dict):
            return []
        created = {o.address for o in outcomes if o.action == "create"}
        deleted = [o.address for o in outcomes if o.action == "delete" and o.address not in created]
        released: list[ReleasedResource] = []
        for resource_type, rows in managed_resources.items():
            tf_types = type_map.get(resource_type)
            if not isinstance(tf_types, list | tuple):
                continue
            for row in rows:
                still_declared = terraform_empty_state.matching_addresses(
                    tf_dir, [(resource_type, row.name)], type_map, self._name_matches_tf_name
                )
                if still_declared:
                    continue
                if any(self._address_belongs_to(a, row.name, tf_types) for a in deleted):
                    released.append(ReleasedResource(resource_type=resource_type, name=row.name))
        return released

    def _address_belongs_to(self, address: str, name: str, tf_types: Sequence[str]) -> bool:
        """Return whether a terraform address is one of the row ``name``'s resources."""
        base = re.sub(r"\[[^\]]*\]$", "", address)
        tf_type, _, label = base.partition(".")
        return tf_type in tf_types and self._name_matches_tf_name(name, label)

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = False, **kwargs: Any
    ) -> DestroyResult:
        """Destroy Terraform-managed infrastructure.

        Args:
            provider: Provider instance
            auto_approve: Pass ``-auto-approve`` to terraform (default: False)
            **kwargs: Options including target_resources, parallelism and
                resource_names (every resource being destroyed, used to map
                prefixed terraform addresses back to their names)

        Returns:
            Destroy result, with ``resource_outcomes``
        """
        target_resources = kwargs.get("target_resources")
        parallelism = kwargs.get("parallelism")
        return cast(
            DestroyResult,
            self._run_terraform(
                provider,
                "destroy",
                auto_approve=auto_approve,
                target_resources=target_resources,
                parallelism=parallelism,
                resource_names=kwargs.get("resource_names"),
            ),
        )

    @override
    def get_version(self) -> str | None:
        """Get Terraform version."""
        if not self.is_available():
            return None

        try:
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, "version", "-json"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(result.stdout)
            return cast(str | None, data.get("terraform_version"))
        except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError):
            return None

    @override
    def validate_config(self, provider: ProviderBase) -> dict[str, Any]:
        """Validate Terraform configuration."""
        tf_dir = provider.terraform_dir

        if not tf_dir.exists():
            return {"valid": False, "error": "Terraform directory does not exist"}

        try:
            env = self._prepare_environment(provider, "validate")
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, "validate"],
                cwd=tf_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                env=env,
            )
            return {
                "valid": result.returncode == 0,
                "output": result.stdout,
                "error": result.stderr if result.returncode != 0 else None,
            }
        except subprocess.CalledProcessError as e:
            return {"valid": False, "error": str(e)}

    def _run_terraform(
        self,
        provider: ProviderBase,
        command: str,
        auto_approve: bool = False,
        target_resources: list[str] | None = None,
        parallelism: int | None = None,
        resource_names: list[str] | None = None,
        *,
        report_orphans: bool = False,
        env_name: str | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        plan_key: bytes | None = None,
        plan_out: str | None = None,
        strict_outputs: bool = False,
        plan_file: str | None = None,
    ) -> BaseResult:
        """Run Terraform command for a provider.

        For apply and destroy commands, the ``-json`` flag is added so that
        structured, line-delimited JSON is emitted on stdout.  This output
        is captured and parsed into :class:`ResourceOutcome` objects that
        describe what terraform did to each resource.  Human-readable
        progress information is printed to the console from the JSON
        ``message`` fields.

        For plan and apply, orphaned SDN zones and vnets (in state, no longer
        declared) are added to the targets of a filtered run together with the
        SDN appliers, and ``-replace=proxmox_sdn_applier.apply`` is passed so the
        removal reaches the nodes. The same replacement, with the appliers
        targeted, is used when an SDN zone or vnet is declared but not yet in
        state and the applier already is (#1153). A filtered destroy that resolves to an
        SDN zone or vnet raises :class:`FilteredDestroyRefusedError`.

        Args:
            provider: Provider instance
            command: Terraform command (plan, apply, destroy)
            auto_approve: If True, add -auto-approve flag
            target_resources: Optional list of resource names to target with -target
            parallelism: Max number of concurrent terraform operations. When
                ``None`` (the default), terraform's built-in default of 10 is
                used.  Set to 1 to serialize all resource operations — useful
                for providers like Proxmox where parallel clones cause CFS lock
                timeouts on shared storage.
            resource_names: Every InfraFoundry resource name in this run. Outcome
                addresses are mapped back to these names, so a prefixed address
                such as ``terraform_data.ova_vm_web_01`` resolves to ``web-01``
                whether or not a target filter is set (#1099). Falls back to
                ``target_resources`` when not given.
            report_orphans: Plan and apply only. Warn about state addresses no
                current package declares, and raise
                :class:`OrphanedResourceConflictError` when a resource this run
                creates reuses the VM id of one (#1459).
            env_name: Environment name for the remediation messages.
            managed_resources: Plan and apply only. The environment's managed rows by
                type. When Terraform's state holds no resources while a managed row's
                resource block is declared, the run raises
                :class:`EmptyTerraformStateError` (#2028).
            plan_key: Plan only. Per-run key; the result gets a ``fingerprint`` (#2083).
            plan_out: Plan only. Save the plan to this file (needs ``plan_key``).
            strict_outputs: Plan only. Resolve output references as an apply does.
            plan_file: Apply only. Apply this saved plan and nothing else: the state checks,
                targets and SDN replacements were settled when it was made.

        Raises:
            EmptyTerraformStateError: Terraform's state is empty but the state database
                records the provider's resources.

        Returns:
            Dict with command results.  For apply/destroy, includes a
            ``resource_outcomes`` key with a list of :class:`ResourceOutcome`.
        """
        tf_dir = provider.terraform_dir

        saved = plan_file is not None and command == "apply"

        # Load credentials and set environment variables
        env = self._prepare_environment(provider, command, strict_outputs=strict_outputs)

        # Initialize if needed
        init_result = self.initialize(tf_dir)
        if not init_result.get("success"):
            return cast(BaseResult, init_result)

        # Build command using full path to terraform binary
        cmd = [self.tool_path, command]
        if command in {"plan", "apply", "destroy"}:
            # Never prompt for missing variables or confirmation: a prompt blocks
            # the run forever when nobody can answer it (#1467).
            cmd.append("-input=false")
        if auto_approve and command in {"apply", "destroy"}:
            cmd.append("-auto-approve")

        # Limit concurrent operations when requested (e.g. -parallelism=1
        # to serialize Proxmox VM clones that contend on NFS storage locks).
        if parallelism is not None and command in {"apply", "destroy", "plan"}:
            cmd.append(f"-parallelism={parallelism}")

        # Orphaned and newly added SDN zones/vnets reach the nodes by replacing the
        # applier, which terraform does not do on its own (#1153).
        extra_targets: list[str] = []
        replacements: list[str] = []
        in_state: list[str] = []
        if command in {"plan", "apply"} and not saved:
            state_known = True
            try:
                in_state = self.state_list(tf_dir, strict=True)
            except TerraformError as e:
                # Unknown state is not empty state: carry on as before.
                logger.warning("Cannot tell whether %s is empty: %s", tf_dir, e)
                state_known = False
            if (
                state_known
                and managed_resources
                and not terraform_empty_state.holds_managed_resources(in_state)
            ):
                self._refuse_empty_state(
                    provider, tf_dir, managed_resources, target_resources, env_name
                )
            extra_targets, replacements = self._sdn_change_args(tf_dir, in_state)

        # Add -target flags for resource filtering
        resolved_targets: list[str] | None = None
        if target_resources and not saved:
            targets = self._resolve_terraform_targets(tf_dir, target_resources, command=command)
            resolved_targets = list(targets)
            if command == "destroy":
                # Backstop: -target on an SDN object cascades through the applier to
                # every VM and container that depends on it (#1153).
                sdn_targets = [t for t in targets if _SDN_OBJECT_TYPE.match(t.split(".", 1)[0])]
                if sdn_targets:
                    raise FilteredDestroyRefusedError(self._refusal_message(sdn_targets))
            targets = list(dict.fromkeys([*targets, *extra_targets]))
            if report_orphans and command in {"plan", "apply"}:
                self._check_orphans(
                    provider.name,
                    tf_dir,
                    in_state,
                    resolved_targets,
                    handled=set(extra_targets),
                    env_name=env_name,
                    env_vars=env,
                )
            if not targets:
                self.console.print(
                    f"[yellow]Warning: No terraform resources matched filter: "
                    f"{target_resources} — skipping[/yellow]"
                )
                skipped: dict[str, Any] = {
                    "exit_code": 0,
                    "success": True,
                    "skipped": True,
                    "output": "",
                    "error": "",
                    "resource_outcomes": [],
                }
                if command == "plan" and plan_key is not None:
                    skipped["fingerprint"] = plan_fingerprint(plan_key, "skipped")
                return cast(BaseResult, skipped)
            for target in targets:
                cmd.extend(["-target", target])

        if command in {"plan", "apply"} and in_state:
            self._report_guest_address_changes(provider, tf_dir, env)

        if report_orphans and command in {"plan", "apply"} and not target_resources and not saved:
            self._check_orphans(
                provider.name,
                tf_dir,
                in_state,
                None,
                handled=set(),
                env_name=env_name,
                env_vars=env,
            )

        for replacement in replacements:
            cmd.extend(["-replace", replacement])

        use_json = command in {"apply", "destroy"}
        if use_json:
            cmd.append("-json")
        if saved and plan_file is not None:
            cmd.append(plan_file)  # the positional argument comes last
        if command == "plan" and plan_out is not None and plan_key is not None:
            cmd.append(f"-out={plan_out}")

        if command == "plan":
            # Plan: capture stdout/stderr for drift parsing
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                cmd,
                cwd=tf_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                env=env,
            )
            plan_result: dict[str, Any] = {
                "exit_code": result.returncode,
                "success": result.returncode == 0,
                "output": result.stdout or "",
                "error": result.stderr or "",
            }
            if plan_key is not None and result.returncode == 0:
                self._add_fingerprint(
                    plan_result,
                    provider=provider,
                    key=plan_key,
                    plan_out=plan_out,
                    strict_outputs=strict_outputs,
                    env=env,
                )
            return cast(BaseResult, plan_result)

        # Apply/Destroy: capture JSON stdout, stream progress to console
        stdout_lines: list[str] = []
        process = subprocess.Popen(  # tool_path binary, runner-built list argv, no shell
            cmd,
            cwd=tf_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # Read stderr in background thread to prevent deadlock
        stderr_lines: list[str] = []
        stderr_thread = threading.Thread(
            target=self._collect_stream,
            args=(process.stderr, stderr_lines),
            daemon=True,
        )
        stderr_thread.start()

        # Read stdout (JSON lines) and display progress
        if process.stdout:
            for line in process.stdout:
                stripped = line.rstrip("\n")
                if not stripped:
                    continue
                stdout_lines.append(stripped)
                self._print_json_progress(stripped)

        process.wait()
        stderr_thread.join(timeout=10)

        stderr_text = "\n".join(stderr_lines)
        response: BaseResult = {
            "exit_code": process.returncode,
            "success": process.returncode == 0,
            "stderr": stderr_text,
            "error": self._extract_error_summary(stdout_lines, stderr_text),
        }
        if saved and process.returncode != 0 and _STALE_PLAN_MARKER in str(response["error"]):
            response["error"] = f"{response['error']} {_STALE_PLAN_HINT}"

        # Parse resource outcomes from JSON output
        outcomes = self._parse_json_output(stdout_lines, tf_dir, resource_names or target_resources)
        response["resource_outcomes"] = outcomes
        # Store JSON-safe version for audit logging
        response["resource_outcomes_summary"] = [o.to_dict() for o in outcomes]

        return response

    @staticmethod
    def _extract_error_summary(stdout_lines: list[str], stderr_text: str) -> str:
        """Build a short error summary from terraform JSON diagnostics or stderr.

        Scans stdout for JSON ``diagnostic`` events with ``@level == "error"``
        and concatenates their ``summary`` fields. Falls back to a truncated
        stderr when no JSON diagnostics are present.

        Args:
            stdout_lines: Lines of terraform JSON output.
            stderr_text: Joined stderr content.

        Returns:
            Short human-readable error summary (possibly empty).
        """
        summaries: list[str] = []
        for line in stdout_lines:
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if data.get("type") != "diagnostic":
                continue
            if data.get("@level") != "error":
                continue
            message = TerraformRunner._format_diagnostic(data)
            if message:
                summaries.append(message)

        if summaries:
            joined = "; ".join(summaries)
            hint = host_key_hint(joined)
            return f"{joined} ({hint})" if hint else joined

        # Fallback: truncated stderr
        if stderr_text:
            truncated = stderr_text.strip()
            hint = host_key_hint(truncated)
            if len(truncated) > 500:
                truncated = truncated[:500] + "..."
            return f"{truncated} ({hint})" if hint else truncated
        return ""

    @staticmethod
    def _format_diagnostic(data: dict[str, Any]) -> str:
        """Render a terraform JSON diagnostic as summary, resource address and detail.

        Terraform puts the explanation of an error in ``diagnostic.detail``; the
        ``summary`` alone (e.g. "Error downloading file from url") rarely says why.

        Args:
            data: One decoded ``diagnostic`` event from terraform JSON output.

        Returns:
            ``"<summary> (<address>): <detail>"``, omitting the parts terraform did not send.
        """
        diagnostic = data.get("diagnostic") or {}
        summary = str(diagnostic.get("summary") or data.get("@message") or "").strip()
        address = str(diagnostic.get("address") or "").strip()
        detail = str(diagnostic.get("detail") or "").strip()
        message = f"{summary} ({address})" if summary and address else summary or address
        if detail:
            message = f"{message}: {detail}" if message else detail
        return message

    @staticmethod
    def _collect_stream(stream: IO[str] | None, collected: list[str]) -> None:
        """Read all lines from a stream into a list.

        Args:
            stream: The pipe to read
            collected: List to append lines to
        """
        if stream is None:
            return
        for line in stream:
            collected.append(line.rstrip("\n"))

    def _print_json_progress(self, json_line: str) -> None:
        """Extract and print a human-readable progress message from a JSON line.

        Args:
            json_line: A single line of terraform JSON output
        """
        try:
            data = json.loads(json_line)
        except json.JSONDecodeError:
            return

        msg_type = data.get("type", "")
        message = data.get("@message", "")

        if msg_type in {"apply_start", "apply_progress", "apply_complete"}:
            if message:
                self.console.print(f"  [dim]{message}[/dim]")
        elif msg_type == "change_summary":
            if message:
                self.console.print(f"  {message}")
        elif msg_type == "diagnostic" and data.get("@level") == "error":
            detail = self._format_diagnostic(data)
            if detail:
                self.console.print(f"  [red]{escape(detail)}[/red]")

    def _parse_json_output(
        self,
        stdout_lines: list[str],
        tf_dir: Path,
        resource_names: list[str] | None = None,
    ) -> list[ResourceOutcome]:
        """Parse terraform JSON output lines into resource outcomes.

        Looks for ``apply_complete`` messages which indicate a resource
        action has finished.  Each such message contains the resource
        address and the action performed.

        Args:
            stdout_lines: Lines of JSON output from terraform
            tf_dir: Terraform working directory (for address-to-name mapping)
            resource_names: Optional list of known InfraFoundry resource names
                for suffix-based address mapping

        Returns:
            List of ResourceOutcome objects
        """
        address_to_name = self._build_address_to_name_map(tf_dir, resource_names)
        outcomes: list[ResourceOutcome] = []

        for line in stdout_lines:
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue

            if data.get("type") != "apply_complete":
                continue

            hook = data.get("hook", {})
            resource = hook.get("resource", {})
            address = resource.get("addr", "")
            action = hook.get("action", "noop")

            if not address:
                continue

            # Map terraform address back to resource name
            resource_name = address_to_name.get(address, "")
            if not resource_name:
                # Fallback: extract the name part from the address and convert
                # underscores back to dashes
                parts = address.rsplit(".", 1)
                resource_name = parts[-1].replace("_", "-") if parts else address

            outcomes.append(
                ResourceOutcome(
                    address=address,
                    action=action,
                    resource_name=resource_name,
                )
            )

        return outcomes

    def _build_address_to_name_map(
        self, tf_dir: Path, resource_names: list[str] | None = None
    ) -> dict[str, str]:
        """Build a mapping from terraform resource addresses to resource names.

        Scans ``.tf`` files for ``resource`` blocks and maps each
        ``type.tf_name`` address back to the original resource name.
        When *resource_names* is provided, suffix matching is used so that
        prefixed terraform names (e.g. ``ova_vm_ontapcl_01``) are correctly
        mapped back to their InfraFoundry name (``ontapcl-01``).

        Args:
            tf_dir: Terraform working directory
            resource_names: Optional list of known InfraFoundry resource names
                for suffix-based matching

        Returns:
            Dict mapping e.g. ``proxmox_vm.demo_web`` to ``demo-web``
        """
        known_tf_names = (
            {name.replace("-", "_") for name in resource_names} if resource_names else set()
        )
        address_map: dict[str, str] = {}
        resource_pattern = re.compile(r'^resource\s+"([^"]+)"\s+"([^"]+)"')

        for tf_file in tf_dir.glob("*.tf"):
            try:
                with open(tf_file, encoding="utf-8") as f:
                    for file_line in f:
                        match = resource_pattern.match(file_line)
                        if match:
                            resource_type = match.group(1)
                            tf_name = match.group(2)
                            address = f"{resource_type}.{tf_name}"
                            # Resolve resource name using suffix matching
                            resource_name = self._resolve_resource_name(tf_name, known_tf_names)
                            address_map[address] = resource_name
            except OSError:
                continue

        return address_map

    @staticmethod
    def _resolve_resource_name(tf_name: str, known_tf_names: set[str]) -> str:
        """Resolve a terraform resource name back to an InfraFoundry resource name.

        Uses three strategies in order:
        1. Exact match against known resource names
        2. Known-template-prefix match (e.g. ``ova_vm_ontapcl_01`` → ``ontapcl-01``)
        3. Fallback: full name conversion (underscores to dashes)

        Args:
            tf_name: Terraform resource name (e.g. ``ova_vm_ontapcl_01``)
            known_tf_names: Known resource names in terraform form (underscores)

        Returns:
            InfraFoundry resource name (with dashes)
        """
        # 1. Exact match
        if tf_name in known_tf_names:
            return tf_name.replace("_", "-")

        # 2. Template-prefix match (handles prefixed names like ova_vm_ontapcl_01)
        for known in known_tf_names:
            if TerraformRunner._has_template_prefix(tf_name, known):
                return known.replace("_", "-")

        # 3. Fallback: full name conversion
        return tf_name.replace("_", "-")

    @staticmethod
    def _name_matches_tf_name(infra_name: str, tf_name: str) -> bool:
        """Return True if *tf_name* corresponds to InfraFoundry *infra_name*.

        Matches either the exact dash-to-underscore conversion or a known
        template prefix followed by it, for templated/prefixed terraform names
        (e.g. ``ovf_ontap_node_01`` corresponds to ``ontap-node-01``).

        Args:
            infra_name: InfraFoundry resource name (dashes allowed).
            tf_name: Terraform resource name as it appears in state/.tf.

        Returns:
            True if ``tf_name`` represents ``infra_name``.
        """
        target = infra_name.replace("-", "_")
        return TerraformRunner._has_template_prefix(tf_name, target)

    @staticmethod
    def _has_template_prefix(tf_name: str, target: str) -> bool:
        """Return True if *tf_name* is *target* or a known template prefix plus *target*.

        Only the prefixes in ``_TEMPLATE_NAME_PREFIXES`` count, so ``ova_vm_fw_test`` is
        not taken for the resource ``test`` just because it ends in ``_test`` (#1856).

        Args:
            tf_name: Terraform resource name as it appears in state/.tf.
            target: InfraFoundry resource name in terraform form (underscores).

        Returns:
            True if ``tf_name`` is ``target`` or ``<known prefix><target>``.
        """
        return tf_name == target or any(
            tf_name == f"{prefix}{target}" for prefix in _TEMPLATE_NAME_PREFIXES
        )

    @staticmethod
    def _declared_addresses(tf_dir: Path) -> list[str]:
        """Return the resource addresses declared in the ``.tf`` files, in file order.

        Args:
            tf_dir: Terraform working directory

        Returns:
            ``type.name`` addresses, without duplicates
        """
        addresses: list[str] = []
        # Pattern matches: resource "type" "name" {
        resource_pattern = re.compile(r'^resource\s+"([^"]+)"\s+"([^"]+)"')
        for tf_file in tf_dir.glob("*.tf"):
            with open(tf_file, encoding="utf-8") as f:
                for line in f:
                    match = resource_pattern.match(line)
                    if match:
                        address = f"{match.group(1)}.{match.group(2)}"
                        if address not in addresses:
                            addresses.append(address)
        return addresses

    def _sdn_change_args(
        self, tf_dir: Path, in_state: list[str] | None = None
    ) -> tuple[list[str], list[str]]:
        """Work out what a plan or apply needs to apply SDN zone and vnet changes.

        Terraform re-runs ``proxmox_sdn_applier.apply`` (through
        ``replace_triggered_by``) when a zone or vnet is updated, but not when one
        it references is removed from config or newly created, so those changes
        would stay staged on the nodes. Replacing the applier makes it run after
        them (#1153).

        - **Orphans:** SDN zones and vnets in state but not declared. The extra
          targets are the orphans plus each applier that is declared or in state,
          and the applier ``apply`` is replaced if it is declared.
        - **Additions:** SDN zones and vnets declared but not in state. When
          ``apply`` is both declared and in state, it is replaced and the declared
          appliers are targeted, since ``-replace`` outside the targets is silently
          ignored. When ``apply`` is not in state, creating it applies the change,
          so nothing is added.

        Args:
            tf_dir: Terraform working directory
            in_state: State addresses already listed by the caller; listed here when
                ``None``

        Returns:
            ``(extra_targets, replacements)``. Both are empty when there are
            neither orphans nor additions that need a replacement.
        """
        if in_state is None:
            in_state = self.state_list(tf_dir)
        declared_list = self._declared_addresses(tf_dir)
        declared = set(declared_list)
        orphans = [
            a for a in in_state if _SDN_OBJECT_TYPE.match(a.split(".", 1)[0]) and a not in declared
        ]
        additions = [
            a
            for a in declared_list
            if _SDN_OBJECT_TYPE.match(a.split(".", 1)[0]) and a not in in_state
        ]
        apply_declared = _SDN_APPLY_ADDRESS in declared
        replace_for_additions = (
            bool(additions) and apply_declared and _SDN_APPLY_ADDRESS in in_state
        )
        if not orphans and not replace_for_additions:
            return [], []
        extra_targets: list[str] = list(orphans)
        if orphans:
            extra_targets.extend(
                a for a in _SDN_APPLIER_ADDRESSES if a in declared or a in in_state
            )
        if replace_for_additions:
            extra_targets.extend(a for a in _SDN_APPLIER_ADDRESSES if a in declared)
        replacements = [_SDN_APPLY_ADDRESS] if apply_declared else []
        return list(dict.fromkeys(extra_targets)), replacements

    def _refuse_empty_state(
        self,
        provider: ProviderBase,
        tf_dir: Path,
        managed_resources: Mapping[str, list[ResourceConfig]],
        target_resources: list[str] | None,
        env_name: str | None,
    ) -> None:
        """Raise when an empty Terraform state hides resources the database records (#2028).

        Raises:
            EmptyTerraformStateError: A managed row's resource block is declared, so a plan
                would create it again.
        """
        names = terraform_empty_state.recorded_terraform_resources(
            tf_dir,
            managed_resources,
            provider.get_terraform_resource_types(),
            self._name_matches_tf_name,
            only_names=target_resources or None,
        )
        if not names:
            return
        env = env_name or tf_dir.parent.parent.name
        raise EmptyTerraformStateError(
            terraform_empty_state.empty_state_message(provider.name, env, names)
        )

    def _check_orphans(
        self,
        provider_name: str,
        tf_dir: Path,
        in_state: list[str],
        targets: list[str] | None,
        *,
        handled: set[str],
        env_name: str | None,
        env_vars: dict[str, str] | None,
    ) -> None:
        """Warn about orphaned state and refuse a VM id collision with it (#1459).

        An orphan is a state address no current package declares. It is reported
        unless a filtered run already targets it (SDN orphans). A new resource, one
        declared but not in state and in ``targets`` when the run is filtered, whose
        VM id an orphan holds raises :class:`OrphanedResourceConflictError`. Read only.

        Args:
            provider_name: Provider name for messages
            tf_dir: Terraform working directory
            in_state: Addresses from ``terraform state list``
            targets: Resolved targets of a filtered run, or ``None`` when unfiltered
            handled: Orphans this run already removes
            env_name: Environment name for messages
            env_vars: Environment for the ``terraform show`` call

        Raises:
            OrphanedResourceConflictError: A new resource reuses an orphan's VM id.
        """
        declared = set(self._declared_addresses(tf_dir))
        orphans = [
            a
            for a in terraform_orphans.orphaned_addresses(
                in_state, declared, terraform_orphans.declared_modules(tf_dir)
            )
            if a not in handled
        ]
        if not orphans:
            return
        self.console.print(
            "[yellow]"
            + escape(
                terraform_orphans.orphan_warning(
                    provider_name, env_name, orphans, filtered=targets is not None
                )
            )
            + "[/yellow]"
        )
        in_state_set = set(in_state)
        new_ids = {
            addr: vm_id
            for addr, vm_id in terraform_orphans.declared_vm_ids(tf_dir).items()
            if addr not in in_state_set and (targets is None or addr in targets)
        }
        if not new_ids:
            return
        held = self._state_vm_ids(tf_dir, env_vars)
        orphan_ids = {a: v for a, v in held.items() if a in set(orphans)}
        collisions = terraform_orphans.find_vmid_collisions(new_ids, orphan_ids)
        if collisions:
            raise OrphanedResourceConflictError(
                terraform_orphans.collision_message(provider_name, env_name, collisions)
            )

    def _report_guest_address_changes(
        self, provider: ProviderBase, tf_dir: Path, env_vars: dict[str, str] | None
    ) -> None:
        """Warn when a VM's configured IPv4 tag differs from the deployed one (#1900).

        Read only and best effort: it never fails the run, and the ``terraform show -json``
        output, which can hold secrets, is never logged.
        """
        try:
            declared = terraform_guest_addresses.declared_vm_ip_tags(tf_dir)
            if not declared:
                return
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, "show", "-json"],
                cwd=tf_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
                env=env_vars,
            )
            changes = terraform_guest_addresses.guest_address_changes(
                declared, terraform_guest_addresses.state_vm_ip_tags(json.loads(result.stdout))
            )
        except (OSError, subprocess.CalledProcessError, json.JSONDecodeError, AttributeError):
            logger.debug("Could not compare guest addresses in %s", tf_dir)
            return
        if changes:
            message = terraform_guest_addresses.guest_address_warning(provider.name, changes)
            self.console.print("[yellow]" + escape(message) + "[/yellow]")

    def _state_vm_ids(self, tf_dir: Path, env_vars: dict[str, str] | None) -> dict[str, str]:
        """Return the VM id of each managed resource in state, ``{}`` if unreadable.

        The ``terraform show -json`` output can hold secrets, so it is never logged.
        """
        try:
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, "show", "-json"],
                cwd=tf_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
                env=env_vars,
            )
            return terraform_orphans.state_vm_ids(json.loads(result.stdout))
        except (subprocess.CalledProcessError, json.JSONDecodeError, AttributeError):
            logger.warning("Could not read VM ids from terraform state in %s", tf_dir)
            return {}

    @staticmethod
    def _refusal_message(sdn_names: list[str]) -> str:
        """Build the message for a filtered destroy that selects SDN objects."""
        listed = ", ".join(sdn_names)
        return (
            f"Refusing a filtered destroy of SDN zone/vnet: {listed}. Terraform would "
            "destroy proxmox_sdn_applier.apply with them, and so every VM and container "
            "that depends on it. To remove a zone or vnet, delete it from the config and "
            "run `foundry infra apply --env <env>` (with the same -p/-r). If the package "
            "has no Proxmox resources left, run `foundry infra apply --env <env> -P proxmox`."
        )

    def check_filtered_destroy(
        self, provider: ProviderBase, resources: list[ResourceConfig]
    ) -> None:
        """Refuse a filtered destroy that selects Proxmox SDN zones or vnets.

        Args:
            provider: Provider whose resources the filter selected
            resources: The selected resources for that provider

        Raises:
            FilteredDestroyRefusedError: If any selected resource is an SDN zone
                or vnet
        """
        tf_types: object = provider.get_terraform_resource_types()
        if not isinstance(tf_types, dict):
            # A provider that cannot map its types has nothing to refuse on; the
            # destroy backstop in _run_terraform still checks the resolved targets.
            return
        sdn_names = [
            r.name
            for r in resources
            if any(_SDN_OBJECT_TYPE.match(t) for t in tf_types.get(r.type, []))
        ]
        if sdn_names:
            raise FilteredDestroyRefusedError(self._refusal_message(sdn_names))

    def forget_kept_on_destroy(
        self, provider: ProviderBase, resources: list[ResourceConfig]
    ) -> list[str]:
        """Remove the addresses the provider keeps on destroy from state (#1349).

        Args:
            provider: Provider whose resources are being destroyed
            resources: The resources this destroy covers

        Returns:
            Addresses removed from state

        Raises:
            TerraformError: If init or ``state rm`` fails; destroying would
                otherwise delete what the user asked to keep
        """
        # Providers are pluggable: one that does not derive from ProviderBase may
        # lack the hook, or return something other than a list. Keep nothing then.
        hook = getattr(provider, "get_state_addresses_kept_on_destroy", None)
        raw = hook(resources) if callable(hook) else None
        addresses = [a for a in raw if isinstance(a, str)] if isinstance(raw, list | tuple) else []
        if not addresses:
            return []
        tf_dir = provider.terraform_dir
        init_result = self.initialize(tf_dir)
        if not init_result.get("success"):
            raise TerraformError(
                f"Could not initialize {tf_dir} to keep {', '.join(addresses)} on destroy"
            )
        in_state = set(self.state_list(tf_dir))
        removed: list[str] = []
        for addr in addresses:
            if addr not in in_state:
                continue
            if not self.state_rm(tf_dir, addr):
                raise TerraformError(f"Could not remove {addr} from state; refusing to destroy it")
            self.console.print(f"Keeping {addr}: removed from state, not destroyed")
            removed.append(addr)
        return removed

    def _resolve_terraform_targets(
        self, tf_dir: Path, resource_names: list[str], command: str = "apply"
    ) -> list[str]:
        """Resolve resource names to terraform resource addresses.

        Scans generated .tf files for resource blocks matching the given names
        (with dashes converted to underscores).

        Args:
            tf_dir: Terraform working directory
            resource_names: List of resource names (e.g., ["demo-web", "esx-host01"])
            command: Terraform command. SDN appliers are added to the targets for
                every command except ``destroy``, where targeting them would also
                destroy their dependents (VMs and containers).

        Returns:
            List of terraform resource addresses (e.g.,
            ["proxmox_virtual_environment_vm.demo_web"])
        """
        targets: list[str] = []
        declared_list = self._declared_addresses(tf_dir)
        declared = set(declared_list)
        for address in declared_list:
            resource_name = address.split(".", 1)[1]
            # Exact match or suffix match for prefixed resources
            # (e.g., "ovf_ontap_node_01" matches "ontap_node_01")
            if any(
                self._name_matches_tf_name(infra_name, resource_name)
                for infra_name in resource_names
            ):
                targets.append(address)

        # Terraform adds a target's dependencies but not its dependents, so the SDN
        # appliers (which depend on / are depended on by zones and vnets) are
        # added by hand or the change is staged but never applied (#1153). Never for
        # destroy: -target on an applier also destroys everything that depends on it.
        if command != "destroy" and any(
            _SDN_OBJECT_TYPE.match(t.split(".", 1)[0]) for t in targets
        ):
            for applier in _SDN_APPLIER_ADDRESSES:
                if applier in declared and applier not in targets:
                    targets.append(applier)

        return targets

    def verify_destroyed(
        self, provider: ProviderBase, expected_destroyed_names: list[str]
    ) -> list[str]:
        """Return resource names that are still present in terraform state.

        Used after destroy to detect cases where terraform exited 0 but a
        resource remains in state (e.g. ``lifecycle { prevent_destroy }``
        blocks, partial failures, silent terraform quirks).

        Args:
            provider: Provider whose state to inspect.
            expected_destroyed_names: Names of resources that should no longer
                be in state.

        Returns:
            List of names from ``expected_destroyed_names`` that are still
            present. Empty list means verification passed.
        """
        current = self.get_resource_ids(provider)  # {tf_name: tf_address}
        still_present: list[str] = []
        for infra_name in expected_destroyed_names:
            for tf_name in current:
                if self._name_matches_tf_name(infra_name, tf_name):
                    still_present.append(infra_name)
                    break
        return still_present

    def state_list(self, working_dir: Path, *, strict: bool = False) -> list[str]:
        """List all resource addresses in terraform state.

        Runs ``terraform state list`` in the given directory and returns
        the resource addresses. Returns an empty list if there is neither a
        local state file nor a ``backend.tf`` (remote state), if terraform reports that
        no state file exists, or the command fails.

        Args:
            working_dir: Terraform working directory containing state
            strict: Raise instead of returning an empty list when the command fails for any
                reason other than a missing state, so the caller can tell an empty state
                from an unknown one (#2028)

        Returns:
            List of terraform resource addresses

        Raises:
            TerraformError: ``strict`` is set and the command failed
        """
        state_file = working_dir / "terraform.tfstate"
        if not state_file.exists() and not (working_dir / "backend.tf").exists():
            return []

        try:
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, "state", "list"],
                cwd=working_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
            )
            addresses = [line.strip() for line in result.stdout.splitlines() if line.strip()]
            return addresses
        except subprocess.CalledProcessError as e:
            if terraform_empty_state.is_missing_state_error(e.stderr):
                return []
            logger.warning("terraform state list failed in %s: %s", working_dir, e.stderr)
            if strict:
                raise TerraformError(f"terraform state list failed in {working_dir}") from e
            return []

    def state_rm(self, working_dir: Path, address: str) -> bool:
        """Remove a resource from terraform state without destroying it.

        Runs ``terraform state rm <address>`` in the given directory.

        Args:
            working_dir: Terraform working directory containing state
            address: Terraform resource address to remove

        Returns:
            True if the resource was successfully removed
        """
        try:
            subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, "state", "rm", address],
                cwd=working_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
            )
            logger.info("Removed %s from terraform state in %s", address, working_dir)
            return True
        except subprocess.CalledProcessError as e:
            logger.warning("terraform state rm %s failed in %s: %s", address, working_dir, e.stderr)
            return False

    def _run_state_command(self, args: list[str], working_dir: Path, action: str) -> str:
        """Run a ``terraform state`` subcommand and return its stdout.

        Never logs the output: pulled state can hold secrets.

        Args:
            args: Arguments after the binary, for example ``["state", "pull"]``.
            working_dir: Directory to run in.
            action: Short description for the error message.

        Returns:
            Standard output of the command.

        Raises:
            TerraformError: If the command exits non-zero.
        """
        try:
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, *args],
                cwd=working_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError as e:
            raise TerraformError(
                f"{action} failed in {working_dir}: {e.stderr}",
                exit_code=e.returncode,
                stderr=e.stderr,
            ) from e
        return result.stdout

    def state_pull(self, working_dir: Path) -> str:
        """Read the current state of the backend a directory is initialised for.

        Args:
            working_dir: Initialised Terraform working directory.

        Returns:
            The state document as JSON text; empty when the backend holds no state.

        Raises:
            TerraformError: If ``terraform state pull`` fails.
        """
        return self._run_state_command(["state", "pull"], working_dir, "terraform state pull")

    def state_push(self, working_dir: Path, state_file: Path) -> None:
        """Write a state document to the backend a directory is initialised for.

        ``terraform state push`` takes the backend lock and refuses a document whose
        lineage differs or whose serial is not newer.

        Args:
            working_dir: Initialised Terraform working directory.
            state_file: File holding the state document to push.

        Raises:
            TerraformError: If ``terraform state push`` fails.
        """
        self._run_state_command(
            ["state", "push", str(state_file)],
            working_dir,
            "terraform state push",
        )

    def state_mv_files(
        self, source_state: Path, target_state: Path, addresses: list[str], scratch_dir: Path
    ) -> None:
        """Move resource addresses from one local state file to another.

        Runs ``terraform state mv -state=<source> -state-out=<target>`` once per address,
        keeping the address. Terraform creates the target file when it is missing or empty
        and writes a ``.backup`` file next to each state file.

        Args:
            source_state: Local state file to move out of.
            target_state: Local state file to move into.
            addresses: Resource addresses to move.
            scratch_dir: Directory to run in; it holds no configuration.

        Raises:
            TerraformError: If any ``terraform state mv`` fails.
        """
        for address in addresses:
            self._run_state_command(
                [
                    "state",
                    "mv",
                    f"-state={source_state}",
                    f"-state-out={target_state}",
                    address,
                    address,
                ],
                scratch_dir,
                f"terraform state mv {address}",
            )

    def get_resource_ids(self, provider: ProviderBase) -> dict[str, str]:
        """Extract Terraform resource IDs from state.

        Args:
            provider: Provider instance

        Returns:
            Dict mapping resource names to Terraform resource addresses
        """
        tf_dir = provider.terraform_dir

        try:
            # Run terraform show -json to get state
            result = subprocess.run(  # tool_path binary, runner-built list argv, no shell
                [self.tool_path, "show", "-json"],
                cwd=tf_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
            )

            state = json.loads(result.stdout)
            resource_ids = {}

            # Extract resource addresses from state
            if "values" in state and "root_module" in state["values"]:
                root = state["values"]["root_module"]
                if "resources" in root:
                    for resource in root["resources"]:
                        # Resource address format: provider_type.resource_name
                        address = resource.get("address")
                        name = resource.get("name")
                        if address and name:
                            resource_ids[name] = address

            return resource_ids

        except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError) as e:
            self.console.print(f"[yellow]Warning: Could not extract Terraform IDs: {e}[/yellow]")
            return {}

    @staticmethod
    def extract_plan_summary(output: str) -> str:
        """Extract a one-line human-readable summary from terraform plan output.

        Scans *output* for Terraform's canonical
        ``Plan: N to add, M to change, K to destroy.`` line and returns the
        same shape as :meth:`parse_plan_for_drift`'s ``summary`` field. When
        no plan line is present but the output contains a "no changes"
        marker, ``"No changes"`` is returned. Empty or unparsable output
        falls through to the documented default ``"Unable to parse plan output"``
        so callers can render it verbatim and the operator can disambiguate
        "the runner produced no output" from "no changes were needed".

        Args:
            output: Captured terraform stdout from ``terraform plan``. ANSI
                color escape codes (CSI sequences like ``\x1b[1m``) are
                stripped before parsing because real terraform invocations
                emit colored output even when stdout is captured via a
                pipe, and the embedded escapes block the regex match.

        Returns:
            A short summary like ``"21 to add"``, ``"1 to import, 4 to add"``,
            ``"No changes"``, or ``"Unable to parse plan output"`` when
            neither marker is found.
        """
        # Strip ANSI color escape codes before parsing. Terraform colors its
        # output by default (e.g. ``\x1b[1mPlan:\x1b[0m \x1b[0m32 to add, ...``)
        # even when stdout is captured, which prevents the regex from matching.
        # No-op on already-clean strings.
        output = re.sub(r"\x1b\[[0-9;]*m", "", output)

        match = _PLAN_LINE_RE.search(output)

        if match:
            to_import = int(match.group(1) or 0)
            to_add = int(match.group(2))
            to_change = int(match.group(3))
            to_destroy = int(match.group(4))

            # Mirror parse_plan_for_drift's summary: omit zero-counts so
            # "Plan: 1 to add, 0 to change, 0 to destroy." renders as
            # "1 to add" rather than the noisier full triple.
            parts = []
            if to_import > 0:
                parts.append(f"{to_import} to import")
            if to_add > 0:
                parts.append(f"{to_add} to add")
            if to_change > 0:
                parts.append(f"{to_change} to change")
            if to_destroy > 0:
                parts.append(f"{to_destroy} to destroy")

            return ", ".join(parts) if parts else "No changes"

        # An outputs-only plan has no ``Plan:`` line, only a ``Changes to Outputs:``
        # block (#1404); it is neither unparsable nor "No changes".
        if "Changes to Outputs:" in output:
            return "Output changes only"

        if "No changes" in output or "no changes are needed" in output.lower():
            return "No changes"

        return "Unable to parse plan output"

    def parse_plan_for_drift(self, plan_result: PlanResult) -> DriftInfo:
        """Parse Terraform plan output to detect drift.

        Args:
            plan_result: Result of :meth:`plan`

        Returns:
            Drift information. When the output can't be parsed, ``has_changes``
            is ``False``, the counts are zero and ``parsed`` is ``False``. A
            skipped plan has no changes and the ``SKIPPED_PLAN_SUMMARY`` summary.
            A failed plan is ``parsed`` False with its error as the summary.
        """
        output = plan_result.get("output", "")

        # A filter that matched no terraform resource skips the plan on purpose
        # (#1125): nothing was planned, so there is nothing to drift.
        if plan_result.get("skipped"):
            return {
                "has_changes": False,
                "to_import": 0,
                "to_add": 0,
                "to_change": 0,
                "to_destroy": 0,
                "summary": SKIPPED_PLAN_SUMMARY,
                "raw_output": output,
            }

        # A failed plan is a failed check whatever its output says (#2011): its
        # text may still contain "No changes" or a plan line.
        if not plan_result.get("success", False):
            return failed_drift_info(str(plan_result.get("error") or "plan failed"), output)

        # Look for Terraform's plan summary line. Real terraform output is coloured
        # (see extract_plan_summary), so strip the escapes before matching; the
        # raw output is still returned unchanged.
        match = _PLAN_LINE_RE.search(re.sub(r"\x1b\[[0-9;]*m", "", output))

        if match:
            to_import = int(match.group(1) or 0)
            to_add = int(match.group(2))
            to_change = int(match.group(3))
            to_destroy = int(match.group(4))

            has_changes = (to_import + to_add + to_change + to_destroy) > 0
            summary = self.extract_plan_summary(output)

            return {
                "has_changes": has_changes,
                "to_import": to_import,
                "to_add": to_add,
                "to_change": to_change,
                "to_destroy": to_destroy,
                "summary": summary,
                "raw_output": output,
            }

        # Outputs-only plan: no resource changes, but the plan is parsed (#1404).
        if "Changes to Outputs:" in re.sub(r"\x1b\[[0-9;]*m", "", output):
            return {
                "has_changes": False,
                "to_import": 0,
                "to_add": 0,
                "to_change": 0,
                "to_destroy": 0,
                "summary": self.extract_plan_summary(output),
                "raw_output": output,
            }

        # If no plan line found, check for "No changes" message
        if "No changes" in output or "no changes are needed" in output.lower():
            return {
                "has_changes": False,
                "to_import": 0,
                "to_add": 0,
                "to_change": 0,
                "to_destroy": 0,
                "summary": "No changes",
                "raw_output": output,
            }

        # Unknown state: drift can't be determined from this output
        return {
            "has_changes": False,
            "to_add": 0,
            "to_change": 0,
            "to_destroy": 0,
            "parsed": False,
            "summary": "Unable to parse plan output",
            "raw_output": output,
        }

    @staticmethod
    def _output_refs(provider: ProviderBase) -> list[str]:
        """Return the ``outputs.<provider>.<output>`` references a provider's inputs hold."""
        # A provider plugin that implements the protocol without ProviderBase may lack
        # the hook, or return something other than a list; it then has no output refs.
        hook = getattr(provider, "get_terraform_output_refs", None)
        raw_refs = hook() if callable(hook) else None
        return (
            [r for r in raw_refs if isinstance(r, str)]
            if isinstance(raw_refs, (list, tuple))
            else []
        )

    def _add_fingerprint(
        self,
        result: dict[str, Any],
        *,
        provider: ProviderBase,
        key: bytes,
        plan_out: str | None,
        strict_outputs: bool,
        env: dict[str, str],
    ) -> None:
        """Fingerprint the saved plan into *result*, or turn the result into a failure.

        ``terraform show -json`` holds sensitive values in clear text: its output is read
        here, hashed with the per-run key and dropped. It is never logged, stored or put in
        an error.

        Args:
            result: The plan result to complete.
            provider: Provider whose Terraform directory holds the plan.
            key: The per-run key.
            plan_out: The saved plan file, or None when no file was asked for.
            strict_outputs: Output references were resolved as an apply does.
            env: Environment for the command.
        """
        if plan_out is None:
            return
        shown = subprocess.run(  # tool_path binary, runner-built list argv, no shell
            [self.tool_path, "show", "-json", plan_out],
            cwd=provider.terraform_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=env,
        )
        fail = f"Could not read the saved plan back (terraform show exit code {shown.returncode})"
        if shown.returncode != 0:
            result.update({"success": False, "error": fail})
            return
        try:
            material = self._plan_material(json.loads(shown.stdout))
            result["fingerprint"] = plan_fingerprint(key, material)
        except (ValueError, TypeError, AttributeError):
            result.update({"success": False, "error": fail})
            return
        # A plan made with placeholders for unreadable outputs is never applied as it is.
        if strict_outputs or not self._output_refs(provider):
            result["plan_file"] = plan_out

    @staticmethod
    def _plan_material(plan: Any) -> dict[str, Any]:
        """Pick what a saved plan would write from ``terraform show -json``.

        Leaves out ``before`` (the state, which is the same unless something changed it) and
        every no-op or read-only entry.

        Raises:
            AttributeError: If *plan* is not a JSON object.
        """
        resources = []
        for entry in plan.get("resource_changes") or []:
            change = entry.get("change") or {}
            if (change.get("actions") or []) in _UNCHANGED_ACTIONS:
                continue
            resources.append(
                {
                    "address": entry.get("address"),
                    "actions": change.get("actions"),
                    "after": change.get("after"),
                    "after_unknown": change.get("after_unknown"),
                    "replace_paths": change.get("replace_paths"),
                    "importing": change.get("importing"),
                }
            )
        resources.sort(key=lambda r: str(r["address"]))
        outputs = {
            name: {
                "actions": change.get("actions"),
                "after": change.get("after"),
                "after_unknown": change.get("after_unknown"),
            }
            for name, change in (plan.get("output_changes") or {}).items()
            if (change.get("actions") or []) not in _UNCHANGED_ACTIONS
        }
        return {"resources": resources, "outputs": outputs}

    def _prepare_environment(
        self,
        provider: ProviderBase,
        command: str | None = None,
        *,
        strict_outputs: bool = False,
    ) -> dict[str, str]:
        """Prepare environment variables for Terraform execution.

        Merges provider-specific ``TF_VAR_*`` variables into the process
        environment so that Terraform reads credentials and settings from
        the environment instead of ``.tfvars`` files on disk.

        ``outputs.<provider>.<output>`` references are read from the producer's
        Terraform outputs (#1536): strictly for ``apply``, with a placeholder and a
        warning for any other command, unless *strict_outputs* asks for the strict read (#2083).

        Args:
            provider: Provider instance
            command: The Terraform command about to run, if any
            strict_outputs: Read output references strictly whatever the command is.

        Returns:
            Environment variables dict with TF_VAR_* entries

        Raises:
            OutputReferenceError: For ``apply``, if a referenced output cannot be read.
        """
        env = os.environ.copy()

        # Merge provider-specific TF_VAR_* env vars (settings + credentials)
        tf_vars = provider.get_terraform_env_vars()
        env.update(tf_vars)

        refs = self._output_refs(provider)
        if refs:
            env.update(
                resolve_output_refs(
                    refs,
                    tool_path=self.tool_path,
                    terraform_root=provider.terraform_dir.parent,
                    strict=command == "apply" or strict_outputs,
                )
            )

        return env
