"""Machine-readable CLI output is written byte for byte, not through the Rich console (#2013)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
import yaml
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.orchestrator import Orchestrator

# Longer than the 80 columns Rich wraps at, with text Rich would read as markup.
LONG = "value [x] [red]def[/red] " + "abcdefghij" * 12
assert len(LONG) > 80


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    envs = tmp_path / "config" / "envs" / "dev"
    (envs / "resources").mkdir(parents=True)
    (envs / "settings.yaml").write_text(
        yaml.safe_dump({"name": "dev", "description": LONG, "providers": ["proxmox"]})
    )
    (envs / "resources" / "vms.yaml").write_text(
        yaml.safe_dump(
            {
                "resources": [
                    {
                        "name": "vm1",
                        "provider": "proxmox",
                        "type": "vm",
                        "config": {"note": LONG},
                    }
                ]
            }
        )
    )
    return tmp_path / "config"


def test_secrets_decrypt_writes_content_exactly(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "secrets.yaml"
    target.write_text("encrypted")
    content = f"token: {LONG}\nother: '[bold]x[/bold]'\n"
    completed = Mock(returncode=0, stdout=content, stderr="")

    with patch("subprocess.run", return_value=completed):
        result = runner.invoke(main, ["secrets", "decrypt", str(target)])

    assert result.exit_code == 0
    assert result.stdout == content


def test_secrets_decrypt_adds_no_newline(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "secrets.txt"
    target.write_text("encrypted")
    completed = Mock(returncode=0, stdout="no-newline [x]", stderr="")

    with patch("subprocess.run", return_value=completed):
        result = runner.invoke(main, ["secrets", "decrypt", str(target)])

    assert result.stdout == "no-newline [x]"


def test_security_json_stdout_is_only_json(runner: CliRunner, config_dir: Path) -> None:
    payload = {"passed": True, "note": LONG}
    scan_result = MagicMock(error=None, passed=True)
    scan_result.to_dict.return_value = payload
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=Mock(spec=Orchestrator)),
        patch("infrafoundry.cli.commands.infra.security.output_root") as root,
        patch("infrafoundry.cli.commands.infra.security.SecurityScanner") as scanner_cls,
    ):
        generated = config_dir / "generated"
        (generated / "dev").mkdir(parents=True)
        root.return_value = generated
        scanner = scanner_cls.return_value
        scanner.is_available.return_value = True
        scanner.get_version.return_value = "3.0"
        scanner.scan.return_value = scan_result
        result = runner.invoke(main, ["infra", "security", "--env", "dev", "--output", "json"])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == payload
    assert "Security Scan: dev" in result.stderr
    assert "Using Checkov" in result.stderr


def test_security_json_failure_keeps_exit_code(runner: CliRunner, config_dir: Path) -> None:
    scan_result = MagicMock(error=None, passed=False)
    scan_result.to_dict.return_value = {"passed": False}
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=Mock(spec=Orchestrator)),
        patch("infrafoundry.cli.commands.infra.security.output_root") as root,
        patch("infrafoundry.cli.commands.infra.security.SecurityScanner") as scanner_cls,
    ):
        (config_dir / "generated" / "dev").mkdir(parents=True)
        root.return_value = config_dir / "generated"
        scanner = scanner_cls.return_value
        scanner.is_available.return_value = True
        scanner.get_version.return_value = None
        scanner.scan.return_value = scan_result
        result = runner.invoke(main, ["infra", "security", "--env", "dev", "-o", "json"])

    assert result.exit_code == 1
    assert json.loads(result.stdout) == {"passed": False}


def _infra_test_orchestrator(resources: list[Any]) -> Mock:
    orchestrator = Mock(spec=Orchestrator)
    orchestrator.config_manager = Mock()
    orchestrator.config_manager.load_environment.return_value.model_dump.return_value = {}
    orchestrator._load_resources = Mock(return_value=(resources, {}))
    return orchestrator


def test_infra_test_json_stdout_is_only_json(runner: CliRunner) -> None:
    results = {"passed": True, "summary": {"total": 1}, "results": [{"message": LONG}]}
    orchestrator = _infra_test_orchestrator([Mock(provider="proxmox")])
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.commands.infra.test.InfraTestRunner") as runner_cls,
    ):
        runner_cls.return_value.run.return_value = results
        result = runner.invoke(main, ["infra", "test", "--env", "dev", "--output", "json"])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == results
    assert "Infrastructure Tests: dev" in result.stderr
    assert "Running tests..." in result.stderr


def test_infra_test_json_no_resources_keeps_stdout_clean(runner: CliRunner) -> None:
    orchestrator = _infra_test_orchestrator([])
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator):
        result = runner.invoke(main, ["infra", "test", "--env", "dev", "-o", "json"])

    assert result.exit_code == 0
    assert result.stdout == ""
    assert "No resources found" in result.stderr


def _show(runner: CliRunner, config_dir: Path, *extra: str) -> Any:
    return runner.invoke(
        main, ["--config-dir", str(config_dir), "config", "show", "--env", "dev", *extra]
    )


def test_config_show_yaml_is_raw(runner: CliRunner, config_dir: Path) -> None:
    result = _show(runner, config_dir, "--format", "yaml")

    assert result.exit_code == 0
    data = yaml.safe_load(result.stdout)
    assert data["resources"][0]["config"]["note"] == LONG
    assert "╭" not in result.stdout


def test_config_show_json_is_raw(runner: CliRunner, config_dir: Path) -> None:
    result = _show(runner, config_dir, "--format", "json")

    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["resources"][0]["config"]["note"] == LONG


@pytest.mark.parametrize("fmt", ["yaml", "json"])
def test_config_show_settings_only_is_raw(runner: CliRunner, config_dir: Path, fmt: str) -> None:
    result = _show(runner, config_dir, "--settings-only", "--format", fmt)

    assert result.exit_code == 0
    loaded = yaml.safe_load(result.stdout) if fmt == "yaml" else json.loads(result.stdout)
    assert loaded["description"] == LONG


@pytest.mark.parametrize("fmt", ["yaml", "json"])
def test_config_show_no_match_warns_on_stderr(
    runner: CliRunner, config_dir: Path, fmt: str
) -> None:
    result = _show(runner, config_dir, "--format", fmt, "--provider", "nope")

    assert result.exit_code == 0
    assert result.stdout == ""
    assert "No resources found" in result.stderr


MERMAID = 'graph TD\n  A["[red]x[/red] ' + "n" * 100 + '"] --> B'


def _graph_orchestrator() -> Mock:
    orchestrator = Mock(spec=Orchestrator)
    orchestrator.build_dependency_graph.return_value.export_to_mermaid.return_value = MERMAID
    return orchestrator


def test_analyze_graph_mermaid_is_raw(runner: CliRunner) -> None:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=_graph_orchestrator()):
        result = runner.invoke(main, ["infra", "analyze", "graph", "--env", "dev"])

    assert result.exit_code == 0
    assert result.stdout == MERMAID + "\n"


def test_analyze_dependencies_mermaid_is_raw(runner: CliRunner) -> None:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=_graph_orchestrator()):
        result = runner.invoke(
            main, ["infra", "analyze", "dependencies", "--env", "dev", "--format", "mermaid"]
        )

    assert result.exit_code == 0
    assert result.stdout == MERMAID + "\n"
