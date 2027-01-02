"""Comparing declared node addresses with the cluster (#2188)."""

from __future__ import annotations

from dataclasses import replace
from itertools import product
from typing import Any

import pytest

from infrafoundry.providers.proxmox.node_address.plan import (
    LiveCluster,
    LiveNode,
    NodeAddressPlan,
    NodeState,
    certificate_names,
    compute_plan,
)
from infrafoundry.providers.proxmox.node_address.spec import NodeAddress
from tests.helpers.fake_proxmox_node_address import hosts_text, new_ip, old_ip

pytestmark = pytest.mark.unit

WANTED = NodeAddress("one", "pve1", "pve1.example.com", new_ip(1))


def _node(
    number: int = 1,
    *,
    hosts_done: bool = False,
    published: bool = False,
    certified: bool = False,
    **changes: Any,
) -> LiveNode:
    name = f"pve{number}"
    state = NodeState(
        hosts=hosts_text(name, new_ip(number) if hosts_done else old_ip(number)),
        digest="d",
        addresses=frozenset({old_ip(number), new_ip(number)}),
        certificate_names=frozenset({new_ip(number) if certified else old_ip(number)}),
    )
    node = LiveNode(
        name=name,
        online=True,
        ip=new_ip(number) if published else old_ip(number),
        ring_addresses=(f"203.0.113.1{number}",),
        state=state,
    )
    return replace(node, **changes)


def _plan(*nodes: LiveNode, quorate: bool = True, has_cluster: bool = True) -> NodeAddressPlan:
    live = LiveCluster({n.name: n for n in nodes}, has_cluster, quorate)
    return compute_plan([WANTED], live)


@pytest.mark.parametrize(
    ("hosts", "published", "certified"), list(product([False, True], repeat=3))
)
def test_only_what_is_missing_is_planned(hosts: bool, published: bool, certified: bool) -> None:
    plan = _plan(_node(hosts_done=hosts, published=published, certified=certified), _node(2))

    missing = [
        kind
        for kind, done in (("hosts", hosts), ("publish", published), ("certificate", certified))
        if not done
    ]
    assert plan.refusals == []
    assert [s.kind for s in plan.steps] == missing
    assert plan.has_changes is bool(missing)
    assert plan.counts["update"] == (1 if missing else 0)


def test_the_details_show_old_and_new_address() -> None:
    lines = _plan(_node(), _node(2)).summary_lines()

    assert lines
    assert all(old_ip(1) in line and new_ip(1) in line for line in lines)


def test_a_standalone_node_is_refused() -> None:
    assert "standalone" in _plan(_node(), has_cluster=False).refusals[0]


@pytest.mark.parametrize(
    ("nodes", "message"),
    [
        ([_node(2)], "not in the cluster"),
        ([_node(online=False, state=None), _node(2)], "offline"),
        ([_node(state=None, error="boom"), _node(2)], "could not be read (boom)"),
        ([_node(ip=None), _node(2)], "does not report"),
    ],
)
def test_refusals_that_always_apply(nodes: list[LiveNode], message: str) -> None:
    plan = _plan(*nodes)

    assert any(message in r for r in plan.refusals), plan.refusals


def test_a_bad_hosts_line_is_refused_on_a_matching_node_too() -> None:
    node = _node(hosts_done=True, published=True, certified=True)
    assert node.state is not None
    broken = replace(node, state=replace(node.state, hosts="127.0.1.1 pve1.example.com pve1\n"))

    assert "loopback" in _plan(broken, _node(2)).refusals[0]


def _without_address() -> LiveNode:
    node = _node()
    assert node.state is not None
    return replace(node, state=replace(node.state, addresses=frozenset({old_ip(1)})))


@pytest.mark.parametrize(
    ("nodes", "quorate", "message"),
    [
        ([_node(), _node(2, online=False, state=None)], True, "offline node(s): pve2"),
        ([_node(), _node(2)], False, "not quorate"),
        ([_without_address(), _node(2)], True, "not on one of its interfaces"),
        ([_node(), _node(2, ip=new_ip(1))], True, "the address of node 'pve2'"),
        ([_node(ring_addresses=()), _node(2)], True, "corosync addresses cannot be read"),
        ([_node(ring_addresses=("PVE1",)), _node(2)], True, "corosync uses the name"),
        (
            [_node(ring_addresses=("pve1.example.com",)), _node(2)],
            True,
            "corosync uses the name",
        ),
        ([_node()], True, "no other node"),
    ],
)
def test_refusals_with_steps(nodes: list[LiveNode], quorate: bool, message: str) -> None:
    plan = _plan(*nodes, quorate=quorate)

    assert any(message in r for r in plan.refusals), plan.refusals


def test_an_offline_peer_does_not_refuse_an_empty_plan() -> None:
    node = _node(hosts_done=True, published=True, certified=True)

    plan = _plan(node, _node(2, online=False, state=None), quorate=False)

    assert plan.refusals == []
    assert plan.steps == []


def test_certificate_names_of_the_cluster_certificate() -> None:
    rows = [
        {"filename": "pveproxy-ssl.pem", "san": ["198.51.100.11"]},
        {"filename": "pve-ssl.pem", "san": ["192.0.2.11", "PVE1", "0000:0000::0001"]},
    ]

    assert certificate_names(rows) == {"192.0.2.11", "pve1", "::1"}
    assert certificate_names(rows[:1]) == frozenset()


@pytest.mark.parametrize("rows", [None, {}, ["x"], [{"filename": "pve-ssl.pem"}]])
def test_an_unreadable_certificate_list(rows: Any) -> None:
    with pytest.raises(ValueError):
        certificate_names(rows)
