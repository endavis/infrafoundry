"""Delete old history from the state database, keeping what is still in use."""

from __future__ import annotations

from pathlib import Path

import click
from rich.table import Table

from infrafoundry.core.audit.models import AuditStatus
from infrafoundry.core.events.types import EventType
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.state.history_prune import DEFAULT_KEEP_ROLLBACK_POINTS, cutoff_for
from infrafoundry.core.state.lock_context import build_lock_holder_id, environments_lock

from ...decorators import with_orchestrator
from ...utils import console
from .state import active_lock_holder, active_locks, backup_state_db, copy_state_db, sqlite_db_path

_LOCK_TTL = 600


@click.command("prune-history")
@click.option("--env", "-e", default=None, help="Limit the prune to one environment.")
@click.option(
    "--keep-days",
    type=click.IntRange(min=0),
    required=True,
    help="Keep history newer than this many days.",
)
@click.option(
    "--keep-rollback-points",
    type=click.IntRange(min=0),
    default=DEFAULT_KEEP_ROLLBACK_POINTS,
    show_default=True,
    help="Newest rollback points of each environment that are always kept.",
)
@click.option(
    "--include-audit",
    is_flag=True,
    help="Also delete audit entries older than --keep-days. Without it the audit trail is kept.",
)
@click.option("--dry-run", is_flag=True, help="Show the row counts without deleting anything.")
@click.option("--yes", "--auto-approve", "yes", is_flag=True, help="Skip the confirmation prompt.")
@click.option(
    "--no-backup",
    is_flag=True,
    help="Do not back up the state database first (required for non-SQLite backends).",
)
@click.option(
    "--backup-dir",
    type=click.Path(file_okay=False, dir_okay=True, writable=True),
    default=None,
    help=(
        "Directory for the pre-prune backup. Defaults to a 'backups' directory "
        "next to the state database. Existing backups are never overwritten."
    ),
)
@click.option(
    "--vacuum",
    is_flag=True,
    help="Run VACUUM afterwards (SQLite only) so the file shrinks; needs free disk space.",
)
@with_orchestrator("State prune-history failed", require_env=False, load_credentials=False)
def prune_history(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str | None,
    keep_days: int,
    keep_rollback_points: int,
    include_audit: bool,
    dry_run: bool,
    yes: bool,
    no_backup: bool,
    backup_dir: str | None,
    vacuum: bool,
) -> None:
    """Delete history older than --keep-days that nothing reads any more.

    Never deleted: the newest row of each resource and what current resources refer to,
    pending on_create and reload obligations, deployments that hold a lock or still run,
    the newest rollback points, and the newest health result of each target. The audit
    trail is kept unless --include-audit is given; `state audit verify` then stays valid
    for the entries that remain.
    A backup is taken first. Holds the lock of every affected environment while it writes,
    and refuses to run while another run holds one.
    """
    state_manager = orchestrator.state_manager
    scope = f"environment '{env}'" if env else "all environments"

    db_path = sqlite_db_path(orchestrator)
    if vacuum and db_path is None:
        raise click.ClickException("--vacuum works on a SQLite state database only.")
    if not dry_run and not no_backup and db_path is None:
        raise click.ClickException(
            "The state backend is not SQLite, so no file backup can be taken. "
            "Back it up with pg_dump, then re-run with --no-backup."
        )

    if env:
        holder = active_lock_holder(orchestrator, env)
        if holder is not None:
            raise click.ClickException(
                f"Environment '{env}' is locked by {holder[0]} (expires {holder[1]}). "
                f"Use 'foundry infra unlock --env {env}' first."
            )
    else:
        held = active_locks(state_manager)
        if held:
            names = ", ".join(sorted(lock.environment for lock in held))
            raise click.ClickException(
                f"Environment(s) locked: {names}. Wait for them or use 'foundry infra unlock'."
            )

    cutoff = cutoff_for(keep_days)
    counts = state_manager.prune_history(
        cutoff,
        env,
        keep_rollback_points=keep_rollback_points,
        include_audit=include_audit,
        dry_run=True,
    )
    total = sum(counts.values())
    if total == 0:
        console.info(f"Nothing to prune: no history older than {keep_days} day(s) in {scope}.")
        return

    table = Table(title=f"Old history in {scope} (older than {keep_days} day(s))")
    table.add_column("Table", style="cyan")
    table.add_column("Rows", justify="right")
    for name, count in counts.items():
        table.add_row(name, str(count))
    table.add_row("total", str(total), style="bold")
    console.print(table)
    if not include_audit:
        console.info("The audit trail (audit_entries) is kept whole.")

    if dry_run:
        console.info("Dry run: nothing was deleted.")
        return

    if not yes and not click.confirm(f"Delete {total} history row(s) in {scope}?", default=False):
        console.warning("Prune cancelled.")
        return

    backup_path: Path | None = None
    # Hold the locks from the backup to the delete: the early check above only answers
    # before the prompt. An environment first deployed after this list was read has no
    # rows older than the cutoff.
    with environments_lock(
        state_manager,
        [env] if env else state_manager.list_environments(),
        ttl=_LOCK_TTL,
        locked_by=build_lock_holder_id(),
        event_manager=orchestrator.event_manager,
    ):
        if not no_backup and db_path is not None:
            backup_path = backup_state_db(
                db_path, backup_dir, copier=copy_state_db, unchanged="deleted"
            )
        deleted = state_manager.prune_history(
            cutoff, env, keep_rollback_points=keep_rollback_points, include_audit=include_audit
        )
    console.success(f"Deleted {sum(deleted.values())} history row(s) in {scope}.")
    if vacuum:
        state_manager.vacuum()
        console.success("State database vacuumed.")
    elif db_path is not None:
        console.info("The file keeps its size until a VACUUM; re-run with --vacuum to shrink it.")

    orchestrator.audit_logger.log(
        event_type=EventType.STATE_HISTORY_PRUNED,
        action="state_history_pruned",
        status=AuditStatus.SUCCESS,
        environment=env,
        command="state prune-history",
        message=f"Pruned {sum(deleted.values())} history rows in {scope}",
        changes_summary=dict(deleted),
        request_metadata={
            "backup_path": str(backup_path) if backup_path else None,
            "keep_days": keep_days,
            "keep_rollback_points": keep_rollback_points,
            "include_audit": include_audit,
            "backend": state_manager.engine.url.drivername,
        },
    )
