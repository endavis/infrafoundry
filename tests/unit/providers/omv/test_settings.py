"""Tests for OpenMediaVault settings loading."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.certs.models import LETSENCRYPT_PRODUCTION, LETSENCRYPT_STAGING
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.omv.settings import (
    OmvSettings,
    OmvSettingsError,
    load_settings,
    settings_from_mapping,
    settings_problems,
)

pytestmark = pytest.mark.unit

PASSWORD = "pw-example-0123"
REFS = {
    "api_url": "https://192.0.2.10",
    "username": "secret://env_secrets/omv/username",
    "password": "secret://env_secrets/omv/password",
}


def _mapping(**extra: Any) -> dict[str, Any]:
    return {"api_url": "https://192.0.2.10", "username": "admin", "password": PASSWORD, **extra}


def _env(settings: dict[str, Any] | None) -> EnvironmentConfig:
    return EnvironmentConfig(
        name="test",
        provider_settings={"omv": settings} if settings is not None else {},
        secrets={"omv": {"username": "admin", "password": PASSWORD}},
    )


def _load(
    settings: dict[str, Any] | None, resources: list[ResourceConfig] | None = None
) -> OmvSettings:
    with patch("infrafoundry.providers.omv.settings.ConfigManager") as manager:
        manager.return_value.load_environment.return_value = _env(settings)
        manager.return_value.get_all_resources_all_providers.return_value = resources or []
        return load_settings(Path("."), "test")


def test_missing_keys_are_named_without_values() -> None:
    got = settings_problems({"api_url": "https://192.0.2.10"})
    assert got == ["provider_settings.omv is missing: username, password"]


def test_literal_credentials_are_rejected() -> None:
    got = settings_problems(_mapping())
    assert any("username must be a secret://" in p for p in got)
    assert any("password must be a secret://" in p and PASSWORD not in p for p in got)


def test_secret_refs_are_accepted() -> None:
    assert settings_problems(REFS) == []


def test_unknown_keys_are_rejected() -> None:
    assert any("unknown key(s): foo" in p for p in settings_problems({**REFS, "foo": 1}))


def test_http_is_refused_without_allow_http() -> None:
    got = settings_problems({**REFS, "api_url": "http://192.0.2.10"})
    assert any("allow_http" in p for p in got)
    assert settings_problems({**REFS, "api_url": "http://192.0.2.10", "allow_http": True}) == []


@pytest.mark.parametrize("url", ["ftp://192.0.2.10", "192.0.2.10", "https://", "https://h:99999"])
def test_a_bad_url_is_rejected(url: str) -> None:
    assert any("api_url" in p for p in settings_problems({**REFS, "api_url": url}))


def test_https_port_defaults() -> None:
    assert settings_from_mapping(_mapping()).https_port == 443
    assert settings_from_mapping(_mapping(api_url="https://192.0.2.10:8443")).https_port == 8443
    http = _mapping(api_url="http://192.0.2.10:8080", allow_http=True)
    assert settings_from_mapping(http).https_port == 443
    assert settings_from_mapping({**http, "https_port": 4443}).https_port == 4443


@pytest.mark.parametrize("value", [0, 70000, True, "443"])
def test_https_port_bounds(value: Any) -> None:
    assert any("https_port" in p for p in settings_problems({**REFS, "https_port": value}))


@pytest.mark.parametrize(("key", "low", "high"), [("timeout", 1, 300), ("apply_timeout", 30, 1800)])
def test_timeout_bounds(key: str, low: int, high: int) -> None:
    for ok in (low, high):
        assert settings_problems({**REFS, key: ok}) == []
    for bad in (low - 1, high + 1, True, "10", 1.5):
        assert any(key in p for p in settings_problems({**REFS, key: bad}))


def test_defaults() -> None:
    settings = settings_from_mapping(_mapping())
    assert (settings.timeout, settings.apply_timeout, settings.verify_ssl) == (10, 180, True)
    assert settings.tls_server_name is None


def test_a_non_bool_flag_is_rejected() -> None:
    assert any("verify_ssl" in p for p in settings_problems({**REFS, "verify_ssl": "no"}))
    assert any("allow_http" in p for p in settings_problems({**REFS, "allow_http": 1}))


def test_repr_hides_the_credentials() -> None:
    text = repr(settings_from_mapping(_mapping()))
    assert PASSWORD not in text and "admin" not in text


def test_properties() -> None:
    settings = settings_from_mapping(_mapping(api_url="https://192.0.2.10/"))
    assert (settings.scheme, settings.host, settings.base_url) == (
        "https",
        "192.0.2.10",
        "https://192.0.2.10",
    )


def test_base_url_is_https_on_the_tls_port_once_validated() -> None:
    plain = settings_from_mapping(_mapping(api_url="http://192.0.2.10", allow_http=True))
    assert plain.base_url == "http://192.0.2.10"
    validated = replace(plain, tls_server_name="nas-a.example.com", https_port=8443)
    assert validated.base_url == "https://192.0.2.10:8443"
    v6 = replace(validated, api_url="https://[2001:db8::10]")
    assert v6.base_url == "https://[2001:db8::10]:8443"


def test_load_resolves_secrets() -> None:
    settings = _load(REFS)
    assert (settings.username, settings.password) == ("admin", PASSWORD)


def test_load_without_settings_raises() -> None:
    with pytest.raises(OmvSettingsError, match=r"provider_settings\.omv"):
        _load(None)


def test_load_reports_problems() -> None:
    with pytest.raises(OmvSettingsError, match="allow_http"):
        _load({**REFS, "api_url": "http://192.0.2.10"})


def _installed_cert(
    directory: str = LETSENCRYPT_PRODUCTION, provider: str = "omv"
) -> ResourceConfig:
    sha = "ab" * 32
    return ResourceConfig(
        name="nas-cert",
        type="certificate",
        provider="acme",
        config={"names": ["nas-a.example.com"], "target": {"provider": provider}},
        package_secrets={
            "acme_certificates": {
                "nas-cert": {
                    "sha256": sha,
                    "installed_sha256": sha,
                    "directory": directory,
                    "not_after": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
                }
            }
        },
    )


def test_an_installed_production_certificate_sets_the_server_name() -> None:
    assert _load(REFS, [_installed_cert()]).tls_server_name == "nas-a.example.com"


def test_no_certificate_staging_or_another_provider_leaves_it_unset() -> None:
    assert _load(REFS, []).tls_server_name is None
    assert _load(REFS, [_installed_cert(LETSENCRYPT_STAGING)]).tls_server_name is None
    assert _load(REFS, [_installed_cert(provider="mikrotik")]).tls_server_name is None


def test_unloadable_resources_keep_the_settings() -> None:
    with patch("infrafoundry.providers.omv.settings.ConfigManager") as manager:
        manager.return_value.load_environment.return_value = _env(REFS)
        manager.return_value.get_all_resources_all_providers.side_effect = InfraFoundryError("x")
        assert load_settings(Path("."), "test").tls_server_name is None
