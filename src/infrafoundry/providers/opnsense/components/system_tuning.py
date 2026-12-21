"""System tuning (sysctl) component manager for OPNsense (#806, #1149).

Manager for the ``system.tuning`` dotted resource type. Uses the 26.1
``core/tunables/*`` controller: each tunable named in YAML is added or
updated, matched by tunable name. Tunables not named in YAML (the box
defaults) are never touched, and destroy is a no-op. The reads were
verified live on 26.1.6_2, and so were the writes (#1238).
"""

from __future__ import annotations

from typing import Any, ClassVar

from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.plan_details import ResourceChange, safe_name
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.types import ResourceOutcome

from ..plan_details import Delta, compare, safe_changes
from ..services.system_tuning import SystemTuningService
from ._singleton import enforce_singleton
from .base import BaseComponentManager


class _TuningDiff:
    """Plan-shape diff with the same surface as ``SingletonDiff``."""

    def __init__(
        self,
        adds: list[dict[str, Any]],
        updates: list[dict[str, Any]],
        live: dict[str, dict[str, str]] | None = None,
    ) -> None:
        """Initialize with per-tunable adds and updates and the live tunables by name."""
        self.adds = adds
        self.updates = updates
        self.live: dict[str, dict[str, str]] = live or {}
        self.deletes: list[Any] = []
        self.locked: list[Any] = []

    @property
    def is_empty(self) -> bool:
        """Return True when there is nothing to add or update."""
        return not self.adds and not self.updates

    def describe_changes(self, type_name: str) -> list[ResourceChange]:
        """List the tunables to add and the fields of the ones to update (#2080)."""
        changes = [
            ResourceChange("add", safe_name(entry.get("tunable"), f"{type_name} #{index}"))
            for index, entry in enumerate(self.adds, start=1)
        ]
        for index, entry in enumerate(self.updates, start=1):
            current = self.live.get(str(entry.get("tunable")), {})
            deltas: list[Delta] = []
            compare(deltas, "value", current.get("value"), entry.get("value"))
            compare(deltas, "descr", current.get("descr"), entry.get("descr"))
            changes.append(
                ResourceChange(
                    "update",
                    safe_name(entry.get("tunable"), f"{type_name} #{index}"),
                    safe_changes(type_name, deltas),
                )
            )
        return changes


class SystemTuningManager(BaseComponentManager):
    """Manager for OPNsense system tunables (per-tunable add/update)."""

    #: Fires one ``core/tunables/reconfigure`` per apply when any tunable
    #: changed (the apply path never reconfigures itself).
    FINALIZATION_HOOK: ClassVar[str] = "tunables_reconfigure"

    def _changes(
        self, env_name: str, resources: list[ResourceConfig], provider_name: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, str]]]:
        enforce_singleton(resources, "system.tuning")
        service = SystemTuningService.from_environment(env_name, provider_name, self.config_dir)
        desired = service.build_desired_tunables(resources[0])
        names = [entry["tunable"] for entry in desired]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise InvalidConfigurationError(
                f"system.tuning lists tunable(s) more than once: {', '.join(duplicates)}"
            )
        live = service.extract_live_tunables(service.get_tunables())
        adds, updates = service.compute_changes(desired, live)
        return adds, updates, live

    def plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        provider_name: str = "opnsense",
    ) -> _TuningDiff:
        """Compute per-tunable adds and updates; live-only tunables are ignored."""
        del add_only
        adds, updates, live = self._changes(env_name, resources, provider_name)
        return _TuningDiff(adds, updates, live)

    def apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        add_only: bool = False,
        provider_name: str = "opnsense",
    ) -> dict[str, Any]:
        """Add and update the tunables named in YAML.

        Reconfigure is not called here; the ``tunables_reconfigure``
        finalization hook fires once when anything changed.
        """
        del auto_approve, add_only
        adds, updates, _live = self._changes(env_name, resources, provider_name)
        service = SystemTuningService.from_environment(env_name, provider_name, self.config_dir)
        outcomes: list[ResourceOutcome] = []
        for entry in adds:
            service.add_tunable(entry)
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_system_tunable.{entry['tunable']}",
                    action="add",
                    resource_name=entry["tunable"],
                )
            )
        for entry in updates:
            service.set_tunable(entry["uuid"], entry)
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_system_tunable.{entry['tunable']}",
                    action="update",
                    resource_name=entry["tunable"],
                )
            )
        return {
            "success": True,
            "resources_created": len(adds),
            "resources_updated": len(updates),
            "resources_deleted": 0,
            "resource_outcomes": outcomes,
        }

    def destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        provider_name: str = "opnsense",
    ) -> dict[str, Any]:
        """No-op: global system singletons are never auto-uninstalled."""
        del env_name, resources, auto_approve, provider_name
        return {
            "success": True,
            "resources_destroyed": 0,
            "resource_outcomes": [],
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

    def migrate(
        self,
        env_name: str,
        *,
        provider_name: str = "opnsense",
    ) -> str:
        """Export current sysctl tuning settings to InfraFoundry YAML."""
        service = SystemTuningService.from_environment(env_name, provider_name, self.config_dir)
        return service.export_to_yaml()
