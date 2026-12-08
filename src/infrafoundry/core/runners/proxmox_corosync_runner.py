"""Runner for Proxmox corosync links (#1830).

``ProxmoxCorosyncRunner`` acts only for ``provider.name == "proxmox"`` and only when the
environment declares a ``corosync`` resource. ``plan`` reads the cluster through the API and
diffs the declared links against it; ``apply`` adds the missing links and addresses by editing
``corosync.conf`` over SSH, additive only; ``destroy`` never removes a link.

Core never imports the provider package: the runner talks to it through the structural
``_CorosyncProvider`` protocol.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Protocol, cast, override

from rich.console import Console
from rich.markup import escape

from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.result_types import ApplyResult, DestroyResult, DriftInfo, PlanResult
from infrafoundry.core.runners.base_runner import BaseRunner

logger = logging.getLogger(__name__)

CORO_TYPE = "corosync"  # core must not import the provider package


class _Plan(Protocol):
    """What the runner reads from a provider plan."""

    refusals: list[str]
    warnings: list[str]

    @property
    def has_changes(self) -> bool:
        """True when a link or address would be added."""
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
    outcomes: list[Any]
    counts: dict[str, int]
    completed: list[Any]

    @property
    def success(self) -> bool:
        """True when nothing was refused and every step ran."""
        ...


class _CorosyncProvider(Protocol):
    """What the runner needs from the Proxmox provider."""

    def corosync_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _Plan:
        """Plan the link additions."""
        ...

    def corosync_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _ApplyOutcome:
        """Apply the link additions."""
        ...

    def corosync_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _ApplyOutcome:
        """Report that destroy removes nothing."""
        ...


class ProxmoxCorosyncRunner(BaseRunner):
    """Plans and applies Proxmox corosync link additions."""

    _tool_name = "proxmox_corosync"
    """Registry key (the registry would otherwise derive ``proxmoxcorosync`` from the class name,
    and the orchestrator would look for ``generate_proxmoxcorosync``)."""

    def __init__(self, console: Console | None = None) -> None:
        """Initialize the runner.

        Args:
            console: Rich console for output (creates default if None)
        """
        super().__init__(console)

    @property
    @override
    def tool_name(self) -> str:
        """Return the registry key; ``generate_proxmox_corosync`` is the dispatch hook."""
        return "proxmox_corosync"

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The runner provisions the cluster, so it auto-runs on plan/apply."""
        return True

    @property
    @override
    def priority(self) -> int:
        """Run before Terraform, like the other direct runners."""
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
            getattr(provider, "generate_proxmox_corosync", None)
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
                "ProxmoxCorosyncRunner requires provider.set_environment(env_name) "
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
        """Return the environment name and the corosync resources in scope (may be empty).

        A provider with no config directory has no resources to read, so the run is a no-op
        before an environment is required: the runner sees every proxmox provider, and one
        without corosync resources must behave exactly as before.
        """
        if not isinstance(getattr(provider, "config_dir", None), Path):
            return "", []
        env_name = self._env_name(provider, kwargs)
        targets = kwargs.get("target_resources")
        resources = [
            r
            for r in self._load_resources(provider, env_name)
            if r.type == CORO_TYPE and (not targets or r.name in targets)
        ]
        return env_name, resources

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Diff the declared links against the cluster; writes nothing.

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
            plan = cast(_CorosyncProvider, provider).corosync_plan(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_corosync plan failed")
            return PlanResult(success=False, error=str(exc))

        if plan.refusals:
            return PlanResult(
                success=False,
                error="corosync plan refused:\n" + "\n".join(f"- {r}" for r in plan.refusals),
            )
        lines = plan.summary_lines()
        for line in lines:
            self.console.print(f"  [dim]proxmox_corosync: {escape(line)}[/dim]")
        for warning in plan.warnings:
            self.console.print(f"  [yellow]proxmox_corosync: {escape(warning)}[/yellow]")
        return PlanResult(
            success=True,
            has_changes=plan.has_changes,
            changes_summary=" | ".join(lines) if plan.has_changes else "No changes",
            output=json.dumps(plan.counts),
        )

    def parse_plan_for_drift(self, plan_result: PlanResult) -> DriftInfo:
        """Count the changes of a plan from its structured output.

        Args:
            plan_result: Result of :meth:`plan`.
        """
        if not plan_result.get("success", False):
            return DriftInfo(
                has_changes=False,
                summary=plan_result.get("error", "plan failed"),
                to_add=0,
                to_change=0,
                to_destroy=0,
            )
        try:
            counts = json.loads(plan_result.get("output", "{}") or "{}")
        except ValueError:
            counts = {}
        add, change, destroy = (int(counts.get(k, 0)) for k in ("create", "update", "delete"))
        return DriftInfo(
            has_changes=bool(add or change or destroy),
            summary=plan_result.get("changes_summary", "No changes"),
            to_add=add,
            to_change=change,
            to_destroy=destroy,
        )

    def apply(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Add the missing links and addresses, then verify them.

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
            outcome = cast(_CorosyncProvider, provider).corosync_apply(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_corosync apply failed")
            return ApplyResult(success=False, error=str(exc))

        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_corosync: {escape(warning)}[/yellow]")
        if outcome.refusals:
            return ApplyResult(
                success=False,
                error="corosync apply refused:\n" + "\n".join(f"- {r}" for r in outcome.refusals),
            )
        result = ApplyResult(
            success=outcome.success,
            resources_created=outcome.counts.get("create", 0),
            resources_updated=outcome.counts.get("update", 0),
        )
        result["resource_outcomes"] = outcome.outcomes
        result["resource_outcomes_summary"] = [o.to_dict() for o in outcome.outcomes]
        if not outcome.success:
            result["error"] = outcome.error or "corosync apply failed"
            return result
        self.console.print(
            f"  [dim]proxmox_corosync: applied {len(outcome.completed)} step(s)[/dim]"
        )
        return result

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Remove nothing: corosync links are never removed by destroy.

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
            outcome = cast(_CorosyncProvider, provider).corosync_destroy(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_corosync destroy failed")
            return DestroyResult(success=False, error=str(exc))
        for warning in outcome.warnings:
            self.console.print(f"  [yellow]proxmox_corosync: {escape(warning)}[/yellow]")
        return DestroyResult(success=True, resources_destroyed=0)
