"""The ``omv`` (OpenMediaVault) install target schema (#1729)."""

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

NAMES = ["nas-a.example.com"]


def problems(raw: Any, names: list[str] | None = None) -> list[str]:
    return target_problems(raw, names or NAMES, "target")


def test_omv_is_a_supported_provider() -> None:
    assert "omv" in SUPPORTED_TARGET_PROVIDERS


@pytest.mark.parametrize(
    "raw",
    [
        {"provider": "omv"},
        {"provider": "omv", "force_ssl_only": True},
        {"provider": "omv", "verify": {"port": 8443, "server_name": "x.example.net"}},
    ],
)
def test_valid_targets(raw: dict[str, Any]) -> None:
    assert problems(raw) == []


@pytest.mark.parametrize("key", ["resource", "device", "key_path", "reload", "cert_path"])
def test_file_and_resource_keys_are_rejected(key: str) -> None:
    got = problems({"provider": "omv", key: "x"})
    assert any(key in p and "do not apply" in p for p in got)


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_force_ssl_only_must_be_a_bool(value: Any) -> None:
    assert any(
        "force_ssl_only" in p for p in problems({"provider": "omv", "force_ssl_only": value})
    )


def test_a_wildcard_only_certificate_needs_a_server_name() -> None:
    wild = ["*.example.com"]
    assert any("server_name" in p for p in problems({"provider": "omv"}, wild))
    assert any("server_name" in p for p in problems({"provider": "omv", "verify": {}}, wild))
    assert problems({"provider": "omv", "verify": {"server_name": "nas-a.example.com"}}, wild) == []


def test_a_bad_verify_is_reported() -> None:
    assert problems({"provider": "omv", "verify": {"port": 0}})


def test_parse_target_defaults() -> None:
    target = parse_target({"provider": "omv"}, ["*.example.com", "nas-a.example.com"])
    assert (target.provider, target.resource, target.key_path) == ("omv", "omv", "")
    assert target.verify_server_name == "nas-a.example.com"
    assert target.verify_port is None
    assert target.force_ssl_only is False


def test_parse_target_reads_port_server_name_and_force_ssl_only() -> None:
    raw = {
        "provider": "omv",
        "force_ssl_only": True,
        "verify": {"port": 8443, "server_name": "gw.example.com"},
    }
    target = parse_target(raw, NAMES)
    assert (target.verify_port, target.verify_server_name) == (8443, "gw.example.com")
    assert target.force_ssl_only is True


def test_resolve_target_needs_no_declared_resource() -> None:
    target = resolve_target({"provider": "omv"}, NAMES, [])
    assert target.resource == "omv"
    assert target.endpoint is None


def test_an_invalid_target_does_not_parse() -> None:
    with pytest.raises(CertificateSchemaError):
        parse_target({"provider": "omv", "owner": "x"}, NAMES)
