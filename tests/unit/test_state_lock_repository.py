"""Unit tests for LockRepository."""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from infrafoundry.core.exceptions import LockAcquisitionError
from infrafoundry.core.state import LockRepository, StateManager
from infrafoundry.core.state.models import Base, DeploymentLock


@pytest.fixture
def temp_db() -> Iterator[str]:
    """Create a temporary database for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_locks.db"
        connection_string = f"sqlite:///{db_path}"
        yield connection_string


@pytest.fixture
def state_manager(temp_db: str) -> StateManager:
    """Create a StateManager with temporary database."""
    manager = StateManager(connection_string=temp_db)
    manager.initialize()
    return manager


@pytest.fixture
def repo(state_manager: StateManager) -> LockRepository:
    """Return the state manager's lock repository."""
    return state_manager.locks


class TestLockRepositoryAcquire:
    def test_acquire_creates_lock(self, repo: LockRepository) -> None:
        lock = repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        assert lock.environment == "dev"
        assert lock.locked_by == "alice@host:1"
        assert lock.expires_at > lock.acquired_at

    def test_acquire_when_held_raises(self, repo: LockRepository) -> None:
        repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        with pytest.raises(LockAcquisitionError) as excinfo:
            repo.acquire("dev", ttl_seconds=60, locked_by="bob@host:2")
        err = excinfo.value
        assert err.environment == "dev"
        assert err.locked_by == "alice@host:1"
        assert err.acquired_at is not None
        assert err.expires_at is not None

    def test_acquire_takes_over_expired_lock(self, repo: LockRepository) -> None:
        # Insert an already-expired row directly via the session.
        past = datetime.now(UTC) - timedelta(hours=1)
        with repo.SessionLocal() as session:
            session.add(
                DeploymentLock(
                    environment="dev",
                    locked_by="stale@host:99",
                    acquired_at=past - timedelta(seconds=60),
                    expires_at=past,
                )
            )
            session.commit()

        lock = repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        assert lock.locked_by == "alice@host:1"
        assert lock.expires_at > datetime.now(UTC).replace(tzinfo=None)

    def test_lock_per_environment_independent(self, repo: LockRepository) -> None:
        repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        # Different env should still succeed.
        lock = repo.acquire("prod", ttl_seconds=60, locked_by="alice@host:1")
        assert lock.environment == "prod"


class TestLockRepositoryRelease:
    def test_release_removes_row(self, repo: LockRepository) -> None:
        repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        released = repo.release("dev", locked_by="alice@host:1")
        assert released is True
        assert repo.get("dev") is None

    def test_release_wrong_owner_refused_without_force(self, repo: LockRepository) -> None:
        repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        released = repo.release("dev", locked_by="bob@host:2")
        assert released is False
        # Lock still present.
        assert repo.get("dev") is not None

    def test_release_force_succeeds(self, repo: LockRepository) -> None:
        repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        released = repo.release("dev", locked_by="bob@host:2", force=True)
        assert released is True
        assert repo.get("dev") is None

    def test_release_nonexistent_returns_false(self, repo: LockRepository) -> None:
        assert repo.release("missing") is False


class TestLockRepositoryCleanup:
    def test_cleanup_stale_only_removes_expired(self, repo: LockRepository) -> None:
        past = datetime.now(UTC) - timedelta(hours=1)
        with repo.SessionLocal() as session:
            session.add(
                DeploymentLock(
                    environment="expired",
                    locked_by="stale@host:1",
                    acquired_at=past - timedelta(seconds=60),
                    expires_at=past,
                )
            )
            session.commit()
        # Active lock.
        repo.acquire("active", ttl_seconds=300, locked_by="alice@host:1")

        count = repo.cleanup_stale()
        assert count == 1
        assert repo.get("expired") is None
        assert repo.get("active") is not None

    def test_list_all_returns_detached(self, repo: LockRepository) -> None:
        repo.acquire("a", ttl_seconds=60, locked_by="alice@host:1")
        repo.acquire("b", ttl_seconds=60, locked_by="bob@host:2")
        locks = repo.list_all()
        assert {lock.environment for lock in locks} == {"a", "b"}


class TestLockRepositoryExtend:
    def test_extend_advances_expires_at(self, repo: LockRepository) -> None:
        lock = repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        original_expires = lock.expires_at
        new_expires = datetime.now(UTC) + timedelta(seconds=600)
        assert repo.extend("dev", "alice@host:1", new_expires) is True

        current = repo.get("dev")
        assert current is not None
        current_expires = current.expires_at
        if current_expires.tzinfo is None:
            current_expires = current_expires.replace(tzinfo=UTC)
        if original_expires.tzinfo is None:
            original_expires = original_expires.replace(tzinfo=UTC)
        assert current_expires > original_expires

    def test_extend_wrong_owner_returns_false(self, repo: LockRepository) -> None:
        repo.acquire("dev", ttl_seconds=60, locked_by="alice@host:1")
        before = repo.get("dev")
        assert before is not None
        new_expires = datetime.now(UTC) + timedelta(seconds=600)
        assert repo.extend("dev", "bob@host:2", new_expires) is False

        after = repo.get("dev")
        assert after is not None
        # Row unchanged: same owner, same expires_at.
        assert after.locked_by == "alice@host:1"
        before_expires = before.expires_at
        after_expires = after.expires_at
        if before_expires.tzinfo is None:
            before_expires = before_expires.replace(tzinfo=UTC)
        if after_expires.tzinfo is None:
            after_expires = after_expires.replace(tzinfo=UTC)
        assert before_expires == after_expires

    def test_extend_missing_row_returns_false(self, repo: LockRepository) -> None:
        new_expires = datetime.now(UTC) + timedelta(seconds=600)
        assert repo.extend("ghost", "alice@host:1", new_expires) is False
        assert repo.get("ghost") is None


class TestLockRepositoryConcurrency:
    def test_concurrent_acquire_only_one_wins(self, tmp_path: Path) -> None:
        """Two threads racing on the same SQLite file: exactly one wins."""
        db_path = tmp_path / "race.db"
        url = f"sqlite:///{db_path}"

        # Prepare schema using one engine.
        init_engine = create_engine(url)
        Base.metadata.create_all(init_engine)
        init_engine.dispose()

        # Two independent engines simulating two processes.
        def make_repo() -> LockRepository:
            engine = create_engine(
                url,
                connect_args={"check_same_thread": False, "timeout": 30},
            )
            return LockRepository(sessionmaker(bind=engine))

        repo_a = make_repo()
        repo_b = make_repo()

        barrier = threading.Barrier(2)
        results: dict[str, object] = {}

        def worker(name: str, repo: LockRepository) -> None:
            barrier.wait()
            try:
                repo.acquire("shared", ttl_seconds=60, locked_by=name)
                results[name] = "ok"
            except LockAcquisitionError as exc:
                results[name] = exc

        t1 = threading.Thread(target=worker, args=("a@host:1", repo_a))
        t2 = threading.Thread(target=worker, args=("b@host:2", repo_b))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        successes = [v for v in results.values() if v == "ok"]
        failures = [v for v in results.values() if isinstance(v, LockAcquisitionError)]
        assert len(successes) == 1
        assert len(failures) == 1


def _expire(repo: LockRepository, environment: str, holder: str) -> None:
    """Leave an already expired lock row for ``environment``."""
    past = datetime.now(UTC) - timedelta(hours=1)
    with repo.SessionLocal() as session:
        session.add(
            DeploymentLock(
                environment=environment,
                locked_by=holder,
                acquired_at=past - timedelta(seconds=60),
                expires_at=past,
            )
        )
        session.commit()


class TestLockRepositoryRace:
    """Two real sessions on a SQLite file never both end up holding a lock (#2046)."""

    @pytest.fixture
    def file_repo(self, tmp_path: Path) -> LockRepository:
        manager = StateManager(connection_string=f"sqlite:///{tmp_path / 'race.db'}")
        manager.initialize()
        return manager.locks

    @staticmethod
    def _race(
        repo: LockRepository, monkeypatch: pytest.MonkeyPatch
    ) -> list[DeploymentLock | LockAcquisitionError]:
        """Run two acquires that both read the row before either one writes."""
        barrier = threading.Barrier(2, timeout=10)
        first_read = threading.local()
        real_read = LockRepository._read

        def read_then_wait(session: Any, environment: str) -> DeploymentLock | None:
            row = real_read(session, environment)
            if not getattr(first_read, "done", False):
                first_read.done = True
                barrier.wait()
            return row

        monkeypatch.setattr(LockRepository, "_read", staticmethod(read_then_wait))
        outcomes: list[DeploymentLock | LockAcquisitionError] = []
        guard = threading.Lock()

        def worker(name: str) -> None:
            try:
                result: DeploymentLock | LockAcquisitionError = repo.acquire(
                    "dev", ttl_seconds=60, locked_by=name
                )
            except LockAcquisitionError as exc:
                result = exc
            with guard:
                outcomes.append(result)

        threads = [threading.Thread(target=worker, args=(f"run-{i}@host:{i}",)) for i in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        return outcomes

    def test_two_takeovers_of_one_expired_lock_give_one_winner(
        self, file_repo: LockRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _expire(file_repo, "dev", "stale@host:99")

        outcomes = self._race(file_repo, monkeypatch)

        winners = [o for o in outcomes if isinstance(o, DeploymentLock)]
        losers = [o for o in outcomes if isinstance(o, LockAcquisitionError)]
        assert len(winners) == 1
        assert len(losers) == 1
        row = file_repo.get("dev")
        assert row is not None
        assert row.locked_by == winners[0].locked_by
        assert losers[0].locked_by == winners[0].locked_by

    def test_two_inserts_of_a_new_lock_give_one_winner(
        self, file_repo: LockRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        outcomes = self._race(file_repo, monkeypatch)

        assert sum(isinstance(o, DeploymentLock) for o in outcomes) == 1
        assert sum(isinstance(o, LockAcquisitionError) for o in outcomes) == 1

    def test_takeover_that_lost_the_swap_sees_the_winner(self, repo: LockRepository) -> None:
        """A row changed between the read and the update is not overwritten."""
        _expire(repo, "dev", "stale@host:99")
        stale_view = repo.get("dev")
        assert stale_view is not None
        winner = repo.acquire("dev", ttl_seconds=60, locked_by="winner@host:1")

        with repo.SessionLocal() as session:
            swapped = LockRepository._take_over(
                session,
                stale_view,
                "loser@host:2",
                datetime.now(UTC),
                datetime.now(UTC) + timedelta(seconds=60),
                None,
            )

        assert swapped is False
        row = repo.get("dev")
        assert row is not None
        assert row.locked_by == "winner@host:1"
        assert row.acquired_at == winner.acquired_at


class TestLockRepositoryReleaseOwn:
    def test_release_with_acquired_at_leaves_a_taken_over_row(self, repo: LockRepository) -> None:
        first = repo.acquire("dev", ttl_seconds=60, locked_by="same@host:1")
        repo.release("dev", force=True)
        second = repo.acquire("dev", ttl_seconds=60, locked_by="same@host:1")
        assert second.acquired_at != first.acquired_at

        assert repo.release("dev", locked_by="same@host:1", acquired_at=first.acquired_at) is False

        assert repo.get("dev") is not None
        assert repo.release("dev", locked_by="same@host:1", acquired_at=second.acquired_at) is True

    def test_extend_with_acquired_at_refuses_another_acquisition(
        self, repo: LockRepository
    ) -> None:
        first = repo.acquire("dev", ttl_seconds=60, locked_by="same@host:1")
        repo.release("dev", force=True)
        repo.acquire("dev", ttl_seconds=60, locked_by="same@host:1")
        later = datetime.now(UTC) + timedelta(hours=1)

        assert repo.extend("dev", "same@host:1", later, acquired_at=first.acquired_at) is False
        assert repo.extend("dev", "same@host:1", later) is True
