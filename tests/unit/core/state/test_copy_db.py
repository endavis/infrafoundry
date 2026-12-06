"""Tests for copying the state database between backends (SQLite to SQLite stand-ins)."""

from __future__ import annotations

import hashlib
import itertools
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine, event, select, text

from infrafoundry.core.audit import AuditLogger
from infrafoundry.core.audit.models import AuditStatus
from infrafoundry.core.events import EventType
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.copy_db import (
    StateCopyError,
    check_lengths,
    copy_state,
    plan_copy,
    reset_sequences,
    verify_copy,
)
from infrafoundry.core.state.models import (
    Base,
    Deployment,
    DeploymentEvent,
    DeploymentLock,
    DeploymentStatus,
    Resource,
    ResourceDependency,
    ResourceState,
)


def _make(path: Path) -> StateManager:
    mgr = StateManager(f"sqlite:///{path}")

    @event.listens_for(mgr.engine, "connect")
    def _fk_on(dbapi_conn, _record) -> None:  # type: ignore[no-untyped-def]
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    mgr.initialize()
    return mgr


@pytest.fixture
def source(tmp_path: Path) -> Iterator[StateManager]:
    mgr = _make(tmp_path / "source.db")
    _seed(mgr, resources=3)
    yield mgr
    mgr.cleanup()


@pytest.fixture
def target(tmp_path: Path) -> Iterator[StateManager]:
    mgr = _make(tmp_path / "target.db")
    yield mgr
    mgr.cleanup()


def _seed(mgr: StateManager, *, resources: int) -> None:
    with mgr.SessionLocal() as s:
        dep = Deployment(
            environment="dev",
            command="apply",
            status=DeploymentStatus.COMPLETED,
            rollback_data={"environment": "dev", "resources": [1, 2]},
        )
        s.add(dep)
        s.flush()
        s.add(DeploymentEvent(deployment_id=dep.id, event_type="x"))
        s.add(
            DeploymentLock(
                environment="dev",
                locked_by="me",
                expires_at=datetime.now(UTC) - timedelta(hours=1),
                deployment_id=dep.id,
            )
        )
        rows = [
            Resource(
                deployment_id=dep.id,
                environment="dev",
                provider="p",
                resource_type="vm",
                name=f"vm-{i}",
                state=ResourceState.ACTIVE,
            )
            for i in range(resources)
        ]
        s.add_all(rows)
        s.flush()
        for a, b in itertools.pairwise(rows):
            s.add(ResourceDependency(resource_id=a.id, depends_on_id=b.id))
        s.commit()
    audit = AuditLogger(mgr.SessionLocal)
    for i in range(3):
        audit.log(
            event_type=EventType.BEFORE_APPLY,
            action=f"apply_started_{i}",
            status=AuditStatus.SUCCESS,
            environment="dev",
            changes_summary={"n": i},
        )


def _dump(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    out: dict[str, list[tuple[object, ...]]] = {}
    with engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            rows = conn.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[table.name] = [tuple(r) for r in rows]
    return out


def test_copy_preserves_every_row_and_reports_counts(
    source: StateManager, target: StateManager
) -> None:
    report = copy_state(source.engine, target.engine)

    assert _dump(target.engine) == _dump(source.engine)
    by_name = {t.name: t for t in report.tables}
    assert by_name["resources"].copied == by_name["resources"].target_rows == 3
    assert by_name["audit_entries"].copied == 3
    assert by_name["resource_dependencies"].source_rows == 2
    assert report.source_total == report.target_total > 0


def test_verify_copy_ok_and_audit_entries_verify_on_target(
    source: StateManager, target: StateManager
) -> None:
    copy_state(source.engine, target.engine)

    result = verify_copy(source, target)

    assert result.ok
    assert AuditLogger(target.SessionLocal).verify_all() == []


def test_entry_failing_on_source_is_a_warning_not_a_mismatch(
    source: StateManager, target: StateManager
) -> None:
    with source.engine.begin() as conn:
        conn.execute(text("UPDATE audit_entries SET checksum = NULL WHERE id = 1"))
    copy_state(source.engine, target.engine)

    result = verify_copy(source, target)

    assert result.ok
    assert result.source_audit_failures == [1]


def test_tampered_target_entry_is_a_mismatch(source: StateManager, target: StateManager) -> None:
    copy_state(source.engine, target.engine)
    with target.engine.begin() as conn:
        conn.execute(text("UPDATE audit_entries SET message = 'changed' WHERE id = 2"))

    result = verify_copy(source, target)

    assert not result.ok
    assert result.new_audit_failures == [2]


def test_count_mismatch_is_reported(source: StateManager, target: StateManager) -> None:
    copy_state(source.engine, target.engine)
    with target.engine.begin() as conn:
        conn.execute(text("DELETE FROM resource_dependencies"))

    assert verify_copy(source, target).count_mismatches == {"resource_dependencies": (2, 0)}


def test_non_empty_target_refused_without_force_and_left_unchanged(
    source: StateManager, target: StateManager
) -> None:
    _seed(target, resources=1)
    before = _dump(target.engine)

    with pytest.raises(StateCopyError, match="--force"):
        copy_state(source.engine, target.engine)

    assert _dump(target.engine) == before


def test_force_empties_target_then_copies(source: StateManager, target: StateManager) -> None:
    _seed(target, resources=1)

    copy_state(source.engine, target.engine, force=True)

    assert _dump(target.engine) == _dump(source.engine)


def test_source_is_never_modified(
    tmp_path: Path, source: StateManager, target: StateManager
) -> None:
    path = tmp_path / "source.db"
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    copy_state(source.engine, target.engine)
    verify_copy(source, target)

    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_failure_partway_rolls_back_everything(source: StateManager, target: StateManager) -> None:
    @event.listens_for(target.engine, "before_cursor_execute")
    def _boom(conn, cursor, statement, parameters, context, executemany) -> None:  # type: ignore[no-untyped-def]
        if statement.startswith("INSERT INTO resources"):
            raise RuntimeError("insert refused")

    with pytest.raises(StateCopyError, match="resources"):
        copy_state(source.engine, target.engine)

    assert all(not rows for rows in _dump(target.engine).values())


def test_batches_cover_all_rows(tmp_path: Path, target: StateManager) -> None:
    src = _make(tmp_path / "batch.db")
    _seed(src, resources=5)

    report = copy_state(src.engine, target.engine, batch_size=2)

    assert {t.name: t.copied for t in report.tables}["resources"] == 5
    assert _dump(target.engine) == _dump(src.engine)
    src.cleanup()


def test_source_missing_a_column_copies_the_shared_columns(
    tmp_path: Path, target: StateManager
) -> None:
    src = _make(tmp_path / "old.db")
    _seed(src, resources=2)
    with src.engine.begin() as conn:
        conn.execute(text("ALTER TABLE resource_dependencies DROP COLUMN dependency_type"))

    report = copy_state(src.engine, target.engine)

    entry = {t.name: t for t in report.tables}["resource_dependencies"]
    assert entry.skipped_columns == ["dependency_type"]
    assert entry.copied == 1
    with target.engine.connect() as conn:
        assert conn.execute(text("SELECT dependency_type FROM resource_dependencies")).all() == [
            (None,)
        ]
    src.cleanup()


def test_unknown_source_table_is_reported_as_skipped(
    source: StateManager, target: StateManager
) -> None:
    with source.engine.begin() as conn:
        conn.execute(text("CREATE TABLE legacy_things (id INTEGER PRIMARY KEY)"))

    assert plan_copy(source.engine, target.engine).skipped_tables == ["legacy_things"]


def test_plan_copy_does_not_create_a_missing_sqlite_target(
    tmp_path: Path, source: StateManager
) -> None:
    from sqlalchemy import create_engine

    path = tmp_path / "never.db"
    engine = create_engine(f"sqlite:///{path}")

    report = plan_copy(source.engine, engine)

    assert report.target_total == 0
    assert not path.exists()


def test_uninitialised_target_is_refused(tmp_path: Path, source: StateManager) -> None:
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite:///{tmp_path / 'bare.db'}")

    with pytest.raises(StateCopyError, match="initialise"):
        copy_state(source.engine, engine)


def test_reset_sequences_does_nothing_on_sqlite(source: StateManager) -> None:
    with source.engine.connect() as conn:
        assert reset_sequences(conn) == []


def test_reset_sequences_issues_setval_per_table_with_an_id() -> None:
    conn = MagicMock()
    conn.dialect.name = "postgresql"

    reset = reset_sequences(conn)

    expected = [t.name for t in Base.metadata.sorted_tables if "id" in t.c]
    assert reset == expected
    assert conn.execute.call_count == len(expected)
    sql = str(conn.execute.call_args_list[0].args[0])
    assert "setval(pg_get_serial_sequence(" in sql


def test_check_lengths_flags_long_values_for_postgresql_only(source: StateManager) -> None:
    with source.engine.begin() as conn:
        conn.execute(text("UPDATE resources SET environment = :e WHERE id = 1"), {"e": "x" * 101})

    problems = check_lengths(source.engine, "postgresql")

    assert any(p.startswith("resources.environment: 1 value") for p in problems)
    assert check_lengths(source.engine, "sqlite") == []


def test_long_value_blocks_copy_to_postgresql_dialect(source: StateManager) -> None:
    with source.engine.begin() as conn:
        conn.execute(text("UPDATE resources SET environment = :e WHERE id = 1"), {"e": "x" * 101})
    fake_target = MagicMock()
    fake_target.dialect.name = "postgresql"

    with pytest.raises(StateCopyError, match=r"resources\.environment"):
        copy_state(source.engine, fake_target)


def test_verify_all_lists_failing_ids(source: StateManager) -> None:
    audit = AuditLogger(source.SessionLocal)
    assert audit.verify_all() == []
    with source.engine.begin() as conn:
        conn.execute(text("UPDATE audit_entries SET message = 'x' WHERE id = 3"))
    assert audit.verify_all() == [3]
