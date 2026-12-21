"""Unit tests for the 'infra move-package' CLI command."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.exceptions import PackageNotFoundError


@pytest.fixture
def cli_runner() -> CliRunner:
    """Fixture for invoking CLI commands."""
    return CliRunner()


def test_required_options(cli_runner: CliRunner) -> None:
    """Required options are enforced."""
    result = cli_runner.invoke(main, ["infra", "move-package"])
    assert result.exit_code != 0
    assert "Missing option" in result.output or "required" in result.output.lower()


def test_requires_config_dir(cli_runner: CliRunner) -> None:
    """Command errors when no config directory is configured."""
    result = cli_runner.invoke(
        main,
        ["infra", "move-package", "--env", "prod", "--package", "foo", "--to-env", "staging"],
    )
    assert result.exit_code != 0
    assert "config" in result.output.lower() or "Error" in result.output


def test_dry_run_shows_actions(cli_runner: CliRunner, tmp_path: Path) -> None:
    """--dry-run shows planned actions via mocked PackageMover."""
    mock_result = {
        "dry_run": True,
        "actions": [
            "Found package 'my-cluster' at /some/path (provider: proxmox)",
            "Move config: /source -> /target",
        ],
        "source_path": "/source",
        "target_path": "/target",
        "provider": "proxmox",
        "state_addresses": [],
    }

    with patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mock_mover_cls:
        mock_instance = MagicMock()
        mock_instance.execute.return_value = mock_result
        mock_mover_cls.return_value = mock_instance

        result = cli_runner.invoke(
            main,
            [
                "-c",
                str(tmp_path),
                "infra",
                "move-package",
                "--env",
                "prod",
                "--package",
                "my-cluster",
                "--to-env",
                "staging",
                "--dry-run",
            ],
        )

    assert result.exit_code == 0
    assert "dry run" in result.output.lower()


def test_success_with_mocked_mover(cli_runner: CliRunner, tmp_path: Path) -> None:
    """Successful move with mocked PackageMover."""
    mock_result = {
        "dry_run": False,
        "actions": [],
        "source_path": "/source",
        "target_path": "/target",
        "provider": "proxmox",
        "state_addresses": ["proxmox_virtual_environment_vm.web_01"],
        "state_rm_results": [{"address": "proxmox_virtual_environment_vm.web_01", "success": True}],
        "state_db_updated": True,
    }

    with patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mock_mover_cls:
        mock_instance = MagicMock()
        mock_instance.execute.return_value = mock_result
        mock_mover_cls.return_value = mock_instance

        result = cli_runner.invoke(
            main,
            [
                "-c",
                str(tmp_path),
                "infra",
                "move-package",
                "--env",
                "prod",
                "--package",
                "my-cluster",
                "--to-env",
                "staging",
            ],
        )

    assert result.exit_code == 0
    assert "proxmox" in result.output.lower()


def test_package_not_found_error(cli_runner: CliRunner, tmp_path: Path) -> None:
    """PackageNotFoundError is reported as CLI error."""
    with patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mock_mover_cls:
        mock_instance = MagicMock()
        mock_instance.execute.side_effect = PackageNotFoundError("Package 'foo' not found")
        mock_mover_cls.return_value = mock_instance

        result = cli_runner.invoke(
            main,
            [
                "-c",
                str(tmp_path),
                "infra",
                "move-package",
                "--env",
                "prod",
                "--package",
                "foo",
                "--to-env",
                "staging",
            ],
        )

    assert result.exit_code != 0
    assert "not found" in result.output.lower() or "Error" in result.output


def test_relative_output_dir_is_made_absolute(
    cli_runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative INFRAFOUNDRY_OUTPUT_DIR reaches PackageMover as an absolute path (#1716)."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INFRAFOUNDRY_OUTPUT_DIR", "rel")
    with patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mover_cls:
        mover_cls.return_value.execute.return_value = {
            "dry_run": True,
            "actions": [],
            "source_path": "s",
            "target_path": "t",
            "provider": "p",
            "state_addresses": [],
        }
        cli_runner.invoke(
            main,
            [
                "-c",
                str(tmp_path),
                "infra",
                "move-package",
                "--env",
                "a",
                "--package",
                "p",
                "--to-env",
                "b",
                "--dry-run",
            ],
        )

    assert mover_cls.call_args.kwargs["generated_dir"] == (tmp_path / "rel").resolve()


def _invoke(cli_runner: CliRunner, tmp_path: Path) -> Any:
    return cli_runner.invoke(
        main,
        [
            "-c",
            str(tmp_path),
            "infra",
            "move-package",
            "--env",
            "prod",
            "--package",
            "web-01",
            "--to-env",
            "staging",
        ],
    )


def test_reports_moved_resources_and_loads_both_environments(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    """The moved count is printed and both environments' credentials are loaded (#1862)."""
    result_data = {
        "dry_run": False,
        "actions": [],
        "source_path": "s",
        "target_path": "t",
        "provider": "proxmox",
        "state_addresses": {"proxmox": ["terraform_data.web_01"]},
        "state_rm_count": 0,
        "state_move_count": 3,
        "state_db_updated": False,
    }
    with (
        patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mover_cls,
        patch("infrafoundry.cli.main._load_env_credentials") as load_credentials,
    ):
        mover_cls.return_value.execute.return_value = result_data
        result = _invoke(cli_runner, tmp_path)

    assert result.exit_code == 0
    assert "Moved 3 resource(s) between terraform states" in result.output
    assert [c.args[0] for c in load_credentials.call_args_list] == ["prod", "staging"]
    assert mover_cls.call_args.kwargs["target_backend"] is not None


def test_orchestrator_is_built_only_when_the_adapter_needs_it(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    """Building the mover does not build an orchestrator (#1862)."""
    with (
        patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mover_cls,
        patch("infrafoundry.cli.main._get_orchestrator") as get_orchestrator,
    ):
        mover_cls.return_value.execute.return_value = {
            "dry_run": True,
            "actions": [],
            "source_path": "s",
            "target_path": "t",
            "provider": "p",
            "state_addresses": {},
        }
        result = _invoke(cli_runner, tmp_path)

    assert result.exit_code == 0
    get_orchestrator.assert_not_called()


def _move_args(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "-c",
        str(tmp_path),
        "infra",
        "move-package",
        "--env",
        "prod",
        "--package",
        "my-cluster",
        "--to-env",
        "dev",
        *extra,
    ]


def test_move_holds_both_environment_locks_while_it_moves(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    """A real move holds the locks of both environments, and releases them (#2046)."""
    from infrafoundry.core.state import StateManager

    manager = StateManager()
    manager.initialize()
    held: list[list[str]] = []

    def execute(**_kwargs: Any) -> dict[str, Any]:
        held.append(sorted(lock.environment for lock in manager.list_locks()))
        return {"dry_run": False, "actions": [], "provider": "proxmox"}

    with patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mover_cls:
        mover_cls.return_value.execute.side_effect = execute
        result = cli_runner.invoke(main, _move_args(tmp_path))

    assert result.exit_code == 0, result.output
    assert held == [["dev", "prod"]]
    assert manager.list_locks() == []


def test_dry_run_move_takes_no_lock(cli_runner: CliRunner, tmp_path: Path) -> None:
    """A dry run changes nothing and takes no lock."""
    from infrafoundry.core.state import StateManager

    manager = StateManager()
    manager.initialize()
    held: list[int] = []

    def execute(**_kwargs: Any) -> dict[str, Any]:
        held.append(len(manager.list_locks()))
        return {"dry_run": True, "actions": [], "provider": "proxmox"}

    with patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mover_cls:
        mover_cls.return_value.execute.side_effect = execute
        result = cli_runner.invoke(main, _move_args(tmp_path, "--dry-run"))

    assert result.exit_code == 0, result.output
    assert held == [0]


def test_move_refused_when_the_target_environment_is_locked(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    """A held lock on either environment stops the move, and the first lock is released."""
    from infrafoundry.core.state import StateManager

    manager = StateManager()
    manager.initialize()
    manager.acquire_lock("prod", 3600, "alice@host:1")

    with patch("infrafoundry.cli.commands.infra.move_package.PackageMover") as mover_cls:
        result = cli_runner.invoke(main, _move_args(tmp_path))

    assert result.exit_code != 0
    assert "locked by alice@host:1" in result.output
    mover_cls.return_value.execute.assert_not_called()
    # "dev" sorts first, was taken, and must not stay behind.
    assert [lock.environment for lock in manager.list_locks()] == ["prod"]
