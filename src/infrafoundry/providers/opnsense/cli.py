"""``foundry provider opnsense upgrade``: upgrade OPNsense firewalls to a new major release.

ADR-0059. The command holds the environment lock for its whole run and checks every
firewall read-only first. Nothing is written before the confirmation. It then upgrades one
firewall at a time (an HA backup before its primary), snapshotting first, and stops at the
first failure. A major upgrade is rolled back by activating the snapshot and rebooting.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click
from rich.console import Console
from rich.table import Table

from infrafoundry.cli.decorators import with_orchestrator
from infrafoundry.cli.progress import stage_printer
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_instances import instance_provider_id

from .components.major_upgrade import (
    CALL_ERRORS,
    DEFAULT_UPGRADE_TIMEOUT,
    FirewallState,
    FirewallTarget,
    MajorUpgradeError,
    OPNsenseMajorUpgrader,
    UpgradeResult,
    check_firewall,
    ha_refusal,
    upgrade_order,
)
from .firewalls import BASE_PROVIDER
from .services.snapshots import SnapshotService
from .services.system_firmware import SystemFirmwareService, version_series

if TYPE_CHECKING:
    from infrafoundry.core.orchestrator import Orchestrator

_SERIES_RE = re.compile(r"^\d+\.\d+$")


def _build_services(
    config_dir: Path, env: str, provider_id: str
) -> tuple[SystemFirmwareService, SnapshotService]:
    client = SystemFirmwareService.client_from_environment(env, provider_id, config_dir)
    return SystemFirmwareService(client), SnapshotService(client)


@dataclass(frozen=True)
class _UpgradeDeps:
    """The seams tests replace: how a firewall's services and the upgrader are built."""

    services: Callable[[Path, str, str], tuple[Any, Any]] = _build_services
    upgrader: Callable[..., OPNsenseMajorUpgrader] = OPNsenseMajorUpgrader


_DEPS = _UpgradeDeps()


def _print_table(states: list[FirewallState], series: str) -> None:
    table = Table(title=f"OPNsense major upgrade to {series}")
    for column in ("Firewall", "Version", "Offered", "Snapshots", "Result"):
        table.add_column(column)
    for state in states:
        table.add_row(
            state.target.name,
            state.version or "-",
            state.offered or "-",
            "yes" if state.snapshots_supported else "no",
            "refused" if state.refusals else "ready",
        )
    Console().print(table)


def _failure_message(
    target: FirewallTarget,
    error: MajorUpgradeError,
    version: str,
    untouched: list[str],
) -> str:
    lines = [
        f"OPNsense major upgrade of {target.name} failed at step '{error.step}': {error}",
        f"The firewall now reports: {version}.",
    ]
    if error.snapshot:
        lines.append(
            f"Snapshot {error.snapshot} was taken first. To roll back, activate that snapshot "
            "(System > Snapshots) and reboot."
        )
    else:
        lines.append("No snapshot was taken, so there is no snapshot to roll back to.")
    lines.append("Firewalls not touched: " + (", ".join(untouched) if untouched else "none") + ".")
    return "\n".join(lines)


def _current_version(service: Any) -> str:
    try:
        version = service.current_version()
    except CALL_ERRORS:
        return "unknown (the version could not be read)"
    return str(version) or "unknown"


@click.group()
def opnsense() -> None:
    """OPNsense provider commands."""


@opnsense.command(name="upgrade")
@click.option("--env", "-e", required=True, help="Environment name")
@click.option("--series", required=True, help="Target release series, for example 26.7")
@click.option("--firewall", default=None, help="Upgrade only this firewall")
@click.option("--dry-run", is_flag=True, help="Check and report only; change nothing")
@click.option("--no-snapshot", is_flag=True, help="Upgrade without taking a snapshot first")
@click.option(
    "--timeout",
    type=int,
    default=DEFAULT_UPGRADE_TIMEOUT,
    show_default=True,
    help="Seconds the upgrade of one firewall may take, reboots included",
)
@click.option(
    "--lock-timeout",
    type=int,
    default=0,
    show_default=True,
    help="Seconds to wait for the environment lock (0 fails fast)",
)
@click.option("--yes", "-y", is_flag=True, help="Do not ask before upgrading")
@with_orchestrator("OPNsense major upgrade failed")
def upgrade(
    ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    series: str,
    firewall: str | None,
    dry_run: bool,
    no_snapshot: bool,
    timeout: int,
    lock_timeout: int,
    yes: bool,
) -> None:
    """Upgrade the environment's OPNsense firewalls to a new major release.

    Checks every firewall read-only, asks once (unless --yes), then upgrades them one at a
    time: an HA backup before its primary. A snapshot is taken first. Each firewall reboots
    and its traffic is interrupted; run this from a path that does not cross the firewall.
    """
    if not _SERIES_RE.match(series):
        raise click.ClickException(f"--series must look like 26.7, got '{series}'")
    say = stage_printer()
    config_dir = orchestrator.config_manager.base_dir
    env_config = orchestrator.config_manager.load_environment(env)
    try:
        targets = upgrade_order(env_config, firewall)
    except MajorUpgradeError as exc:
        raise click.ClickException(str(exc)) from exc
    resources = orchestrator.config_manager.get_all_resources_all_providers(env)

    with orchestrator.environment_lock(env, timeout=lock_timeout):
        states = _check_all(config_dir, env, env_config, targets, series, no_snapshot)
        _print_table(states, series)
        refused = [s for s in states if s.refusals]
        for state in refused:
            for reason in state.refusals:
                click.echo(f"{state.target.name}: {reason}")
        if refused:
            raise click.ClickException(
                "refused: "
                + ", ".join(s.target.name for s in refused)
                + ("" if dry_run else "; nothing was changed")
            )
        if dry_run:
            click.echo("Dry run: nothing was changed.")
            return
        names = ", ".join(t.name for t in targets)
        question = (
            f"Upgrade {names} to {series}? Each firewall reinstalls its base system and "
            "reboots, and its traffic is interrupted."
        )
        if not yes and not click.confirm(question, default=False):
            click.echo("Aborted; nothing was changed.")
            return
        done = _upgrade_all(config_dir, env, targets, series, resources, say, no_snapshot, timeout)
    for target in done:
        say(f"Next: foundry infra plan --env {env} -P {target.provider_id}")


def _check_all(
    config_dir: Path,
    env: str,
    env_config: Any,
    targets: list[FirewallTarget],
    series: str,
    no_snapshot: bool,
) -> list[FirewallState]:
    run_names = {t.name for t in targets}
    states: list[FirewallState] = []
    for target in targets:
        service, snapshots = _DEPS.services(config_dir, env, target.provider_id)
        try:
            state = check_firewall(service, snapshots, target, series, no_snapshot=no_snapshot)
            guard = ha_refusal(
                target,
                run_names,
                series,
                lambda backup: _backup_series(config_dir, env, env_config, backup),
            )
        except CALL_ERRORS as exc:
            raise click.ClickException(f"the check of {target.name} failed: {exc}") from exc
        if guard is not None:
            state.refusals.append(guard)
        states.append(state)
    return states


def _backup_series(config_dir: Path, env: str, env_config: Any, backup: str) -> str:
    """Read the series the HA backup firewall named ``backup`` runs now."""
    provider_id = instance_provider_id(
        BASE_PROVIDER, backup, getattr(env_config, "provider_settings", None)
    )
    service, _ = _DEPS.services(config_dir, env, provider_id)
    return version_series(str(service.current_version()))


def _upgrade_all(
    config_dir: Path,
    env: str,
    targets: list[FirewallTarget],
    series: str,
    resources: list[ResourceConfig],
    say: Callable[[str], None],
    no_snapshot: bool,
    timeout: int,
) -> list[FirewallTarget]:
    done: list[FirewallTarget] = []
    for index, target in enumerate(targets):
        untouched = [t.name for t in targets[index + 1 :]]
        service, snapshots = _DEPS.services(config_dir, env, target.provider_id)
        types = sorted({r.type for r in resources if r.provider == target.provider_id})
        say(f"{target.name}: upgrading to {series} ...")
        upgrader = _DEPS.upgrader(service, snapshots, progress=say)
        try:
            result: UpgradeResult = upgrader.upgrade(
                series, resource_types=types, no_snapshot=no_snapshot, timeout=timeout
            )
        except MajorUpgradeError as exc:
            raise click.ClickException(
                _failure_message(target, exc, _current_version(service), untouched)
            ) from exc
        say(f"{target.name} now runs OPNsense {result.version}.")
        for warning in result.endpoint_warnings:
            say(f"{target.name}: warning: {warning}")
        if result.endpoint_errors:
            raise click.ClickException(
                f"the upgrade of {target.name} succeeded, but its resources no longer match "
                "the new release:\n"
                + "\n".join(result.endpoint_errors)
                + "\nFirewalls not touched: "
                + (", ".join(untouched) if untouched else "none")
                + "."
            )
        done.append(target)
    return done
