"""The ``node_address`` schema (#2188)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.providers.proxmox.node_address.spec import (
    NodeAddress,
    addresses_from_resources,
    check_resources,
)
from tests.helpers.fake_proxmox_node_address import resource

pytestmark = pytest.mark.unit

GOOD: dict[str, Any] = {"node": "pve1", "fqdn": "pve1.example.com", "address": "192.0.2.11"}


def test_a_good_resource_is_parsed() -> None:
    assert addresses_from_resources([resource("a", **GOOD, ssh_host="192.0.2.51")]) == [
        NodeAddress("a", "pve1", "pve1.example.com", "192.0.2.11", "192.0.2.51")
    ]


def test_the_fqdn_case_does_not_matter() -> None:
    assert check_resources([resource("a", **{**GOOD, "fqdn": "PVE1.example.com"})]) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"node": None}, "missing field(s): node"),
        ({"fqdn": None}, "missing field(s): fqdn"),
        ({"address": None}, "missing field(s): address"),
        ({"node": "pve1/x"}, "'node' must be a node name"),
        ({"fqdn": "pve1"}, "'fqdn' must be a fully qualified"),
        ({"fqdn": "pve2.example.com"}, "'fqdn' must start with the node name"),
        ({"address": "192.0.2.11/24"}, "'address' must be"),
        ({"address": "2001:db8::1"}, "'address' must be"),
        ({"address": "127.0.1.1"}, "'address' must be"),
        ({"address": 5}, "'address' must be"),
        ({"ssh_host": "-oProxyCommand=x"}, "'ssh_host' must be"),
        ({"ssh_host": "a b"}, "'ssh_host' must be"),
        ({"extra": 1}, "unknown field(s): extra"),
        ({"import_id": "x"}, "'import_id' is not used"),
    ],
)
def test_each_field_error(change: dict[str, Any], message: str) -> None:
    findings = check_resources([resource("a", **{**GOOD, **change})])

    assert any(message in text for _, text in findings), findings
    with pytest.raises(ValueError, match="node_address 'a'"):
        addresses_from_resources([resource("a", **{**GOOD, **change})])


def test_one_resource_per_node_and_a_unique_address() -> None:
    other = {"node": "pve2", "fqdn": "pve2.example.com", "address": "192.0.2.11"}

    findings = check_resources(
        [resource("a", **GOOD), resource("b", **{**GOOD, "address": "192.0.2.12"})]
    )
    assert "already declared by 'a'" in findings[0][1]

    findings = check_resources([resource("a", **GOOD), resource("b", **other)])
    assert "already used by 'a'" in findings[0][1]
