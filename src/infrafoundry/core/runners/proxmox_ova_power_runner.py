"""Runner for the power state of Proxmox OVA and disk-image VMs (#1946).

``ova_vms.tf`` builds these VMs with ``terraform_data`` and ``qm``, so Terraform has no power
state for them. ``ProxmoxOvaPowerRunner`` starts the ones that are declared running and stopped,
through the Proxmox API, and shuts one down only when it sets ``started: false``.

Core never imports the provider package: the runner talks to it through the structural
``_OvaPowerProvider`` protocol. It is deliberately not ``DriftDetectable``: drift detection
takes the first direct runner that is, and this must not displace the corosync runner.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Protocol, cast, override

from rich.console import Console
from rich.markup import escape

from infrafoundry.core.approved_plan import sorted_material, with_fingerprint
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.result_types import ApplyResult, DestroyResult, PlanResult
from infrafoundry.core.runners.base_runner import BaseRunner

logger = logging.getLogger(__name__)

VM_TYPE = "vm"


class _Plan(Protocol):
    """What the runner reads from a provider plan."""

    warnings: list[str]
    actions: list[Any]

    @property
    def has_changes(self) -> bool:
        """True when a VM would be started or stopped."""
        ...

    @property
    def counts(self) -> dict[str, int]:
        """Starts and stops."""
        ...

    def summary_lines(self) -> list[str]:
        """Human-readable summary lines."""
        ...


class _ApplyOutcome(Protocol):
    """What the runner reads from a provider apply or destroy result."""

    warnings: list[str]
    error: str | None
    counts: dict[str, int]

    @property
    def success(self) -> bool:
        """True when every action ran."""
        ...


class _OvaPowerProvider(Protocol):
    """What the runner needs from the Proxmox provider."""

    def ova_power_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _Plan:
        """Plan the power changes."""
        ...

    def ova_power_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _ApplyOutcome:
        """Apply the power changes."""
        ...

    def ova_power_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _ApplyOutcome:
        """Report that destroy changes no power state."""
        ...


class ProxmoxOvaPowerRunner(BaseRunner):
    """Starts stopped OVA and disk-image VMs that are declared running."""

    _tool_name = "proxmox_ova_power"
    """Registry key; ``generate_proxmox_ova_power`` is the dispatch hook."""

    def __init__(self, console: Console | None = None) -> None:
        """Initialize the runner.

        Args:
            console: Rich console for output (creates default if None)
        """
        super().__init__(console)

    @property
    @override
    def tool_name(self) -> str:
        """Return the registry key."""
        return "proxmox_ova_power"

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The runner reconciles VM state, so it auto-runs on plan/apply."""
        return True

    @property
    @override
    def priority(self) -> int:
        """Run before Terraform.

        Every OVA blueprint starts its VM in an ``on_create`` role, after it has prepared the
        VM while stopped. Before Terraform the runner only sees VMs that already exist, so a
        VM created or rebuilt in this run stays stopped for its bootstrap.
        """
        return -10

    @override
    def is_available(self) -> bool:
        """Always available: the runner needs nothing external."""
        return True

    @override
    def initialize(self, working_dir: Path, **kwargs: Any) -> dict[str, Any]:
        """No-op initialization."""
        return {"success": True, "output": "no init required"}

    @staticmethod
    def _supports(provider: ProviderBase) -> bool:
        """Return True for the proxmox provider only (every IaC runner sees every provider)."""
        return getattr(provider, "name", None) == "proxmox" and callable(
            getattr(provider, "generate_proxmox_ova_power", None)
        )

    @staticmethod
    def _env_name(provider: ProviderBase, kwargs: dict[str, Any]) -> str:
        """Return the active environment name.

        Raises:
            RuntimeError: If neither the run nor the provider names an environment.
        """
        env_name = kwargs.get("env_name") or getattr(provider, "_current_environment", None)
        if not env_name:
            raise RuntimeError(
                "ProxmoxOvaPowerRunner requires provider.set_environment(env_name) "
                "to be called before plan."
            )
        return str(env_name)

    @staticmethod
    def _load_resources(provider: ProviderBase, env_name: str) -> list[ResourceConfig]:
        """Read this provider's resources for the environment."""
        from infrafoundry.core.config import ConfigManager

        config_dir = getattr(provider, "config_dir", None)
        if not isinstance(config_dir, Path):
            return []
        manager = ConfigManager(config_dir)
        if not manager.load_environment(env_name):
            return []
        return [
            r
            for r in manager.get_all_resources_all_providers(env_name)
            if r.provider == provider.name
        ]

    def _scope(
        self, provider: ProviderBase, kwargs: dict[str, Any]
    ) -> tuple[str, list[ResourceConfig]]:
        """Return the environment name and the VMs in scope (may be empty).

        Which VMs are OVA or disk-image VMs is the provider's call; core does not know
        ``ova_source``.
        """
        if not isinstance(getattr(provider, "config_dir", None), Path):
            return "", []
        env_name = self._env_name(provider, kwargs)
        targets = kwargs.get("target_resources")
        resources = [
            r
            for r in self._load_resources(provider, env_name)
            if r.type == VM_TYPE and (not targets or r.name in targets)
        ]
        return env_name, resources

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Report the VMs that would be started or stopped; writes nothing.

        An API error is a warning, never a plan failure.

        Args:
            provider: The Proxmox provider.
            **kwargs: ``target_resources`` restricts the run; ``env_name`` overrides the
                provider's current environment.
        """
        no_change = PlanResult(success=True, has_changes=False, changes_summary="No changes")
        if not self._supports(provider):
            return no_change
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not resources:
                return no_change
            plan = cast(_OvaPowerProvider, provider).ova_power_plan(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_ova_power plan failed")
            return PlanResult(success=False, error=str(exc))

        lines = plan.summary_lines()
        for line in lines:
            self.console.print(f"  [dim]proxmox_ova_power: {escape(line)}[/dim]")
        for warning in plan.warnings:
            self.console.print(f"  [yellow]proxmox_ova_power: {escape(warning)}[/yellow]")
        return with_fingerprint(
            PlanResult(
                success=True,
                has_changes=plan.has_changes,
                changes_summary=" | ".join(lines) if plan.has_changes else "No changes",
                output=json.dumps(plan.counts),
            ),
            kwargs.get("plan_key"),
            lambda: sorted_material(plan.actions),
        )

    def apply(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Start (or shut down) the VMs, then confirm each reached its state.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored; the run is always approved.
            **kwargs: ``target_resources`` restricts the run; ``env_name`` overrides the
                provider's current environment.
        """
        if not self._supports(provider):
            return ApplyResult(success=True, resources_created=0, resources_updated=0)
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not resources:
                return ApplyResult(success=True, resources_created=0, resources_updated=0)
            outcome = cast(_OvaPowerProvider, provider).ova_power_apply(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_ova_power apply failed")
            return ApplyResult(success=False, error=str(exc))

        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_ova_power: {escape(warning)}[/yellow]")
        if not outcome.success:
            return ApplyResult(
                success=False, error=outcome.error or "proxmox_ova_power apply failed"
            )
        changed = sum(outcome.counts.values())
        if changed:
            self.console.print(f"  [dim]proxmox_ova_power: changed {changed} VM(s)[/dim]")
        return ApplyResult(success=True, resources_created=0, resources_updated=changed)

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Change nothing: Terraform's destroy provisioner already stops and purges the VM.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored.
            **kwargs: ``target_resources`` restricts the run; ``env_name`` overrides the
                provider's current environment.
        """
        if not self._supports(provider):
            return DestroyResult(success=True, resources_destroyed=0)
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not resources:
                return DestroyResult(success=True, resources_destroyed=0)
            outcome = cast(_OvaPowerProvider, provider).ova_power_destroy(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_ova_power destroy failed")
            return DestroyResult(success=False, error=str(exc))
        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_ova_power: {escape(warning)}[/yellow]")
        return DestroyResult(success=True, resources_destroyed=0)
