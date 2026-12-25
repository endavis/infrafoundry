"""Runner for the backup jobs of Proxmox VMs and containers (#2103).

``ProxmoxBackupRunner`` acts only for ``provider.name == "proxmox"`` and only when a guest
declares a ``backup`` key, or an earlier apply recorded one. It works through the Proxmox API
after Terraform: it creates one job per guest with a ``backup:`` block, and for ``backup: false``
adds the guest to the exclude list of hand-made "all guests" jobs. Destroy deletes the own job
of a destroyed guest; it never touches the backups themselves.

Priority and registration order both put it after Terraform: plan and apply sort by priority,
destroy walks the registry in registration order. Core never imports the provider package: the
runner talks to it through the structural ``_BackupProvider`` protocol.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, cast, override

from rich.console import Console
from rich.markup import escape

from infrafoundry.core.approved_plan import sorted_material, with_fingerprint
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.result_types import (
    ApplyResult,
    DestroyResult,
    DriftInfo,
    PlanResult,
    drift_info_from_counts_plan,
)
from infrafoundry.core.runners.base_runner import BaseRunner

logger = logging.getLogger(__name__)

GUEST_TYPES = ("vm", "container")
STORAGE_TYPE = "storage"  # core must not import the provider package


class _Plan(Protocol):
    """What the runner reads from a provider plan."""

    refusals: list[str]
    warnings: list[str]

    @property
    def changes(self) -> list[Any]:
        """Every change, for the fingerprint."""
        ...

    @property
    def has_changes(self) -> bool:
        """True when a job or an exclusion would change."""
        ...

    @property
    def counts(self) -> dict[str, int]:
        """Creates, updates and deletes."""
        ...

    def summary_lines(self) -> list[str]:
        """Human-readable summary lines."""
        ...


class _ApplyOutcome(Protocol):
    """What the runner reads from a provider apply or destroy result."""

    refusals: list[str]
    warnings: list[str]
    error: str | None
    counts: dict[str, int]
    completed: list[Any]

    @property
    def success(self) -> bool:
        """True when nothing was refused and every step ran."""
        ...


class _BackupProvider(Protocol):
    """What the runner needs from the Proxmox provider."""

    def backup_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> _Plan:
        """Plan the backup changes."""
        ...

    def backup_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> _ApplyOutcome:
        """Apply the backup changes."""
        ...

    def backup_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _ApplyOutcome:
        """Delete the own jobs of the destroyed guests."""
        ...


class ProxmoxBackupRunner(BaseRunner):
    """Plans and applies the backup jobs of Proxmox guests."""

    _tool_name = "proxmox_backup"
    """Registry key; ``generate_proxmox_backup`` is the dispatch hook."""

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
        return "proxmox_backup"

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The runner provisions backup jobs, so it auto-runs on plan/apply."""
        return True

    @property
    @override
    def priority(self) -> int:
        """Run after Terraform (priority 0): the guests must exist, and a rebuilt guest has
        lost its VMID from the jobs by then."""
        return 10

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
            getattr(provider, "generate_proxmox_backup", None)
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
                "ProxmoxBackupRunner requires provider.set_environment(env_name) "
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
        """Return the environment name and the resources the provider decides on.

        Guests are cut down to the targets; storages stay, since a guest may name a storage
        declared in the same configuration. Whether any guest uses ``backup`` is the provider's
        call: it makes no API call when none does.
        """
        if not isinstance(getattr(provider, "config_dir", None), Path):
            return "", []
        env_name = self._env_name(provider, kwargs)
        targets = kwargs.get("target_resources")
        resources = [
            r
            for r in self._load_resources(provider, env_name)
            if r.type == STORAGE_TYPE
            or (r.type in GUEST_TYPES and (not targets or r.name in targets))
        ]
        return env_name, resources

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Report the job and exclusion changes; writes nothing.

        An unreadable cluster or missing credentials fail the plan when a guest declares
        ``backup``: otherwise an unprotected guest would look protected.

        Args:
            provider: The Proxmox provider.
            **kwargs: ``target_resources`` restricts the run; ``env_name`` overrides the
                provider's current environment; ``managed_resources`` holds the rows of the
                last apply; ``add_only`` suppresses deletes.
        """
        no_change = PlanResult(success=True, has_changes=False, changes_summary="No changes")
        if not self._supports(provider):
            return no_change
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not resources:
                return no_change
            plan = cast(_BackupProvider, provider).backup_plan(
                env_name,
                resources,
                target_resources=kwargs.get("target_resources"),
                managed_resources=kwargs.get("managed_resources"),
                add_only=bool(kwargs.get("add_only", False)),
            )
        except Exception as exc:
            logger.exception("proxmox_backup plan failed")
            return PlanResult(success=False, error=str(exc))

        for warning in plan.warnings:
            self.console.print(f"  [yellow]proxmox_backup: {escape(warning)}[/yellow]")
        if plan.refusals:
            return PlanResult(
                success=False,
                error="backup plan refused:\n" + "\n".join(f"- {r}" for r in plan.refusals),
            )
        lines = plan.summary_lines()
        for line in lines:
            self.console.print(f"  [dim]proxmox_backup: {escape(line)}[/dim]")
        return with_fingerprint(
            PlanResult(
                success=True,
                has_changes=plan.has_changes,
                changes_summary=" | ".join(lines) if plan.has_changes else "No changes",
                output=json.dumps(plan.counts),
            ),
            kwargs.get("plan_key"),
            lambda: sorted_material(plan.changes),
        )

    def parse_plan_for_drift(self, plan_result: PlanResult) -> DriftInfo:
        """Count the changes of a plan from its structured output.

        Args:
            plan_result: Result of :meth:`plan`.
        """
        return drift_info_from_counts_plan(plan_result)

    def apply(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Write the job and exclusion changes, computed from the live cluster.

        Returns no ``resource_outcomes``: a backup change fires no ``on_update`` handler.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored; the run is always approved.
            **kwargs: As for :meth:`plan`.
        """
        if not self._supports(provider):
            return ApplyResult(success=True, resources_created=0, resources_updated=0)
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not resources:
                return ApplyResult(success=True, resources_created=0, resources_updated=0)
            outcome = cast(_BackupProvider, provider).backup_apply(
                env_name,
                resources,
                target_resources=kwargs.get("target_resources"),
                managed_resources=kwargs.get("managed_resources"),
                add_only=bool(kwargs.get("add_only", False)),
            )
        except Exception as exc:
            logger.exception("proxmox_backup apply failed")
            return ApplyResult(success=False, error=str(exc))

        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_backup: {escape(warning)}[/yellow]")
        if outcome.refusals:
            return ApplyResult(
                success=False,
                error="backup apply refused:\n" + "\n".join(f"- {r}" for r in outcome.refusals),
            )
        if not outcome.success:
            return ApplyResult(success=False, error=outcome.error or "backup apply failed")
        if outcome.completed:
            self.console.print(
                f"  [dim]proxmox_backup: applied {len(outcome.completed)} step(s)[/dim]"
            )
        return ApplyResult(
            success=True,
            resources_created=outcome.counts.get("create", 0),
            resources_updated=outcome.counts.get("update", 0),
        )

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Delete the own jobs of the destroyed guests; the backups stay.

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
            outcome = cast(_BackupProvider, provider).backup_destroy(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_backup destroy failed")
            return DestroyResult(success=False, error=str(exc))
        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_backup: {escape(warning)}[/yellow]")
        if not outcome.success:
            return DestroyResult(success=False, error=outcome.error or "backup destroy failed")
        return DestroyResult(success=True, resources_destroyed=0)
