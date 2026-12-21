"""Tests for the environment cache shared between ConfigManager instances (#2050)."""

import os
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yaml

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.config_manager import clear_shared_environment_cache
from infrafoundry.core.secrets.secret_manager import SecretManager
from infrafoundry.providers.mikrotik.settings import load_settings


@pytest.fixture(autouse=True)
def _age_key(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Loading secrets needs a key file to exist; the files here are plain YAML."""
    key = tmp_path_factory.mktemp("age") / "age.key"
    key.write_text("# not a real key\n")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(key))


def _write_env(base: Path, env: str = "dev", host: str = "https://192.0.2.1") -> None:
    env_dir = base / env
    env_dir.mkdir(parents=True)
    settings = {
        "name": env,
        "provider_settings": {
            "mikrotik": {"api_url": host, "username": "admin", "password": "secret://pw"}
        },
    }
    (env_dir / "settings.yaml").write_text(yaml.safe_dump(settings))
    (env_dir / "secrets.yaml").write_text(yaml.safe_dump({"pw": "hunter2"}))


def _decrypt_counter() -> tuple[list[str], Any]:
    calls: list[str] = []
    real = SecretManager.populate_environment_config

    def counting(self: SecretManager, env_config: Any) -> None:
        calls.append(self.env_name)
        real(self, env_config)

    return calls, patch.object(SecretManager, "populate_environment_config", counting)


def test_environment_decrypted_once_across_managers(tmp_path: Path) -> None:
    """Many components each build a ConfigManager; the secrets are decrypted once."""
    _write_env(tmp_path)
    calls, patcher = _decrypt_counter()
    with patcher:
        for _ in range(6):
            ConfigManager(tmp_path).load_environment("dev")
    assert len(calls) == 1


def test_settings_loaders_share_one_load(tmp_path: Path) -> None:
    """Repeated provider settings loads in a plan decrypt secrets once."""
    _write_env(tmp_path)
    calls, patcher = _decrypt_counter()
    with patcher:
        results = [load_settings(tmp_path, "dev") for _ in range(5)]
    assert len(calls) == 1
    assert all(r == results[0] for r in results)


def test_edit_is_seen_by_the_next_manager(tmp_path: Path) -> None:
    _write_env(tmp_path)
    assert ConfigManager(tmp_path).load_environment("dev").secrets == {"pw": "hunter2"}
    (tmp_path / "dev" / "secrets.yaml").write_text(yaml.safe_dump({"pw": "changed-longer"}))
    assert ConfigManager(tmp_path).load_environment("dev").secrets == {"pw": "changed-longer"}


def test_same_size_edit_is_seen_when_mtime_moves(tmp_path: Path) -> None:
    _write_env(tmp_path)
    ConfigManager(tmp_path).load_environment("dev")
    settings = tmp_path / "dev" / "settings.yaml"
    st = settings.stat()
    settings.write_text(settings.read_text().replace("https://192.0.2.1", "192.0.2.9"))
    os.utime(settings, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    env = ConfigManager(tmp_path).load_environment("dev")
    assert env.provider_settings["mikrotik"]["api_url"] == "192.0.2.9"


def test_new_and_removed_files_invalidate(tmp_path: Path) -> None:
    _write_env(tmp_path)
    (tmp_path / "dev" / "secrets.yaml").unlink()
    assert ConfigManager(tmp_path).load_environment("dev").secrets is None
    (tmp_path / "dev" / "secrets.yaml").write_text(yaml.safe_dump({"pw": "x"}))
    assert ConfigManager(tmp_path).load_environment("dev").secrets == {"pw": "x"}


def test_config_dirs_are_separate(tmp_path: Path) -> None:
    _write_env(tmp_path / "a", host="https://192.0.2.1")
    _write_env(tmp_path / "b", host="192.0.2.2")
    a = ConfigManager(tmp_path / "a").load_environment("dev")
    b = ConfigManager(tmp_path / "b").load_environment("dev")
    assert a.provider_settings["mikrotik"]["api_url"] == "https://192.0.2.1"
    assert b.provider_settings["mikrotik"]["api_url"] == "192.0.2.2"


def test_environment_variables_are_part_of_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_env(tmp_path)
    monkeypatch.delenv("INFRAFOUNDRY_IAC_TOOL", raising=False)
    default = ConfigManager(tmp_path).load_environment("dev")
    monkeypatch.setenv("INFRAFOUNDRY_IAC_TOOL", "opentofu")
    other = ConfigManager(tmp_path).load_environment("dev")
    assert other.iac_tool.value == "opentofu"
    assert default.iac_tool != other.iac_tool


def test_callers_cannot_corrupt_each_other(tmp_path: Path) -> None:
    _write_env(tmp_path)
    first = ConfigManager(tmp_path).load_environment("dev")
    first.provider_settings["mikrotik"]["api_url"] = "198.51.100.7"
    assert first.secrets is not None
    first.secrets["pw"] = "mutated"
    second = ConfigManager(tmp_path).load_environment("dev")
    assert second.provider_settings["mikrotik"]["api_url"] == "https://192.0.2.1"
    assert second.secrets == {"pw": "hunter2"}


def test_custom_secret_provider_never_shares(tmp_path: Path) -> None:
    _write_env(tmp_path)
    provider = MagicMock()
    provider.load_secret.return_value = {"pw": "from-provider"}
    ConfigManager(tmp_path).load_environment("dev")
    env = ConfigManager(tmp_path, secret_provider=provider).load_environment("dev")
    assert env.secrets == {"pw": "from-provider"}


def test_clear_shared_cache_forces_reload(tmp_path: Path) -> None:
    _write_env(tmp_path)
    calls, patcher = _decrypt_counter()
    with patcher:
        ConfigManager(tmp_path).load_environment("dev")
        clear_shared_environment_cache()
        ConfigManager(tmp_path).load_environment("dev")
    assert len(calls) == 2


def test_clear_cache_forces_reload_and_cleanup_does_not(tmp_path: Path) -> None:
    """clear_cache() reads the files again; cleaning up one manager keeps the shared entry."""
    _write_env(tmp_path)
    calls, patcher = _decrypt_counter()
    with patcher:
        first = ConfigManager(tmp_path)
        first.load_environment("dev")
        first.cleanup()
        second = ConfigManager(tmp_path)
        second.load_environment("dev")
        assert len(calls) == 1
        second.clear_cache()
        second.load_environment("dev")
    assert len(calls) == 2


def test_replaced_file_with_the_same_size_and_mtime_is_seen(tmp_path: Path) -> None:
    """A file moved over the old one changes the inode, whatever its times say."""
    _write_env(tmp_path)
    ConfigManager(tmp_path).load_environment("dev")
    secrets = tmp_path / "dev" / "secrets.yaml"
    st = secrets.stat()
    new = tmp_path / "new-secrets.yaml"
    new.write_text(yaml.safe_dump({"pw": "hunter3"}))
    os.utime(new, ns=(st.st_atime_ns, st.st_mtime_ns))
    new.replace(secrets)
    assert ConfigManager(tmp_path).load_environment("dev").secrets == {"pw": "hunter3"}
