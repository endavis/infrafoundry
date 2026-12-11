"""The ``network.ip.management_interface`` schema."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.ontap.management_schema import (
    check_resources,
    desired_from_resources,
    to_api_kwargs,
)

from .conftest import mgmt_lif

pytestmark = pytest.mark.unit


def _messages(*resources: ResourceConfig) -> list[str]:
    return [f.message for f in check_resources(list(resources))]


def test_a_valid_declaration_passes_and_the_name_defaults_to_the_resource_name() -> None:
    assert _messages(mgmt_lif()) == []
    [desired] = desired_from_resources([mgmt_lif("cluster_mgmt")])
    assert (desired.name, desired.role, desired.key) == ("cluster_mgmt", "cluster", "cluster_mgmt")
    assert desired.fields == {"address": "192.0.2.1", "netmask": 24}


def test_other_types_are_skipped() -> None:
    other = ResourceConfig(name="x", type="network.ip.interface", provider="ontap", config={})
    assert check_resources([other]) == [] and desired_from_resources([other]) == []


@pytest.mark.parametrize(
    ("config", "needle"),
    [
        ({"role": None}, "missing required field(s): role"),
        ({"role": "svm"}, "role must be one of"),
        ({"absent": True}, "never deleted"),
        ({"vlan": 3}, "unknown field(s): vlan"),
        ({"netmask": 99}, "too long"),
        ({"netmask": "bogus"}, "not a netmask"),
        ({"address": "not-an-ip"}, "not an IP address"),
        ({"address": None}, "missing required field(s): address"),
    ],
)
def test_bad_declarations_are_errors(config: dict[str, Any], needle: str) -> None:
    assert any(needle in m for m in _messages(mgmt_lif(**config)))


def test_two_cluster_lifs_and_duplicate_names_are_errors() -> None:
    two = _messages(mgmt_lif("a"), mgmt_lif("b", address="192.0.2.2"))
    assert any("only one management interface can have role 'cluster'" in m for m in two)
    dup = _messages(mgmt_lif("a", role="node"), mgmt_lif("b", role="node", name="a"))
    assert any("duplicate management interface 'a'" in m for m in dup)


def test_a_dotted_mask_equals_a_prefix_length() -> None:
    [a] = desired_from_resources([mgmt_lif(netmask="255.255.255.0")])
    [b] = desired_from_resources([mgmt_lif(netmask=24)])
    assert a.fields == b.fields


def test_api_kwargs_carry_address_and_netmask_only() -> None:
    assert to_api_kwargs({"address": "192.0.2.1", "netmask": 24}) == {
        "ip.address": "192.0.2.1",
        "ip.netmask": "24",
    }
