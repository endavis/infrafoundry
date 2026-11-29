"""``installed_certificates`` and the ``match`` filter of ``installed_server_name`` (#1687)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from infrafoundry.core.certs.models import LETSENCRYPT_PRODUCTION
from infrafoundry.core.certs.target_lookup import installed_certificates, installed_server_name
from infrafoundry.core.provider import ResourceConfig

pytestmark = pytest.mark.unit

NOW = dt.datetime(2026, 6, 1, tzinfo=dt.UTC)
SHA = "ab" * 32


def cert(
    name: str, device: str | None, *, installed: bool = True, provider: str = "openwrt"
) -> ResourceConfig:
    target: dict[str, Any] = {"provider": provider}
    if device:
        target["device"] = device
    entry = {
        "sha256": SHA,
        "installed_sha256": SHA if installed else "",
        "directory": LETSENCRYPT_PRODUCTION,
        "not_after": (NOW + dt.timedelta(days=30)).isoformat(),
    }
    return ResourceConfig(
        name=name,
        type="certificate",
        provider="acme",
        config={"names": [f"{name}.example.com"], "target": target},
        package_secrets={"acme_certificates": {name: entry}},
    )


def only(device: str) -> Any:
    return lambda target: target.get("device") == device


def test_only_installed_certificates_of_the_provider_are_listed() -> None:
    found = installed_certificates(
        [cert("a", "x"), cert("b", "x", installed=False), cert("c", None, provider="mikrotik")],
        "openwrt",
    )
    assert [(c.name, c.sha256, c.target.device) for c in found] == [("a", SHA, "x")]
    assert found[0].target.verify_server_name == "a.example.com"


def test_match_filters_the_listing() -> None:
    res = [cert("a", "x"), cert("b", "y")]
    assert [c.name for c in installed_certificates(res, "openwrt", match=only("y"))] == ["b"]


def test_match_keeps_another_devices_certificate_from_switching_this_one() -> None:
    res = [cert("a", "x")]
    assert installed_server_name(res, "openwrt", NOW, match=only("x")) == "a.example.com"
    assert installed_server_name(res, "openwrt", NOW, match=only("y")) is None


def test_a_non_certificate_resource_and_a_bad_target_are_skipped() -> None:
    other = ResourceConfig(name="h", type="host", provider="host", config={})
    bad = cert("bad", None)
    bad.config["target"]["owner"] = "root"
    assert installed_certificates([other, bad], "openwrt") == []
