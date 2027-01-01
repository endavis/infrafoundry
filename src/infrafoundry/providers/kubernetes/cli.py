"""``foundry provider kubernetes restore`` and ``backup``: restic backups of a workload's volume.

ADR-0045. Both commands hold the environment lock for their whole run. Snapshots are listed
by a short read-only Job; ``--dry-run`` stops after that and changes nothing else. ``backup``
(#1986) runs the backup CronJob once and prints the id of the snapshot it made.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import click
from rich.console import Console
from rich.table import Table

from infrafoundry.cli.decorators import with_orchestrator
from infrafoundry.cli.progress import stage_printer
from infrafoundry.core.config.host_key_scope import HostKeyScope, host_key_scope
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_instances import (
    declared_instances,
    instance_provider_id,
    split_provider_id,
)

from .restore.client import KubeOps, connect
from .restore.restorer import ResticRestorer
from .restore.snapshots import Snapshot, check_snapshot_path, select_snapshot
from .restore.spec import RestoreError, RestoreSpec, RestoreSpecError, restore_spec

if TYPE_CHECKING:
    from infrafoundry.core.orchestrator import Orchestrator

BASE = "kubernetes"


@dataclass(frozen=True)
class _RestoreDeps:
    """The seams tests replace: how clients and restorers are built."""

    connect: Callable[[EnvironmentConfig, str], KubeOps] = connect
    restorer: Callable[..., ResticRestorer] = ResticRestorer


_DEPS = _RestoreDeps()


def _find_backup(
    orchestrator: Orchestrator, env: str, backup: str, cluster: str | None
) -> tuple[ResourceConfig, list[ResourceConfig], EnvironmentConfig]:
    """Resolve ``--backup`` (and ``--cluster``) to the cronjob resource."""
    manager = orchestrator.config_manager
    env_config = manager.load_environment(env)
    resources = manager.get_all_resources_all_providers(env)
    wanted: str | None = None
    if cluster is not None:
        if cluster not in declared_instances(BASE, env_config.provider_settings):
            raise click.UsageError(f"Unknown cluster '{cluster}' in environment '{env}'")
        wanted = instance_provider_id(BASE, cluster, env_config.provider_settings)
    found = [
        r
        for r in resources
        if r.type == "cronjobs"
        and r.name == backup
        and split_provider_id(r.provider)[0] == BASE
        and (wanted is None or r.provider == wanted)
    ]
    if not found:
        raise click.UsageError(f"No kubernetes cronjobs resource '{backup}' in environment '{env}'")
    if len(found) > 1:
        clusters = ", ".join(sorted(r.provider for r in found))
        raise click.UsageError(f"'{backup}' exists on several clusters ({clusters}); use --cluster")
    return found[0], resources, env_config


def _print_snapshots(chosen: Snapshot, others: list[Snapshot], spec: RestoreSpec) -> None:
    table = Table(title=f"Restic snapshots for {spec.backup}")
    for column in ("ID", "Time", "Host", "Tags", "Size", "Selected"):
        table.add_column(column)
    for snap in others:
        size = f"{snap.size} bytes" if snap.size is not None else "unknown"
        table.add_row(
            snap.short_id,
            snap.time,
            snap.hostname,
            ",".join(snap.tags) or "-",
            size,
            "yes" if snap.id == chosen.id else "",
        )
    Console().print(table)


def _load_spec(
    orchestrator: Orchestrator, env: str, backup: str, cluster: str | None
) -> tuple[ResourceConfig, RestoreSpec, EnvironmentConfig]:
    """Resolve the backup and read its ``restore:`` block."""
    resource, resources, env_config = _find_backup(orchestrator, env, backup, cluster)
    try:
        spec = restore_spec(resource, resources)
    except RestoreSpecError as exc:
        raise click.ClickException("Invalid restore settings:\n" + "\n".join(exc.errors)) from exc
    return resource, spec, env_config


def _failure(error: RestoreError, action: str = "Restore") -> click.ClickException:
    lines = [f"{action} failed at step '{error.step}': {error.reason}"]
    lines.append(f"State left: {error.state or 'nothing was changed'}.")
    if error.log_tail:
        lines.append("Last log lines:\n" + error.log_tail)
    return click.ClickException("\n".join(lines))


@click.group()
def kubernetes() -> None:
    """Kubernetes provider commands."""


@kubernetes.command(name="restore")
@click.option("--env", "-e", required=True, help="Environment name")
@click.option("--backup", required=True, help="Name of the backup cronjobs resource")
@click.option("--cluster", default=None, help="Cluster name, when the backup is on several")
@click.option(
    "--snapshot", default="latest", show_default=True, help="Snapshot id (or prefix), or 'latest'"
)
@click.option("--dry-run", is_flag=True, help="List the snapshots and stop; change nothing")
@click.option("--yes", "-y", is_flag=True, help="Do not ask before restoring")
@click.option(
    "--lock-timeout",
    type=int,
    default=0,
    show_default=True,
    help="Seconds to wait for the environment lock (0 fails fast)",
)
@with_orchestrator("Kubernetes restore failed")
def restore(
    ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    backup: str,
    cluster: str | None,
    snapshot: str,
    dry_run: bool,
    yes: bool,
    lock_timeout: int,
) -> None:
    """Restore a restic snapshot into the workload's volume.

    Reads the restore: block of the backup cronjob. Stops the backup CronJob and the
    workload, DELETES the contents of the target directory, restores the snapshot and
    starts both again. A failure leaves them stopped and says so.
    """
    with host_key_scope(HostKeyScope(providers=frozenset({BASE}))):
        resource, spec, env_config = _load_spec(orchestrator, env, backup, cluster)
        say = stage_printer()
        with orchestrator.environment_lock(env, timeout=lock_timeout):
            try:
                kube = _DEPS.connect(env_config, resource.provider)
            except InfraFoundryError as exc:
                raise click.ClickException(f"Cannot reach the cluster: {exc}") from exc
            try:
                restorer: Any = _DEPS.restorer(kube, spec, progress=say)
                try:
                    restorer.check_references(restoring=True)
                    snapshots = restorer.list_snapshots()
                    chosen = select_snapshot(snapshots, snapshot)
                    check_snapshot_path(chosen, spec.snapshot_path)
                except RestoreError as exc:
                    raise _failure(exc) from exc
                _print_snapshots(chosen, snapshots, spec)
                if dry_run:
                    click.echo(f"Dry run: would restore {chosen.short_id}; nothing was changed.")
                    return
                question = (
                    f"Restore snapshot {chosen.short_id} into claim {spec.claim}? "
                    f"The contents of {spec.target} are DELETED first, and "
                    f"{spec.workload_kind} {spec.workload_name} is stopped meanwhile."
                )
                if not yes and not click.confirm(question, default=False):
                    click.echo("Aborted; nothing was changed.")
                    return
                try:
                    outcome = restorer.restore(chosen)
                except RestoreError as exc:
                    raise _failure(exc) from exc
            finally:
                kube.close()
        if outcome.replicas > 0:
            say(f"Restored snapshot {chosen.short_id}; {spec.workload_name} is running again.")
        else:
            say(
                f"Restored snapshot {chosen.short_id}; {spec.workload_name} was left at 0 replicas."
            )


@kubernetes.command(name="backup")
@click.option("--env", "-e", required=True, help="Environment name")
@click.option("--backup", required=True, help="Name of the backup cronjobs resource")
@click.option("--cluster", default=None, help="Cluster name, when the backup is on several")
@click.option("--dry-run", is_flag=True, help="List the snapshots and stop; change nothing")
@click.option("--yes", "-y", is_flag=True, help="Do not ask before running the backup")
@click.option(
    "--lock-timeout",
    type=int,
    default=0,
    show_default=True,
    help="Seconds to wait for the environment lock (0 fails fast)",
)
@with_orchestrator("Kubernetes backup failed")
def backup_now(
    ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    backup: str,
    cluster: str | None,
    dry_run: bool,
    yes: bool,
    lock_timeout: int,
) -> None:
    """Run a backup CronJob once and print the id of the new snapshot.

    Reads the restore: block of the backup cronjob, creates a Job from the CronJob's job
    template, waits for it and reports the snapshot it made. The workload is not stopped.
    """
    with host_key_scope(HostKeyScope(providers=frozenset({BASE}))):
        resource, spec, env_config = _load_spec(orchestrator, env, backup, cluster)
        say = stage_printer()
        with orchestrator.environment_lock(env, timeout=lock_timeout):
            try:
                kube = _DEPS.connect(env_config, resource.provider)
            except InfraFoundryError as exc:
                raise click.ClickException(f"Cannot reach the cluster: {exc}") from exc
            try:
                restorer: Any = _DEPS.restorer(kube, spec, progress=say)
                try:
                    restorer.check_references(restoring=False)
                    snapshots: list[Snapshot] = restorer.list_snapshots()
                except RestoreError as exc:
                    raise _failure(exc, "Backup") from exc
                if snapshots:
                    newest = snapshots[-1]
                    click.echo(f"newest: {newest.short_id} ({newest.time})")
                else:
                    click.echo("no snapshot yet")
                if dry_run:
                    click.echo(
                        f"Dry run: would run a backup Job from CronJob {spec.backup}; "
                        "nothing was changed."
                    )
                    return
                question = f"Run backup {spec.backup} now in namespace {spec.namespace}?"
                if not yes and not click.confirm(question, default=False):
                    click.echo("Aborted; nothing was changed.")
                    return
                try:
                    snap: Snapshot = restorer.run_backup(snapshots)
                except RestoreError as exc:
                    raise _failure(exc, "Backup") from exc
            finally:
                kube.close()
        say(f"Backup finished: new snapshot {snap.short_id}.")
        click.echo(f"Snapshot id: {snap.id}")
