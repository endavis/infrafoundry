"""Runner for the VLAN interfaces of Proxmox nodes (#2186).

``ProxmoxNodeNetworkRunner`` acts only for ``provider.name == "proxmox"`` and only when there
is a ``node_vlan`` resource or a managed ``node_vlan`` row. It works through the Proxmox API,
one reload per node, before the corosync and storage runners and Terraform: they need the node
addresses. Core never imports the provider package: the runner talks to it through the
structural ``_NodeNetworkProvider`` protocol.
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
from infrafoundry.core.managed_set import ReleasedResource
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.result_types import (
    ApplyResult,
    DestroyResult,
    DriftInfo,
    PlanResult,
    drift_info_from_counts_plan,
)
from infrafoundry.core.runners.base_runner import BaseRunner
from infrafoundry.core.types import ResourceOutcome

logger = logging.getLogger(__name__)

TYPE_NAME = "node_vlan"  # core must not import the provider package


class _Plan(Protocol):
    """What the runner reads from a provider plan."""

    refusals: list[str]
    warnings: list[str]

    @property
    def steps(self) -> list[Any]:
        """Every write, for the fingerprint."""
        ...

    @property
    def has_changes(self) -> bool:
        """True when an interface would change."""
        ...

    @property
    def counts(self) -> dict[str, int]:
        """Creates, updates and deletes."""
        ...

    def summary_lines(self) -> list[str]:
        """Human-readable summary lines."""
        ...


class _Outcome(Protocol):
    """What the runner reads from a provider apply or destroy result."""

    refusals: list[str]
    warnings: list[str]
    error: str | None
    counts: dict[str, int]
    outcomes: list[ResourceOutcome]
    completed: list[str]
    released: list[ReleasedResource]

    @property
    def success(self) -> bool:
        """True when nothing was refused and every node was verified."""
        ...


class _NodeNetworkProvider(Protocol):
    """What the runner needs from the Proxmox provider."""

    def node_network_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> _Plan:
        """Plan the interface changes."""
        ...

    def node_network_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> _Outcome:
        """Apply the interface changes."""
        ...

    def node_network_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _Outcome:
        """Delete the declared interfaces."""
        ...


class ProxmoxNodeNetworkRunner(BaseRunner):
    """Plans and applies the VLAN interfaces of Proxmox nodes."""

    _tool_name = "proxmox_node_network"
    """Registry key; ``generate_proxmox_node_network`` is the dispatch hook."""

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
        return "proxmox_node_network"

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The runner provisions node interfaces, so it auto-runs on plan/apply."""
        return True

    @property
    @override
    def priority(self) -> int:
        """Run first of the Proxmox runners: corosync, storages and guests use these
        addresses."""
        return -20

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
            getattr(provider, "generate_proxmox_node_network", None)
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
                "ProxmoxNodeNetworkRunner requires provider.set_environment(env_name) "
                "to be called before plan."
            )
        return str(env_name)

    @staticmethod
    def _load_resources(provider: ProviderBase, env_name: str) -> list[ResourceConfig]:
        """Read this provider's resources for the environment.

        Raises:
            RuntimeError: If the environment cannot be loaded: reading it as empty would
                delete every managed interface.
        """
        from infrafoundry.core.config import ConfigManager

        manager = ConfigManager(cast(Path, getattr(provider, "config_dir", None)))
        if not manager.load_environment(env_name):
            raise RuntimeError(f"environment '{env_name}' could not be loaded")
        return [
            r
            for r in manager.get_all_resources_all_providers(env_name)
            if r.provider == provider.name
        ]

    def _scope(
        self, provider: ProviderBase, kwargs: dict[str, Any]
    ) -> tuple[str, list[ResourceConfig]]:
        """Return the environment name and every declared ``node_vlan``.

        Targets are the provider's to apply: a targeted run still compares against all of them.
        """
        if not isinstance(getattr(provider, "config_dir", None), Path):
            return "", []
        env_name = self._env_name(provider, kwargs)
        resources = [r for r in self._load_resources(provider, env_name) if r.type == TYPE_NAME]
        return env_name, resources

    @staticmethod
    def _nothing_to_do(resources: list[ResourceConfig], kwargs: dict[str, Any]) -> bool:
        """True without a declared or managed ``node_vlan``."""
        managed = kwargs.get("managed_resources") or {}
        return not resources and not managed.get(TYPE_NAME)

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Report the interface changes; writes nothing.

        A refused change fails the plan, so it never reaches approval.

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
            if self._nothing_to_do(resources, kwargs):
                return no_change
            plan = cast(_NodeNetworkProvider, provider).node_network_plan(
                env_name,
                resources,
                target_resources=kwargs.get("target_resources"),
                managed_resources=kwargs.get("managed_resources"),
                add_only=bool(kwargs.get("add_only", False)),
            )
        except Exception as exc:
            logger.exception("proxmox_node_network plan failed")
            return PlanResult(success=False, error=str(exc))

        for warning in plan.warnings:
            self.console.print(f"  [yellow]proxmox_node_network: {escape(warning)}[/yellow]")
        if plan.refusals:
            return PlanResult(
                success=False,
                error="node network plan refused:\n" + "\n".join(f"- {r}" for r in plan.refusals),
            )
        lines = plan.summary_lines()
        for line in lines:
            self.console.print(f"  [dim]proxmox_node_network: {escape(line)}[/dim]")
        return with_fingerprint(
            PlanResult(
                success=True,
                has_changes=plan.has_changes,
                changes_summary=" | ".join(lines) if plan.has_changes else "No changes",
                output=json.dumps(plan.counts),
            ),
            kwargs.get("plan_key"),
            lambda: sorted_material(plan.steps),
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
        """Change the interfaces node by node, computed from the live nodes.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored; the run is always approved.
            **kwargs: As for :meth:`plan`.
        """
        if not self._supports(provider):
            return ApplyResult(success=True, resources_created=0, resources_updated=0)
        try:
            env_name, resources = self._scope(provider, kwargs)
            if self._nothing_to_do(resources, kwargs):
                return ApplyResult(success=True, resources_created=0, resources_updated=0)
            outcome = cast(_NodeNetworkProvider, provider).node_network_apply(
                env_name,
                resources,
                target_resources=kwargs.get("target_resources"),
                managed_resources=kwargs.get("managed_resources"),
                add_only=bool(kwargs.get("add_only", False)),
            )
        except Exception as exc:
            logger.exception("proxmox_node_network apply failed")
            return ApplyResult(success=False, error=str(exc))

        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_node_network: {escape(warning)}[/yellow]")
        if outcome.refusals:
            return ApplyResult(
                success=False,
                error="node network apply refused:\n"
                + "\n".join(f"- {r}" for r in outcome.refusals),
            )
        result = ApplyResult(
            success=outcome.success,
            resources_created=outcome.counts.get("create", 0),
            resources_updated=outcome.counts.get("update", 0),
            resources_deleted=outcome.counts.get("delete", 0),
        )
        result["resource_outcomes"] = outcome.outcomes
        result["resource_outcomes_summary"] = [o.to_dict() for o in outcome.outcomes]
        if not outcome.success:
            result["error"] = outcome.error or "node network apply failed"
            return result
        if outcome.completed:
            self.console.print(
                f"  [dim]proxmox_node_network: changed {len(outcome.completed)} node(s)[/dim]"
            )
        if outcome.released:
            result["released_resources"] = outcome.released
        return result

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Delete the declared interfaces that exist, with the same refusals as apply.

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
            outcome = cast(_NodeNetworkProvider, provider).node_network_destroy(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_node_network destroy failed")
            return DestroyResult(success=False, error=str(exc))

        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_node_network: {escape(warning)}[/yellow]")
        result = DestroyResult(
            success=outcome.success, resources_destroyed=outcome.counts.get("delete", 0)
        )
        result["resource_outcomes"] = outcome.outcomes
        result["resource_outcomes_summary"] = [o.to_dict() for o in outcome.outcomes]
        if outcome.refusals:
            result["error"] = "node network destroy refused:\n" + "\n".join(
                f"- {r}" for r in outcome.refusals
            )
        elif not outcome.success:
            result["error"] = outcome.error or "node network destroy failed"
        return result
