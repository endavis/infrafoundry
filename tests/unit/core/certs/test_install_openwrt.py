"""The ``openwrt`` (GL.iNet) install target schema (#1687)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.certs.install import (
    SUPPORTED_TARGET_PROVIDERS,
    parse_target,
    resolve_target,
    target_problems,
)
from infrafoundry.core.certs.models import CertificateSchemaError

pytestmark = pytest.mark.unit

NAMES = ["router-a.example.com"]


def problems(raw: Any, names: list[str] | None = None) -> list[str]:
    return target_problems(raw, names or NAMES, "target")


def test_openwrt_is_a_supported_provider() -> None:
    assert "openwrt" in SUPPORTED_TARGET_PROVIDERS


@pytest.mark.parametrize(
    "raw",
    [
        {"provider": "openwrt"},
        {"provider": "openwrt", "device": "router-a"},
        {"provider": "openwrt", "device": "a1", "verify": {"port": 8443, "server_name": "x.test"}},
    ],
)
def test_valid_targets(raw: dict[str, Any]) -> None:
    assert problems(raw) == []


@pytest.mark.parametrize("device", ["Router_A", "", "-a", 5, "a" * 40])
def test_the_device_must_be_an_instance_name(device: Any) -> None:
    assert any("device" in p for p in problems({"provider": "openwrt", "device": device}))


@pytest.mark.parametrize(
    "key", ["resource", "fullchain_path", "key_path", "owner", "key_mode", "sudo", "reload"]
)
def test_file_and_reload_keys_are_rejected(key: str) -> None:
    got = problems({"provider": "openwrt", key: "x"})
    assert any(key in p and "do not apply" in p for p in got)


def test_a_wildcard_only_certificate_needs_a_server_name() -> None:
    wild = ["*.example.com"]
    assert any("server_name" in p for p in problems({"provider": "openwrt"}, wild))
    assert any("server_name" in p for p in problems({"provider": "openwrt", "verify": {}}, wild))
    ok = {"provider": "openwrt", "verify": {"server_name": "router-a.example.com"}}
    assert problems(ok, wild) == []


def test_a_bad_verify_is_reported() -> None:
    assert problems({"provider": "openwrt", "verify": {"port": 0}})


def test_parse_target_defaults_to_the_first_plain_name_and_no_port() -> None:
    target = parse_target({"provider": "openwrt"}, ["*.example.com", "router-a.example.com"])
    assert (target.provider, target.resource, target.device) == ("openwrt", "openwrt", None)
    assert target.verify_server_name == "router-a.example.com"
    assert target.verify_port is None
    assert target.key_path == ""


def test_parse_target_reads_device_port_and_server_name() -> None:
    raw = {
        "provider": "openwrt",
        "device": "router-a",
        "verify": {"port": 8443, "server_name": "gw.example.com"},
    }
    target = parse_target(raw, NAMES)
    assert (target.resource, target.device) == ("router-a", "router-a")
    assert (target.verify_port, target.verify_server_name) == (8443, "gw.example.com")


def test_resolve_target_needs_no_declared_resource() -> None:
    target = resolve_target({"provider": "openwrt", "device": "router-a"}, NAMES, [])
    assert target.device == "router-a"
    assert target.endpoint is None


def test_an_invalid_target_does_not_parse() -> None:
    with pytest.raises(CertificateSchemaError):
        parse_target({"provider": "openwrt", "owner": "x"}, NAMES)
