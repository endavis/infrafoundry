"""Offline rules of ``node_vlan`` (#2186)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.providers.proxmox.node_network.spec import (
    check_resources,
    managed_keys,
    vlans_from_resources,
)
from tests.helpers.fake_proxmox_network import resource

pytestmark = pytest.mark.unit

VALID: dict[str, Any] = {"node": "pve1", "interface": "vmbr0.60", "address": "192.0.2.11/24"}


def test_a_valid_resource_parses() -> None:
    [vlan] = vlans_from_resources(
        [resource("mgmt", **VALID, gateway="192.0.2.1", mtu=9000, comment=" management\n")]
    )

    assert vlan.key == ("pve1", "vmbr0.60")
    assert (vlan.parent, vlan.tag, vlan.ip) == ("vmbr0", 60, "192.0.2.11")
    assert (vlan.gateway, vlan.mtu, vlan.comment) == ("192.0.2.1", 9000, "management")


@pytest.mark.parametrize(
    "change",
    [
        {"import_id": "pve1:vmbr0.60"},
        {"vlan_id": 60},
        {"address": None},
        {"node": "pve1/../x"},
        {"interface": "vlan60"},
        {"interface": "vmbr0.0"},
        {"interface": "vmbr0.060"},
        {"interface": "vmbr0.4095"},
        {"interface": "vmbr0.60.5"},
        {"interface": "longparentname.100"},
        {"address": "192.0.2.11"},
        {"address": "192.0.2.0/24"},
        {"address": "192.0.2.255/24"},
        {"address": "2001:db8::1/64"},
        {"gateway": "198.51.100.1"},
        {"gateway": "192.0.2.11"},
        {"gateway": "router"},
        {"mtu": 1279},
        {"mtu": 65521},
        {"mtu": "9000"},
        {"mtu": True},
        {"comment": ""},
    ],
)
def test_a_bad_field_is_refused(change: dict[str, Any]) -> None:
    resources = [resource("mgmt", **{**VALID, **change})]

    assert check_resources(resources)
    with pytest.raises(ValueError):
        vlans_from_resources(resources)


@pytest.mark.parametrize(
    "second",
    [
        {"node": "pve1", "interface": "vmbr0.60", "address": "192.0.2.20/24"},
        {"node": "pve2", "interface": "vmbr0.60", "address": "192.0.2.11/24"},
        {
            "node": "pve1",
            "interface": "vmbr0.70",
            "address": "198.51.100.5/24",
            "gateway": "198.51.100.1",
        },
    ],
)
def test_resources_that_clash_are_refused(second: dict[str, Any]) -> None:
    first = resource("a", **VALID, gateway="192.0.2.1")

    assert check_resources([first, resource("b", **second)])


def test_one_gateway_on_each_of_two_nodes_is_accepted() -> None:
    other = {"node": "pve2", "interface": "vmbr0.60", "address": "192.0.2.12/24"}

    assert not check_resources(
        [resource("a", **VALID, gateway="192.0.2.1"), resource("b", **other, gateway="192.0.2.1")]
    )


def test_managed_keys_reads_only_the_identity() -> None:
    rows = [
        resource("kept", node="pve1", interface="vmbr0.60", address="<package-secret>"),
        resource("bad", node="pve1", interface="../x"),
    ]

    assert managed_keys(rows) == ({"kept": ("pve1", "vmbr0.60")}, {"bad"})
