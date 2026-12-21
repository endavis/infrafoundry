"""Repository for deployment lock operations.

Backs the ``deployment_locks`` table used by :mod:`infrafoundry.core.state.lock_context`
to provide per-environment exclusive locking around every command that changes an
environment's state or infrastructure (ADR-0002).

Every change to an existing row is one conditional statement whose ``WHERE`` names the
values the caller read or was given, and the row count tells whether the change landed.
That works the same on SQLite and PostgreSQL and needs no schema change.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from infrafoundry.core.exceptions import LockAcquisitionError
from infrafoundry.core.state.models import DeploymentLock

_TAKEOVER_ATTEMPTS = 3


def _held_error(environment: str, row: DeploymentLock) -> LockAcquisitionError:
    """Build the "locked by another holder" error from the row that holds the lock."""
    return LockAcquisitionError(
        environment=environment,
        locked_by=row.locked_by,
        acquired_at=_as_aware(row.acquired_at),
        expires_at=_as_aware(row.expires_at),
    )


class LockRepository:
    """Handles all deployment-lock database operations.

    Mirrors :class:`DeploymentRepository` in shape: constructed with a
    ``sessionmaker``, opens a fresh session per call, and returns detached
    (expunged) ORM instances so callers do not hold onto closed sessions.
    """

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        """Initialize repository with SQLAlchemy session factory.

        Args:
            session_factory: SQLAlchemy sessionmaker instance.
        """
        self.SessionLocal = session_factory

    def acquire(
        self,
        environment: str,
        ttl_seconds: int,
        locked_by: str,
        deployment_id: int | None = None,
    ) -> DeploymentLock:
        """Acquire an exclusive lock on ``environment``.

        Behavior:
        - If no row exists, insert one. Commit, return.
        - If an active (non-expired) row exists, raise ``LockAcquisitionError``.
        - If an expired row exists, take it over with one conditional ``UPDATE``
          that repeats the values that were read (compare-and-swap). Of two runs
          that read the same expired row only one wins; the other looks at the
          winner's row and raises ``LockAcquisitionError``.
        - If a concurrent inserter wins the race, ``IntegrityError`` is caught
          and converted to ``LockAcquisitionError`` with fresh metadata.

        Args:
            environment: Environment name to lock.
            ttl_seconds: How long (seconds) the lock should remain valid.
            locked_by: Identifier of the lock holder (``user@host:pid``).
            deployment_id: Optional deployment ID to associate with the lock.

        Returns:
            The freshly-acquired :class:`DeploymentLock` (detached). Its
            ``acquired_at`` identifies this acquisition: pass it to :meth:`release`
            and :meth:`extend` so they act only on this run's row.

        Raises:
            LockAcquisitionError: If the lock is already held by another
                active owner.
        """
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=ttl_seconds)

        with self.SessionLocal() as session:
            # A takeover can lose to another taker, and the winner can release before
            # we look again; a few rounds settle both without looping forever.
            for _ in range(_TAKEOVER_ATTEMPTS):
                existing = self._read(session, environment)
                if existing is None:
                    return self._insert(
                        session, environment, locked_by, now, expires_at, deployment_id
                    )
                if _as_aware(existing.expires_at) > now:
                    # Active lock held by another owner.
                    raise _held_error(environment, existing)
                if self._take_over(session, existing, locked_by, now, expires_at, deployment_id):
                    lock = self._read(session, environment)
                    if lock is None:  # pragma: no cover - released between commit and read
                        break
                    session.expunge(lock)
                    return lock
                # Someone else took it over first: look at the row again.
            current = self._read(session, environment)
            if current is None:
                raise LockAcquisitionError(
                    environment=environment,
                    locked_by="unknown",
                    acquired_at=now,
                    expires_at=now,
                    message=f"Failed to acquire lock on '{environment}': it kept changing",
                )
            raise _held_error(environment, current)

    @staticmethod
    def _read(session: Session, environment: str) -> DeploymentLock | None:
        """Return the lock row of ``environment`` as the database holds it now."""
        session.expire_all()
        return (
            session.query(DeploymentLock)
            .filter(DeploymentLock.environment == environment)
            .one_or_none()
        )

    @staticmethod
    def _take_over(
        session: Session,
        existing: DeploymentLock,
        locked_by: str,
        now: datetime,
        expires_at: datetime,
        deployment_id: int | None,
    ) -> bool:
        """Take over the expired row ``existing`` only if it is still exactly that row.

        The ``WHERE`` repeats the values that were read, so of two runs that read the
        same expired row only one updates it; the other sees ``rowcount == 0``.

        Returns:
            ``True`` if this run now holds the lock.
        """
        result = session.execute(
            update(DeploymentLock)
            .where(
                DeploymentLock.id == existing.id,
                DeploymentLock.locked_by == existing.locked_by,
                DeploymentLock.acquired_at == existing.acquired_at,
                DeploymentLock.expires_at == existing.expires_at,
            )
            .values(
                locked_by=locked_by,
                acquired_at=now,
                expires_at=expires_at,
                deployment_id=deployment_id,
            )
        )
        session.commit()
        return bool(result.rowcount == 1)  # type: ignore[attr-defined]

    @staticmethod
    def _insert(
        session: Session,
        environment: str,
        locked_by: str,
        now: datetime,
        expires_at: datetime,
        deployment_id: int | None,
    ) -> DeploymentLock:
        """Insert the first lock row; a concurrent inserter that wins ends as "locked"."""
        lock = DeploymentLock(
            environment=environment,
            locked_by=locked_by,
            acquired_at=now,
            expires_at=expires_at,
            deployment_id=deployment_id,
        )
        session.add(lock)
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            winner = LockRepository._read(session, environment)
            if winner is None:
                # The winner already released; report it as contention anyway.
                raise LockAcquisitionError(
                    environment=environment,
                    locked_by="unknown",
                    acquired_at=now,
                    expires_at=now,
                    message=f"Failed to acquire lock on '{environment}': {exc}",
                ) from exc
            raise _held_error(environment, winner) from exc
        session.refresh(lock)
        session.expunge(lock)
        return lock

    def release(
        self,
        environment: str,
        locked_by: str | None = None,
        force: bool = False,
        acquired_at: datetime | None = None,
    ) -> bool:
        """Release the lock on ``environment``.

        The delete is one statement whose ``WHERE`` names the holder, so a run never
        removes a row that another run took over between a read and the delete.

        Args:
            environment: Environment name whose lock should be released.
            locked_by: Optional owner identifier. If provided (and ``force``
                is False) the lock is only released when the owner matches.
            force: If True, release the lock regardless of the owner. Only
                ``infra unlock --force`` does this.
            acquired_at: The ``acquired_at`` of the row :meth:`acquire` returned.
                If provided (and ``force`` is False) the lock is only released
                while the row is still that acquisition, which tells two runs
                with the same holder id apart.

        Returns:
            ``True`` if a row was actually deleted. ``False`` if no lock
            existed, or if the holder did not match and ``force`` was False
            (silent refusal - wrong-owner without force is a no-op).
        """
        stmt = delete(DeploymentLock).where(DeploymentLock.environment == environment)
        if not force:
            if locked_by is not None:
                stmt = stmt.where(DeploymentLock.locked_by == locked_by)
            if acquired_at is not None:
                stmt = stmt.where(DeploymentLock.acquired_at == acquired_at)
        with self.SessionLocal() as session:
            result = session.execute(stmt)
            session.commit()
            return bool(result.rowcount > 0)  # type: ignore[attr-defined]

    def extend(
        self,
        environment: str,
        locked_by: str,
        new_expires_at: datetime,
        acquired_at: datetime | None = None,
    ) -> bool:
        """Extend the expiration of an owned lock.

        Args:
            environment: Environment name whose lock should be extended.
            locked_by: Owner identifier; the row is only updated when this
                matches the current ``locked_by`` value.
            new_expires_at: New absolute expiration timestamp.
            acquired_at: The ``acquired_at`` of the caller's acquisition; when
                given, the row is only updated while it is still that one.

        Returns:
            ``True`` if the row was updated. ``False`` if the row is missing
            or owned by a different holder (e.g. it was taken over after
            expiry by another process). Caller is responsible for deciding
            what to do with a ``False`` return - typically: log, emit a
            ``LOCK_HEARTBEAT_FAILED`` event, and continue. No exception path
            is taken for "wrong owner" - heartbeat must not raise into the
            caller's apply loop.
        """
        stmt = (
            update(DeploymentLock)
            .where(
                DeploymentLock.environment == environment,
                DeploymentLock.locked_by == locked_by,
            )
            .values(expires_at=new_expires_at)
        )
        if acquired_at is not None:
            stmt = stmt.where(DeploymentLock.acquired_at == acquired_at)
        with self.SessionLocal() as session:
            result = session.execute(stmt)
            session.commit()
            return bool(result.rowcount > 0)  # type: ignore[attr-defined]

    def get(self, environment: str) -> DeploymentLock | None:
        """Return the current lock row for ``environment``, if any.

        Args:
            environment: Environment name.

        Returns:
            Detached :class:`DeploymentLock` or ``None`` when no row exists.
        """
        with self.SessionLocal() as session:
            lock = (
                session.query(DeploymentLock)
                .filter(DeploymentLock.environment == environment)
                .one_or_none()
            )
            if lock is None:
                return None
            session.expunge(lock)
            return lock

    def list_all(self) -> list[DeploymentLock]:
        """Return all lock rows (detached).

        Returns:
            List of :class:`DeploymentLock` instances, possibly empty.
        """
        with self.SessionLocal() as session:
            locks = session.query(DeploymentLock).all()
            for lock in locks:
                session.expunge(lock)
            return list(locks)

    def cleanup_stale(self) -> int:
        """Delete all expired locks.

        Returns:
            Number of rows removed.
        """
        now = datetime.now(UTC)
        with self.SessionLocal() as session:
            expired = session.query(DeploymentLock).filter(DeploymentLock.expires_at <= now).all()
            count = len(expired)
            for lock in expired:
                session.delete(lock)
            if count:
                session.commit()
            return count


def _as_aware(value: datetime) -> datetime:
    """Return ``value`` as a timezone-aware UTC datetime.

    SQLite stores naive datetimes even when we pass aware ones in; normalize
    on read so comparisons and rendered messages are consistent.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value
