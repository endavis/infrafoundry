"""``foundry config set``."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main

pytestmark = pytest.mark.unit


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def envs(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "test").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test User")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "test" / "settings.yaml").write_text("# keep\na:\n  b: 1\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")
    return root


def invoke(envs: Path, errors: list[str], *args: str) -> Any:
    orchestrator = Mock()
    orchestrator.config_manager.base_dir = envs
    orchestrator.validate_offline_errors.return_value = errors
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
    ):
        return CliRunner().invoke(main, ["config", "set", "--env", "test", *args])


def test_success_commits_the_file(envs: Path) -> None:
    result = invoke(envs, [], "settings.yaml", "a.b", "3")
    assert result.exit_code == 0, result.output
    assert "Set a.b in settings.yaml (committed)." in result.output
    assert (envs / "test" / "settings.yaml").read_text() == "# keep\na:\n  b: 3\n"
    assert _git(envs, "log", "-1", "--format=%s").strip() == "chore(test): set a.b in settings.yaml"


def test_validation_failure_exits_1_with_errors_and_reverts(envs: Path) -> None:
    result = invoke(envs, ["proxmox: bad value"], "settings.yaml", "a.b", "3")
    assert result.exit_code == 1
    assert "proxmox: bad value" in result.output
    assert (envs / "test" / "settings.yaml").read_text() == "# keep\na:\n  b: 1\n"


def test_dry_run_prints_the_diff_and_changes_nothing(envs: Path) -> None:
    result = invoke(envs, [], "settings.yaml", "a.b", "3", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "+  b: 3" in result.output
    assert "Dry run" in result.output
    assert (envs / "test" / "settings.yaml").read_text() == "# keep\na:\n  b: 1\n"


def test_no_commit_leaves_the_change_uncommitted(envs: Path) -> None:
    head = _git(envs, "rev-parse", "HEAD")
    result = invoke(envs, [], "settings.yaml", "a.b", "3", "--no-commit")
    assert result.exit_code == 0, result.output
    assert "not committed" in result.output
    assert _git(envs, "rev-parse", "HEAD") == head


def test_a_refusal_is_a_usage_style_error(envs: Path) -> None:
    result = invoke(envs, [], "../x.yaml", "a.b", "3")
    assert result.exit_code == 1
    assert "outside the environment directory" in result.output
