"""CLI tests for ``foundry state prune-history`` against the per-test isolated state DB."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from sqlalchemy import select

from infrafoundry.cli.main import main
from infrafoundry.core.audit import AuditLogger
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.models import Deployment, DeploymentStatus

_SQLITE_PATH = "infrafoundry.cli.commands.state.prune_history.sqlite_db_path"
_COPY = "infrafoundry.cli.commands.state.prune_history.copy_state_db"


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    (tmp_path / "config" / "envs" / "fw-prod").mkdir(parents=True)
    return tmp_path / "config"


@pytest.fixture
def manager() -> StateManager:
    mgr = StateManager()
    mgr.initialize()
    return mgr


def _seed_old(mgr: StateManager, env: str = "fw-prod") -> int:
    """One old failed plan that is safe to delete, plus a newer one that stays."""
    long_ago = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=400)
    with mgr.SessionLocal() as s:
        for when in (long_ago, long_ago + timedelta(days=1)):
            s.add(
                Deployment(
                    environment=env,
                    command="plan",
                    status=DeploymentStatus.FAILED,
                    started_at=when,
                    completed_at=when,
                )
            )
        s.commit()
        return int(s.scalars(select(Deployment.id).order_by(Deployment.id)).first() or 0)


def _count(mgr: StateManager) -> int:
    with mgr.SessionLocal() as s:
        return len(list(s.scalars(select(Deployment.id))))


def _run(config_dir: Path, *args: str, input: str | None = None):  # type: ignore[no-untyped-def]
    return CliRunner().invoke(
        main, ["-c", str(config_dir), "state", "prune-history", *args], input=input
    )


def test_keep_days_is_required(config_dir: Path) -> None:
    assert _run(config_dir).exit_code != 0


def test_dry_run_changes_nothing(manager: StateManager, config_dir: Path, tmp_path: Path) -> None:
    _seed_old(manager)
    backup_dir = tmp_path / "backups"

    result = _run(config_dir, "--keep-days", "30", "--dry-run", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert "deployments" in result.output
    assert _count(manager) == 2
    assert not backup_dir.exists()
    assert (
        AuditLogger(session_factory=manager.SessionLocal).query(action="state_history_pruned") == []
    )


def test_yes_backs_up_deletes_and_audits(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    _seed_old(manager)
    backup_dir = tmp_path / "backups"

    result = _run(
        config_dir,
        "--keep-days",
        "30",
        "--auto-approve",
        "--vacuum",
        "--backup-dir",
        str(backup_dir),
    )

    assert result.exit_code == 0, result.output
    assert _count(manager) == 1
    assert len(list(backup_dir.glob("infrafoundry_state_*.db"))) == 1
    assert "vacuumed" in result.output
    audit = AuditLogger(session_factory=manager.SessionLocal)
    assert len(audit.query(action="state_history_pruned")) == 1
    assert audit.verify_all() == []


def test_audit_entries_go_only_with_include_audit(manager: StateManager, config_dir: Path) -> None:
    """The option reaches the prune; without it the trail is reported as kept."""
    _seed_old(manager)
    kept = _run(config_dir, "--keep-days", "30", "--dry-run")
    asked = _run(config_dir, "--keep-days", "30", "--dry-run", "--include-audit")
    assert "kept whole" in kept.output
    assert "kept whole" not in asked.output


def test_declining_the_prompt_deletes_nothing(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    _seed_old(manager)
    result = _run(config_dir, "--keep-days", "30", "--backup-dir", str(tmp_path / "b"), input="n\n")
    assert result.exit_code == 0, result.output
    assert _count(manager) == 2


def test_failed_backup_deletes_nothing(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    _seed_old(manager)
    with patch(_COPY, side_effect=OSError("disk full")):
        result = _run(config_dir, "--keep-days", "30", "--yes", "--backup-dir", str(tmp_path / "b"))
    assert result.exit_code != 0
    assert "Backup failed" in result.output
    assert _count(manager) == 2


def test_refuses_while_the_environment_is_locked(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    _seed_old(manager)
    manager.acquire_lock("fw-prod", 3600, "holder")
    for args in (["--env", "fw-prod"], []):
        result = _run(config_dir, *args, "--keep-days", "30", "--yes", "--no-backup")
        assert result.exit_code != 0
        assert "locked" in result.output
    assert _count(manager) == 2


def test_other_environments_lock_does_not_block_an_env_scoped_prune(
    manager: StateManager, config_dir: Path
) -> None:
    _seed_old(manager)
    manager.acquire_lock("fw-test", 3600, "holder")
    result = _run(config_dir, "--env", "fw-prod", "--keep-days", "30", "--yes", "--no-backup")
    assert result.exit_code == 0, result.output
    assert _count(manager) == 1


@pytest.mark.parametrize(
    ("args", "expected"),
    [(["--env", "fw-prod"], {"fw-prod"}), ([], {"fw-prod", "fw-test"})],
)
def test_holds_the_lock_of_every_affected_environment_while_it_deletes(
    manager: StateManager,
    config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    args: list[str],
    expected: set[str],
) -> None:
    _seed_old(manager)
    _seed_old(manager, "fw-test")
    seen: dict[bool, set[str]] = {}
    real = StateManager.prune_history

    def spy(self: StateManager, *a: Any, **kw: Any) -> dict[str, int]:
        seen[kw.get("dry_run", False)] = {lock.environment for lock in manager.list_locks()}
        return real(self, *a, **kw)

    monkeypatch.setattr(StateManager, "prune_history", spy)

    result = _run(config_dir, *args, "--keep-days", "30", "--yes", "--no-backup")

    assert result.exit_code == 0, result.output
    assert seen == {True: set(), False: expected}
    assert manager.list_locks() == []


def test_non_sqlite_backend_needs_no_backup_flag(manager: StateManager, config_dir: Path) -> None:
    _seed_old(manager)
    with patch(_SQLITE_PATH, return_value=None):
        refused = _run(config_dir, "--keep-days", "30", "--yes")
        vacuum = _run(config_dir, "--keep-days", "30", "--yes", "--no-backup", "--vacuum")
        ok = _run(config_dir, "--keep-days", "30", "--yes", "--no-backup")
    assert refused.exit_code != 0
    assert "not SQLite" in refused.output
    assert vacuum.exit_code != 0
    assert ok.exit_code == 0, ok.output
    assert _count(manager) == 1


def test_nothing_to_prune(manager: StateManager, config_dir: Path) -> None:
    result = _run(config_dir, "--keep-days", "30", "--yes")
    assert result.exit_code == 0, result.output
    assert "Nothing to prune" in result.output


def test_rollback_to_a_pruned_id_says_so(manager: StateManager, config_dir: Path) -> None:
    result = CliRunner().invoke(main, ["-c", str(config_dir), "infra", "rollback", "to", "999"])
    assert result.exit_code != 0
    assert "prune-history" in result.output
