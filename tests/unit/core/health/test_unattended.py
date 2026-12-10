"""Preflight of unattended health runs (#1756)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from infrafoundry.core.config.models import EnvironmentConfig, SecretBackendsConfig
from infrafoundry.core.health.unattended import age_key_problem, backend_problems

ENCRYPTED = "a: ENC[AES256_GCM,data:xx]\nsops:\n  version: 3.9\n"


def _env_dir(tmp_path: Path, *, encrypted: bool = True) -> Path:
    env_dir = tmp_path / "envs" / "prod"
    env_dir.mkdir(parents=True)
    (env_dir / "secrets.yaml").write_text(ENCRYPTED if encrypted else "a: 1\n", encoding="utf-8")
    return env_dir


def test_no_encrypted_yaml_is_no_problem(tmp_path: Path) -> None:
    assert age_key_problem(_env_dir(tmp_path, encrypted=False), {}, tmp_path) is None


def test_missing_key_is_a_problem(tmp_path: Path) -> None:
    problem = age_key_problem(_env_dir(tmp_path), {}, tmp_path / "home")
    assert problem is not None
    assert "no age key" in problem


def test_env_age_key_file_is_found(tmp_path: Path) -> None:
    env_dir = _env_dir(tmp_path)
    (env_dir / "age.key").write_text("AGE-SECRET-KEY-1ABC\n", encoding="utf-8")
    assert age_key_problem(env_dir, {}, tmp_path / "home") is None


def test_sops_age_key_variable_and_default_location(tmp_path: Path) -> None:
    env_dir = _env_dir(tmp_path)
    assert age_key_problem(env_dir, {"SOPS_AGE_KEY": "AGE-SECRET-KEY-1ABC"}, tmp_path) is None
    keys = tmp_path / "xdg" / "sops" / "age" / "keys.txt"
    keys.parent.mkdir(parents=True)
    keys.write_text("AGE-SECRET-KEY-1ABC\n", encoding="utf-8")
    assert age_key_problem(env_dir, {"XDG_CONFIG_HOME": str(tmp_path / "xdg")}, tmp_path) is None
    home_keys = tmp_path / "home" / ".config" / "sops" / "age" / "keys.txt"
    home_keys.parent.mkdir(parents=True)
    home_keys.write_text("AGE-SECRET-KEY-1ABC\n", encoding="utf-8")
    assert age_key_problem(env_dir, {}, tmp_path / "home") is None


def test_passphrase_protected_key_is_a_problem(tmp_path: Path) -> None:
    env_dir = _env_dir(tmp_path)
    key = tmp_path / "protected.txt"
    key.write_text("age-encryption.org/v1\n-> scrypt\n", encoding="utf-8")
    problem = age_key_problem(env_dir, {"SOPS_AGE_KEY_FILE": str(key)}, tmp_path)
    assert problem is not None
    assert "interactive" in problem
    key.write_text("-----BEGIN AGE ENCRYPTED FILE-----\nxx\n", encoding="utf-8")
    assert age_key_problem(env_dir, {"SOPS_AGE_KEY_FILE": str(key)}, tmp_path) is not None


def test_env_key_takes_precedence_over_variable(tmp_path: Path) -> None:
    env_dir = _env_dir(tmp_path)
    (env_dir / "age.key").write_text("AGE-SECRET-KEY-1ABC\n", encoding="utf-8")
    protected = tmp_path / "protected.txt"
    protected.write_text("age-encryption.org/v1\n", encoding="utf-8")
    assert age_key_problem(env_dir, {"SOPS_AGE_KEY_FILE": str(protected)}, tmp_path) is None


def _bitwarden_env() -> EnvironmentConfig:
    backends = SecretBackendsConfig.model_validate(
        {"bitwarden": {"server": "https://vault.example.com"}}
    )
    return EnvironmentConfig(name="prod", secret_backends=backends)


def test_no_backend_has_no_problem() -> None:
    assert backend_problems(EnvironmentConfig(name="prod")) == []


def test_bitwarden_missing_bw_and_credentials(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    for var in ("BW_CLIENTID", "BW_CLIENTSECRET", "BW_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    with patch("infrafoundry.core.health.unattended.shutil.which", return_value=None):
        problems = backend_problems(_bitwarden_env())
    assert any("not on PATH" in p for p in problems)
    assert any("client_id" in p for p in problems)


def test_bitwarden_ready(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    for var in ("BW_CLIENTID", "BW_CLIENTSECRET", "BW_PASSWORD"):
        monkeypatch.setenv(var, "value-123456")
    with patch("infrafoundry.core.health.unattended.shutil.which", return_value="/usr/bin/bw"):
        assert backend_problems(_bitwarden_env()) == []


def test_config_repo_default_key_is_found(tmp_path: Path) -> None:
    env_dir = _env_dir(tmp_path)
    assert age_key_problem(env_dir, {}, tmp_path / "home", config_repo=tmp_path) is not None
    default = tmp_path / "secrets" / "age.key"
    default.parent.mkdir()
    default.write_text("AGE-SECRET-KEY-1ABC\n", encoding="utf-8")
    assert age_key_problem(env_dir, {}, tmp_path / "home", config_repo=tmp_path) is None
    default.write_text("age-encryption.org/v1\n", encoding="utf-8")
    problem = age_key_problem(env_dir, {}, tmp_path / "home", config_repo=tmp_path)
    assert problem is not None
    assert "interactive" in problem
