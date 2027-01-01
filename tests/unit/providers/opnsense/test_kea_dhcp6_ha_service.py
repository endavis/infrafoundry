"""Unit tests for the Kea DHCPv6 HA services (#2176)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from infrafoundry.core.config.package_loader import PackageLoader
from infrafoundry.core.exceptions import APIError, InvalidConfigurationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.services._identity import OpnsenseDriftError
from infrafoundry.providers.opnsense.services.kea_dhcp4_ha import (
    DHCPV4,
    DHCPV6,
    KeaHAPeerConfig,
    LiveKeaHAPeer,
    peer_configs_from_resources,
)
from infrafoundry.providers.opnsense.services.kea_dhcp6_ha import (
    KeaHAPeerV6Service,
    KeaHASettingsV6Service,
)
from tests.helpers.mocks import opnsense_client_mock

URL = "http://192.0.2.1:8002/"


def _response() -> dict[str, Any]:
    ha = {
        "enabled": "0",
        "this_server_name": "",
        "%this_server_name": "fw-a",
        "max_unacked_clients": "2",
    }
    return {"dhcpv6": {"general": {"enabled": "1"}, "ha": ha}}


def _settings(*responses: Any) -> KeaHASettingsV6Service:
    client = opnsense_client_mock()
    client.request.side_effect = list(responses)
    return KeaHASettingsV6Service(client)


def _peers(*responses: Any) -> KeaHAPeerV6Service:
    client = opnsense_client_mock()
    client.request.side_effect = list(responses)
    return KeaHAPeerV6Service(client)


def _calls(service: Any) -> list[tuple[str, str]]:
    return [(c.args[0], c.args[1]) for c in service.client.request.call_args_list]


def test_settings_read_and_write_use_dhcpv6() -> None:
    svc = _settings(_response(), {"result": "saved"})
    ha = svc.live_ha(svc.get_settings())
    payload = svc.build_set_payload(ha, {"enabled": "1"})
    assert payload == {
        "dhcpv6": {"ha": {"enabled": "1", "this_server_name": "", "max_unacked_clients": "2"}}
    }
    svc.set_settings(payload)
    assert _calls(svc) == [("GET", "kea/dhcpv6/get"), ("POST", "kea/dhcpv6/set")]


@pytest.mark.parametrize("response", [{}, {"dhcpv6": {}}, {"dhcpv4": {"ha": {}}}])
def test_missing_section_raises(response: Any) -> None:
    with pytest.raises(APIError, match=r"dhcpv6\.ha"):
        _settings().live_ha(response)


def test_errors_name_the_dhcpv6_type() -> None:
    for config in ({"bogus": 1}, {"enabled": "yes"}):
        resource = ResourceConfig(
            name="kea.dhcp6.ha", type="kea.dhcp6.ha", provider="opnsense", config=config
        )
        with pytest.raises(InvalidConfigurationError, match=r"kea\.dhcp6\.ha"):
            _settings().build_desired(resource)


def test_settings_export_uses_the_dhcp6_path() -> None:
    text = _settings(_response()).export_to_yaml()
    assert yaml.safe_load(text)["opnsense"]["kea"]["dhcp6"]["ha"]["enabled"] is False


def test_peer_calls_use_dhcpv6_paths_and_peer_envelope() -> None:
    svc = _peers(
        {"rows": [{"uuid": "u1", "name": "fw-a"}]},
        {"peer": {"name": "fw-a", "role": "primary", "url": URL}},
        {"result": "saved"},
        {"result": "saved"},
        {"result": "deleted"},
    )
    (live,) = svc.search()
    want = KeaHAPeerConfig(name="fw-a", role="primary", url=URL)
    svc.add(want)
    svc.update("u1", want)
    svc.delete(live)
    assert _calls(svc) == [
        ("GET", "kea/dhcpv6/searchPeer"),
        ("GET", "kea/dhcpv6/getPeer/u1"),
        ("POST", "kea/dhcpv6/addPeer"),
        ("POST", "kea/dhcpv6/setPeer/u1"),
        ("POST", "kea/dhcpv6/delPeer/u1"),
    ]
    body = svc.client.request.call_args_list[2].kwargs["data"]  # type: ignore[attr-defined]
    assert body == {"peer": {"name": "fw-a", "role": "primary", "url": URL}}


def test_failed_write_and_duplicates_name_dhcpv6() -> None:
    want = KeaHAPeerConfig(name="fw-a", role="primary", url=URL)
    with pytest.raises(APIError, match="kea dhcpv6 ha peer"):
        _peers({"result": "failed", "validations": {}}).add(want)
    live = [LiveKeaHAPeer(uuid=u, name="fw-a") for u in ("u1", "u2")]
    with pytest.raises(OpnsenseDriftError, match="kea dhcpv6 ha peer"):
        _peers().compute_diff([want], live)


def test_parsers_ignore_the_other_family() -> None:
    config = {"name": "fw-a", "role": "primary", "url": URL}
    rows = [
        ResourceConfig(name=n, type=t, provider="opnsense", config=config)
        for n, t in (("fw-a", DHCPV4.peer_type), ("fw-a-v6", DHCPV6.peer_type))
    ]
    assert [p.handle for p in peer_configs_from_resources(rows)] == ["fw-a"]
    (v6,) = peer_configs_from_resources(rows, DHCPV6)
    assert (v6.name, v6.handle) == ("fw-a", "fw-a-v6")


def test_export_handles_carry_v6_and_round_trip(tmp_path: Path) -> None:
    svc = _peers(
        {"rows": [{"uuid": "1", "name": "fw-a"}]},
        {"peer": {"name": "fw-a", "role": "primary", "url": URL}},
    )
    text = svc.export_to_yaml(reserved={"fw-a"})
    leaf = yaml.safe_load(text)["opnsense"]["kea"]["dhcp6"]["ha_peers"]
    assert leaf == [{"name": "fw-a-v6", "config": {"name": "fw-a", "role": "primary", "url": URL}}]
    parsed = PackageLoader(tmp_path)._parse_nested_provider_format(
        yaml.safe_load(text)["opnsense"], "opnsense", "s.yaml"
    )
    assert [(r.type, r.name) for r in parsed] == [("kea.dhcp6.ha_peers", "fw-a-v6")]
