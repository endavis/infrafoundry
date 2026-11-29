"""``tls_server_name`` of the GL.iNet web settings follows the installed certificate (#1687)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.certs.models import LETSENCRYPT_PRODUCTION, LETSENCRYPT_STAGING
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.openwrt.glinet.settings import load_web_settings

pytestmark = pytest.mark.unit

SHA = "cd" * 32
WEB: dict[str, Any] = {"web_password": "web-password-example", "tls_fingerprint": "ab" * 32}
DEVICES: dict[str, Any] = {
    "primary": "router-a",
    "devices": {
        "router-a": {"address": "192.0.2.2", **WEB},
        "router-b": {"address": "192.0.2.3", **WEB},
    },
}


def cert(
    name: str, device: str | None, *, directory: str = LETSENCRYPT_PRODUCTION, days: int = 30
) -> ResourceConfig:
    target: dict[str, Any] = {"provider": "openwrt"}
    if device:
        target["device"] = device
    entry = {
        "sha256": SHA,
        "installed_sha256": SHA,
        "directory": directory,
        "not_after": (dt.datetime.now(dt.UTC) + dt.timedelta(days=days)).isoformat(),
    }
    return ResourceConfig(
        name=name,
        type="certificate",
        provider="acme",
        config={"names": [f"{name}.example.com"], "target": target},
        package_secrets={"acme_certificates": {name: entry}},
    )


def load(
    settings: dict[str, Any], resources: list[ResourceConfig], provider: str = "openwrt"
) -> Any:
    env = EnvironmentConfig(name="test", provider_settings={"openwrt": settings})
    with patch("infrafoundry.providers.openwrt.glinet.settings.ConfigManager") as manager:
        manager.return_value.load_environment.return_value = env
        manager.return_value.get_all_resources_all_providers.return_value = resources
        return load_web_settings(Path("."), "test", provider)


FLAT: dict[str, Any] = {"address": "192.0.2.2", **WEB}


def test_a_production_certificate_sets_the_server_name_and_keeps_the_pin() -> None:
    web = load(FLAT, [cert("router-a", None)])
    assert web.tls_server_name == "router-a.example.com"
    assert web.fingerprint == "ab" * 32


def test_staging_expired_and_absent_certificates_leave_the_pin() -> None:
    assert load(FLAT, []).tls_server_name is None
    assert load(FLAT, [cert("a", None, directory=LETSENCRYPT_STAGING)]).tls_server_name is None
    assert load(FLAT, [cert("a", None, days=-1)]).tls_server_name is None


def test_a_certificate_of_another_device_does_not_switch_this_one() -> None:
    res = [cert("router-b", "router-b")]
    assert load(DEVICES, res, "openwrt").tls_server_name is None
    assert load(DEVICES, res, "openwrt@router-b").tls_server_name == "router-b.example.com"


def test_a_target_without_device_belongs_to_the_primary() -> None:
    res = [cert("main", None)]
    assert load(DEVICES, res, "openwrt").tls_server_name == "main.example.com"
    assert load(DEVICES, res, "openwrt@router-b").tls_server_name is None


def test_a_resource_loading_error_keeps_the_pin() -> None:
    env = EnvironmentConfig(name="test", provider_settings={"openwrt": FLAT})
    with patch("infrafoundry.providers.openwrt.glinet.settings.ConfigManager") as manager:
        manager.return_value.load_environment.return_value = env
        manager.return_value.get_all_resources_all_providers.side_effect = InfraFoundryError("x")
        web = load_web_settings(Path("."), "test")
    assert web.tls_server_name is None
    assert web.fingerprint == "ab" * 32
