"""Shared builders for the QNAP provider tests (documentation values only)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.qnap.components.firmware import FIRMWARE_TYPE
from infrafoundry.providers.qnap.components.manager import QnapConfigManager
from infrafoundry.providers.qnap.settings import QnapSettings

from .qnap_fake import ServedQnap
from .qnap_fake import served_qnap as served_qnap  # re-exported fixture

SETTINGS = QnapSettings(
    api_url="https://192.0.2.10",
    username="admin-example",
    password="pw-example",
    fingerprint="a" * 64,
)

RAW_SETTINGS: dict[str, Any] = {
    "api_url": "https://192.0.2.10",
    "username": "secret://env_secrets/qnap/username",
    "password": "secret://env_secrets/qnap/password",
    "tls_fingerprint": "AB:" * 31 + "AB",
}


def firmware(name: str = "sw-fw", **config: Any) -> ResourceConfig:
    """Build a ``firmware.update`` resource."""
    return ResourceConfig(name=name, type=FIRMWARE_TYPE, provider="qnap", config=config)


def make_env(
    settings: dict[str, Any] | None = None, secrets: dict[str, Any] | None = None
) -> EnvironmentConfig:
    """Build an EnvironmentConfig with QNAP provider settings."""
    return EnvironmentConfig(
        name="test",
        provider_settings={"qnap": settings} if settings is not None else {},
        secrets=secrets or {},
    )


def settings_for(served: ServedQnap, **overrides: Any) -> QnapSettings:
    """Settings that point at a running fake, pinned to its certificate."""
    from .qnap_fake import PASSWORD, USER

    values: dict[str, Any] = {
        "api_url": served.api_url,
        "username": USER,
        "password": PASSWORD,
        "fingerprint": served.fingerprint,
        "timeout": 5,
    }
    values.update(overrides)
    return QnapSettings(**values)


def vlan(name: str = "v10", **config: Any) -> ResourceConfig:
    """Build a ``vlan`` resource; ``config`` holds ``id``, ``tagged``, ``untagged``, ``absent``."""
    return ResourceConfig(name=name, type="vlan", provider="qnap", config=config)


def lag(name: str = "uplink", **config: Any) -> ResourceConfig:
    """Build a ``lacp.group`` resource; ``config`` holds ``group``, ``mode``, ``members``."""
    return ResourceConfig(name=name, type="lacp.group", provider="qnap", config=config)


def port(name: str = "p5", **config: Any) -> ResourceConfig:
    """Build a ``port`` resource; ``config`` holds ``port`` and the settings to manage."""
    return ResourceConfig(name=name, type="port", provider="qnap", config=config)


def manager_for(
    fake: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **settings: Any
) -> QnapConfigManager:
    """Build a manager that talks to ``fake`` with settings that need no environment files."""
    from .config_fake import FakeClock

    values: dict[str, Any] = {"management_vlan": 1}
    values.update(settings)
    monkeypatch.setattr(
        "infrafoundry.providers.qnap.components.manager.load_settings",
        lambda _dir, _env: replace(SETTINGS, **values),
    )
    clock = fake.clock or FakeClock()
    fake.clock = clock
    return QnapConfigManager(
        tmp_path, client_factory=lambda _s: fake, sleep=clock.sleep, clock=clock.clock
    )


def management(name: str = "sw-management", **config: Any) -> ResourceConfig:
    """Build a ``management.address`` resource; defaults renumber the fake to 198.51.100.0/24."""
    values: dict[str, Any] = {
        "address": "198.51.100.10",
        "prefix": 24,
        "gateway": "198.51.100.1",
        "dns": "198.51.100.53",
    }
    values.update(config)
    return ResourceConfig(name=name, type="management.address", provider="qnap", config=values)


def cutover_manager(
    fake: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    api_host: str = "198.51.100.10",
    resolver: Any = None,
    **settings: Any,
) -> QnapConfigManager:
    """Build a manager whose clients reach ``fake`` only at its current address.

    The settings go through ``apply_connect_address``, so an active override swaps the host
    of ``api_url`` (configured as ``api_host``) as in a real run.
    """
    from infrafoundry.providers.qnap.settings import apply_connect_address

    from .config_fake import FakeClock

    values: dict[str, Any] = {"management_vlan": 1, "api_url": f"https://{api_host}"}
    values.update(settings)
    monkeypatch.setattr(
        "infrafoundry.providers.qnap.components.manager.load_settings",
        lambda _dir, _env: apply_connect_address(replace(SETTINGS, **values)),
    )
    clock = fake.clock or FakeClock()
    fake.clock = clock
    return QnapConfigManager(
        tmp_path,
        client_factory=fake.client_for,
        sleep=clock.sleep,
        clock=clock.clock,
        host_resolver=resolver or (lambda _host: frozenset()),
    )
