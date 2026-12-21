"""Storage for health check results (#1755).

Results are appended to ``health_check_results``; only ``state prune`` and
``state prune-history`` delete them and ``state rename-env`` rewrites their
``environment`` (#1874).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker

from infrafoundry.core.health.types import FAILURE_STATUSES, CheckResult
from infrafoundry.core.state.models import HealthCheckResult


@dataclass(frozen=True)
class StoredResult:
    """A recorded result."""

    run_id: str
    environment: str
    check_name: str
    provider: str
    resource: str | None
    status: str
    expected: bool
    message: str
    checked_at: datetime

    @property
    def is_failure(self) -> bool:
        """Whether the stored result counts as a failure."""
        return self.status in {s.value for s in FAILURE_STATUSES} and not self.expected

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON shape: ISO-8601 UTC timestamp, every other field as stored."""
        return {
            "run_id": self.run_id,
            "environment": self.environment,
            "check": self.check_name,
            "provider": self.provider,
            "resource": self.resource,
            "status": self.status,
            "expected": self.expected,
            "message": self.message,
            "checked_at": self.checked_at.isoformat(),
        }


def _stored(row: HealthCheckResult) -> StoredResult:
    checked = row.checked_at
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=UTC)
    return StoredResult(
        run_id=row.run_id,
        environment=row.environment,
        check_name=row.check_name,
        provider=row.provider,
        resource=row.resource,
        status=row.status,
        expected=row.expected,
        message=row.message,
        checked_at=checked,
    )


class HealthStore:
    """Reads and appends health check results."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        """Create the store.

        Args:
            session_factory: SQLAlchemy sessionmaker of the state database.
        """
        self.SessionLocal = session_factory

    def record(
        self,
        run_id: str,
        environment: str,
        results: Sequence[CheckResult],
        checked_at: datetime | None = None,
    ) -> None:
        """Append ``results`` in one transaction."""
        when = checked_at or datetime.now(UTC)
        with self.SessionLocal() as session:
            session.add_all(
                HealthCheckResult(
                    run_id=run_id,
                    environment=environment,
                    check_name=r.check_name,
                    provider=r.provider,
                    resource=r.resource,
                    status=r.status.value,
                    expected=r.expected,
                    message=r.message,
                    checked_at=when,
                )
                for r in results
            )
            session.commit()

    def history(self, environment: str, limit: int = 50) -> list[StoredResult]:
        """Return the newest ``limit`` results of ``environment``, newest first."""
        with self.SessionLocal() as session:
            rows = (
                session.query(HealthCheckResult)
                .filter(HealthCheckResult.environment == environment)
                .order_by(HealthCheckResult.checked_at.desc(), HealthCheckResult.id.desc())
                .limit(limit)
                .all()
            )
            return [_stored(row) for row in rows]

    def latest(self, environment: str) -> list[StoredResult]:
        """Return the newest result per (check, provider, resource), sorted by target."""
        with self.SessionLocal() as session:
            rows = (
                session.query(HealthCheckResult)
                .filter(HealthCheckResult.environment == environment)
                .order_by(HealthCheckResult.checked_at.desc(), HealthCheckResult.id.desc())
                .all()
            )
            seen: set[tuple[str, str, str | None]] = set()
            newest: list[StoredResult] = []
            for row in rows:
                key = (row.check_name, row.provider, row.resource)
                if key in seen:
                    continue
                seen.add(key)
                newest.append(_stored(row))
        return sorted(newest, key=lambda s: (s.check_name, s.provider, s.resource or ""))

    def last_known(self, environment: str) -> dict[tuple[str, str, str | None], StoredResult]:
        """Return the newest non-``skipped`` result per (check, provider, resource).

        A ``skipped`` row says nothing about the target, so it never hides the last real status.
        """
        with self.SessionLocal() as session:
            rows = (
                session.query(HealthCheckResult)
                .filter(
                    HealthCheckResult.environment == environment,
                    HealthCheckResult.status != "skipped",
                )
                .order_by(HealthCheckResult.checked_at.desc(), HealthCheckResult.id.desc())
                .all()
            )
            known: dict[tuple[str, str, str | None], StoredResult] = {}
            for row in rows:
                known.setdefault((row.check_name, row.provider, row.resource), _stored(row))
        return known

    def last_run_times(self, environment: str) -> dict[str, datetime]:
        """Return the newest ``checked_at`` per check name, as timezone-aware UTC."""
        with self.SessionLocal() as session:
            rows = (
                session.query(HealthCheckResult.check_name, func.max(HealthCheckResult.checked_at))
                .filter(HealthCheckResult.environment == environment)
                .group_by(HealthCheckResult.check_name)
                .all()
            )
        out: dict[str, datetime] = {}
        for name, when in rows:
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            out[name] = when.astimezone(UTC)
        return out
