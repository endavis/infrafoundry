"""CLI tests for ``foundry state copy-db`` against the per-test isolated state DB."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine as real_create_engine
from sqlalchemy.exc import NoSuchModuleError

from infrafoundry.cli.main import main
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.models import DeploymentLock, DeploymentStatus, ResourceState
from infrafoundry.core.state.password_secret import resolve_state_url

_MODULE = "infrafoundry.cli.commands.state.copy_db"


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    (tmp_path / "config" / "envs" / "dev").mkdir(parents=True)
    return tmp_path / "config"


@pytest.fixture
def manager() -> StateManager:
    mgr = StateManager()
    mgr.initialize()
    dep_id = mgr.create_deployment("dev", "apply")
    mgr.update_deployment_status(dep_id, DeploymentStatus.COMPLETED)
    mgr.track_resource(dep_id, "dev", "p", "vm", "dev-vm", ResourceState.ACTIVE)
    return mgr


def _run(config_dir: Path, *args: str, input: str | None = None):  # type: ignore[no-untyped-def]
    return CliRunner().invoke(main, ["-c", str(config_dir), "state", "copy-db", *args], input=input)


def _url(path: Path) -> str:
    return f"sqlite:///{path}"


def _add_lock(mgr: StateManager, expires_in: timedelta) -> None:
    with mgr.SessionLocal() as s:
        s.add(
            DeploymentLock(
                environment="dev", locked_by="alice", expires_at=datetime.now(UTC) + expires_in
            )
        )
        s.commit()


def test_dry_run_prints_counts_and_creates_no_target(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    target = tmp_path / "copy.db"

    result = _run(config_dir, "--to", _url(target), "--dry-run")

    assert result.exit_code == 0, result.output
    assert "resources" in result.output
    assert "Dry run: nothing was changed." in result.output
    assert not target.exists()


def test_copy_succeeds_and_prints_export_lines(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    target = tmp_path / "copy.db"

    result = _run(config_dir, "--to", _url(target), "--yes")

    assert result.exit_code == 0, result.output
    assert "Verified" in result.output
    assert "export INFRAFOUNDRY_STATE_BACKEND=sqlite" in result.output
    assert "export INFRAFOUNDRY_STATE_CONNECTION=" in result.output
    copy = StateManager(_url(target))
    assert copy.list_environments() == ["dev"]
    assert manager.list_environments() == ["dev"]
    copy.cleanup()


def test_password_is_masked_in_output(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    stand_in = StateManager(_url(tmp_path / "copy.db"))
    url = "postgresql+psycopg://user:s3cret@db.example.com:5432/infrafoundry"

    with patch(f"{_MODULE}._open_target", return_value=stand_in):
        result = _run(config_dir, "--to", url, "--yes")

    assert result.exit_code == 0, result.output
    assert "s3cret" not in result.output
    assert "export INFRAFOUNDRY_STATE_BACKEND=postgresql" in result.output
    assert "user:***@db.example.com" in result.output


def test_unexpired_lock_blocks_and_names_holder(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    _add_lock(manager, timedelta(hours=1))
    target = tmp_path / "copy.db"

    result = _run(config_dir, "--to", _url(target), "--yes")

    assert result.exit_code != 0
    assert "alice" in result.output
    assert not target.exists()


def test_expired_lock_does_not_block(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    _add_lock(manager, timedelta(hours=-1))

    result = _run(config_dir, "--to", _url(tmp_path / "copy.db"), "--yes")

    assert result.exit_code == 0, result.output


def test_same_database_is_refused(manager: StateManager, config_dir: Path) -> None:
    result = _run(config_dir, "--to", _url(Path(str(manager.engine.url.database))), "--yes")

    assert result.exit_code != 0
    assert "current state database" in result.output


def test_missing_psycopg2_gives_install_and_url_hint(
    manager: StateManager, config_dir: Path
) -> None:
    def fake(url: str, **kwargs: Any) -> Any:
        if url.startswith("postgresql://"):
            raise NoSuchModuleError("Can't load plugin: sqlalchemy.dialects:postgresql.psycopg2")
        return real_create_engine(url, **kwargs)

    with patch("infrafoundry.core.state.state_manager.create_engine", fake):
        result = _run(config_dir, "--to", "postgresql://user:pw@db.example.com/x", "--yes")

    assert result.exit_code != 0
    assert "infrafoundry[postgres]" in result.output
    assert "postgresql+psycopg://" in result.output
    assert "pw@" not in result.output


def test_non_empty_target_needs_force(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    target = tmp_path / "copy.db"
    assert _run(config_dir, "--to", _url(target), "--yes").exit_code == 0

    refused = _run(config_dir, "--to", _url(target), "--yes")
    forced = _run(config_dir, "--to", _url(target), "--yes", "--force")

    assert refused.exit_code != 0
    assert "--force" in refused.output
    assert forced.exit_code == 0, forced.output


def test_target_is_read_from_environment(
    manager: StateManager,
    config_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "from-env.db"
    monkeypatch.setenv("INFRAFOUNDRY_STATE_COPY_TO", _url(target))

    result = _run(config_dir, "--yes")

    assert result.exit_code == 0, result.output
    assert target.exists()


def test_declining_the_prompt_copies_nothing(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    target = tmp_path / "copy.db"

    result = _run(config_dir, "--to", _url(target), input="n\n")

    assert result.exit_code == 0
    assert "Copy cancelled" in result.output
    assert not target.exists()


def test_target_without_password_gets_secret_and_output_hides_it(
    manager: StateManager, config_dir: Path, tmp_path: Path
) -> None:
    secret = "pw-copy-db-value"  # fake value used only to check for leaks
    seen: list[str | None] = []
    stand_in = StateManager(_url(tmp_path / "copy.db"))

    def fake_open(target_url: Any) -> StateManager:
        resolved = resolve_state_url(
            target_url.render_as_string(hide_password=False),
            environ={
                "INFRAFOUNDRY_STATE_PASSWORD_SECRET": "secrets/state.yaml#postgres.app_password",
                "INFRAFOUNDRY_CONFIG_REPO": str(config_dir),
            },
            loader=lambda _d, _f, _k: secret,
        )
        seen.append(resolved.password if not isinstance(resolved, str) else None)
        return stand_in

    (config_dir / "secrets").mkdir()
    (config_dir / "secrets" / "state.yaml").write_text("x: y\n")
    url = "postgresql+psycopg://user@db.example.com:5432/infrafoundry"
    with patch(f"{_MODULE}._open_target", side_effect=fake_open):
        result = _run(config_dir, "--to", url, "--yes")

    assert result.exit_code == 0, result.output
    assert seen == [secret]
    assert secret not in result.output
    assert "INFRAFOUNDRY_STATE_PASSWORD_SECRET" in result.output
