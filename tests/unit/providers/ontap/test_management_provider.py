"""The management LIF type on the provider: registration and the settings override."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrafoundry.core.connect_address import connect_addresses, reset_for_tests
from infrafoundry.providers.ontap import OntapProvider, register

from .test_settings import _installed_cert, _load_with

pytestmark = pytest.mark.unit

MGMT = "network.ip.management_interface"


def test_the_type_is_registered_and_not_deletable(tmp_path: Path) -> None:
    provider = OntapProvider(tmp_path, tmp_path / "generated")
    assert MGMT in provider.get_resource_types() and MGMT in register().resource_types
    assert provider.get_dependencies()[MGMT] == []
    assert provider.get_terraform_resource_types()[MGMT] == [
        "ontap_network_ip_management_interface"
    ]
    assert MGMT not in provider.deletable_types()


def test_the_override_sets_host_and_keeps_the_configured_one() -> None:
    try:
        with connect_addresses({"ontap": "192.0.2.50"}):
            settings = _load_with([])
    finally:
        reset_for_tests()
    assert (settings.host, settings.configured_host) == ("192.0.2.50", "cluster1.example.com")
    assert settings.target_host == "cluster1.example.com"
    assert _load_with([]).configured_host is None


def test_the_host_name_check_applies_with_verify_ssl_and_a_dns_host() -> None:
    from dataclasses import replace

    with connect_addresses({"ontap": "192.0.2.50"}):
        settings = replace(_load_with([]), fingerprint=None, verify_ssl=True)
    assert settings.connection_params().check_host_name == "cluster1.example.com"
    assert replace(settings, fingerprint="a" * 64).connection_params().check_host_name is None
    assert (
        replace(settings, tls_server_name="x.example.com").connection_params().check_host_name
        is None
    )
    assert (
        replace(settings, configured_host="192.0.2.1").connection_params().check_host_name is None
    )
    assert replace(settings, configured_host=None).connection_params().check_host_name is None


def test_an_installed_certificate_keeps_its_server_name_under_the_override() -> None:
    with connect_addresses({"ontap": "192.0.2.50"}):
        settings = _load_with([_installed_cert()])
    assert settings.tls_server_name == "cluster1.example.com"
    assert settings.connection_params().check_host_name is None
