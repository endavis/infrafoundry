"""Ledger of service reloads a failed apply left owed (#2033).

A direct-API apply that fails after it wrote some components cannot always run their
reloads (the box stopped answering, or a reload itself failed). The written configuration
then matches the YAML, the next plan shows no change and nothing would reload the service.
The ledger records the owed reload as append-only ``DeploymentEvent`` rows, with no schema
change, the way ``pending_on_create`` does: ``reload_pending`` when a reload is owed and
``reload_done`` once it ran. A ``(provider, key)`` is owed when its newest row in the
environment is ``reload_pending``. ``provider`` is the provider instance, so two firewalls
of one environment keep separate ledgers.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from infrafoundry.core.state.models import Deployment, DeploymentEvent

EVENT_RELOAD_PENDING = "reload_pending"
EVENT_RELOAD_DONE = "reload_done"


def _record(
    session_factory: sessionmaker[Session],
    event_type: str,
    deployment_id: int,
    provider: str,
    key: str,
) -> None:
    with session_factory() as session:
        session.add(
            DeploymentEvent(
                deployment_id=deployment_id,
                event_type=event_type,
                resource_name=key,
                message=f"{event_type} for {provider}:{key}",
                extra_data={"provider": provider, "kind": "reload"},
            )
        )
        session.commit()


def record_reload_pending(
    session_factory: sessionmaker[Session], deployment_id: int, provider: str, key: str
) -> None:
    """Append a ``reload_pending`` row.

    Args:
        session_factory: Session factory bound to the state database.
        deployment_id: Deployment the row belongs to.
        provider: Provider instance name.
        key: Reload key (a finalization hook key, or the HA sync key).
    """
    _record(session_factory, EVENT_RELOAD_PENDING, deployment_id, provider, key)


def record_reload_done(
    session_factory: sessionmaker[Session], deployment_id: int, provider: str, key: str
) -> None:
    """Append a ``reload_done`` row, clearing the owed reload.

    Args:
        session_factory: Session factory bound to the state database.
        deployment_id: Deployment the row belongs to.
        provider: Provider instance name.
        key: Reload key.
    """
    _record(session_factory, EVENT_RELOAD_DONE, deployment_id, provider, key)


def get_pending_reloads(
    session_factory: sessionmaker[Session], environment: str, provider: str
) -> list[str]:
    """List the reload keys whose newest ledger row is ``reload_pending``.

    Args:
        session_factory: Session factory bound to the state database.
        environment: Environment to inspect.
        provider: Provider instance name.

    Returns:
        Owed reload keys, sorted.
    """
    with session_factory() as session:
        rows = session.scalars(
            select(DeploymentEvent)
            .join(Deployment, Deployment.id == DeploymentEvent.deployment_id)
            .where(
                Deployment.environment == environment,
                DeploymentEvent.event_type.in_([EVENT_RELOAD_PENDING, EVENT_RELOAD_DONE]),
            )
            .order_by(DeploymentEvent.id.asc())
        ).all()
        newest: dict[str, str] = {}
        for row in rows:
            data = row.extra_data or {}
            if str(data.get("provider", "")) != provider or not row.resource_name:
                continue
            newest[row.resource_name] = row.event_type
    return sorted(key for key, event in newest.items() if event == EVENT_RELOAD_PENDING)
