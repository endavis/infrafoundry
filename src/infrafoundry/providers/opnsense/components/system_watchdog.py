"""Software-watchdog component manager for OPNsense (#2123, ADR-0061).

Manager for the ``system.watchdog`` singleton: the FreeBSD ``watchdogd`` with the kernel
soft timer, installed as two files over SSH (see ``services/system_watchdog.py``). Unlike other
singletons it is removed together with its YAML: ``DELETE_SCOPE = "managed_set"`` makes the
runner call it with an empty resource list while a managed row remains. Every SSH failure
raises, so a plan that cannot read the firewall fails instead of reporting "no changes".
"""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from infrafoundry.core.plan_details import ResourceChange
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.types import ResourceOutcome

from ..plan_details import Delta
from ..services import system_watchdog as svc
from ._singleton import SingletonDiff, enforce_singleton
from .base import BaseComponentManager

logger = logging.getLogger(__name__)

_TYPE = "system.watchdog"
_ADDRESS = "opnsense_system_watchdog.system_watchdog"


class WatchdogDiff(SingletonDiff):
    """A singleton diff that can also carry the removal of the whole resource."""

    def __init__(
        self,
        update: dict[str, Any] | None,
        *,
        deltas: list[Delta] | None = None,
        warnings: list[str] | None = None,
        delete: bool = False,
    ) -> None:
        """Initialize the diff; ``delete`` records the removal of ``system.watchdog``."""
        super().__init__(update, warnings=warnings, deltas=deltas)
        if delete:
            self.deletes = [_TYPE]

    @property
    def is_empty(self) -> bool:
        """Return True when there is nothing to update or delete."""
        return not self.updates and not self.deletes

    def describe_changes(self, type_name: str) -> list[ResourceChange]:
        """List the update's fields, or the delete."""
        changes = super().describe_changes(type_name)
        changes.extend(ResourceChange("delete", type_name) for _ in self.deletes)
        return changes


def _empty_result(**extra: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "success": True,
        "resources_created": 0,
        "resources_updated": 0,
        "resources_deleted": 0,
        "resource_outcomes": [],
    }
    result.update(extra)
    return result


class SystemWatchdogManager(BaseComponentManager):
    """Manager for the ``system.watchdog`` singleton."""

    #: Removing the block (or ``infra destroy``) must stop the service and delete the files.
    DELETE_SCOPE: ClassVar[str] = "managed_set"

    def _target(self, env_name: str, provider_name: str) -> Any:
        return svc.resolve_target(env_name, provider_name, self.config_dir)

    @staticmethod
    def _config(resources: list[ResourceConfig]) -> svc.WatchdogConfig:
        enforce_singleton(resources, _TYPE)
        return svc.WatchdogConfig.from_mapping(resources[0].config)

    def plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
    ) -> WatchdogDiff:
        """Compute the diff for the watchdog.

        Args:
            env_name: Active environment name.
            resources: The ``system.watchdog`` resource; empty when only a managed row is left.
            add_only: Suppresses the removal of a block that left the YAML.
            managed_resources: Rows InfraFoundry applied before (ADR-0018).
            provider_name: ``opnsense`` or ``opnsense@<name>``.

        Returns:
            The diff apply would execute.

        Raises:
            RuntimeError: If the firewall cannot be read over SSH.
            InvalidConfigurationError: If the settings are invalid.
        """
        if not resources:
            if add_only or not managed_resources:
                return WatchdogDiff(None)
            state = svc.read_state(self._target(env_name, provider_name))
            warnings = [w.replace("was kept", "will be kept") for w in self._kept(state)]
            return WatchdogDiff(None, delete=state.installed, warnings=warnings)
        config = self._config(resources)
        state = svc.read_state(self._target(env_name, provider_name))
        deltas = svc.drift(config, state)
        warnings = svc.install_warnings(state) if config.enabled and deltas else []
        if not config.enabled and deltas:
            warnings = [w.replace("was kept", "will be kept") for w in self._kept(state)]
        return WatchdogDiff({"name": _TYPE} if deltas else None, deltas=deltas, warnings=warnings)

    @staticmethod
    def _kept(state: svc.WatchdogState) -> list[str]:
        return svc.kept_warnings(svc.unmarked_paths(state)) if state.installed else []

    def apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        add_only: bool = False,
        deletes_only: bool = False,
        managed_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
    ) -> dict[str, Any]:
        """Install, update or remove the watchdog.

        Args:
            env_name: Active environment name.
            resources: The ``system.watchdog`` resource; empty to remove a managed one.
            auto_approve: No-op.
            add_only: Suppresses the removal of a block that left the YAML.
            deletes_only: No-op (the type has no split delete phase).
            managed_resources: Rows InfraFoundry applied before (ADR-0018).
            provider_name: ``opnsense`` or ``opnsense@<name>``.

        Returns:
            Counts, ``resource_outcomes`` and ``warnings``.

        Raises:
            RuntimeError: On an SSH failure, a failing check script, or when the firewall
                does not match the settings after the install.
        """
        del auto_approve
        if deletes_only:
            return _empty_result()
        if not resources:
            if add_only or not managed_resources:
                return _empty_result()
            target = self._target(env_name, provider_name)
            return self._remove(target, "delete")
        config = self._config(resources)
        target = self._target(env_name, provider_name)
        state = svc.read_state(target)
        deltas = svc.drift(config, state)
        if not deltas:
            return _empty_result()
        if not config.enabled:
            return self._remove(target, "update")
        warnings = svc.install_warnings(state)
        logger.info("system.watchdog: installing (%s)", ", ".join(d.field for d in deltas))
        svc.install(target, config)
        remaining = svc.drift(config, svc.read_state(target))
        if remaining:
            raise RuntimeError(
                "system.watchdog: the firewall does not match the settings after the install "
                f"({', '.join(d.field for d in remaining)})"
            )
        result = _empty_result(warnings=warnings)
        result["resources_updated"] = 1
        result["resource_outcomes"] = [
            ResourceOutcome(address=_ADDRESS, action="update", resource_name=_TYPE)
        ]
        return result

    def _remove(self, target: Any, action: str) -> dict[str, Any]:
        """Remove the watchdog and report it as ``action`` (``delete`` or ``update``)."""
        removed = svc.remove(target)
        result = _empty_result(warnings=svc.kept_warnings(removed.kept))
        if not removed.removed:
            return result
        key = "resources_deleted" if action == "delete" else "resources_updated"
        result[key] = 1
        result["resource_outcomes"] = [
            ResourceOutcome(address=_ADDRESS, action=action, resource_name=_TYPE)
        ]
        return result

    def destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        provider_name: str = "opnsense",
    ) -> dict[str, Any]:
        """Stop the service and delete the files.

        Returns:
            ``resources_destroyed`` is 1 when something was removed, else 0.
        """
        del auto_approve, resources
        removed = svc.remove(self._target(env_name, provider_name))
        return {
            "success": True,
            "resources_destroyed": 1 if removed.removed else 0,
            "resource_outcomes": [],
            "warnings": svc.kept_warnings(removed.kept),
        }

    def get_resource_ids(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        provider_name: str = "opnsense",
    ) -> dict[str, str]:
        """Return the singleton's stable id."""
        del env_name, provider_name
        return {resource.name: "global" for resource in resources}
