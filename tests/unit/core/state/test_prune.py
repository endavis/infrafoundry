"""Tests for ``StateManager.prune_environment`` against a real temporary SQLite DB."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import event, func, select

from infrafoundry.core.exceptions import StateError
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.models import (
    Deployment,
    DeploymentEvent,
    DeploymentLock,
    DeploymentStatus,
    HealthCheckResult,
    Resource,
    ResourceDependency,
    ResourceState,
)

TABLES = {
    "resource_dependencies": ResourceDependency,
    "deployment_events": DeploymentEvent,
    "resources": Resource,
    "deployment_locks": DeploymentLock,
    "deployments": Deployment,
    "health_check_results": HealthCheckResult,
}


@pytest.fixture
def manager(tmp_path: Path) -> Iterator[StateManager]:
    """A StateManager on its own SQLite file with foreign keys enforced."""
    mgr = StateManager(f"sqlite:///{tmp_path / 'state.db'}")

    @event.listens_for(mgr.engine, "connect")
    def _fk_on(dbapi_conn, _record) -> None:  # type: ignore[no-untyped-def]
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    mgr.initialize()
    yield mgr
    mgr.cleanup()


def _seed(mgr: StateManager, env: str, *, resources: int = 2) -> list[int]:
    """Add 1 deployment, its event and lock, and ``resources`` chained resources."""
    with mgr.SessionLocal() as s:
        dep = Deployment(environment=env, command="apply", status=DeploymentStatus.COMPLETED)
        s.add(dep)
        s.flush()
        s.add(DeploymentEvent(deployment_id=dep.id, event_type="x"))
        s.add(
            DeploymentLock(
                environment=env,
                locked_by="me",
                expires_at=datetime.now(UTC) - timedelta(hours=1),
                deployment_id=dep.id,
            )
        )
        rows = [
            Resource(
                deployment_id=dep.id,
                environment=env,
                provider="p",
                resource_type="vm",
                name=f"{env}-{i}",
                state=ResourceState.ACTIVE,
            )
            for i in range(resources)
        ]
        s.add_all(rows)
        s.flush()
        for a, b in itertools.pairwise(rows):
            s.add(ResourceDependency(resource_id=a.id, depends_on_id=b.id))
        s.commit()
        return [r.id for r in rows]


def _counts(mgr: StateManager) -> dict[str, int]:
    with mgr.SessionLocal() as s:
        return {
            n: s.execute(select(func.count()).select_from(m)).scalar_one()
            for n, m in TABLES.items()
        }


def test_prunes_only_target_environment(manager: StateManager) -> None:
    _seed(manager, "stale", resources=3)
    _seed(manager, "keep", resources=2)

    result = manager.prune_environment("stale")

    assert result == {
        "resource_dependencies": 2,
        "deployment_events": 1,
        "resources": 3,
        "deployment_locks": 1,
        "deployments": 1,
        "health_check_results": 0,
    }
    assert manager.list_environments() == ["keep"]
    assert _counts(manager) == {
        "resource_dependencies": 1,
        "deployment_events": 1,
        "resources": 2,
        "deployment_locks": 1,
        "deployments": 1,
        "health_check_results": 0,
    }


def test_dry_run_deletes_nothing(manager: StateManager) -> None:
    _seed(manager, "stale")
    before = _counts(manager)

    result = manager.prune_environment("stale", dry_run=True)

    assert result["resources"] == 2
    assert _counts(manager) == before


def test_unknown_environment_returns_zeros(manager: StateManager) -> None:
    _seed(manager, "keep")

    result = manager.prune_environment("ghost")

    assert set(result) == set(TABLES)
    assert not any(result.values())


def test_audit_entries_are_kept(manager: StateManager) -> None:
    from infrafoundry.core.audit import AuditLogger
    from infrafoundry.core.audit.models import AuditStatus
    from infrafoundry.core.events.types import EventType

    _seed(manager, "stale")
    logger = AuditLogger(session_factory=manager.SessionLocal)
    logger.log(EventType.AFTER_APPLY, "apply_completed", AuditStatus.SUCCESS, environment="stale")

    manager.prune_environment("stale")

    assert len(logger.query(env="stale")) == 1


def test_midway_failure_rolls_back_earlier_deletes(manager: StateManager) -> None:
    """The last delete fails after earlier ones ran; nothing may be committed."""
    _seed(manager, "stale")
    before = _counts(manager)
    from infrafoundry.core.state import prune as prune_mod

    real_delete = prune_mod.delete
    calls = {"n": 0}

    def flaky(table: object) -> object:
        calls["n"] += 1
        if calls["n"] == 5:
            raise RuntimeError("boom")
        return real_delete(table)  # type: ignore[arg-type]

    with patch.object(prune_mod, "delete", flaky), pytest.raises(RuntimeError):
        manager.prune_environment("stale")

    assert calls["n"] == 5
    assert _counts(manager) == before


def test_cross_environment_reference_raises_and_deletes_nothing(manager: StateManager) -> None:
    _seed(manager, "stale")
    with manager.SessionLocal() as s:
        dep_id = s.execute(
            select(Deployment.id).where(Deployment.environment == "stale")
        ).scalar_one()
        s.add(
            Resource(
                deployment_id=dep_id,
                environment="other",
                provider="p",
                resource_type="vm",
                name="x",
                state=ResourceState.ACTIVE,
            )
        )
        s.commit()
    before = _counts(manager)

    with pytest.raises(
        StateError, match=r"reference its deployments: other \(1\)\. Prune those environments"
    ):
        manager.prune_environment("stale")

    assert _counts(manager) == before


# --- prune_providers / list_provider_resources -------------------------------------------


def _seed_providers(mgr: StateManager, env: str, providers: list[str]) -> None:
    """One deployment, plus per provider a resource, a stamped event and a dependency."""
    with mgr.SessionLocal() as s:
        dep = Deployment(environment=env, command="apply", status=DeploymentStatus.COMPLETED)
        s.add(dep)
        s.flush()
        s.add(DeploymentEvent(deployment_id=dep.id, event_type="plain"))
        s.add(
            DeploymentLock(
                environment=env,
                locked_by="me",
                expires_at=datetime.now(UTC) - timedelta(hours=1),
                deployment_id=dep.id,
            )
        )
        rows = []
        for provider in providers:
            s.add(
                DeploymentEvent(
                    deployment_id=dep.id, event_type="x", extra_data={"provider": provider}
                )
            )
            rows.append(
                Resource(
                    deployment_id=dep.id,
                    environment=env,
                    provider=provider,
                    resource_type="vm",
                    name=f"{provider}-vm",
                    state=ResourceState.ACTIVE,
                )
            )
        s.add_all(rows)
        s.flush()
        for a, b in itertools.pairwise(rows):
            s.add(ResourceDependency(resource_id=a.id, depends_on_id=b.id))
        s.commit()


def _provider_names(mgr: StateManager, env: str) -> list[str]:
    with mgr.SessionLocal() as s:
        return sorted(
            s.execute(select(Resource.provider).where(Resource.environment == env)).scalars()
        )


def test_prune_providers_dry_run_deletes_nothing(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["fw", "dns"])
    before = _counts(manager)

    result = manager.prune_providers("dev", ["fw"], dry_run=True)

    assert result == {
        "resource_dependencies": 1,
        "deployment_events": 1,
        "resources": 1,
        "health_check_results": 0,
    }
    assert _counts(manager) == before


def test_prune_providers_deletes_only_that_provider(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["fw", "dns", "dhcp"])

    result = manager.prune_providers("dev", ["fw"])

    assert result == {
        "resource_dependencies": 1,
        "deployment_events": 1,
        "resources": 1,
        "health_check_results": 0,
    }
    assert _provider_names(manager, "dev") == ["dhcp", "dns"]
    counts = _counts(manager)
    assert counts["resource_dependencies"] == 1
    # the plain event and the other providers' events remain
    assert counts["deployment_events"] == 3
    # deployments and locks are never pruned
    assert counts["deployments"] == 1
    assert counts["deployment_locks"] == 1


def test_prune_providers_leaves_other_environments(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["fw", "dns"])
    _seed_providers(manager, "prod", ["fw", "dns"])

    manager.prune_providers("dev", ["fw"])

    assert _provider_names(manager, "dev") == ["dns"]
    assert _provider_names(manager, "prod") == ["dns", "fw"]
    with manager.SessionLocal() as s:
        prod_events = s.execute(
            select(func.count())
            .select_from(DeploymentEvent)
            .join(Deployment, Deployment.id == DeploymentEvent.deployment_id)
            .where(Deployment.environment == "prod")
        ).scalar_one()
    assert prod_events == 3


def test_prune_providers_instance_id_matches_only_itself(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["opnsense", "opnsense@fw-b"])

    manager.prune_providers("dev", ["opnsense@fw-b"])
    assert _provider_names(manager, "dev") == ["opnsense"]

    _seed_providers(manager, "other", ["opnsense", "opnsense@fw-b"])
    manager.prune_providers("other", ["opnsense"])
    assert _provider_names(manager, "other") == ["opnsense@fw-b"]


def test_prune_providers_multiple(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["fw", "dns", "dhcp"])

    result = manager.prune_providers("dev", ["fw", "dns"])

    assert result["resources"] == 2
    assert result["deployment_events"] == 2
    assert result["resource_dependencies"] == 2
    assert _provider_names(manager, "dev") == ["dhcp"]


def test_prune_providers_unknown_provider_is_noop(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["fw"])
    before = _counts(manager)

    result = manager.prune_providers("dev", ["ghost"])

    assert not any(result.values())
    assert _counts(manager) == before


def test_list_provider_resources(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["fw", "dns", "opnsense@fw-b"])
    _seed_providers(manager, "prod", ["fw"])

    rows = manager.list_provider_resources("dev", ["fw", "opnsense@fw-b"])

    assert rows == [("fw", "vm", "fw-vm"), ("opnsense@fw-b", "vm", "opnsense@fw-b-vm")]


# --- health check results (#1874) ---------------------------------------------------------


def _seed_health(mgr: StateManager, env: str, providers: list[str]) -> None:
    """One health row per provider in ``env``."""
    with mgr.SessionLocal() as s:
        for provider in providers:
            s.add(
                HealthCheckResult(
                    run_id="r1",
                    environment=env,
                    check_name="connectivity",
                    provider=provider,
                    resource=None,
                    status="ok",
                    expected=False,
                    message="",
                )
            )
        s.commit()


def _health_providers(mgr: StateManager, env: str) -> list[str]:
    with mgr.SessionLocal() as s:
        return sorted(
            s.execute(
                select(HealthCheckResult.provider).where(HealthCheckResult.environment == env)
            ).scalars()
        )


def test_prune_environment_deletes_only_its_health_rows(manager: StateManager) -> None:
    _seed(manager, "stale")
    _seed_health(manager, "stale", ["fw", "dns", "*"])
    _seed_health(manager, "keep", ["fw"])

    result = manager.prune_environment("stale")

    assert result["health_check_results"] == 3
    assert _health_providers(manager, "stale") == []
    assert _health_providers(manager, "keep") == ["fw"]


def test_prune_environment_dry_run_counts_health_rows(manager: StateManager) -> None:
    _seed_health(manager, "stale", ["fw", "dns"])

    result = manager.prune_environment("stale", dry_run=True)

    assert result["health_check_results"] == 2
    assert _health_providers(manager, "stale") == ["dns", "fw"]


def test_prune_environment_with_only_health_rows(manager: StateManager) -> None:
    _seed_health(manager, "stale", ["fw"])

    result = manager.prune_environment("stale")

    assert result["health_check_results"] == 1
    assert _health_providers(manager, "stale") == []


def test_prune_providers_deletes_only_their_health_rows(manager: StateManager) -> None:
    _seed_providers(manager, "dev", ["fw", "dns"])
    _seed_health(manager, "dev", ["fw", "dns", "*"])
    _seed_health(manager, "prod", ["fw"])

    result = manager.prune_providers("dev", ["fw"])

    assert result["health_check_results"] == 1
    assert _health_providers(manager, "dev") == ["*", "dns"]
    assert _health_providers(manager, "prod") == ["fw"]


def test_prune_providers_health_dry_run_deletes_nothing(manager: StateManager) -> None:
    _seed_health(manager, "dev", ["fw", "dns"])

    result = manager.prune_providers("dev", ["fw"], dry_run=True)

    assert result["health_check_results"] == 1
    assert _health_providers(manager, "dev") == ["dns", "fw"]


def test_prune_providers_health_instance_match_is_exact(manager: StateManager) -> None:
    _seed_health(manager, "dev", ["opnsense", "opnsense@fw-b"])

    manager.prune_providers("dev", ["opnsense@fw-b"])
    assert _health_providers(manager, "dev") == ["opnsense"]

    _seed_health(manager, "other", ["opnsense", "opnsense@fw-b"])
    manager.prune_providers("other", ["opnsense"])
    assert _health_providers(manager, "other") == ["opnsense@fw-b"]


def test_prune_keeps_audit_entries_with_health_rows(manager: StateManager) -> None:
    from infrafoundry.core.audit import AuditLogger
    from infrafoundry.core.audit.models import AuditStatus
    from infrafoundry.core.events.types import EventType

    _seed_health(manager, "stale", ["fw"])
    logger = AuditLogger(session_factory=manager.SessionLocal)
    logger.log(EventType.AFTER_APPLY, "apply_completed", AuditStatus.SUCCESS, environment="stale")

    manager.prune_environment("stale")

    assert len(logger.query(env="stale")) == 1
