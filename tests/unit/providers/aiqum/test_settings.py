"""AIQUM provider settings: offline checks, trust modes, paths and loading."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.connect_address import connect_addresses, reset_for_tests
from infrafoundry.providers.aiqum import settings as aiqum_settings
from infrafoundry.providers.aiqum.settings import (
    DEFAULT_SPEC_DIR,
    AiqumSettings,
    AiqumSettingsError,
    load_settings,
    settings_from_mapping,
    settings_problems,
    spec_file_for,
)

from .conftest import RAW_SETTINGS

pytestmark = pytest.mark.unit

RESOLVED: dict[str, Any] = {**RAW_SETTINGS, "username": "user-example", "password": "pw-example"}


def _problems(**changes: Any) -> list[str]:
    raw = {**RAW_SETTINGS, **changes}
    return settings_problems({k: v for k, v in raw.items() if v is not None})


def test_valid_settings_have_no_problems() -> None:
    assert settings_problems(dict(RAW_SETTINGS)) == []


def test_missing_keys_are_named_with_the_aiqum_prefix() -> None:
    problems = settings_problems({"tls_fingerprint": RAW_SETTINGS["tls_fingerprint"]})
    assert problems == ["provider_settings.aiqum is missing: host, username, password"]


def test_unknown_keys_and_a_url_host_are_rejected() -> None:
    assert any("unknown key(s): color" in p for p in _problems(color="red"))
    assert any("without a scheme or path" in p for p in _problems(host="https://aiqum.example.com"))


def test_plaintext_credentials_are_rejected_without_echoing_them() -> None:
    problems = _problems(password="plain-text-value")
    assert any("password must be a secret:// reference" in p for p in problems)
    assert not any("plain-text-value" in p for p in problems)


def test_a_trust_mode_is_required_and_the_message_says_server() -> None:
    problems = _problems(tls_fingerprint=None)
    assert any("tls_fingerprint (the server's SHA-256" in p for p in problems)
    assert _problems(tls_fingerprint=None, verify_ssl=False) == []
    assert _problems(tls_fingerprint=None, verify_ssl=True) == []
    assert _problems(tls_fingerprint=None, ca_bundle="certs/ca.pem") == []


@pytest.mark.parametrize("extra", [{"ca_bundle": "ca.pem"}, {"verify_ssl": True}])
def test_pin_with_chain_validation_is_rejected(extra: dict[str, Any]) -> None:
    assert any("tls_fingerprint cannot be combined" in p for p in _problems(**extra))


@pytest.mark.parametrize("bad", [0, 601, True, "10"])
def test_timeout_is_checked(bad: Any) -> None:
    assert any("timeout" in p for p in _problems(timeout=bad))


def test_defaults_pin_normalization_and_spec_path() -> None:
    settings = settings_from_mapping(RESOLVED)
    assert settings.fingerprint == "ab" * 32
    assert settings.timeout == 30
    assert settings.api_spec_dir == Path(DEFAULT_SPEC_DIR).expanduser()
    assert not settings.unverified
    assert settings.spec_file == settings.api_spec_dir / "aiqum" / "all.json"
    assert settings.connection_params().spec_file == settings.spec_file


def test_opt_out_is_recorded() -> None:
    raw = {k: v for k, v in RESOLVED.items() if k != "tls_fingerprint"}
    assert settings_from_mapping({**raw, "verify_ssl": False}).unverified
    assert not settings_from_mapping({**raw, "verify_ssl": True}).unverified


def test_relative_paths_resolve_against_the_config_dir(tmp_path: Path) -> None:
    raw = {k: v for k, v in RESOLVED.items() if k != "tls_fingerprint"}
    settings = settings_from_mapping(
        {**raw, "ca_bundle": "certs/ca.pem", "api_spec_dir": "apis"}, config_dir=tmp_path
    )
    assert settings.ca_bundle == tmp_path / "certs" / "ca.pem"
    assert settings.api_spec_dir == tmp_path / "apis"
    assert spec_file_for({"api_spec_dir": "apis"}, tmp_path) == tmp_path / "apis/aiqum/all.json"


def test_repr_hides_the_credentials() -> None:
    text = repr(settings_from_mapping(RESOLVED))
    assert "pw-example" not in text and "user-example" not in text


def test_invalid_mapping_error_names_keys_not_values() -> None:
    with pytest.raises(AiqumSettingsError) as caught:
        settings_from_mapping({**RESOLVED, "timeout": "secret-looking-value"})
    assert "timeout" in str(caught.value) and "secret-looking-value" not in str(caught.value)


def _env(raw: dict[str, Any] | None) -> MagicMock:
    env = MagicMock()
    env.provider_settings = {"aiqum": raw} if raw is not None else {}
    return env


def test_load_resolves_secret_references(tmp_path: Path) -> None:
    with (
        patch.object(aiqum_settings, "ConfigManager") as manager,
        patch.object(aiqum_settings, "resolved_provider_settings", return_value=dict(RESOLVED)),
    ):
        manager.return_value.load_environment.return_value = _env(dict(RAW_SETTINGS))
        loaded = load_settings(tmp_path, "test")
    assert isinstance(loaded, AiqumSettings) and loaded.password == "pw-example"


def test_load_without_settings_raises(tmp_path: Path) -> None:
    with patch.object(aiqum_settings, "ConfigManager") as manager:
        manager.return_value.load_environment.return_value = _env(None)
        with pytest.raises(AiqumSettingsError, match=r"provider_settings\.aiqum"):
            load_settings(tmp_path, "test")


def test_load_with_plaintext_secret_raises_before_resolving(tmp_path: Path) -> None:
    with (
        patch.object(aiqum_settings, "ConfigManager") as manager,
        patch.object(aiqum_settings, "resolved_provider_settings") as resolve,
    ):
        manager.return_value.load_environment.return_value = _env(
            {**RAW_SETTINGS, "password": "plain"}
        )
        with pytest.raises(AiqumSettingsError, match="secret://"):
            load_settings(tmp_path, "test")
    resolve.assert_not_called()


@pytest.fixture(autouse=True)
def _clean_overrides() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def _load(tmp_path: Path) -> AiqumSettings:
    with (
        patch.object(aiqum_settings, "ConfigManager") as manager,
        patch.object(aiqum_settings, "resolved_provider_settings", return_value=dict(RESOLVED)),
    ):
        manager.return_value.load_environment.return_value = _env(dict(RAW_SETTINGS))
        return load_settings(tmp_path, "test")


def test_connect_address_override_replaces_only_the_host(tmp_path: Path) -> None:
    with connect_addresses({"aiqum": "192.0.2.10"}):
        loaded = _load(tmp_path)
    assert loaded.host == "192.0.2.10"
    assert loaded.connection_params().host == "192.0.2.10"
    assert (loaded.username, loaded.password) == ("user-example", "pw-example")
    assert loaded.fingerprint == _load(tmp_path).fingerprint
    assert loaded.timeout == _load(tmp_path).timeout


def test_without_an_override_the_configured_host_is_kept(tmp_path: Path) -> None:
    assert _load(tmp_path).host == "aiqum.example.com"


def test_an_override_for_another_provider_is_ignored(tmp_path: Path) -> None:
    with connect_addresses({"opnsense": "192.0.2.1"}):
        assert _load(tmp_path).host == "aiqum.example.com"


def test_an_ipv6_override_is_stored_unbracketed(tmp_path: Path) -> None:
    with connect_addresses({"aiqum": "2001:db8::10"}):
        assert _load(tmp_path).host == "2001:db8::10"


def test_an_override_keeps_the_configured_host_for_the_certificate_check(tmp_path: Path) -> None:
    with connect_addresses({"aiqum": "192.0.2.10"}):
        loaded = _load(tmp_path)
    assert loaded.configured_host == "aiqum.example.com"
    # The fixture pins a fingerprint, which does not depend on the host name.
    assert loaded.fingerprint is not None
    assert loaded.connection_params().check_host_name is None
    unpinned = replace(loaded, fingerprint=None, verify_ssl=True)
    assert unpinned.connection_params().check_host_name == "aiqum.example.com"


def test_without_an_override_there_is_no_host_name_check(tmp_path: Path) -> None:
    loaded = _load(tmp_path)
    assert loaded.configured_host is None
    assert loaded.connection_params().check_host_name is None


def test_check_host_name_rules() -> None:
    base = AiqumSettings(host="192.0.2.10", username="u", password="p", configured_host=None)
    named = replace(base, configured_host="aiqum.example.com")
    assert named.connection_params().check_host_name == "aiqum.example.com"
    pinned = replace(named, fingerprint="ab" * 32)
    assert pinned.connection_params().check_host_name is None
    for literal in ("192.0.2.5", "2001:db8::5"):
        assert replace(base, configured_host=literal).connection_params().check_host_name is None
