"""Tests for resolving the state database password from a SOPS secret."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.engine import URL

from infrafoundry.core.state import StateManager
from infrafoundry.core.state.password_secret import (
    PASSWORD_SECRET_ENV,
    StatePasswordSecretError,
    parse_secret_reference,
    resolve_state_url,
)
from infrafoundry.core.state.urls import display_url

PG_URL = "postgresql+psycopg://infra@db.example.com:5432/infrafoundry"
REFERENCE = "secrets/state.yaml#postgres.app_password"
PASSWORD = "pw-unit-test-value"  # fake value used only to check for leaks


class _Loader:
    def __init__(self, result: Any = PASSWORD, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[Path, str, str]] = []

    def __call__(self, secrets_dir: Path, filename: str, key: str) -> Any:
        self.calls.append((secrets_dir, filename, key))
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "state.yaml").write_text("encrypted: placeholder\n")
    return tmp_path


def _env(repo: Path, reference: str = REFERENCE) -> dict[str, str]:
    return {PASSWORD_SECRET_ENV: reference, "INFRAFOUNDRY_CONFIG_REPO": str(repo)}


def test_unset_setting_returns_string_without_loading() -> None:
    loader = _Loader()
    assert resolve_state_url(PG_URL, environ={}, loader=loader) == PG_URL
    assert loader.calls == []


def test_sqlite_url_is_unchanged(repo: Path) -> None:
    loader = _Loader()
    url = "sqlite:///state.db"
    assert resolve_state_url(url, environ=_env(repo), loader=loader) == url
    assert loader.calls == []


def test_url_with_password_wins(repo: Path) -> None:
    loader = _Loader()
    url = "postgresql+psycopg://infra:inline@db.example.com/infrafoundry"
    assert resolve_state_url(url, environ=_env(repo), loader=loader) == url
    assert loader.calls == []


def test_passwordless_postgres_gets_password(repo: Path) -> None:
    loader = _Loader()
    result = resolve_state_url(PG_URL, environ=_env(repo), loader=loader)

    assert isinstance(result, URL)
    assert result.password == PASSWORD
    assert result.host == "db.example.com"
    assert loader.calls == [(repo.resolve() / "secrets", "state.yaml", "postgres.app_password")]
    assert PASSWORD not in display_url(result)


def test_numeric_password_is_stringified(repo: Path) -> None:
    result = resolve_state_url(PG_URL, environ=_env(repo), loader=_Loader(result=12345))
    assert isinstance(result, URL)
    assert result.password == "12345"


def test_resolves_against_cwd_without_config_repo(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(repo)
    loader = _Loader()
    resolve_state_url(PG_URL, environ={PASSWORD_SECRET_ENV: REFERENCE}, loader=loader)
    assert loader.calls[0][0] == repo.resolve() / "secrets"


@pytest.mark.parametrize(
    "reference",
    [
        "",
        "secrets/state.yaml",
        "#postgres.password",
        "secrets/state.yaml#",
        "secrets/state.yaml#a..b",
        "secrets/state.yaml#.a",
        "/etc/state.yaml#a.b",
        "../state.yaml#a.b",
        "secrets/../../state.yaml#a.b",
        "C:\\state.yaml#a.b",
    ],
)
def test_invalid_references_are_rejected(reference: str) -> None:
    with pytest.raises(StatePasswordSecretError):
        parse_secret_reference(reference)


def test_parse_accepts_valid_reference() -> None:
    assert parse_secret_reference(REFERENCE) == ("secrets/state.yaml", "postgres.app_password")


def test_invalid_reference_never_reaches_loader(repo: Path) -> None:
    loader = _Loader()
    with pytest.raises(StatePasswordSecretError) as info:
        resolve_state_url(PG_URL, environ=_env(repo, "../x.yaml#a"), loader=loader)
    assert loader.calls == []
    assert PASSWORD_SECRET_ENV in str(info.value)


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX symlinks")
def test_symlink_escape_is_rejected(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    (outside / "state.yaml").write_text("x: y\n")
    (repo / "link").symlink_to(outside)
    loader = _Loader()

    with pytest.raises(StatePasswordSecretError, match="outside"):
        resolve_state_url(PG_URL, environ=_env(repo, "link/state.yaml#a.b"), loader=loader)
    assert loader.calls == []


def test_missing_file(repo: Path) -> None:
    loader = _Loader()
    with pytest.raises(StatePasswordSecretError, match="does not exist"):
        resolve_state_url(PG_URL, environ=_env(repo, "secrets/none.yaml#a.b"), loader=loader)
    assert loader.calls == []


@pytest.mark.parametrize("error", [KeyError("postgres"), TypeError("not a dict")])
def test_missing_key_or_non_dict_node(repo: Path, error: Exception) -> None:
    with pytest.raises(StatePasswordSecretError, match="not present") as info:
        resolve_state_url(PG_URL, environ=_env(repo), loader=_Loader(error=error))
    assert info.value.__cause__ is None


@pytest.mark.parametrize("error", [RuntimeError(f"sops said {PASSWORD}"), OSError(PASSWORD)])
def test_decrypt_failure_hides_provider_text(repo: Path, error: Exception) -> None:
    with pytest.raises(StatePasswordSecretError, match="could not be decrypted") as info:
        resolve_state_url(PG_URL, environ=_env(repo), loader=_Loader(error=error))
    assert PASSWORD not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


@pytest.mark.parametrize("value", [None, "", True, ["a"], {"a": "b"}])
def test_bad_value_types(repo: Path, value: Any) -> None:
    with pytest.raises(StatePasswordSecretError):
        resolve_state_url(PG_URL, environ=_env(repo), loader=_Loader(result=value))


def test_state_manager_uses_secret_without_leaking(
    repo: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(PASSWORD_SECRET_ENV, REFERENCE)
    monkeypatch.setenv("INFRAFOUNDRY_CONFIG_REPO", str(repo))
    monkeypatch.setattr(
        "infrafoundry.core.state.password_secret._sops_loader",
        _Loader(),
    )
    # The default loader is bound at call time inside resolve_state_url.
    with caplog.at_level(logging.DEBUG):
        manager = StateManager(PG_URL)
    try:
        assert manager.engine.url.password == PASSWORD
        assert PASSWORD not in caplog.text
        assert PASSWORD not in display_url(manager.engine.url)
        assert PASSWORD not in repr(manager.engine)
    finally:
        manager.engine.dispose()
