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


_AGE = "SOPS_AGE_KEY_FILE"


def _unset_age(monkeypatch: pytest.MonkeyPatch) -> None:
    # setenv first so monkeypatch restores the original state after the CLI sets os.environ.
    monkeypatch.setenv(_AGE, "")
    monkeypatch.delenv(_AGE)
    monkeypatch.delenv("INFRAFOUNDRY_CONFIG_REPO", raising=False)
    monkeypatch.delenv(_KEY, raising=False)


@pytest.mark.unit
class TestAgeKeyDefaultStartup:
    """Startup defaults SOPS_AGE_KEY_FILE to the config repository's secrets/age.key."""

    @staticmethod
    def _with_key(config_repo: Path) -> Path:
        key = config_repo / "secrets" / "age.key"
        key.parent.mkdir()
        key.write_text("key")
        return key

    def test_default_applied(self, config_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _unset_age(monkeypatch)
        key = self._with_key(config_repo)
        result = CliRunner().invoke(main, ["-c", str(config_repo)])
        assert result.exit_code == 0, result.output
        assert os.environ[_AGE] == str(key)

    def test_config_repo_env_var_variant(
        self, config_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _unset_age(monkeypatch)
        key = self._with_key(config_repo)
        monkeypatch.setenv("INFRAFOUNDRY_CONFIG_REPO", str(config_repo))
        result = CliRunner().invoke(main, [])
        assert result.exit_code == 0, result.output
        assert os.environ[_AGE] == str(key)

    def test_preset_wins(self, config_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _unset_age(monkeypatch)
        self._with_key(config_repo)
        monkeypatch.setenv(_AGE, "preset.key")
        result = CliRunner().invoke(main, ["-c", str(config_repo)])
        assert result.exit_code == 0, result.output
        assert os.environ[_AGE] == "preset.key"

    def test_env_file_value_wins(self, config_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _unset_age(monkeypatch)
        self._with_key(config_repo)
        with (config_repo / "infrafoundry.env").open("a") as fh:
            fh.write(f"{_AGE}=from-file.key\n")
        result = CliRunner().invoke(main, ["-c", str(config_repo)])
        assert result.exit_code == 0, result.output
        assert os.environ[_AGE] == "from-file.key"

    def test_no_key_file_stays_unset(
        self, config_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _unset_age(monkeypatch)
        result = CliRunner().invoke(main, ["-c", str(config_repo)])
        assert result.exit_code == 0, result.output
        assert _AGE not in os.environ
