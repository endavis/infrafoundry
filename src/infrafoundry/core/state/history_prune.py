"""Delete old history from the state database while keeping everything still in use (#2049).

``state prune`` removes a whole environment or provider. This module removes only rows that
are old *and* that nothing reads any more, so the answers of ``infra deployed``,
``infra rollback list``, drift, the pending ``on_create`` and reload ledgers, the health
status and the audit commands stay the same for what is kept.

Kept rows, per table:

* ``resources``: every row newer than the cutoff, and for each resource the newest row (by id
  and by creation time), the newest ``ACTIVE`` row, the newest ``ACTIVE``/``DELETED`` row (the
  managed-set rule), the newest non-``PLANNED`` row and every ``PLANNED`` row newer than that
  (``state reconcile`` counts them), plus whatever a kept resource depends on.
* ``resource_dependencies``: rows whose two resources are both kept.
* ``deployments``: newer than the cutoff; still running or planned; holding an environment
  lock; referenced by a kept resource or ledger event; the newest ``keep_rollback_points``
  rollback points of each environment; the newest deployment of each environment and of each
  command and dry-run kind (``infra deployed`` and ``infra history`` read them).
* ``deployment_events``: of a deleted deployment all; of a kept deployment those older than the
  cutoff, except the newest ``on_create_*`` and ``reload_*`` ledger row of each key.
* ``health_check_results``: newer than the cutoff, and per target the newest result and the
  newest non-``skipped`` one (they decide whether a status change is notified).
* ``audit_entries``: every entry carries its own checksum and none refers to another, so
  removing old ones leaves ``state audit verify`` valid for the rest. They are kept
  unless the caller asks for them (``include_audit``).

Timestamps are stored as naive UTC, so the cutoff is compared in that form.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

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
from infrafoundry.core.state.pending_on_create import EVENT_DONE, EVENT_PENDING
from infrafoundry.core.state.pending_reloads import EVENT_RELOAD_DONE, EVENT_RELOAD_PENDING

# Tables a history prune touches, in the foreign-key-safe order they are deleted.
HISTORY_PRUNE_TABLES: tuple[str, ...] = (
    "resource_dependencies",
    "deployment_events",
    "resources",
    "deployments",
    "health_check_results",
    "audit_entries",
)

DEFAULT_KEEP_ROLLBACK_POINTS = 10

_BATCH = 500
_LEDGER_EVENTS = (EVENT_PENDING, EVENT_DONE, EVENT_RELOAD_PENDING, EVENT_RELOAD_DONE)
_RUNNING = (DeploymentStatus.IN_PROGRESS, DeploymentStatus.PLANNED)


@dataclass
class HistoryPrunePlan:
    """Ids of the rows a history prune deletes, per table."""

    ids: dict[str, list[int]] = field(
        default_factory=lambda: {name: [] for name in HISTORY_PRUNE_TABLES}
    )
    audit_cutoff: datetime | None = None
    audit_environment: str | None = None

    def counts(self, audit_count: int) -> dict[str, int]:
        """Return the row count per table, ``audit_count`` standing in for the audit rows."""
        out = {name: len(ids) for name, ids in self.ids.items()}
        out["audit_entries"] = audit_count
        return out


def naive_utc(value: datetime) -> datetime:
    """Return ``value`` as naive UTC, the form the state columns store."""
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def cutoff_for(keep_days: int, now: datetime | None = None) -> datetime:
    """Return the naive-UTC instant ``keep_days`` days before ``now``."""
    return naive_utc(now or datetime.now(UTC)) - timedelta(days=keep_days)


def _chunks(values: Sequence[int]) -> Iterable[Sequence[int]]:
    for start in range(0, len(values), _BATCH):
        yield values[start : start + _BATCH]


def _newest(rows: Iterable[Any], key: Any) -> Any:
    best = None
    for row in rows:
        if best is None or key(row) > key(best):
            best = row
    return best


def _plan_resources(
    session: Session, cutoff: datetime, environment: str | None, plan: HistoryPrunePlan
) -> set[int]:
    """Fill the resource and dependency deletions; return the deployment ids kept resources use."""
    stmt = select(
        Resource.id,
        Resource.deployment_id,
        Resource.environment,
        Resource.provider,
        Resource.resource_type,
        Resource.name,
        Resource.state,
        Resource.created_at,
        Resource.updated_at,
    )
    rows = session.execute(stmt).all()
    in_scope = [r for r in rows if environment is None or r.environment == environment]

    keep: set[int] = set()
    by_type: dict[tuple[str, str, str, str], list[Any]] = {}
    by_name: dict[tuple[str, str, str], list[Any]] = {}
    for row in in_scope:
        if max(naive_utc(row.created_at), naive_utc(row.updated_at)) >= cutoff:
            keep.add(row.id)
        by_type.setdefault((row.environment, row.provider, row.resource_type, row.name), []).append(
            row
        )
        by_name.setdefault((row.environment, row.provider, row.name), []).append(row)

    for group in by_type.values():
        keep.add(max(r.id for r in group))
        active = [r.id for r in group if r.state == ResourceState.ACTIVE]
        if active:
            keep.add(max(active))
        managed = [r.id for r in group if r.state in (ResourceState.ACTIVE, ResourceState.DELETED)]
        if managed:
            keep.add(max(managed))
        non_planned = [r.id for r in group if r.state != ResourceState.PLANNED]
        if non_planned:
            newest = max(non_planned)
            keep.add(newest)
            keep.update(r.id for r in group if r.id > newest)
    for group in by_name.values():
        newest_created = max(naive_utc(r.created_at) for r in group)
        keep.update(r.id for r in group if naive_utc(r.created_at) == newest_created)
        keep.add(max(r.id for r in group))

    scope_ids = {r.id for r in in_scope}
    deps = session.execute(
        select(
            ResourceDependency.id, ResourceDependency.resource_id, ResourceDependency.depends_on_id
        )
    ).all()
    deps = [d for d in deps if d.resource_id in scope_ids or d.depends_on_id in scope_ids]
    changed = True
    while changed:
        changed = False
        for dep in deps:
            if (
                # A resource of another environment is not pruned here, so it counts as kept.
                (dep.resource_id in keep or dep.resource_id not in scope_ids)
                and dep.depends_on_id not in keep
                and dep.depends_on_id in scope_ids
            ):
                keep.add(dep.depends_on_id)
                changed = True

    deleted_resources = sorted(scope_ids - keep)
    deleted_set = set(deleted_resources)
    plan.ids["resources"] = deleted_resources
    plan.ids["resource_dependencies"] = sorted(
        d.id for d in deps if d.resource_id in deleted_set or d.depends_on_id in deleted_set
    )
    # Resources of every environment count, since one may point at another's deployment.
    return {r.deployment_id for r in rows if r.id not in deleted_set}


def _ledger_keepers(session: Session, environment: str | None) -> dict[int, int]:
    """Return ``{event id: deployment id}`` of the newest ledger row of each key."""
    stmt = (
        select(
            DeploymentEvent.id,
            DeploymentEvent.deployment_id,
            DeploymentEvent.event_type,
            DeploymentEvent.resource_name,
            DeploymentEvent.extra_data,
            Deployment.environment,
        )
        .join(Deployment, Deployment.id == DeploymentEvent.deployment_id)
        .where(DeploymentEvent.event_type.in_(_LEDGER_EVENTS))
        .order_by(DeploymentEvent.id.asc())
    )
    if environment is not None:
        stmt = stmt.where(Deployment.environment == environment)
    newest: dict[tuple[str, str, str, str, str], tuple[int, int]] = {}
    for row in session.execute(stmt).all():
        data = row.extra_data if isinstance(row.extra_data, dict) else {}
        family = "reload" if row.event_type.startswith("reload_") else "create"
        key = (
            row.environment,
            family,
            str(data.get("provider", "")),
            row.resource_name or "",
            str(data.get("kind", "")),
        )
        newest[key] = (row.id, row.deployment_id)
    return dict(newest.values())


def _plan_deployments(
    session: Session,
    cutoff: datetime,
    environment: str | None,
    keep_rollback_points: int,
    resource_deployments: set[int],
    keeper_events: dict[int, int],
    plan: HistoryPrunePlan,
) -> None:
    """Fill the deployment deletions."""
    stmt = select(
        Deployment.id,
        Deployment.environment,
        Deployment.command,
        Deployment.status,
        Deployment.dry_run,
        Deployment.started_at,
        Deployment.completed_at,
        Deployment.rollback_data.isnot(None).label("has_rollback"),
    )
    if environment is not None:
        stmt = stmt.where(Deployment.environment == environment)
    rows = session.execute(stmt).all()

    locked = set(
        session.scalars(
            select(DeploymentLock.deployment_id).where(DeploymentLock.deployment_id.isnot(None))
        )
    )
    keep: set[int] = set(resource_deployments) | {i for i in locked if i is not None}
    keep |= set(keeper_events.values())
    for row in rows:
        last = max(naive_utc(row.started_at), naive_utc(row.completed_at or row.started_at))
        if last >= cutoff or row.status in _RUNNING:
            keep.add(row.id)

    by_env: dict[str, list[Any]] = {}
    for row in rows:
        by_env.setdefault(row.environment, []).append(row)
    for env_rows in by_env.values():
        keep.add(_newest(env_rows, lambda r: (naive_utc(r.started_at), r.id)).id)
        by_kind: dict[tuple[str, bool], list[Any]] = {}
        for row in env_rows:
            by_kind.setdefault((row.command, bool(row.dry_run)), []).append(row)
        for kind_rows in by_kind.values():
            keep.add(_newest(kind_rows, lambda r: (naive_utc(r.started_at), r.id)).id)
        points = sorted(
            (
                r
                for r in env_rows
                if r.command == "apply"
                and r.status == DeploymentStatus.COMPLETED
                and not r.dry_run
                and r.has_rollback
            ),
            key=lambda r: (naive_utc(r.completed_at or r.started_at), r.id),
            reverse=True,
        )
        keep.update(r.id for r in points[:keep_rollback_points])

    plan.ids["deployments"] = sorted(r.id for r in rows if r.id not in keep)


def _plan_events(
    session: Session,
    cutoff: datetime,
    environment: str | None,
    deleted_deployments: set[int],
    keeper_events: dict[int, int],
    plan: HistoryPrunePlan,
) -> None:
    stmt = select(
        DeploymentEvent.id, DeploymentEvent.deployment_id, DeploymentEvent.timestamp
    ).join(Deployment, Deployment.id == DeploymentEvent.deployment_id)
    if environment is not None:
        stmt = stmt.where(Deployment.environment == environment)
    ids: list[int] = []
    for row in session.execute(stmt).all():
        if row.id in keeper_events:
            continue
        if row.deployment_id in deleted_deployments or naive_utc(row.timestamp) < cutoff:
            ids.append(row.id)
    plan.ids["deployment_events"] = sorted(ids)


def _plan_health(
    session: Session, cutoff: datetime, environment: str | None, plan: HistoryPrunePlan
) -> None:
    stmt = select(
        HealthCheckResult.id,
        HealthCheckResult.environment,
        HealthCheckResult.check_name,
        HealthCheckResult.provider,
        HealthCheckResult.resource,
        HealthCheckResult.status,
        HealthCheckResult.checked_at,
    )
    if environment is not None:
        stmt = stmt.where(HealthCheckResult.environment == environment)
    rows = session.execute(stmt).all()
    keep: set[int] = set()
    newest: dict[tuple[str, str, str, str | None], Any] = {}
    newest_real: dict[tuple[str, str, str, str | None], Any] = {}
    for row in rows:
        when = (naive_utc(row.checked_at), row.id)
        target = (row.environment, row.check_name, row.provider, row.resource)
        if target not in newest or when > newest[target][0]:
            newest[target] = (when, row.id)
        if row.status != "skipped" and (target not in newest_real or when > newest_real[target][0]):
            newest_real[target] = (when, row.id)
        if naive_utc(row.checked_at) >= cutoff:
            keep.add(row.id)
    keep.update(item[1] for item in newest.values())
    keep.update(item[1] for item in newest_real.values())
    plan.ids["health_check_results"] = sorted(r.id for r in rows if r.id not in keep)


def _audit_filter(cutoff: datetime, environment: str | None) -> list[Any]:
    from infrafoundry.core.audit.models import AuditEntry  # audit models import this package

    conditions: list[Any] = [AuditEntry.timestamp < cutoff]
    if environment is not None:
        conditions.append(AuditEntry.environment == environment)
    return conditions


def plan_history_prune(
    session: Session,
    cutoff: datetime,
    environment: str | None = None,
    keep_rollback_points: int = DEFAULT_KEEP_ROLLBACK_POINTS,
    include_audit: bool = False,
) -> HistoryPrunePlan:
    """Work out which rows to delete, without changing anything.

    Args:
        session: Open session on the state database.
        cutoff: Naive-UTC instant; only rows older than it can be deleted.
        environment: Limit the prune to one environment; ``None`` covers all of them.
        keep_rollback_points: Newest rollback points of each environment that always stay.
        include_audit: Also delete audit entries older than the cutoff.

    Returns:
        The plan, with the ids to delete per table.
    """
    plan = HistoryPrunePlan()
    resource_deployments = _plan_resources(session, cutoff, environment, plan)
    keepers = _ledger_keepers(session, environment)
    _plan_deployments(
        session, cutoff, environment, keep_rollback_points, resource_deployments, keepers, plan
    )
    _plan_events(session, cutoff, environment, set(plan.ids["deployments"]), keepers, plan)
    _plan_health(session, cutoff, environment, plan)
    if include_audit:
        plan.audit_cutoff = cutoff
        plan.audit_environment = environment
    return plan


def _count_audit(session: Session, plan: HistoryPrunePlan) -> int:
    from infrafoundry.core.audit.models import AuditEntry  # audit models import this package

    if plan.audit_cutoff is None:
        return 0
    return int(
        session.execute(
            select(func.count())
            .select_from(AuditEntry)
            .where(*_audit_filter(plan.audit_cutoff, plan.audit_environment))
        ).scalar_one()
    )


def prune_history(
    session_factory: sessionmaker[Session],
    cutoff: datetime,
    environment: str | None = None,
    *,
    keep_rollback_points: int = DEFAULT_KEEP_ROLLBACK_POINTS,
    include_audit: bool = False,
    dry_run: bool = False,
) -> dict[str, int]:
    """Delete (or count, when ``dry_run``) history older than ``cutoff`` that nothing reads.

    Deletes in foreign-key-safe order in one transaction, in batches of 500 ids, and rolls
    back on any error. A dry run changes nothing.

    Args:
        session_factory: Session factory bound to the state database.
        cutoff: Naive-UTC instant; only rows older than it can be deleted.
        environment: Limit the prune to one environment; ``None`` covers all of them.
        keep_rollback_points: Newest rollback points of each environment that always stay.
        include_audit: Also delete audit entries older than the cutoff.
        dry_run: Count the rows without deleting.

    Returns:
        Row count per table in :data:`HISTORY_PRUNE_TABLES`.
    """
    with session_factory() as session:
        plan = plan_history_prune(session, cutoff, environment, keep_rollback_points, include_audit)
        counts = plan.counts(_count_audit(session, plan))
        if dry_run or not any(counts.values()):
            return counts
        try:
            for model, table in (
                (ResourceDependency, "resource_dependencies"),
                (DeploymentEvent, "deployment_events"),
                (Resource, "resources"),
                (Deployment, "deployments"),
                (HealthCheckResult, "health_check_results"),
            ):
                for chunk in _chunks(plan.ids[table]):
                    session.execute(delete(model).where(model.id.in_(list(chunk))))
            if plan.audit_cutoff is not None:
                from infrafoundry.core.audit.models import AuditEntry

                session.execute(
                    delete(AuditEntry).where(
                        *_audit_filter(plan.audit_cutoff, plan.audit_environment)
                    )
                )
            session.commit()
        except Exception:
            session.rollback()
            raise
        return counts
