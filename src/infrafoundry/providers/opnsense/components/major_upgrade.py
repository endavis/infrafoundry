"""Major release upgrade of an OPNsense firewall (#2107, ADR-0059).

Component layer of ``foundry provider opnsense upgrade``. A major upgrade reinstalls and
reboots the firewall's base system, so it is an operator command, never part of
``infra apply``. This module holds the logic the command drives:

- :func:`upgrade_order` picks the firewalls and puts an HA backup before its primary;
- :func:`check_firewall` reads one firewall and collects every reason to refuse;
- :class:`OPNsenseMajorUpgrader` snapshots, upgrades, waits and verifies one firewall.

A failure raises :class:`MajorUpgradeError` naming the step, the version the box reports
and the snapshot, so the operator knows how to roll back.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from infrafoundry.core.exceptions import APIError, InfraFoundryError
from infrafoundry.core.provider_instances import declared_instances, instance_provider_id
from infrafoundry.core.stage_progress import StageProgress, ignore_progress

from ..endpoint_support import check_resource_types
from ..firewalls import BASE_PROVIDER, ha_backup_name, ha_primary_name
from ..services.snapshots import SnapshotService, snapshot_name
from ..services.system_firmware import SystemFirmwareService, version_series

logger = logging.getLogger(__name__)

DEFAULT_UPGRADE_TIMEOUT = 3600

#: Errors a firewall call can raise while the box reinstalls or reboots.
CALL_ERRORS = (InfraFoundryError, OSError, httpx.HTTPError)


class MajorUpgradeError(InfraFoundryError):
    """A major upgrade failed.

    Attributes:
        step: Where it failed (``snapshot``, ``upgrade`` or ``verify``).
        snapshot: Name of the snapshot taken before the upgrade, if any.
    """

    def __init__(self, step: str, message: str, snapshot: str | None = None) -> None:
        """Initialize the error with the failed step and the snapshot taken so far."""
        super().__init__(message)
        self.step = step
        self.snapshot = snapshot


@dataclass(frozen=True)
class FirewallTarget:
    """One firewall of the run.

    Attributes:
        name: Firewall name (the provider id for a flat configuration).
        provider_id: ``opnsense`` or ``opnsense@<name>``.
        ha_backup: Name of the firewall configured as this one's HA backup, if any.
        ha_primary: Name of the firewall this one is the HA backup of, if any.
    """

    name: str
    provider_id: str
    ha_backup: str | None = None
    ha_primary: str | None = None


@dataclass
class FirewallState:
    """What the read-only check found on one firewall.

    Attributes:
        target: The firewall.
        version: The version it runs now.
        offered: The major release it offers (``""`` if none).
        snapshots_supported: Whether it supports snapshots.
        refusals: Every reason the upgrade must not start.
    """

    target: FirewallTarget
    version: str
    offered: str
    snapshots_supported: bool
    refusals: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class UpgradeResult:
    """The outcome of one successful firewall upgrade.

    Attributes:
        version: The version the firewall runs afterwards.
        snapshot: The snapshot taken first, or ``None`` with ``--no-snapshot``.
        endpoint_errors: Resource types whose endpoints the new release lacks.
        endpoint_warnings: Reasons the endpoint check was skipped or approximate.
    """

    version: str
    snapshot: str | None
    endpoint_errors: list[str] = field(default_factory=list)
    endpoint_warnings: list[str] = field(default_factory=list)


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def upgrade_order(env_config: Any, firewall: str | None = None) -> list[FirewallTarget]:
    """Return the firewalls to upgrade, each HA backup before its primary.

    Args:
        env_config: The environment config (``provider_settings`` carries the firewalls).
        firewall: Limit the run to this firewall name.

    Returns:
        HA pairs first (backup, then primary), then the unpaired firewalls, in
        declaration order. A flat configuration yields one target named ``opnsense``.

    Raises:
        MajorUpgradeError: If ``firewall`` is not declared.
    """
    settings: Mapping[str, Any] | None = getattr(env_config, "provider_settings", None)
    names = declared_instances(BASE_PROVIDER, dict(settings) if settings else None)
    if not names:
        if firewall is not None:
            raise MajorUpgradeError(
                "select", f"--firewall {firewall}: the environment declares a single firewall"
            )
        return [FirewallTarget(name=BASE_PROVIDER, provider_id=BASE_PROVIDER)]
    if firewall is not None and firewall not in names:
        raise MajorUpgradeError(
            "select", f"--firewall {firewall}: not declared (declared: {', '.join(names)})"
        )
    by_name = {
        name: _target(env_config, name, dict(settings) if settings else None) for name in names
    }
    ordered: list[str] = []
    for name in names:
        backup = by_name[name].ha_backup
        if backup is not None and backup in by_name and by_name[backup].ha_primary == name:
            for member in (backup, name):
                if member not in ordered:
                    ordered.append(member)
    ordered.extend(name for name in names if name not in ordered)
    if firewall is not None:
        ordered = [firewall]
    return [by_name[name] for name in ordered]


def _target(env_config: Any, name: str, settings: dict[str, Any] | None) -> FirewallTarget:
    provider_id = instance_provider_id(BASE_PROVIDER, name, settings)
    return FirewallTarget(
        name=name,
        provider_id=provider_id,
        ha_backup=ha_backup_name(env_config, provider_id),
        ha_primary=ha_primary_name(env_config, provider_id),
    )


def ha_refusal(
    target: FirewallTarget,
    run_names: Collection[str],
    series: str,
    backup_series: Callable[[str], str],
) -> str | None:
    """Return why a primary may not upgrade before its backup, else ``None``.

    The rule applies only when the backup is not part of the run (``--firewall`` on the
    primary): a backup in the run is upgraded first. A backup already on ``series`` is fine.

    Args:
        target: The firewall to check.
        run_names: Names of the firewalls in this run.
        series: Target series.
        backup_series: Returns the series the named firewall runs now.
    """
    backup = target.ha_backup
    if backup is None or target.ha_primary is not None or backup in run_names:
        return None
    current = backup_series(backup)
    if current == series:
        return None
    return (
        f"its HA backup {backup} is not in this run and is not on {series} yet "
        f"(it runs {current or 'an unknown series'}); upgrade it first"
    )


def check_firewall(
    service: SystemFirmwareService,
    snapshots: SnapshotService,
    target: FirewallTarget,
    series: str,
    *,
    no_snapshot: bool,
) -> FirewallState:
    """Read one firewall and collect every reason the upgrade must be refused.

    Read-only: it runs a firmware check (which only refreshes the catalogue) and reads the
    cached status and the snapshot support.

    Args:
        service: Firmware service for the firewall.
        snapshots: Snapshot service for the firewall.
        target: The firewall.
        series: Target series.
        no_snapshot: Whether the operator waived the snapshot.

    Returns:
        The firewall's state.
    """
    status = service.check_for_updates()
    version = _text(status.get("product_version")) if isinstance(status, dict) else ""
    if not version:
        version = service.current_version()
    supported = False
    if not no_snapshot:
        try:
            supported = snapshots.supported()
        except APIError as exc:
            logger.debug("opnsense: snapshot support probe failed: %s", exc)
    refusals = service.major_upgrade_refusals(
        status, series, snapshots_supported=supported, no_snapshot=no_snapshot
    )
    offered = _text(status.get("upgrade_major_version")) if isinstance(status, dict) else ""
    return FirewallState(
        target=target,
        version=version,
        offered=offered,
        snapshots_supported=supported,
        refusals=refusals,
    )


class OPNsenseMajorUpgrader:
    """Snapshots, upgrades and verifies one firewall."""

    def __init__(
        self,
        service: SystemFirmwareService,
        snapshots: SnapshotService,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        progress: StageProgress | None = None,
    ) -> None:
        """Initialize the upgrader.

        Args:
            service: Firmware service for the firewall.
            snapshots: Snapshot service for the firewall.
            now: Current time for the snapshot name; replaced in tests.
            progress: Receives one message per stage boundary reached.
        """
        self._service = service
        self._snapshots = snapshots
        self._now = now
        self._progress: StageProgress = progress or ignore_progress

    def upgrade(
        self,
        series: str,
        *,
        resource_types: Collection[str] = (),
        no_snapshot: bool = False,
        timeout: float = DEFAULT_UPGRADE_TIMEOUT,
    ) -> UpgradeResult:
        """Upgrade the firewall to ``series``.

        Steps: snapshot (unless waived), start the upgrade and wait for the series, verify
        the version, then check the endpoints this firewall's resource types need.

        Args:
            series: Target series, e.g. ``"26.7"``.
            resource_types: Resource types configured for this firewall.
            no_snapshot: Skip the snapshot.
            timeout: Seconds for the upgrade job and every reboot together.

        Returns:
            The upgrade's outcome. Endpoint errors are reported in it, not raised.

        Raises:
            MajorUpgradeError: On any failure; ``step`` says where.
        """
        snapshot: str | None = None
        if not no_snapshot:
            name = snapshot_name(series, self._now())
            self._progress(f"Creating snapshot {name} ...")
            try:
                snapshot = self._snapshots.create(name)
            except CALL_ERRORS as exc:
                raise MajorUpgradeError(
                    "snapshot", f"could not create snapshot {name}: {exc}"
                ) from exc
        self._progress(f"Starting the upgrade to {series} ...")
        try:
            self._service.start_major_upgrade()
            self._service.wait_for_series(series, timeout=timeout)
        except CALL_ERRORS as exc:
            raise MajorUpgradeError("upgrade", str(exc), snapshot) from exc
        try:
            version = self._service.current_version()
        except CALL_ERRORS as exc:
            raise MajorUpgradeError(
                "verify", f"could not read the version: {exc}", snapshot
            ) from exc
        if version_series(version) != series:
            raise MajorUpgradeError(
                "verify",
                f"the box reports {version or 'no version'}, not a {series} release",
                snapshot,
            )
        support = check_resource_types(version, resource_types)
        return UpgradeResult(
            version=version,
            snapshot=snapshot,
            endpoint_errors=support.errors,
            endpoint_warnings=support.warnings,
        )
