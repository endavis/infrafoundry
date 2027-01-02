"""Runners for per-node Proxmox settings: the shared base and the VLAN interfaces (#2186).

``ProxmoxNodeRunnerBase`` is shared with the node address runner (#2188): a subclass names
its resource type and the provider hooks behind it.

``ProxmoxNodeNetworkRunner`` acts only for ``provider.name == "proxmox"`` and only when there
is a ``node_vlan`` resource or a managed ``node_vlan`` row. It works through the Proxmox API,
one reload per node, before the corosync and storage runners and Terraform: they need the node
addresses. Core never imports the provider package: the runner calls the provider's
``<hook>_plan``, ``<hook>_apply`` and ``<hook>_destroy`` methods.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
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


class ProxmoxNodeRunnerBase(BaseRunner):
    """Plans and applies one resource type of Proxmox nodes through the provider's hooks."""

    _tool_name: str
    """Registry key; ``generate_<tool name>`` is the dispatch hook."""
    _type_name: str
    """The resource type; core must not import the provider package."""
    _hook: str
    """Prefix of the provider's ``_plan``, ``_apply`` and ``_destroy`` methods."""
    _label: str
    """What messages call the resources."""
    _priority: int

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
        return self._tool_name

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The runner provisions nodes, so it auto-runs on plan/apply."""
        return True

    @property
    @override
    def priority(self) -> int:
        """Return the place among the runners; lower runs first."""
        return self._priority

    @override
    def is_available(self) -> bool:
        """Always available: the runner needs nothing external."""
        return True

    @override
    def initialize(self, working_dir: Path, **kwargs: Any) -> dict[str, Any]:
        """No-op initialization."""
        return {"success": True, "output": "no init required"}

    def _supports(self, provider: ProviderBase) -> bool:
        """Return True for the proxmox provider only (every IaC runner sees every provider)."""
        return getattr(provider, "name", None) == "proxmox" and callable(
            getattr(provider, f"generate_{self._tool_name}", None)
        )

    @classmethod
    def _env_name(cls, provider: ProviderBase, kwargs: dict[str, Any]) -> str:
        """Return the active environment name.

        Raises:
            RuntimeError: If neither the run nor the provider names an environment.
        """
        env_name = kwargs.get("env_name") or getattr(provider, "_current_environment", None)
        if not env_name:
            raise RuntimeError(
                f"{cls.__name__} requires provider.set_environment(env_name) "
                "to be called before plan."
            )
        return str(env_name)

    @staticmethod
    def _load_resources(provider: ProviderBase, env_name: str) -> list[ResourceConfig]:
        """Read this provider's resources for the environment.

        Raises:
            RuntimeError: If the environment cannot be loaded: reading it as empty would
                release or delete every managed resource.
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
        """Return the environment name and every declared resource of the type.

        Targets are the provider's to apply: a targeted run still compares against all of them.
        """
        if not isinstance(getattr(provider, "config_dir", None), Path):
            return "", []
        env_name = self._env_name(provider, kwargs)
        resources = [
            r for r in self._load_resources(provider, env_name) if r.type == self._type_name
        ]
        return env_name, resources

    def _nothing_to_do(self, resources: list[ResourceConfig], kwargs: dict[str, Any]) -> bool:
        """True without a declared or managed resource of the type."""
        managed = kwargs.get("managed_resources") or {}
        return not resources and not managed.get(self._type_name)

    def _call(self, provider: ProviderBase, action: str) -> Callable[..., Any]:
        """Return the provider's ``<hook>_<action>`` method."""
        return cast(Callable[..., Any], getattr(provider, f"{self._hook}_{action}"))

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Report the changes; writes nothing.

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
            plan = cast(
                _Plan,
                self._call(provider, "plan")(
                    env_name,
                    resources,
                    target_resources=kwargs.get("target_resources"),
                    managed_resources=kwargs.get("managed_resources"),
                    add_only=bool(kwargs.get("add_only", False)),
                ),
            )
        except Exception as exc:
            logger.exception("%s plan failed", self._tool_name)
            return PlanResult(success=False, error=str(exc))

        for warning in plan.warnings:
            self.console.print(f"  [yellow]{self._tool_name}: {escape(warning)}[/yellow]")
        if plan.refusals:
            return PlanResult(
                success=False,
                error=f"{self._label} plan refused:\n" + "\n".join(f"- {r}" for r in plan.refusals),
            )
        lines = plan.summary_lines()
        for line in lines:
            self.console.print(f"  [dim]{self._tool_name}: {escape(line)}[/dim]")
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
        """Change the nodes one by one, computed from their live state.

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
            outcome = cast(
                _Outcome,
                self._call(provider, "apply")(
                    env_name,
                    resources,
                    target_resources=kwargs.get("target_resources"),
                    managed_resources=kwargs.get("managed_resources"),
                    add_only=bool(kwargs.get("add_only", False)),
                ),
            )
        except Exception as exc:
            logger.exception("%s apply failed", self._tool_name)
            return ApplyResult(success=False, error=str(exc))

        for warning in outcome.warnings:
            self.console.print(f"  [yellow]{self._tool_name}: {escape(warning)}[/yellow]")
        if outcome.refusals:
            return ApplyResult(
                success=False,
                error=f"{self._label} apply refused:\n"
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
            result["error"] = outcome.error or f"{self._label} apply failed"
            return result
        if outcome.completed:
            self.console.print(
                f"  [dim]{self._tool_name}: changed {len(outcome.completed)} node(s)[/dim]"
            )
        if outcome.released:
            result["released_resources"] = outcome.released
        return result

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Destroy the declared resources, as the provider defines it.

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
            outcome = cast(
                _Outcome,
                self._call(provider, "destroy")(
                    env_name, resources, target_resources=kwargs.get("target_resources")
                ),
            )
        except Exception as exc:
            logger.exception("%s destroy failed", self._tool_name)
            return DestroyResult(success=False, error=str(exc))

        for warning in outcome.warnings:
            self.console.print(f"  [yellow]{self._tool_name}: {escape(warning)}[/yellow]")
        result = DestroyResult(
            success=outcome.success, resources_destroyed=outcome.counts.get("delete", 0)
        )
        result["resource_outcomes"] = outcome.outcomes
        result["resource_outcomes_summary"] = [o.to_dict() for o in outcome.outcomes]
        if outcome.refusals:
            result["error"] = f"{self._label} destroy refused:\n" + "\n".join(
                f"- {r}" for r in outcome.refusals
            )
        elif not outcome.success:
            result["error"] = outcome.error or f"{self._label} destroy failed"
        return result


# BaseRunner is named again so that the API check still sees it as a direct base.
class ProxmoxNodeNetworkRunner(ProxmoxNodeRunnerBase, BaseRunner):
    """Plans and applies the VLAN interfaces of Proxmox nodes."""

    _tool_name = "proxmox_node_network"
    _type_name = TYPE_NAME
    _hook = "node_network"
    _label = "node network"
    # First of the Proxmox runners: corosync, storages and guests use these addresses.
    _priority = -20
