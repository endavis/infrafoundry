"""Runners for moving and removing mounted Proxmox storages (#2189).

Terraform creates, replaces and deletes the storage entry, but deleting an entry does not
unmount it. ``ProxmoxStorageRunner`` runs before Terraform: it refuses a storage that guests
use, disables the old entry and unmounts it. ``ProxmoxStorageVerifyRunner`` runs after
Terraform: it checks the new mounts and, on destroy, unmounts the destroyed storages.

They are two runners because plan and apply sort by priority while destroy walks the
registry in registration order. Neither is drift-detectable. Core never imports the provider
package: they talk to it through the structural ``_StorageProvider`` protocol.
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
from infrafoundry.core.result_types import ApplyResult, DestroyResult, PlanResult
from infrafoundry.core.runners.base_runner import BaseRunner

logger = logging.getLogger(__name__)


class _Plan(Protocol):
    """What the runner reads from a provider plan."""

    refusals: list[str]
    warnings: list[str]

    @property
    def moves(self) -> list[Any]:
        """Every move and removal, for the fingerprint."""
        ...

    @property
    def has_changes(self) -> bool:
        """True when a storage would be moved or removed."""
        ...

    @property
    def counts(self) -> dict[str, int]:
        """Updates and deletes."""
        ...

    def summary_lines(self) -> list[str]:
        """Human-readable summary lines."""
        ...


class _Outcome(Protocol):
    """What the runners read from a provider step."""

    refusals: list[str]
    warnings: list[str]
    error: str | None


class _StorageProvider(Protocol):
    """What the runners need from the Proxmox provider."""

    def storage_move_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> _Plan:
        """Plan the moves and removals."""
        ...

    def storage_move_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> _Outcome:
        """Disable and unmount before Terraform."""
        ...

    def storage_move_verify(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> _Outcome:
        """Check the mounts after Terraform."""
        ...

    def storage_move_check_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _Outcome:
        """Refuse an unsafe destroy."""
        ...

    def storage_move_unmount_destroyed(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> _Outcome:
        """Unmount the destroyed storages."""
        ...


class _ProxmoxStorageBase(BaseRunner):
    """What both storage runners share."""

    _tool_name = ""
    _hook = ""

    def __init__(self, console: Console | None = None) -> None:
        """Initialize the runner.

        Args:
            console: Rich console for output (creates default if None)
        """
        super().__init__(console)

    @property
    @override
    def tool_name(self) -> str:
        """Return the registry key; ``generate_<tool_name>`` is the dispatch hook."""
        return self._tool_name

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The runner changes the cluster, so it auto-runs on plan/apply."""
        return True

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
            getattr(provider, self._hook, None)
        )

    @staticmethod
    def _load_resources(provider: ProviderBase, env_name: str) -> list[ResourceConfig]:
        """Read this provider's resources for the environment.

        Raises:
            RuntimeError: If the environment cannot be loaded: an empty list would look like
                every storage was removed.
        """
        from infrafoundry.core.config import ConfigManager

        config_dir = cast(Path, getattr(provider, "config_dir", None))
        manager = ConfigManager(config_dir)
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
        """Return the environment name and all of the provider's resources.

        A provider with no config directory has no resources to read, so the run is a no-op.

        Raises:
            RuntimeError: If neither the run nor the provider names an environment.
        """
        if not isinstance(getattr(provider, "config_dir", None), Path):
            return "", []
        env_name = kwargs.get("env_name") or getattr(provider, "_current_environment", None)
        if not env_name:
            raise RuntimeError(
                f"{type(self).__name__} requires provider.set_environment(env_name) "
                "to be called before plan."
            )
        return str(env_name), self._load_resources(provider, str(env_name))

    def _warn(self, warnings: list[str]) -> None:
        for warning in warnings:
            self.console.print(f"  [yellow]{self._tool_name}: {escape(warning)}[/yellow]")

    def _failure(self, outcome: _Outcome, phase: str) -> str | None:
        """Print the warnings and return the error text of a failed step, or None."""
        self._warn(outcome.warnings)
        if outcome.refusals:
            return f"storage {phase} refused:\n" + "\n".join(f"- {r}" for r in outcome.refusals)
        return outcome.error


class ProxmoxStorageRunner(_ProxmoxStorageBase):
    """Releases the old mounts before Terraform replaces or destroys a storage."""

    _tool_name = "proxmox_storage"
    _hook = "generate_proxmox_storage"

    @property
    @override
    def priority(self) -> int:
        """Run before Terraform: the old entry is needed to know what to unmount."""
        return -10

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Report the moves and removals; reads the API only.

        Args:
            provider: The Proxmox provider.
            **kwargs: ``target_resources`` restricts the run and disables removals;
                ``env_name`` overrides the provider's current environment;
                ``managed_resources`` holds the rows of the last apply.
        """
        no_change = PlanResult(success=True, has_changes=False, changes_summary="No changes")
        if not self._supports(provider):
            return no_change
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not env_name:
                return no_change
            plan = cast(_StorageProvider, provider).storage_move_plan(
                env_name,
                resources,
                target_resources=kwargs.get("target_resources"),
                managed_resources=kwargs.get("managed_resources"),
            )
        except Exception as exc:
            logger.exception("proxmox_storage plan failed")
            return PlanResult(success=False, error=str(exc))

        self._warn(plan.warnings)
        if plan.refusals:
            return PlanResult(
                success=False,
                error="storage plan refused:\n" + "\n".join(f"- {r}" for r in plan.refusals),
            )
        lines = plan.summary_lines()
        for line in lines:
            self.console.print(f"  [dim]proxmox_storage: {escape(line)}[/dim]")
        return with_fingerprint(
            PlanResult(
                success=True,
                has_changes=plan.has_changes,
                changes_summary=" | ".join(lines) if plan.has_changes else "No changes",
                output=json.dumps(plan.counts),
            ),
            kwargs.get("plan_key"),
            lambda: sorted_material(plan.moves),
        )

    def apply(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Disable and unmount the storages Terraform is about to replace or remove.

        Returns no ``resource_outcomes`` and zero counts: Terraform reports the change.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored; the run is always approved.
            **kwargs: As for :meth:`plan`.
        """
        done = ApplyResult(success=True, resources_created=0, resources_updated=0)
        if not self._supports(provider):
            return done
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not env_name:
                return done
            outcome = cast(_StorageProvider, provider).storage_move_apply(
                env_name,
                resources,
                target_resources=kwargs.get("target_resources"),
                managed_resources=kwargs.get("managed_resources"),
            )
        except Exception as exc:
            logger.exception("proxmox_storage apply failed")
            return ApplyResult(success=False, error=str(exc))
        error = self._failure(outcome, "apply")
        return ApplyResult(success=False, error=error) if error else done

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Only refuse: guests destroyed in the same run may still use the storage.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored.
            **kwargs: ``target_resources`` restricts the run; ``env_name`` overrides the
                provider's current environment.
        """
        done = DestroyResult(success=True, resources_destroyed=0)
        if not self._supports(provider):
            return done
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not env_name:
                return done
            outcome = cast(_StorageProvider, provider).storage_move_check_destroy(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_storage destroy check failed")
            return DestroyResult(success=False, error=str(exc))
        error = self._failure(outcome, "destroy")
        return DestroyResult(success=False, error=error) if error else done


class ProxmoxStorageVerifyRunner(_ProxmoxStorageBase):
    """Checks the mounts after Terraform, and unmounts destroyed storages."""

    _tool_name = "proxmox_storage_verify"
    _hook = "generate_proxmox_storage_verify"

    @property
    @override
    def priority(self) -> int:
        """Run after Terraform (priority 0): the new entry must exist."""
        return 20

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Report nothing: ``proxmox_storage`` plans the changes.

        Args:
            provider: The provider.
            **kwargs: Ignored.
        """
        return PlanResult(success=True, has_changes=False, changes_summary="No changes")

    def apply(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Check that every node mounts each moved storage from the declared server.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored.
            **kwargs: As for :meth:`ProxmoxStorageRunner.plan`.
        """
        done = ApplyResult(success=True, resources_created=0, resources_updated=0)
        if not self._supports(provider):
            return done
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not env_name:
                return done
            outcome = cast(_StorageProvider, provider).storage_move_verify(
                env_name,
                resources,
                target_resources=kwargs.get("target_resources"),
                managed_resources=kwargs.get("managed_resources"),
            )
        except Exception as exc:
            logger.exception("proxmox_storage_verify apply failed")
            return ApplyResult(success=False, error=str(exc))
        error = self._failure(outcome, "verification")
        return ApplyResult(success=False, error=error) if error else done

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Unmount the destroyed storages on their nodes.

        Args:
            provider: The Proxmox provider.
            auto_approve: Ignored.
            **kwargs: As for :meth:`ProxmoxStorageRunner.destroy`.
        """
        done = DestroyResult(success=True, resources_destroyed=0)
        if not self._supports(provider):
            return done
        try:
            env_name, resources = self._scope(provider, kwargs)
            if not env_name:
                return done
            outcome = cast(_StorageProvider, provider).storage_move_unmount_destroyed(
                env_name, resources, target_resources=kwargs.get("target_resources")
            )
        except Exception as exc:
            logger.exception("proxmox_storage_verify destroy failed")
            return DestroyResult(success=False, error=str(exc))
        error = self._failure(outcome, "unmount")
        return DestroyResult(success=False, error=error) if error else done
