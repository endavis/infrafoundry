"""Diff and safety rules of ``node_vlan`` (#2186)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.node_network.manager import NodeNetworkManager
from infrafoundry.providers.proxmox.node_network.plan import NodeNetworkPlan
from tests.helpers.fake_proxmox_network import (
    FakeNetworkClient,
    resource,
    static_row,
    vlan_row,
)

pytestmark = pytest.mark.unit


def _no_lookup(host: str) -> list[str]:
    raise AssertionError(f"unexpected lookup of {host}")


def _plan(
    client: FakeNetworkClient,
    resources: list[ResourceConfig],
    managed: list[ResourceConfig] | None = None,
    **kwargs: Any,
) -> NodeNetworkPlan:
    kwargs.setdefault("resolve", _no_lookup)
    manager = NodeNetworkManager(client, resolve=kwargs.pop("resolve"))  # type: ignore[arg-type]
    return manager.plan(resources, managed_resources={"node_vlan": managed or []}, **kwargs)


def _mgmt(name: str = "mgmt", **change: Any) -> ResourceConfig:
    config = {
        "node": "pve1",
        "interface": "vmbr0.60",
        "address": "192.0.2.11/24",
        "gateway": "192.0.2.1",
        **change,
    }
    return resource(name, **{k: v for k, v in config.items() if v is not None})


def _vlan70(name: str = "storage", **change: Any) -> ResourceConfig:
    config = {"node": "pve1", "interface": "vmbr0.70", "address": "203.0.113.11/24", **change}
    return resource(name, **config)


def _refused(plan: NodeNetworkPlan, text: str) -> None:
    assert any(text in r for r in plan.refusals), plan.refusals


def test_a_matching_interface_is_adopted_with_no_steps() -> None:
    client = FakeNetworkClient()
    client.live["pve1"]["vmbr0.60"].update(mtu="9000", comments="by hand\n")

    plan = _plan(client, [_mgmt()])

    assert (plan.steps, plan.refusals, plan.warnings) == ([], [], [])


def test_missing_autostart_is_an_update() -> None:
    client = FakeNetworkClient()
    del client.live["pve1"]["vmbr0.60"]["autostart"]

    [step] = _plan(client, [_mgmt()]).steps

    assert (step.kind, step.params["autostart"]) == ("update", 1)
    assert "mtu" not in step.params


def test_a_gateway_move_drops_before_it_adds() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.50", "203.0.113.11/24"))
    new = resource(
        "a-new",
        node="pve1",
        interface="vmbr0.50",
        address="203.0.113.11/24",
        gateway="203.0.113.1",
    )

    plan = _plan(client, [new, _mgmt(gateway=None)])

    assert plan.refusals == []
    assert [(s.interface, s.params.get("delete")) for s in plan.steps] == [
        ("vmbr0.60", "gateway"),
        ("vmbr0.50", None),
    ]


def test_a_targeted_half_of_a_gateway_move_is_refused() -> None:
    client = FakeNetworkClient()
    new = _vlan70(gateway="203.0.113.1")

    plan = _plan(client, [new, _mgmt(gateway=None)], target_resources=["storage"])

    _refused(plan, "would have a default gateway on vmbr0.60, vmbr0.70")


def test_losing_the_only_gateway_is_refused() -> None:
    plan = _plan(FakeNetworkClient(), [_mgmt(gateway=None)])

    _refused(plan, "without a default gateway")


@pytest.mark.parametrize(
    ("node_ip", "ring", "api"),
    [
        ("192.0.2.11", "198.51.100.11", "203.0.113.99"),
        ("203.0.113.99", "192.0.2.11", "203.0.113.99"),
        ("203.0.113.99", "198.51.100.11", "192.0.2.11"),
    ],
    ids=["node ip", "ring address", "api address"],
)
@pytest.mark.parametrize("delete", [True, False], ids=["delete", "re-address"])
def test_a_lockout_interface_is_not_deleted_or_re_addressed(
    node_ip: str, ring: str, api: str, delete: bool
) -> None:
    client = FakeNetworkClient()
    client.nodes["pve1"].update(ip=node_ip, ring0_addr=ring)
    client.api_url = f"https://{api}:8006/api2/json"
    del client.live["pve1"]["vmbr0.60"]["gateway"]

    if delete:
        plan = _plan(client, [], managed=[_mgmt(gateway=None)])
    else:
        plan = _plan(client, [_mgmt(address="192.0.2.50/24", gateway=None)])

    _refused(plan, "which the node is reached by")


def test_a_gateway_mtu_and_comment_change_on_a_lockout_interface_is_allowed() -> None:
    plan = _plan(FakeNetworkClient(), [_mgmt(gateway="192.0.2.254", mtu=1400, comment="m")])

    assert plan.refusals == []
    assert [s.kind for s in plan.steps] == ["update"]


def test_a_failed_name_lookup_is_refused() -> None:
    client = FakeNetworkClient()
    client.api_url = "https://pve.example.com:8006/api2/json"

    def fail(host: str) -> list[str]:
        raise OSError("no such name")

    plan = _plan(client, [_mgmt(address="192.0.2.50/24")], resolve=fail)

    _refused(plan, "'pve.example.com' cannot be resolved")


def test_unreadable_corosync_addresses_are_refused() -> None:
    client = FakeNetworkClient()
    client.nodes["pve1"]["ring0_addr"] = ""

    _refused(_plan(client, [_mgmt(address="192.0.2.50/24")]), "corosync addresses")


def test_a_missing_parent_and_a_wrong_type_are_refused() -> None:
    client = FakeNetworkClient()
    client.add("pve1", static_row("vmbr0.70", "bridge"))

    _refused(_plan(client, [_vlan70(interface="vmbr9.70")]), "parent interface 'vmbr9'")
    _refused(_plan(client, [_vlan70()]), "is a bridge, not a VLAN")


def test_the_same_vlan_under_another_name_is_refused() -> None:
    client = FakeNetworkClient()
    client.add(
        "pve1",
        {"iface": "vlan70", "type": "vlan", "vlan-id": "70", "vlan-raw-device": "vmbr0"},
    )

    _refused(_plan(client, [_vlan70()]), "already exists as vlan70")


@pytest.mark.parametrize(
    "user",
    [
        static_row("vmbr1", "bridge", bridge_ports="vmbr0.70 eno2"),
        static_row("bond0", "bond", slaves="vmbr0.70"),
        {"iface": "x", "type": "vlan", "vlan-raw-device": "vmbr0.70"},
    ],
    ids=["bridge", "bond", "vlan"],
)
def test_an_interface_in_use_is_not_deleted(user: dict[str, Any]) -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))
    client.add("pve1", user)

    _refused(_plan(client, [], managed=[_vlan70()]), f"used by {user['iface']}")


def test_an_address_on_another_interface_is_refused() -> None:
    client = FakeNetworkClient()

    _refused(_plan(client, [_vlan70(address="192.0.2.12/24")]), "already on pve2 vmbr0.60")
    _refused(_plan(client, [_vlan70(address="198.51.100.11/24")]), "already on pve1 eno2")


def test_a_dhcp_interface_is_not_changed() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", method="dhcp"))

    _refused(_plan(client, [_vlan70()]), "configured by DHCP")


def test_an_offline_node_in_scope_is_refused_and_out_of_scope_warns() -> None:
    client = FakeNetworkClient()
    client.nodes["pve2"]["online"] = 0

    assert any("'pve2' is offline" in w for w in _plan(client, [_vlan70()]).warnings)
    _refused(_plan(client, [_vlan70(node="pve2")]), "'pve2' is offline")


def test_a_node_outside_the_cluster_is_refused() -> None:
    _refused(_plan(FakeNetworkClient(), [_vlan70(node="pve9")]), "not in the cluster")


def test_no_quorum_is_refused_only_with_steps() -> None:
    client = FakeNetworkClient()
    client.quorate = 0

    assert _plan(client, [_mgmt()]).refusals == []
    _refused(_plan(client, [_vlan70()]), "not quorate")


def test_inactive_and_mtu_above_the_parent_warn() -> None:
    client = FakeNetworkClient()
    client.live["pve1"]["vmbr0"]["mtu"] = "1500"
    del client.live["pve1"]["vmbr0.60"]["active"]

    warnings = _plan(client, [_mgmt(), _vlan70(mtu=9000)]).warnings

    assert any("not active" in w for w in warnings)
    assert any("above the 1500 of vmbr0" in w for w in warnings)


def test_a_removed_resource_is_deleted_only_in_a_full_run() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))
    client.add("pve1", vlan_row("vmbr0.80", "203.0.113.80/24"))  # unmanaged
    managed = [_vlan70()]

    assert [(s.kind, s.interface) for s in _plan(client, [_mgmt()], managed).steps] == [
        ("delete", "vmbr0.70")
    ]
    assert _plan(client, [_mgmt()], managed, add_only=True).steps == []
    assert _plan(client, [_mgmt()], managed, target_resources=["mgmt"]).steps == []


@pytest.mark.parametrize("kwargs", [{"add_only": True}, {"target_resources": ["storage"]}])
def test_a_changed_identity_deletes_the_old_interface(kwargs: dict[str, Any]) -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))
    wanted = _vlan70(interface="vmbr0.71", address="203.0.113.71/24")

    plan = _plan(client, [wanted], [_vlan70()], **kwargs)

    assert plan.refusals == []
    assert [(s.kind, s.interface, s.replaces) for s in plan.steps] == [
        ("delete", "vmbr0.70", True),
        ("create", "vmbr0.71", True),
    ]


def test_nothing_declared_or_managed_makes_no_call() -> None:
    client = FakeNetworkClient()

    assert _plan(client, []).steps == []
    assert client.calls == []


@pytest.mark.parametrize("method6", ["auto", "dhcp"])
def test_an_interface_with_automatic_ipv6_is_not_changed(method6: str) -> None:
    client = FakeNetworkClient()
    client.live["pve1"]["vmbr0.60"].update(method6=method6)

    assert _plan(client, [_mgmt()]).refusals == []
    plan = _plan(client, [_mgmt(mtu=1400)])

    _refused(plan, f"its IPv6 is set to '{method6}'")
    assert plan.steps == []


def test_a_hidden_parent_names_the_permission() -> None:
    client = FakeNetworkClient()
    del client.live["pve1"]["vmbr0"]

    _refused(_plan(client, [_vlan70()]), "SDN.Audit")


def test_a_delete_shows_the_ipv6_address() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24", cidr6="2001:db8:70::11/64"))

    [step] = _plan(client, [_mgmt()], [_vlan70()]).steps

    assert step.detail == "address 203.0.113.11/24 2001:db8:70::11/64"
