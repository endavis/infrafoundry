"""Which device a GL.iNet certificate target names (#1687)."""

from __future__ import annotations

import pytest

from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.providers.openwrt.glinet.targets import (
    device_provider_id,
    target_matches_device,
)

pytestmark = pytest.mark.unit

FLAT = {"address": "192.0.2.2"}
MANY = {
    "primary": "router-a",
    "devices": {"router-a": {"address": "192.0.2.2"}, "router-b": {"address": "192.0.2.3"}},
}
SINGLE = {"devices": {"router-a": {"address": "192.0.2.2"}}}
AMBIGUOUS = {"devices": MANY["devices"]}


def test_no_device_is_the_plain_provider() -> None:
    assert device_provider_id(FLAT, None) == "openwrt"
    assert device_provider_id(MANY, None) == "openwrt"


def test_a_device_is_qualified() -> None:
    assert device_provider_id(MANY, "router-b") == "openwrt@router-b"


def test_a_device_without_a_devices_map_is_an_error() -> None:
    with pytest.raises(CertificateInstallError, match="declares no devices"):
        device_provider_id(FLAT, "router-a")
    with pytest.raises(CertificateInstallError):
        device_provider_id(None, "router-a")


def test_flat_settings_match_only_a_target_without_device() -> None:
    assert target_matches_device({"provider": "openwrt"}, FLAT, "openwrt")
    assert not target_matches_device({"provider": "openwrt", "device": "x"}, FLAT, "openwrt")
    assert target_matches_device({"provider": "openwrt"}, None, "openwrt")


def test_named_devices_match_their_own_provider_id() -> None:
    target = {"provider": "openwrt", "device": "router-b"}
    assert target_matches_device(target, MANY, "openwrt@router-b")
    assert not target_matches_device(target, MANY, "openwrt")
    assert not target_matches_device(target, MANY, "openwrt@router-a")


def test_a_target_without_device_names_the_primary() -> None:
    target = {"provider": "openwrt"}
    assert target_matches_device(target, MANY, "openwrt")
    assert target_matches_device(target, MANY, "openwrt@router-a")
    assert not target_matches_device(target, MANY, "openwrt@router-b")
    assert target_matches_device(target, SINGLE, "openwrt")


def test_a_target_without_device_and_no_primary_matches_nothing() -> None:
    assert not target_matches_device({"provider": "openwrt"}, AMBIGUOUS, "openwrt")
