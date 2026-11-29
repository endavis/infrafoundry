"""The GL.iNet RPC client validates the CA and host name once a certificate is installed (#1687)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from infrafoundry.core.tls_pin import PinnedHTTPSConnection
from infrafoundry.core.tls_server_name import ServerNameHTTPSConnection
from infrafoundry.providers.openwrt.glinet import rpc
from infrafoundry.providers.openwrt.glinet.rpc import (
    GlinetRpcClient,
    GlinetTlsPinError,
    GlinetTlsValidationError,
)
from infrafoundry.providers.openwrt.glinet.settings import GlinetWebSettings

from .glinet_fake import PASSWORD, ServedGlinet

pytestmark = pytest.mark.unit

BASE = GlinetWebSettings(
    address="192.0.2.2", password=PASSWORD, port=443, fingerprint="ab" * 32, connect_timeout=3
)


def test_without_a_server_name_the_factory_pins() -> None:
    assert isinstance(rpc._default_factory(BASE), PinnedHTTPSConnection)


def test_a_server_name_selects_validation_and_overrides_pin_and_verify_ssl() -> None:
    settings = replace(BASE, tls_server_name="router-a.example.com", verify_ssl=False)
    connection = rpc._default_factory(settings)
    assert isinstance(connection, ServerNameHTTPSConnection)
    assert connection.host == "192.0.2.2"
    assert connection._server_name == "router-a.example.com"


def test_probe_maps_a_validation_failure_with_a_renew_hint(served_glinet: ServedGlinet) -> None:
    settings = replace(
        BASE, address="127.0.0.1", port=served_glinet.port, tls_server_name="router-a.example.com"
    )
    with pytest.raises(GlinetTlsValidationError, match="foundry certs renew") as raised:
        GlinetRpcClient(settings).probe_tls()
    assert isinstance(raised.value, GlinetTlsPinError)
    assert "router-a.example.com" in str(raised.value)


def test_a_request_maps_a_validation_failure_too(served_glinet: ServedGlinet) -> None:
    settings = replace(
        BASE, address="127.0.0.1", port=served_glinet.port, tls_server_name="router-a.example.com"
    )
    with pytest.raises(GlinetTlsValidationError), GlinetRpcClient(settings).session():
        pass
    assert served_glinet.state.requests == 0
