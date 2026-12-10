"""``foundry secrets set``."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.config_edit import ConfigEditor
from tests.unit.core.certs.fakes import FakeSopsRun

pytestmark = pytest.mark.unit

_CLI = "infrafoundry.cli.commands.secrets.secrets"
SENTINEL = "sentinel-secret-value-5555"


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
    (root / "test" / "secrets.yaml").write_text(
        json.dumps({"note": "sops: ENC[AES256_GCM,fake]", "variables": {}})
    )
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")
    return root


def invoke(
    envs: Path,
    *args: str,
    stdin: str | None = None,
    tty: bool = False,
    errors: list[str] | None = None,
) -> tuple[Any, FakeSopsRun]:
    sops = FakeSopsRun()
    orchestrator = Mock()
    orchestrator.config_manager.base_dir = envs

    def build(_orch: Any, env: str) -> ConfigEditor:
        return ConfigEditor(envs / env, env, lambda: list(errors or []), run=sops)

    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
        patch(f"{_CLI}.build_editor", side_effect=build),
        patch(f"{_CLI}._stdin_is_tty", return_value=tty),
    ):
        result = CliRunner().invoke(main, ["secrets", "set", "--env", "test", *args], input=stdin)
    return result, sops


def test_stdin_value_is_stored_committed_and_never_printed(envs: Path) -> None:
    result, sops = invoke(envs, "secrets.yaml", "variables.token", stdin=SENTINEL + "\n")
    assert result.exit_code == 0, result.output
    assert "Set variables.token in secrets.yaml (committed)." in result.output
    assert SENTINEL not in result.output
    assert json.loads(sops.calls[0][1]["input"]) == SENTINEL
    assert SENTINEL not in _git(envs, "log", "-1", "--format=%B")


def test_a_value_argument_is_a_usage_error(envs: Path) -> None:
    result, _ = invoke(envs, "secrets.yaml", "variables.token", SENTINEL)
    assert result.exit_code == 2


def test_tty_uses_the_hidden_prompt_with_confirmation(envs: Path) -> None:
    with patch(f"{_CLI}.click.prompt", return_value=SENTINEL) as prompt:
        result, sops = invoke(envs, "secrets.yaml", "variables.token", tty=True)
    assert result.exit_code == 0, result.output
    prompt.assert_called_once_with("Value", hide_input=True, confirmation_prompt=True)
    assert json.loads(sops.calls[0][1]["input"]) == SENTINEL


def test_empty_value_is_refused(envs: Path) -> None:
    result, sops = invoke(envs, "secrets.yaml", "variables.token", stdin="\n")
    assert result.exit_code == 1
    assert "empty" in result.output
    assert sops.calls == []


def test_dry_run_reads_no_value_and_writes_nothing(envs: Path) -> None:
    head = _git(envs, "rev-parse", "HEAD")
    result, sops = invoke(envs, "secrets.yaml", "variables.token", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "Dry run" in result.output
    assert sops.calls == []
    assert _git(envs, "rev-parse", "HEAD") == head


def test_validation_failure_exits_1_and_reverts(envs: Path) -> None:
    before = (envs / "test" / "secrets.yaml").read_bytes()
    result, _ = invoke(
        envs, "secrets.yaml", "variables.token", stdin=SENTINEL, errors=["proxmox: bad"]
    )
    assert result.exit_code == 1
    assert "proxmox: bad" in result.output
    assert SENTINEL not in result.output
    assert (envs / "test" / "secrets.yaml").read_bytes() == before
