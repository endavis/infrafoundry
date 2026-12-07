"""Copy the state database into another backend (SQLite to PostgreSQL)."""

from __future__ import annotations

from pathlib import Path

import click
from rich.table import Table
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, NoSuchModuleError

from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.copy_db import (
    CopyReport,
    StateCopyError,
    check_lengths,
    copy_state,
    plan_copy,
    verify_copy,
)
from infrafoundry.core.state.urls import display_url

from ...decorators import with_orchestrator
from ...utils import console
from .state import active_locks

_DRIVER_HINT = (
    "The database driver for '{url}' is not installed. For PostgreSQL install "
    "'infrafoundry[postgres]' and use a 'postgresql+psycopg://' URL."
)


def _same_database(a: URL, b: URL) -> bool:
    """True when both URLs point at the same database (passwords are ignored)."""
    if a.get_backend_name() != b.get_backend_name():
        return False
    if a.get_backend_name() == "sqlite":
        if not a.database or not b.database or ":memory:" in (a.database, b.database):
            return False
        return Path(a.database).resolve() == Path(b.database).resolve()
    return (
        a.host == b.host
        and (a.port or 0) == (b.port or 0)
        and a.database == b.database
        and a.query == b.query
    )


def _open_target(target_url: URL) -> StateManager:
    try:
        return StateManager(target_url.render_as_string(hide_password=False))
    except (NoSuchModuleError, ModuleNotFoundError) as exc:
        raise click.ClickException(_DRIVER_HINT.format(url=display_url(target_url))) from exc


def _print_report(report: CopyReport) -> None:
    table = Table(title="State tables")
    table.add_column("Table", style="cyan")
    table.add_column("Source rows", justify="right")
    table.add_column("Target rows", justify="right")
    for entry in report.tables:
        table.add_row(entry.name, str(entry.source_rows), str(entry.target_rows))
    table.add_row("total", str(report.source_total), str(report.target_total), style="bold")
    console.print(table)
    if report.skipped_tables:
        console.warning(
            "Source tables unknown to this version are not copied: "
            + ", ".join(report.skipped_tables)
        )
    for entry in report.tables:
        if entry.source_rows and entry.skipped_columns:
            console.warning(
                f"{entry.name}: the source has no column(s) {', '.join(entry.skipped_columns)}; "
                "the target defaults apply."
            )


@click.command("copy-db")
@click.option(
    "--to",
    "target",
    required=True,
    envvar="INFRAFOUNDRY_STATE_COPY_TO",
    help=(
        "Connection URL of the target database, for example "
        "postgresql+psycopg://user:password@db.example.com:5432/infrafoundry. "
        "Also read from INFRAFOUNDRY_STATE_COPY_TO so the password stays off the command line. "
        "A URL without a password gets it from INFRAFOUNDRY_STATE_PASSWORD_SECRET when set."
    ),
)
@click.option(
    "--dry-run", is_flag=True, help="Show row counts and problems; do not touch the target."
)
@click.option("--force", is_flag=True, help="Empty a non-empty target before copying.")
@click.option("--yes", is_flag=True, help="Skip the confirmation prompt.")
@with_orchestrator("State copy-db failed", require_env=False, load_credentials=False)
def copy_db(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    target: str,
    dry_run: bool,
    force: bool,
    yes: bool,
) -> None:
    """Copy the state database into another backend, then verify the copy.

    Copies every table, with its ids, in one transaction: the target ends up complete or
    untouched. The current database is only read and stays as it is. The command does not
    switch backends; it prints the variables to set once you are satisfied.
    """
    source = orchestrator.state_manager
    try:
        target_url = make_url(target)
    except ArgumentError as exc:
        raise click.ClickException("--to is not a valid database URL.") from exc

    if _same_database(source.engine.url, target_url):
        raise click.ClickException("The target is the current state database. Nothing to copy.")

    held = active_locks(source)
    if held:
        names = ", ".join(f"'{lock.environment}' by {lock.locked_by}" for lock in held)
        raise click.ClickException(
            f"Deployment lock(s) held: {names}. Wait for them to expire or release them with "
            "'foundry infra unlock' first."
        )

    target_manager = _open_target(target_url)
    try:
        problems = check_lengths(source.engine, target_manager.engine.dialect.name)
        try:
            report = plan_copy(source.engine, target_manager.engine)
        except (NoSuchModuleError, ModuleNotFoundError) as exc:
            raise click.ClickException(_DRIVER_HINT.format(url=display_url(target_url))) from exc
        except Exception as exc:
            raise click.ClickException(
                f"Cannot read the target '{display_url(target_url)}': {type(exc).__name__}"
            ) from exc

        console.info(f"Source: {display_url(source.engine.url)}")
        console.info(f"Target: {display_url(target_url)}")
        _print_report(report)
        for problem in problems:
            console.error(problem)

        if dry_run:
            if report.target_total and not force:
                console.warning("The target is not empty; a real run needs --force.")
            console.info("Dry run: nothing was changed.")
            if problems:
                raise click.ClickException("Values do not fit the target schema.")
            return

        if problems:
            raise click.ClickException("Values do not fit the target schema. Nothing was copied.")
        if report.target_total and not force:
            raise click.ClickException(
                f"The target already holds {report.target_total} row(s). "
                "Use --force to empty it first. Nothing was changed."
            )
        if not yes and not click.confirm(
            f"Copy {report.source_total} row(s) into '{display_url(target_url)}'"
            + (" after emptying it" if report.target_total else "")
            + "?",
            default=False,
        ):
            console.warning("Copy cancelled.")
            return

        try:
            target_manager.initialize()
            result = copy_state(source.engine, target_manager.engine, force=force)
        except StateCopyError as exc:
            raise click.ClickException(str(exc)) from exc
        console.success(f"Copied {sum(t.copied for t in result.tables)} row(s).")

        check = verify_copy(source, target_manager)
        if check.source_audit_failures:
            console.warning(
                f"{len(check.source_audit_failures)} audit entries already failed the integrity "
                "check in the source (for example without a checksum); they are copied as is."
            )
        if not check.ok:
            lines = [
                f"{name}: source {s}, target {t}" for name, (s, t) in check.count_mismatches.items()
            ]
            if check.new_audit_failures:
                lines.append(
                    f"audit entries failing only on the target: {check.new_audit_failures}"
                )
            raise click.ClickException(
                "Verification failed (" + "; ".join(lines) + "). Do not switch to the target."
            )
        console.success("Verified: row counts match and the audit entries check out.")
    finally:
        target_manager.cleanup()

    console.info(
        "The current state database was not changed. To switch, set (use the real password):"
    )
    click.echo(f"export INFRAFOUNDRY_STATE_BACKEND={target_url.get_backend_name()}")
    click.echo(f"export INFRAFOUNDRY_STATE_CONNECTION='{display_url(target_url)}'")
    console.info(
        "To keep the password out of the URL, drop it and set INFRAFOUNDRY_STATE_PASSWORD_SECRET "
        "to '<file in the config repository>#<key>' (for example "
        "secrets/state.yaml#postgres.app_password)."
    )
