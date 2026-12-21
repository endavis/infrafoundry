"""Tests for ``prune_history``: what goes, what must stay, and that answers do not change."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select

from infrafoundry.core.audit import AuditLogger
from infrafoundry.core.audit.models import AuditEntry
from infrafoundry.core.health.store import HealthStore
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.history_prune import cutoff_for, naive_utc
from infrafoundry.core.state.models import (
    Deployment,
    DeploymentEvent,
    DeploymentStatus,
    HealthCheckResult,
    Resource,
    ResourceDependency,
    ResourceState,
)

NOW = datetime(2030, 1, 1, tzinfo=UTC)
OLD = naive_utc(NOW - timedelta(days=100))
OLDER = naive_utc(NOW - timedelta(days=200))
NEW = naive_utc(NOW - timedelta(days=1))
CUTOFF = cutoff_for(30, NOW)


@pytest.fixture
def mgr(tmp_path: Path) -> StateManager:
    manager = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    manager.initialize()
    return manager


def _deployment(
    mgr: StateManager,
    when: datetime,
    *,
    env: str = "fw-prod",
    command: str = "apply",
    status: DeploymentStatus = DeploymentStatus.COMPLETED,
    rollback: bool = True,
    dry_run: bool = False,
) -> int:
    with mgr.SessionLocal() as s:
        dep = Deployment(
            environment=env,
            command=command,
            status=status,
            started_at=when,
            completed_at=when,
            dry_run=dry_run,
            commit_sha="a" * 40,
            rollback_data={"environment": env, "resources": []} if rollback else None,
        )
        s.add(dep)
        s.commit()
        return dep.id


def _resource(
    mgr: StateManager,
    dep: int,
    name: str,
    state: ResourceState,
    when: datetime,
    env: str = "fw-prod",
) -> int:
    with mgr.SessionLocal() as s:
        row = Resource(
            deployment_id=dep,
            environment=env,
            provider="opnsense",
            resource_type="alias",
            name=name,
            state=state,
            created_at=when,
            updated_at=when,
        )
        s.add(row)
        s.commit()
        return row.id


def _event(
    mgr: StateManager, dep: int, event_type: str, name: str, when: datetime, **extra: Any
) -> int:
    with mgr.SessionLocal() as s:
        ev = DeploymentEvent(
            deployment_id=dep,
            event_type=event_type,
            resource_name=name,
            timestamp=when,
            extra_data={"provider": "opnsense", "kind": "resource", **extra},
        )
        s.add(ev)
        s.commit()
        return ev.id


def _health(mgr: StateManager, when: datetime, status: str, resource: str = "r1") -> int:
    with mgr.SessionLocal() as s:
        row = HealthCheckResult(
            run_id="run",
            environment="fw-prod",
            check_name="connectivity",
            provider="opnsense",
            resource=resource,
            status=status,
            expected=False,
            message="",
            checked_at=when,
        )
        s.add(row)
        s.commit()
        return row.id


def _audit(mgr: StateManager, when: datetime, env: str | None = "fw-prod") -> int:
    logger = AuditLogger(mgr.SessionLocal)
    with mgr.SessionLocal() as s:
        entry = AuditEntry(
            timestamp=when,
            event_type="before_apply",
            user_identifier="tester",
            environment=env,
            action="apply_started",
            status="in_progress",
        )
        entry.checksum = logger._calculate_checksum(entry)
        s.add(entry)
        s.commit()
        return entry.id


def _ids(mgr: StateManager, model: Any) -> set[int]:
    with mgr.SessionLocal() as s:
        return set(s.scalars(select(model.id)))


def _run(mgr: StateManager, **kwargs: Any) -> dict[str, int]:
    kwargs.setdefault("keep_rollback_points", 1)
    kwargs.setdefault("include_audit", True)
    return mgr.prune_history(CUTOFF, kwargs.pop("environment", None), **kwargs)


def test_old_history_is_deleted_and_recent_stays(mgr: StateManager) -> None:
    old_dep = _deployment(mgr, OLDER, command="plan", rollback=False)
    keeper = _deployment(mgr, OLD)
    new_dep = _deployment(mgr, NEW, command="plan", rollback=False)
    old_ev = _event(mgr, old_dep, "note", "x", OLDER)
    new_ev = _event(mgr, new_dep, "note", "x", NEW)
    old_health = _health(mgr, OLDER, "ok")
    _health(mgr, OLD, "ok")
    _health(mgr, NEW, "ok")
    old_audit = _audit(mgr, OLD)
    new_audit = _audit(mgr, NEW)

    counts = _run(mgr)

    assert counts["deployments"] == 1
    assert _ids(mgr, Deployment) == {keeper, new_dep}
    assert old_ev not in _ids(mgr, DeploymentEvent)
    assert new_ev in _ids(mgr, DeploymentEvent)
    assert old_health not in _ids(mgr, HealthCheckResult)
    assert _ids(mgr, AuditEntry) == {new_audit}
    assert old_audit not in _ids(mgr, AuditEntry)


def test_dry_run_changes_nothing_and_reports_counts(mgr: StateManager) -> None:
    dep = _deployment(mgr, OLDER, command="plan", rollback=False)
    _deployment(mgr, OLD)
    _resource(mgr, dep, "a", ResourceState.ACTIVE, OLDER)
    _resource(mgr, dep, "a", ResourceState.ACTIVE, OLD)
    _event(mgr, dep, "note", "x", OLDER)
    _health(mgr, OLDER, "ok")
    _health(mgr, OLD, "ok")
    _audit(mgr, OLD)

    def tables() -> tuple[set[int], ...]:
        return tuple(
            _ids(mgr, m)
            for m in (
                Deployment,
                Resource,
                DeploymentEvent,
                HealthCheckResult,
                AuditEntry,
                ResourceDependency,
            )
        )

    before = tables()
    dry = _run(mgr, dry_run=True)
    assert tables() == before
    assert dry["resources"] == 1
    assert dry["audit_entries"] == 1
    real = _run(mgr)
    assert real == dry
    assert tables() != before


def test_latest_resource_rows_stay_and_answers_are_equal(mgr: StateManager) -> None:
    keep_dep = _deployment(mgr, OLD)
    old_dep = _deployment(mgr, OLDER, command="plan", rollback=False)
    other_dep = _deployment(mgr, OLDER, command="plan", rollback=False)
    a_old = _resource(mgr, old_dep, "a", ResourceState.ACTIVE, OLDER)
    a_new = _resource(mgr, keep_dep, "a", ResourceState.ACTIVE, OLD)
    a_plan = _resource(mgr, keep_dep, "a", ResourceState.PLANNED, OLD)
    b_active = _resource(mgr, other_dep, "b", ResourceState.ACTIVE, OLDER)
    b_deleted = _resource(mgr, keep_dep, "b", ResourceState.DELETED, OLD)
    c_old = _resource(mgr, old_dep, "c", ResourceState.PLANNED, OLDER)
    c_new = _resource(mgr, old_dep, "c", ResourceState.PLANNED, OLD)
    d_active = _resource(mgr, other_dep, "d", ResourceState.ACTIVE, OLDER)
    d_plan = _resource(mgr, other_dep, "d", ResourceState.PLANNED, OLD)

    def answers() -> Any:
        managed = sorted((r.name, r.id) for r in mgr.get_managed_resources("fw-prod", "opnsense"))
        latest: dict[str, tuple[int, str]] = {}
        for r in mgr.get_resources(environment="fw-prod"):  # newest first, like infra deployed
            latest.setdefault(r.name, (r.id, r.state.value))
        by_name = {n: mgr.get_resource_by_name("fw-prod", "opnsense", n).id for n in "abcd"}  # type: ignore[union-attr]
        return managed, latest, by_name, [d.id for d in mgr.get_rollback_points("fw-prod", 1)]

    before = answers()
    _run(mgr)
    assert answers() == before
    remaining = _ids(mgr, Resource)
    assert {a_new, a_plan, b_deleted, c_new, d_plan} <= remaining
    # The newest ACTIVE rows drive the managed set and reconcile, so they stay too.
    assert {b_active, d_active} <= remaining
    assert a_old not in remaining
    assert c_old not in remaining
    # The deployments they point at stayed with them.
    assert {keep_dep, other_dep, old_dep} == _ids(mgr, Deployment)


def test_dependencies_of_kept_resources_stay(mgr: StateManager) -> None:
    dep = _deployment(mgr, OLD)
    old_dep = _deployment(mgr, OLDER, command="plan", rollback=False)
    base_old = _resource(mgr, old_dep, "base", ResourceState.ACTIVE, OLDER)
    base_new = _resource(mgr, dep, "base", ResourceState.ACTIVE, OLD)
    stale_user = _resource(mgr, old_dep, "user", ResourceState.ACTIVE, OLDER)
    user = _resource(mgr, dep, "user", ResourceState.ACTIVE, OLD)
    with mgr.SessionLocal() as s:
        s.add_all(
            [
                ResourceDependency(resource_id=user, depends_on_id=base_old),
                ResourceDependency(resource_id=stale_user, depends_on_id=base_new),
            ]
        )
        s.commit()

    counts = _run(mgr)

    # The row a current resource depends on stays; the dependency of the deleted row goes.
    assert {base_old, base_new, user} <= _ids(mgr, Resource)
    assert stale_user not in _ids(mgr, Resource)
    assert counts["resource_dependencies"] == 1
    with mgr.SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(ResourceDependency)) == 1


def test_pending_on_create_and_reload_obligations_stay(mgr: StateManager) -> None:
    keep = _deployment(mgr, OLD)
    d_pending = _deployment(mgr, OLDER, command="plan", rollback=False)
    d_done = _deployment(mgr, OLDER, command="plan", rollback=False)
    d_reload = _deployment(mgr, OLDER, command="plan", rollback=False)
    _event(mgr, d_done, "on_create_pending", "vm1", OLDER)
    done_row = _event(mgr, d_done, "on_create_done", "vm1", OLDER)
    pending_row = _event(mgr, d_pending, "on_create_pending", "vm2", OLDER)
    _event(mgr, d_reload, "reload_pending", "dhcp", OLDER, kind="reload")
    reload_row = _event(mgr, d_reload, "reload_pending", "dhcp", OLDER, kind="reload")
    pending_before = mgr.get_pending_on_create("fw-prod")
    reloads_before = mgr.get_pending_reloads("fw-prod", "opnsense")
    assert [p.name for p in pending_before] == ["vm2"]
    assert reloads_before == ["dhcp"]

    _run(mgr)

    assert mgr.get_pending_on_create("fw-prod") == pending_before
    assert mgr.get_pending_reloads("fw-prod", "opnsense") == reloads_before
    assert {done_row, pending_row, reload_row} <= _ids(mgr, DeploymentEvent)
    assert {d_pending, d_done, d_reload, keep} <= _ids(mgr, Deployment)
    # The superseded pending row of vm1 is not needed.
    assert len(_ids(mgr, DeploymentEvent)) == 3


def test_locked_and_running_deployments_stay(mgr: StateManager) -> None:
    _deployment(mgr, OLD)
    locked = _deployment(mgr, OLDER, command="plan", rollback=False)
    running = _deployment(
        mgr, OLDER, command="destroy", rollback=False, status=DeploymentStatus.IN_PROGRESS
    )
    gone = _deployment(
        mgr, OLDER, command="destroy", rollback=False, status=DeploymentStatus.FAILED
    )
    _deployment(mgr, OLD, command="destroy", rollback=False, status=DeploymentStatus.FAILED)
    mgr.acquire_lock("fw-prod", 3600, "holder", deployment_id=locked)

    _run(mgr)

    remaining = _ids(mgr, Deployment)
    assert {locked, running} <= remaining
    assert gone not in remaining


def test_rollback_points_and_rollback_list_answer_are_kept(mgr: StateManager) -> None:
    points = [_deployment(mgr, OLDER + timedelta(days=i)) for i in range(5)]
    no_data = _deployment(mgr, OLDER, rollback=False)
    failed = _deployment(mgr, OLDER, status=DeploymentStatus.FAILED)
    before = [d.id for d in mgr.get_rollback_points("fw-prod", 2)]

    _run(mgr, keep_rollback_points=2)

    assert [d.id for d in mgr.get_rollback_points("fw-prod", 2)] == before
    assert set(before) == {points[4], points[3]}
    remaining = _ids(mgr, Deployment)
    assert points[0] not in remaining
    assert no_data not in remaining
    assert failed not in remaining
    assert mgr.get_deployment_by_id(points[0]) is None


def test_latest_health_result_per_target_stays(mgr: StateManager) -> None:
    _deployment(mgr, OLD)
    _health(mgr, OLDER, "ok")
    last_real = _health(mgr, OLD, "failed")
    skipped_after = _health(mgr, OLD + timedelta(days=1), "skipped")
    other_only = _health(mgr, OLDER, "ok", resource="r2")
    store = HealthStore(mgr.SessionLocal)
    latest_before = store.latest("fw-prod")
    known_before = store.last_known("fw-prod")
    runs_before = store.last_run_times("fw-prod")

    counts = _run(mgr)

    assert counts["health_check_results"] == 1
    assert {last_real, skipped_after, other_only} == _ids(mgr, HealthCheckResult)
    assert store.latest("fw-prod") == latest_before
    assert store.last_known("fw-prod") == known_before
    assert store.last_run_times("fw-prod") == runs_before


def test_audit_verification_still_passes_for_what_is_kept(mgr: StateManager) -> None:
    _deployment(mgr, OLD)
    old = _audit(mgr, OLD)
    kept = [_audit(mgr, NEW), _audit(mgr, NEW, env=None)]
    logger = AuditLogger(mgr.SessionLocal)
    assert logger.verify_all() == []

    _run(mgr)

    assert _ids(mgr, AuditEntry) == set(kept)
    assert old not in _ids(mgr, AuditEntry)
    assert logger.verify_all() == []
    assert all(logger.verify_integrity(i) for i in kept)


def test_audit_trail_is_kept_unless_asked(mgr: StateManager) -> None:
    _deployment(mgr, OLD)
    _audit(mgr, OLDER)
    counts = mgr.prune_history(CUTOFF)
    assert counts["audit_entries"] == 0
    assert len(_ids(mgr, AuditEntry)) == 1


def test_environment_scope_leaves_other_environments_alone(mgr: StateManager) -> None:
    _deployment(mgr, OLD, env="fw-test")
    stale_test = _deployment(mgr, OLDER, env="fw-test", command="plan", rollback=False)
    _deployment(mgr, OLD, env="fw-test", command="plan", rollback=False)
    _deployment(mgr, OLD)
    stale_prod = _deployment(mgr, OLDER, command="plan", rollback=False)
    _deployment(mgr, OLD, command="plan", rollback=False)
    _audit(mgr, OLDER, env="fw-test")
    _audit(mgr, OLDER, env="fw-prod")

    _run(mgr, environment="fw-test")

    remaining = _ids(mgr, Deployment)
    assert stale_test not in remaining
    assert stale_prod in remaining
    with mgr.SessionLocal() as s:
        assert list(s.scalars(select(AuditEntry.environment))) == ["fw-prod"]


def test_deployment_used_by_another_environments_resource_stays(mgr: StateManager) -> None:
    _deployment(mgr, OLD)
    shared = _deployment(mgr, OLDER, command="plan", rollback=False)
    _resource(mgr, shared, "x", ResourceState.ACTIVE, OLD, env="fw-test")
    _run(mgr, environment="fw-prod")
    assert shared in _ids(mgr, Deployment)


def test_large_deletes_are_batched(mgr: StateManager) -> None:
    dep = _deployment(mgr, OLD)
    with mgr.SessionLocal() as s:
        s.add_all(
            DeploymentEvent(deployment_id=dep, event_type="note", timestamp=OLDER)
            for _ in range(1500)
        )
        s.commit()
    counts = _run(mgr)
    assert counts["deployment_events"] == 1500
    assert _ids(mgr, DeploymentEvent) == set()


def test_failure_rolls_everything_back(mgr: StateManager, monkeypatch: pytest.MonkeyPatch) -> None:
    dep = _deployment(mgr, OLD)
    old_dep = _deployment(mgr, OLDER, command="plan", rollback=False)
    _event(mgr, old_dep, "note", "x", OLDER)
    _resource(mgr, dep, "a", ResourceState.ACTIVE, OLDER)
    _resource(mgr, dep, "a", ResourceState.ACTIVE, OLD)
    before = (_ids(mgr, Deployment), _ids(mgr, DeploymentEvent), _ids(mgr, Resource))

    from infrafoundry.core.state import history_prune

    calls = {"n": 0}

    def _fail_on_resources(values: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 3:  # events and dependencies went, resources fail
            raise RuntimeError("disk full")
        yield from [values]

    monkeypatch.setattr(history_prune, "_chunks", _fail_on_resources)

    with pytest.raises(RuntimeError):
        _run(mgr)
    assert (_ids(mgr, Deployment), _ids(mgr, DeploymentEvent), _ids(mgr, Resource)) == before


def test_timestamps_with_timezone_compare_as_utc() -> None:
    aware = datetime(2030, 1, 1, 12, tzinfo=UTC)
    assert naive_utc(aware) == datetime(2030, 1, 1, 12)
    assert cutoff_for(1, aware) == datetime(2029, 12, 31, 12)


def test_a_dependency_of_another_environment_stays(mgr: StateManager) -> None:
    """An environment-scoped prune keeps a row that another environment depends on."""
    dep = _deployment(mgr, OLDER)
    needed = _resource(mgr, dep, "shared", ResourceState.ACTIVE, OLDER)
    stale = _resource(mgr, dep, "shared", ResourceState.ACTIVE, OLDER)
    _resource(mgr, dep, "shared", ResourceState.ACTIVE, OLD)
    other = _deployment(mgr, OLD, env="fw-test")
    user = _resource(mgr, other, "user", ResourceState.ACTIVE, OLD, env="fw-test")
    with mgr.SessionLocal() as s:
        s.add(ResourceDependency(resource_id=user, depends_on_id=needed))
        s.commit()

    counts = _run(mgr, environment="fw-prod")

    assert counts["resource_dependencies"] == 0
    assert needed in _ids(mgr, Resource)
    assert stale not in _ids(mgr, Resource)
