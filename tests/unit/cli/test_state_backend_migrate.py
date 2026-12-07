"""CLI tests for ``foundry state backend migrate`` (#1794)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yaml
from click.testing import CliRunner, Result

from infrafoundry.cli.main import main
from infrafoundry.core.backend_migration import ProviderMigration


def _config(tmp_path: Path, *, remote: bool = True) -> Path:
    config_dir = tmp_path / "config"
    env_dir = config_dir / "envs" / "dev"
    env_dir.mkdir(parents=True)
    settings: dict[str, Any] = {"name": "dev"}
    if remote:
        settings["backend"] = {
            "type": "s3",
            "s3": {
                "bucket": "example-tfstate",
                "key": "dev/terraform.tfstate",
                "region": "us-east-1",
            },
        }
    (env_dir / "settings.yaml").write_text(yaml.dump(settings), encoding="utf-8")
    return config_dir


def _invoke(config_dir: Path, *args: str, input_text: str | None = None) -> Result:
    return CliRunner().invoke(
        main,
        ["-c", str(config_dir), "state", "backend", "migrate", "--env", "dev", *args],
        input=input_text,
    )


def _would(pid: str = "pve") -> ProviderMigration:
    return ProviderMigration(pid, "would_migrate", resources=3, location="dev/terraform.tfstate")


def _done(pid: str = "pve") -> ProviderMigration:
    return ProviderMigration(
        pid, "migrated", resources=3, location="dev/terraform.tfstate", backup=Path("x.backup")
    )


@pytest.fixture
def patched() -> Any:
    """Patch the orchestrator's providers and the migrator; yield (providers, run)."""
    with (
        patch(
            "infrafoundry.core.orchestrator.Orchestrator.backend_providers",
            return_value={"pve": MagicMock()},
        ) as providers,
        patch("infrafoundry.core.backend_migration.BackendMigrator.run") as run,
        patch("infrafoundry.core.orchestrator.Orchestrator.environment_lock") as lock,
    ):
        yield providers, run, lock


@pytest.mark.unit
def test_to_local_is_rejected(tmp_path: Path) -> None:
    result = _invoke(_config(tmp_path), "--to", "local")
    assert result.exit_code != 0
    assert "not supported" in result.output


@pytest.mark.unit
def test_from_remote_is_rejected(tmp_path: Path) -> None:
    result = _invoke(_config(tmp_path), "--from", "s3")
    assert result.exit_code != 0
    assert "Only local state" in result.output


@pytest.mark.unit
def test_no_remote_backend_configured(tmp_path: Path) -> None:
    result = _invoke(_config(tmp_path, remote=False))
    assert result.exit_code != 0
    assert "No remote backend configured" in result.output


@pytest.mark.unit
def test_to_must_match_configured_backend(tmp_path: Path) -> None:
    result = _invoke(_config(tmp_path), "--to", "gcs")
    assert result.exit_code != 0
    assert "does not match" in result.output


@pytest.mark.unit
def test_dry_run_prints_table_and_does_not_migrate(tmp_path: Path, patched: Any) -> None:
    _, run, lock = patched
    run.return_value = [_would()]
    result = _invoke(_config(tmp_path), "--dry-run")
    assert result.exit_code == 0, result.output
    assert "would_migrate" in result.output
    run.assert_called_once()
    assert run.call_args.kwargs["dry_run"] is True
    lock.assert_not_called()


@pytest.mark.unit
def test_auto_approve_migrates_without_prompt(tmp_path: Path, patched: Any) -> None:
    _, run, lock = patched
    run.side_effect = [[_would()], [_done()]]
    result = _invoke(_config(tmp_path), "--auto-approve")
    assert result.exit_code == 0, result.output
    assert run.call_count == 2
    assert run.call_args.kwargs["dry_run"] is False
    lock.assert_called_once_with("dev")
    assert "Migrated 1 provider" in result.output


@pytest.mark.unit
def test_declined_confirmation_migrates_nothing(tmp_path: Path, patched: Any) -> None:
    _, run, lock = patched
    run.return_value = [_would()]
    result = _invoke(_config(tmp_path), input_text="n\n")
    assert result.exit_code == 0
    assert "cancelled" in result.output
    run.assert_called_once()
    lock.assert_not_called()


@pytest.mark.unit
def test_nothing_to_migrate_does_not_prompt(tmp_path: Path, patched: Any) -> None:
    _, run, _ = patched
    run.return_value = [ProviderMigration("pve", "skipped", detail="no local state")]
    result = _invoke(_config(tmp_path))
    assert result.exit_code == 0
    assert "Nothing to migrate" in result.output
    run.assert_called_once()


@pytest.mark.unit
def test_failed_provider_exits_non_zero_with_error(tmp_path: Path, patched: Any) -> None:
    _, run, _ = patched
    failed = ProviderMigration("pve", "failed", resources=3, detail="init exploded")
    run.side_effect = [[_would()], [failed]]
    result = _invoke(_config(tmp_path), "--auto-approve")
    assert result.exit_code != 0
    assert "init exploded" in result.output
    assert "Remaining providers were not touched" in result.output


@pytest.mark.unit
def test_provider_filter_is_passed_through(tmp_path: Path, patched: Any) -> None:
    providers, run, _ = patched
    run.return_value = [_would()]
    result = _invoke(_config(tmp_path), "--dry-run", "-P", "pve", "-P", "other")
    assert result.exit_code == 0, result.output
    assert providers.call_args.args == ("dev", ["pve", "other"])


def _long_backup(tmp_path: Path) -> Path:
    return tmp_path / ("nested-directory-name" * 3) / "terraform.tfstate.pre-migrate.backup"


@pytest.mark.unit
def test_backup_path_is_printed_outside_the_table_on_one_line(
    tmp_path: Path, patched: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib

    from rich.console import Console as RichConsole

    from infrafoundry.cli.utils import InfraFoundryConsole

    backend_module = importlib.import_module("infrafoundry.cli.commands.state.backend")
    monkeypatch.setattr(backend_module, "console", InfraFoundryConsole(RichConsole(width=80)))
    backup = _long_backup(tmp_path)
    assert len(str(backup)) > 80
    done = ProviderMigration(
        "pve", "migrated", resources=3, location="dev/terraform.tfstate", backup=backup
    )
    _, run, _ = patched
    run.side_effect = [[_would()], [done]]
    result = _invoke(_config(tmp_path), "--auto-approve")
    assert result.exit_code == 0, result.output
    table_lines = [ln for ln in result.output.splitlines() if ln.startswith(("│", "┃", "┏", "└"))]
    assert not any("pre-migrate" in ln for ln in table_lines)
    assert f"Backup for pve: {backup}" in result.output.splitlines()


@pytest.mark.unit
def test_one_backup_line_per_provider_with_a_backup(tmp_path: Path, patched: Any) -> None:
    _, run, _ = patched
    results = [
        ProviderMigration("pve", "migrated", resources=1, backup=tmp_path / "a.backup"),
        ProviderMigration("dns", "migrated", resources=1, backup=tmp_path / "b.backup"),
        ProviderMigration("fw", "skipped", detail="no local state"),
    ]
    run.side_effect = [[_would()], results]
    result = _invoke(_config(tmp_path), "--auto-approve")
    assert result.exit_code == 0, result.output
    assert result.output.count("Backup for ") == 2
    assert "Backup for fw" not in result.output


@pytest.mark.unit
def test_no_backup_line_without_a_backup(tmp_path: Path, patched: Any) -> None:
    _, run, _ = patched
    run.return_value = [_would()]
    result = _invoke(_config(tmp_path), "--dry-run")
    assert result.exit_code == 0, result.output
    assert "Backup for" not in result.output
