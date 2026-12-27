"""management.address: schema checks, live parsers and the write body."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.qnap.client import QnapApiDriftError
from infrafoundry.providers.qnap.components.diff import UPDATE
from infrafoundry.providers.qnap.components.management import (
    api_url_problem,
    diff_management,
    dns_subnet_warning,
    extra_gateway_warning,
    management_mismatches,
)
from infrafoundry.providers.qnap.management_schema import (
    DesiredManagement,
    LiveManagement,
    desired_management,
    management_body,
    parse_management,
)
from infrafoundry.providers.qnap.schema import check_resources, desired_from_resources

from .conftest import management

pytestmark = pytest.mark.unit


def _messages(*resources: Any) -> list[str]:
    return [f.message for f in check_resources(list(resources))]


def test_valid_resource_has_no_findings() -> None:
    assert _messages(management()) == []
    assert _messages(management(dns=None)) == []


@pytest.mark.parametrize(
    ("changes", "text"),
    [
        ({"address": None}, "missing required field(s): address"),
        ({"gateway": None}, "missing required field(s): gateway"),
        ({"prefix": None}, "missing required field(s): prefix"),
        ({"address": "not-an-ip"}, "'address' must be an IPv4 address"),
        ({"address": "2001:db8::1"}, "'address' must be an IPv4 address"),
        ({"prefix": 0}, "'prefix' must be an integer within 1-30"),
        ({"prefix": 31}, "'prefix' must be an integer within 1-30"),
        ({"prefix": True}, "'prefix' must be an integer within 1-30"),
        ({"address": "198.51.100.0"}, "network or broadcast address"),
        ({"address": "198.51.100.255"}, "network or broadcast address"),
        ({"address": "224.0.0.1"}, "'address' must be a unicast host address"),
        ({"gateway": "192.0.2.1"}, "'gateway' must be inside the subnet"),
        ({"gateway": "198.51.100.10"}, "'gateway' must differ from 'address'"),
        ({"gateway": "198.51.100.255"}, "network or broadcast address"),
        ({"dns": "nope"}, "'dns' must be a unicast IPv4 address"),
        ({"dns": "224.0.0.1"}, "'dns' must be a unicast IPv4 address"),
        ({"absent": True}, "'absent' is not allowed"),
        ({"vlan": 5}, "unknown field(s): vlan"),
    ],
)
def test_each_invalid_field(changes: dict[str, Any], text: str) -> None:
    config = {k: v for k, v in changes.items() if v is not None}
    base = {"address": "198.51.100.10", "prefix": 24, "gateway": "198.51.100.1"}
    base = {k: v for k, v in base.items() if changes.get(k, 0) is not None}
    resource = ResourceConfig(
        name="sw-management", type="management.address", provider="qnap", config={**base, **config}
    )
    assert any(text in m for m in _messages(resource))


def test_two_resources_are_refused() -> None:
    messages = _messages(management("a"), management("b"))
    assert any("only one management.address" in m for m in messages)


def test_desired_from_resources_includes_the_singleton() -> None:
    [desired] = desired_from_resources([management()])
    assert isinstance(desired, DesiredManagement)
    assert desired.key == ("1",) and desired.mask == "255.255.255.0"
    assert desired_management([management(dns=None)])[0].dns is None


def _interface(**val: Any) -> list[dict[str, Any]]:
    base = {
        "enableInterface": True,
        "enableDhcpClient": False,
        "ipv4Address": "192.0.2.10",
        "subnetMask": "255.255.255.0",
    }
    return [{"key": "1", "val": {**base, **val}}]


def _route(*hops: str, prefix: int = 0, network: str = "0.0.0.0") -> list[dict[str, Any]]:
    return [
        {
            "key": {"networkAddress": network, "networkPrefixSize": prefix, "nextHop": hop},
            "val": {"vlanID": "1", "distance": 1},
        }
        for hop in hops
    ]


def _dns(address: str = "192.0.2.53", state: Any = 0, key: str = "1") -> list[dict[str, Any]]:
    return [{"key": key, "val": {"IpAddress": address, "State": state}}]


def test_parse_valid_shapes() -> None:
    live = parse_management(_interface(), _route("192.0.2.1"), _dns())
    assert live == LiveManagement("192.0.2.10", 24, False, ("192.0.2.1",), "192.0.2.53")


def test_parse_ignores_non_default_routes_and_keeps_several_defaults() -> None:
    route = _route("192.0.2.1", "192.0.2.2") + _route("192.0.2.9", prefix=24, network="10.0.0.0")
    assert parse_management(_interface(), route, _dns()).gateways == ("192.0.2.1", "192.0.2.2")


def test_parse_without_default_route_or_dns() -> None:
    live = parse_management(_interface(), [], [])
    assert live.gateways == () and live.dns is None


@pytest.mark.parametrize("dns", [_dns(state=1), _dns(state="up"), _dns(key="99")])
def test_no_static_dns_server(dns: list[dict[str, Any]]) -> None:
    assert parse_management(_interface(), _route("192.0.2.1"), dns).dns is None


@pytest.mark.parametrize(
    ("interface", "route", "dns"),
    [
        ([], [], []),
        ({}, [], []),
        ([{"key": "2", "val": {}}], [], []),
        (_interface(subnetMask="0.0.0.255"), [], []),
        (_interface(subnetMask="255.0.255.0"), [], []),
        (_interface(ipv4Address="x"), [], []),
        (_interface(enableDhcpClient="no"), [], []),
        (_interface(), {}, []),
        (_interface(), [{"key": "x", "val": {}}], []),
        (_interface(), [{"key": {"nextHop": "bad"}, "val": {}}], []),
        (_interface(), [], {}),
        (_interface(), [], [{"key": "1"}]),
        (_interface(), [], _dns(address="bad")),
    ],
)
def test_malformed_shapes_are_drift(interface: Any, route: Any, dns: Any) -> None:
    with pytest.raises(QnapApiDriftError):
        parse_management(interface, route, dns)


def test_dhcp_flag_is_read() -> None:
    assert parse_management(_interface(enableDhcpClient=True), [], []).dhcp is True


def test_body_is_the_whole_static_configuration() -> None:
    [desired] = desired_management([management()])
    assert management_body(desired, "192.0.2.53") == {
        "idx": "1",
        "data": {
            "enableDhcpClient": False,
            "enableInterface": True,
            "dnsAddress": ["198.51.100.53"],
            "ipv4Address": "198.51.100.10",
            "subnetMask": "255.255.255.0",
            "networkPrefixAddress": "0.0.0.0",
            "networkPrefixSize": 0,
            "nextHop": "198.51.100.1",
            "distance": 1,
        },
    }


def test_omitted_dns_keeps_the_live_server_or_sends_an_empty_list() -> None:
    [desired] = desired_management([management(dns=None)])
    assert management_body(desired, "192.0.2.53")["data"]["dnsAddress"] == ["192.0.2.53"]
    assert management_body(desired, None)["data"]["dnsAddress"] == []


def test_diff_unchanged_and_each_field() -> None:
    live = LiveManagement("198.51.100.10", 24, False, ("198.51.100.1",), "198.51.100.53")
    [desired] = desired_management([management()])
    assert diff_management(desired, live).is_empty
    [change] = diff_management(
        desired, LiveManagement("192.0.2.10", 24, True, ("192.0.2.1",), "192.0.2.53")
    ).changes
    assert change.kind == UPDATE
    assert change.notes == (
        "192.0.2.10/24 → 198.51.100.10/24",
        "gateway 192.0.2.1 → 198.51.100.1",
        "dns 192.0.2.53 → 198.51.100.53",
        "DHCP client → static",
    )


def test_omitted_dns_is_not_a_difference() -> None:
    live = LiveManagement("198.51.100.10", 24, False, ("198.51.100.1",), "192.0.2.53")
    [desired] = desired_management([management(dns=None)])
    assert diff_management(desired, live).is_empty


def test_mismatches_name_the_fields() -> None:
    [desired] = desired_management([management()])
    live = LiveManagement("192.0.2.10", 25, True, ("192.0.2.1",), None)
    assert management_mismatches(desired, live, "198.51.100.53") == [
        "address",
        "prefix",
        "gateway",
        "dns",
        "dhcp",
    ]


def test_extra_default_routes_warn_only_when_the_gateway_is_among_them() -> None:
    [desired] = desired_management([management()])
    two = LiveManagement("198.51.100.10", 24, False, ("192.0.2.1", "198.51.100.1"), None)
    assert extra_gateway_warning(desired, two) and "192.0.2.1" in str(
        extra_gateway_warning(desired, two)
    )
    only = LiveManagement("198.51.100.10", 24, False, ("198.51.100.1",), None)
    assert extra_gateway_warning(desired, only) is None
    other = LiveManagement("198.51.100.10", 24, False, ("192.0.2.1",), None)
    assert extra_gateway_warning(desired, other) is None


def test_dns_in_the_old_subnet_warns_when_dns_is_omitted() -> None:
    [omitted] = desired_management([management(dns=None)])
    old = LiveManagement("192.0.2.10", 24, False, ("192.0.2.1",), "192.0.2.53")
    assert dns_subnet_warning(omitted, old) is not None
    elsewhere = LiveManagement("192.0.2.10", 24, False, ("192.0.2.1",), "203.0.113.53")
    assert dns_subnet_warning(omitted, elsewhere) is None
    [declared] = desired_management([management()])
    assert dns_subnet_warning(declared, old) is None


def test_api_url_problem() -> None:
    [desired] = desired_management([management()])
    assert api_url_problem(desired, "https://198.51.100.10") is None
    assert api_url_problem(desired, "https://sw.example.com") is None
    assert api_url_problem(desired, "https://192.0.2.10") is not None
