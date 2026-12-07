"""CLI startup reads the config repository's ``infrafoundry.env``."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.state import StateManager

_KEY = "INFRAFOUNDRY_STATE_CONNECTION"


@pytest.fixture
def config_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "config"
    (repo / "envs").mkdir(parents=True)
    db = tmp_path / "from-file.db"
    (repo / "infrafoundry.env").write_text(f"{_KEY}=sqlite:///{db.as_posix()}\n")
    return repo


@pytest.mark.unit
class TestConfigEnvStartup:
    """Startup wiring of ``load_config_env``."""

    def test_state_connection_from_file_reaches_state_manager(
        self, config_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(_KEY, raising=False)
        result = CliRunner().invoke(main, ["-c", str(config_repo)])
        assert result.exit_code == 0, result.output
        assert StateManager().engine.url.database == (tmp_path / "from-file.db").as_posix()

    def test_preset_value_wins(self, config_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_KEY, "sqlite:///preset.db")
        result = CliRunner().invoke(main, ["-c", str(config_repo)])
        assert result.exit_code == 0, result.output
        assert StateManager().engine.url.database == "preset.db"

    def test_config_repo_env_var_works(
        self, config_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(_KEY, raising=False)
        monkeypatch.setenv("INFRAFOUNDRY_CONFIG_REPO", str(config_repo))
        result = CliRunner().invoke(main, [])
        assert result.exit_code == 0, result.output
        assert "from-file.db" in StateManager().engine.url.render_as_string()

    def test_no_repo_reads_nothing(
        self,
        config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.delenv(_KEY, raising=False)
        monkeypatch.delenv("INFRAFOUNDRY_CONFIG_REPO", raising=False)
        monkeypatch.chdir(config_repo)
        result = CliRunner().invoke(main, [])
        assert result.exit_code == 0, result.output
        assert _KEY not in os.environ
