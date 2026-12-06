"""Copy the whole state database from one backend to another (#1762).

The copy walks ``Base.metadata.sorted_tables`` (foreign-key order) with SQLAlchemy Core,
reads the source in id order in batches and inserts the rows with their ids. It writes the
target in ONE transaction, so the target ends up either complete or untouched. The source is
only read. Nothing here switches the backend: the caller prints the variables to set.
"""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import Connection, Engine, String, func, inspect, select

# Importing the audit models registers ``audit_entries`` in ``Base.metadata``.
import infrafoundry.core.audit.models  # noqa: F401  # registers audit_entries in Base.metadata
from infrafoundry.core.audit.logger import AuditLogger
from infrafoundry.core.exceptions import StateError
from infrafoundry.core.state.models import Base

if TYPE_CHECKING:
    from sqlalchemy import Table

    from infrafoundry.core.state.state_manager import StateManager

DEFAULT_BATCH_SIZE = 1000


class StateCopyError(StateError):
    """Copying the state database failed; the target was left unchanged."""


@dataclass
class TableCopy:
    """Row counts and columns of one table in a copy."""

    name: str
    source_rows: int = 0
    target_rows: int = 0
    copied: int = 0
    columns: list[str] = field(default_factory=list)
    skipped_columns: list[str] = field(default_factory=list)


@dataclass
class CopyReport:
    """Per-table result (or plan) of a state database copy."""

    tables: list[TableCopy] = field(default_factory=list)
    skipped_tables: list[str] = field(default_factory=list)

    @property
    def source_total(self) -> int:
        """Total rows in the source tables the models know."""
        return sum(t.source_rows for t in self.tables)

    @property
    def target_total(self) -> int:
        """Total rows already in the target tables."""
        return sum(t.target_rows for t in self.tables)


@dataclass
class VerifyResult:
    """Outcome of comparing a copy against its source."""

    count_mismatches: dict[str, tuple[int, int]] = field(default_factory=dict)
    new_audit_failures: list[int] = field(default_factory=list)
    source_audit_failures: list[int] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when counts match and no audit entry fails only on the target."""
        return not self.count_mismatches and not self.new_audit_failures


def _sqlite_file_missing(engine: Engine) -> bool:
    """True for a file-backed SQLite engine whose file does not exist yet.

    Inspecting such an engine would create an empty file, so callers skip it.
    """
    if engine.dialect.name != "sqlite":
        return False
    database = engine.url.database
    if not database or database == ":memory:":
        return False
    return not Path(database).exists()


def _existing_tables(engine: Engine) -> set[str]:
    if _sqlite_file_missing(engine):
        return set()
    return set(inspect(engine).get_table_names())


def _columns(engine: Engine, table_name: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table_name)}


def _count(conn: Connection, table: Table) -> int:
    return int(conn.execute(select(func.count()).select_from(table)).scalar_one())


def plan_copy(source_engine: Engine, target_engine: Engine) -> CopyReport:
    """Count the rows of every state table in the source and the target.

    Writes nothing and, for a SQLite target whose file does not exist, does not create it.

    Args:
        source_engine: Engine of the database to copy from.
        target_engine: Engine of the database to copy to.

    Returns:
        A report listing, per model table in foreign-key order, the source and target row
        counts and the shared columns. ``skipped_tables`` names source tables the models do
        not know.
    """
    source_tables = _existing_tables(source_engine)
    target_tables = _existing_tables(target_engine)
    report = CopyReport()
    # A SQLite target without a file is never connected to: connecting would create it.
    with source_engine.connect() as src, ExitStack() as stack:
        tgt = stack.enter_context(target_engine.connect()) if target_tables else None
        for table in Base.metadata.sorted_tables:
            entry = TableCopy(name=table.name)
            if table.name in source_tables:
                source_cols = _columns(source_engine, table.name)
                model_cols = [c.name for c in table.columns]
                entry.columns = [c for c in model_cols if c in source_cols]
                entry.skipped_columns = [c for c in model_cols if c not in source_cols]
                entry.source_rows = _count(src, table)
            else:
                entry.skipped_columns = [c.name for c in table.columns]
            if tgt is not None and table.name in target_tables:
                entry.target_rows = _count(tgt, table)
            report.tables.append(entry)
    known = {t.name for t in Base.metadata.sorted_tables}
    report.skipped_tables = sorted(source_tables - known)
    return report


def check_lengths(source_engine: Engine, target_dialect: str) -> list[str]:
    """Find source values too long for the target's ``String(n)`` columns.

    SQLite does not enforce ``String(n)``; PostgreSQL does. For a SQLite target there is
    nothing to check.

    Args:
        source_engine: Engine of the database to copy from.
        target_dialect: Dialect name of the target (``sqlite``, ``postgresql``, ...).

    Returns:
        One message per table column that holds an over-long value (empty when none).
    """
    if target_dialect == "sqlite":
        return []
    source_tables = _existing_tables(source_engine)
    problems: list[str] = []
    with source_engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in source_tables:
                continue
            present = _columns(source_engine, table.name)
            for column in table.columns:
                length = getattr(column.type, "length", None)
                if not isinstance(column.type, String) or not length or column.name not in present:
                    continue
                too_long = conn.execute(
                    select(func.count()).select_from(table).where(func.length(column) > length)
                ).scalar_one()
                if too_long:
                    problems.append(
                        f"{table.name}.{column.name}: {too_long} value(s) longer than {length} "
                        "characters"
                    )
    return problems


def reset_sequences(conn: Connection) -> list[str]:
    """Move PostgreSQL id sequences past the copied ids.

    Rows are inserted with explicit ids, which leaves a serial sequence at its start, so the
    next normal insert would collide. Does nothing on other dialects.

    Args:
        conn: Open connection to the target (inside the copy transaction).

    Returns:
        Names of the tables whose sequence was reset.
    """
    if conn.dialect.name != "postgresql":
        return []
    reset: list[str] = []
    for table in Base.metadata.sorted_tables:
        if "id" not in table.c or not table.c.id.primary_key:
            continue
        # Built from constructs, the table name a bound parameter: no SQL text from strings.
        top = func.max(table.c.id)
        conn.execute(
            select(
                func.setval(
                    func.pg_get_serial_sequence(table.name, "id"),
                    func.coalesce(top, 1),
                    top.is_not(None),
                )
            ).select_from(table)
        )
        reset.append(table.name)
    return reset


def _wrap(table_name: str, exc: Exception) -> StateCopyError:
    # ``orig`` is the driver error; the SQLAlchemy wrapper's text would carry row values.
    detail = getattr(exc, "orig", None) or exc
    return StateCopyError(
        f"Copying table '{table_name}' failed ({type(detail).__name__}: {detail}). "
        "The target was left unchanged."
    )


def copy_state(
    source_engine: Engine,
    target_engine: Engine,
    *,
    force: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> CopyReport:
    """Copy every state table from ``source_engine`` into ``target_engine``.

    The target schema must already exist (``StateManager(target).initialize()``). The whole
    copy runs in one target transaction: any error rolls everything back. Only columns
    present in both databases are copied, so an older source file works.

    Args:
        source_engine: Engine of the database to copy from; only read.
        target_engine: Engine of the initialised database to copy to.
        force: Empty a non-empty target first (inside the same transaction).
        batch_size: Rows read and inserted per round trip.

    Returns:
        The per-table report with ``copied`` and ``target_rows`` (rows now in the target).

    Raises:
        StateCopyError: Target not initialised or not empty (without ``force``), values too
            long for the target, or any error while copying.
    """
    problems = check_lengths(source_engine, target_engine.dialect.name)
    if problems:
        raise StateCopyError(
            "Values do not fit the target schema: " + "; ".join(problems) + ". Nothing was copied."
        )

    target_tables = _existing_tables(target_engine)
    missing = [t.name for t in Base.metadata.sorted_tables if t.name not in target_tables]
    if missing:
        raise StateCopyError(
            f"The target has no table(s) {', '.join(missing)}; initialise it first. "
            "Nothing was copied."
        )

    report = plan_copy(source_engine, target_engine)
    if report.target_total and not force:
        raise StateCopyError(
            f"The target already holds {report.target_total} row(s). Use --force to empty it "
            "first. Nothing was changed."
        )

    current = "(target)"
    try:
        with source_engine.connect() as src, target_engine.begin() as tgt:
            if report.target_total:
                for table in reversed(Base.metadata.sorted_tables):
                    current = table.name
                    tgt.execute(table.delete())
            for table, entry in zip(Base.metadata.sorted_tables, report.tables, strict=True):
                current = table.name
                if not entry.columns or not entry.source_rows:
                    entry.target_rows = 0
                    continue
                columns = [table.c[name] for name in entry.columns]
                order = list(table.primary_key.columns)
                stmt = select(*columns).order_by(*order)
                result = src.execution_options(stream_results=True).execute(stmt)
                for batch in result.partitions(batch_size):
                    tgt.execute(table.insert(), [dict(row._mapping) for row in batch])
                    entry.copied += len(batch)
            current = "(sequences)"
            reset_sequences(tgt)
            for table, entry in zip(Base.metadata.sorted_tables, report.tables, strict=True):
                entry.target_rows = _count(tgt, table)
    except StateCopyError:
        raise
    except Exception as exc:
        raise _wrap(current, exc) from exc
    return report


def _audit_failures(manager: StateManager) -> list[int]:
    if "audit_entries" not in _existing_tables(manager.engine):
        return []
    return AuditLogger(manager.SessionLocal).verify_all()


def verify_copy(source: StateManager, target: StateManager) -> VerifyResult:
    """Compare a finished copy against its source.

    Row counts must match per table. Audit entries are re-checked with
    ``AuditLogger.verify_all`` on both sides: ids failing only on the target are mismatches;
    ids that already failed on the source (for example without a checksum) are reported
    separately and are not blockers.

    Args:
        source: State manager of the source database.
        target: State manager of the target database.

    Returns:
        The verification result.
    """
    result = VerifyResult()
    source_tables = _existing_tables(source.engine)
    with source.engine.connect() as src, target.engine.connect() as tgt:
        for table in Base.metadata.sorted_tables:
            source_rows = _count(src, table) if table.name in source_tables else 0
            target_rows = _count(tgt, table)
            if source_rows != target_rows:
                result.count_mismatches[table.name] = (source_rows, target_rows)
    source_failed = _audit_failures(source)
    target_failed = _audit_failures(target)
    result.source_audit_failures = source_failed
    result.new_audit_failures = sorted(set(target_failed) - set(source_failed))
    return result
