"""Tests for the health result store and its schema upgrade path (#1755)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from infrafoundry.core.health.store import HealthStore
from infrafoundry.core.health.types import CheckResult, HealthStatus
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.models import Base, Deployment, HealthCheckResult

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def manager(tmp_path: Path) -> Iterator[StateManager]:
    mgr = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    mgr.initialize()
    yield mgr
    mgr.cleanup()


def _res(provider: str, status: HealthStatus, message: str = "") -> CheckResult:
    return CheckResult("connectivity", provider, status, message)


def test_latest_returns_newest_per_target(manager: StateManager) -> None:
    store = HealthStore(manager.SessionLocal)
    store.record(
        "r1", "prod", [_res("fw-prod", HealthStatus.OFFLINE), _res("vm-01", HealthStatus.OK)], T0
    )
    store.record("r2", "prod", [_res("fw-prod", HealthStatus.OK)], T0 + timedelta(minutes=1))

    latest = {r.provider: r for r in store.latest("prod")}

    assert latest["fw-prod"].status == "ok"
    assert latest["fw-prod"].run_id == "r2"
    assert latest["vm-01"].run_id == "r1"
    assert len(latest) == 2


def test_history_is_newest_first_and_limited(manager: StateManager) -> None:
    store = HealthStore(manager.SessionLocal)
    for i in range(4):
        store.record(f"r{i}", "prod", [_res("fw-prod", HealthStatus.OK)], T0 + timedelta(minutes=i))

    history = store.history("prod", 3)

    assert [r.run_id for r in history] == ["r3", "r2", "r1"]


def test_environments_are_isolated(manager: StateManager) -> None:
    store = HealthStore(manager.SessionLocal)
    store.record("r1", "prod", [_res("fw-prod", HealthStatus.OK)], T0)
    store.record("r2", "test", [_res("fw-test", HealthStatus.ERROR)], T0)

    assert [r.provider for r in store.latest("prod")] == ["fw-prod"]
    assert [r.provider for r in store.history("test")] == ["fw-test"]


def test_datetimes_are_utc_aware_and_dict_is_iso(manager: StateManager) -> None:
    store = HealthStore(manager.SessionLocal)
    store.record("r1", "prod", [_res("fw-prod", HealthStatus.OK, "reachable")], T0)

    stored = store.latest("prod")[0]

    assert stored.checked_at.tzinfo is not None
    assert stored.to_dict()["checked_at"] == T0.isoformat()
    assert stored.to_dict()["check"] == "connectivity"
    assert stored.to_dict()["message"] == "reachable"


def test_expected_failure_is_not_a_stored_failure(manager: StateManager) -> None:
    store = HealthStore(manager.SessionLocal)
    store.record(
        "r1",
        "prod",
        [CheckResult("connectivity", "openwrt@office", HealthStatus.OFFLINE, expected=True)],
        T0,
    )

    assert store.latest("prod")[0].is_failure is False


def test_initialize_adds_the_table_to_an_existing_database(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = create_engine(url)
    Deployment.__table__.create(engine)  # type: ignore[attr-defined]
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO deployments (environment, command, status, started_at, dry_run) "
                "VALUES ('prod', 'apply', 'COMPLETED', '2026-01-01 00:00:00', 0)"
            )
        )
    engine.dispose()
    assert "health_check_results" not in inspect(create_engine(url)).get_table_names()

    mgr = StateManager(url)
    mgr.initialize()
    try:
        names = inspect(mgr.engine).get_table_names()
        with mgr.engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) FROM deployments")).scalar()
        assert "health_check_results" in names
        assert count == 1
        index_names = {i["name"] for i in inspect(mgr.engine).get_indexes("health_check_results")}
        assert "ix_health_results_target_time" in index_names
    finally:
        mgr.cleanup()


def test_ddl_compiles_for_postgresql() -> None:
    table = Base.metadata.tables[HealthCheckResult.__tablename__]
    dialect = postgresql.dialect()

    ddl = str(CreateTable(table).compile(dialect=dialect))
    index_ddl = [str(CreateIndex(i).compile(dialect=dialect)) for i in table.indexes]

    assert "health_check_results" in ddl
    assert len(index_ddl) == 3


def test_last_known_skips_a_newer_skipped_row(manager: StateManager) -> None:
    store = HealthStore(manager.SessionLocal)
    store.record("r1", "prod", [_res("fw-prod", HealthStatus.OK)], T0)
    store.record("r2", "prod", [_res("fw-prod", HealthStatus.SKIPPED)], T0 + timedelta(minutes=1))
    store.record("r3", "test", [_res("fw-prod", HealthStatus.OFFLINE)], T0 + timedelta(minutes=2))

    known = store.last_known("prod")

    assert list(known) == [("connectivity", "fw-prod", None)]
    assert known[("connectivity", "fw-prod", None)].run_id == "r1"
    assert store.last_known("empty") == {}


def test_last_run_times_is_newest_per_check_in_utc(manager: StateManager) -> None:
    store = HealthStore(manager.SessionLocal)
    store.record("r1", "prod", [_res("fw-prod", HealthStatus.OK)], T0)
    store.record("r2", "prod", [_res("fw-prod", HealthStatus.SKIPPED)], T0 + timedelta(minutes=5))
    store.record("r3", "test", [_res("fw-test", HealthStatus.OK)], T0 + timedelta(hours=1))

    times = store.last_run_times("prod")

    assert times == {"connectivity": T0 + timedelta(minutes=5)}
    assert times["connectivity"].tzinfo is not None
