"""Tests for the health engine (#1755)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from infrafoundry.core.health.engine import (
    HealthEngine,
    available_checks,
    lock_held,
)
from infrafoundry.core.health.store import HealthStore
from infrafoundry.core.health.types import (
    CheckResult,
    HealthContext,
    HealthStatus,
    HealthTarget,
)
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.models import Deployment, DeploymentLock, Resource

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class _Fake:
    def __init__(self, name: str, *, needs_lock: bool = False, crash_on: str | None = None) -> None:
        self.name = name
        self.needs_lock = needs_lock
        self._crash_on = crash_on

    def targets(self, ctx: HealthContext) -> list[HealthTarget]:
        return [HealthTarget("a"), HealthTarget("b")]

    def run(self, ctx: HealthContext, target: HealthTarget) -> CheckResult:
        if target.provider == self._crash_on:
            raise RuntimeError("boom")
        return CheckResult(self.name, target.provider, HealthStatus.OK)


@pytest.fixture
def manager(tmp_path: Path) -> Iterator[StateManager]:
    mgr = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    mgr.initialize()
    yield mgr
    mgr.cleanup()


def _ctx() -> HealthContext:
    return HealthContext("prod", object(), {})


def _engine(manager: StateManager, *checks: _Fake, locked: bool = False) -> HealthEngine:
    return HealthEngine(
        HealthStore(manager.SessionLocal),
        lambda _env: locked,
        checks=list(checks),
        clock=lambda: NOW,
        run_id=lambda: "run-1",
    )


def test_connectivity_is_registered() -> None:
    assert "connectivity" in available_checks()


def test_runs_all_checks_with_one_run_id(manager: StateManager) -> None:
    outcome = _engine(manager, _Fake("one"), _Fake("two")).run(_ctx())

    assert {(r.check_name, r.provider) for r in outcome.results} == {
        ("one", "a"),
        ("one", "b"),
        ("two", "a"),
        ("two", "b"),
    }
    stored = HealthStore(manager.SessionLocal).history("prod")
    assert {s.run_id for s in stored} == {"run-1"}
    assert len(stored) == 4
    assert outcome.failed is False


def test_selection_runs_only_named_checks(manager: StateManager) -> None:
    outcome = _engine(manager, _Fake("one"), _Fake("two")).run(_ctx(), ["two"])

    assert {r.check_name for r in outcome.results} == {"two"}


def test_unknown_check_raises(manager: StateManager) -> None:
    with pytest.raises(ValueError, match="nope"):
        _engine(manager, _Fake("one")).run(_ctx(), ["nope"])


def test_lock_held_skips_checks_that_need_it(manager: StateManager) -> None:
    outcome = _engine(manager, _Fake("locky", needs_lock=True), _Fake("free"), locked=True).run(
        _ctx()
    )

    by_check = {r.check_name: r for r in outcome.results}
    assert by_check["locky"].status == HealthStatus.SKIPPED
    assert "lock" in by_check["locky"].message
    assert by_check["free"].status == HealthStatus.OK
    assert outcome.failed is False


def test_lock_held_ignores_expired_lock(manager: StateManager) -> None:
    with manager.SessionLocal() as session:
        session.add(
            DeploymentLock(
                environment="prod",
                locked_by="someone@host:1",
                acquired_at=NOW - timedelta(hours=2),
                expires_at=NOW - timedelta(hours=1),
            )
        )
        session.commit()

    assert lock_held(manager.locks, "prod", NOW) is False
    assert lock_held(manager.locks, "prod", NOW - timedelta(minutes=90)) is True
    assert lock_held(manager.locks, "other", NOW) is False


def test_engine_writes_nothing_but_results(manager: StateManager) -> None:
    _engine(manager, _Fake("one", needs_lock=True)).run(_ctx())

    with manager.SessionLocal() as session:
        assert session.query(DeploymentLock).count() == 0
        assert session.query(Deployment).count() == 0
        assert session.query(Resource).count() == 0


def test_crashing_check_is_isolated(manager: StateManager) -> None:
    outcome = _engine(manager, _Fake("one", crash_on="a")).run(_ctx())

    by_provider = {r.provider: r for r in outcome.results}
    assert by_provider["a"].status == HealthStatus.ERROR
    assert "boom" in by_provider["a"].message
    assert by_provider["b"].status == HealthStatus.OK
    assert outcome.failed is True
