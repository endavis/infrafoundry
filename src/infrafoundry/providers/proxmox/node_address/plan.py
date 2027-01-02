"""Compare the declared node addresses with the nodes, and refuse what cannot be decided.

Pure code: the caller reads the cluster into a :class:`LiveCluster`. A node needs up to three
steps: ``hosts`` (the node's line), ``publish`` (the address the cluster reports) and
``certificate`` (the names of ``pve-ssl.pem``). Only what is missing is planned, so a run that
stopped is finished by the next one.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .hosts import own_line, replace_address
from .spec import TYPE_NAME, NodeAddress

HOSTS = "hosts"
PUBLISH = "publish"
CERTIFICATE = "certificate"
CERTIFICATE_FILE = "pve-ssl.pem"


@dataclass(frozen=True)
class NodeState:
    """What is read from one online node."""

    hosts: str
    digest: str
    addresses: frozenset[str]
    """The addresses of its interfaces."""
    certificate_names: frozenset[str]
    """The names of ``pve-ssl.pem``; empty when it is not there."""


@dataclass(frozen=True)
class LiveNode:
    """One node; ``state`` is None when it was not read."""

    name: str
    online: bool
    ip: str | None = None
    ring_addresses: tuple[str, ...] = ()
    """The corosync ``ringN_addr`` values of the node."""
    state: NodeState | None = None
    error: str | None = None
    """Why an online node could not be read."""


@dataclass(frozen=True)
class LiveCluster:
    """The nodes of the cluster."""

    nodes: Mapping[str, LiveNode]
    has_cluster: bool
    quorate: bool


@dataclass(frozen=True)
class Step:
    """One change of a node."""

    kind: str
    resource_name: str
    node: str
    detail: str

    @property
    def line(self) -> str:
        """The plan line of this step."""
        return f"update {TYPE_NAME} '{self.resource_name}' {self.node} {self.kind}: {self.detail}"


@dataclass(frozen=True)
class NodeChange:
    """What an apply needs for one node that has steps."""

    resource_name: str
    node: str
    address: str
    published: str
    """The address the cluster reported at plan time."""
    hosts: str
    """The hosts file as it must be."""
    digest: str
    """The digest of the hosts file at plan time."""
    kinds: tuple[str, ...]


@dataclass
class NodeAddressPlan:
    """The planned changes and what the plan noticed."""

    steps: list[Step] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    changes: dict[str, NodeChange] = field(default_factory=dict)
    nodes: tuple[str, ...] = ()
    """Every node of the cluster."""

    @property
    def has_changes(self) -> bool:
        """True when a node would change."""
        return bool(self.steps)

    @property
    def counts(self) -> dict[str, int]:
        """One update per node with steps."""
        return {"create": 0, "update": len({s.node for s in self.steps}), "delete": 0}

    def summary_lines(self) -> list[str]:
        """One line per step."""
        return [step.line for step in self.steps]


def normalize_name(value: str) -> str:
    """Return an address in its canonical form, and a host name without case."""
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return value.casefold()


def certificate_names(rows: Any) -> frozenset[str]:
    """Return the names of ``pve-ssl.pem`` from ``GET nodes/{node}/certificates/info``.

    Args:
        rows: The data of the answer.

    Raises:
        ValueError: If the answer or the names of the certificate cannot be read.
    """
    if not isinstance(rows, list) or not all(isinstance(row, Mapping) for row in rows):
        raise ValueError("the certificate list cannot be read")
    for row in rows:
        if row.get("filename") == CERTIFICATE_FILE:
            names = row.get("san")
            if not isinstance(names, list):
                raise ValueError(f"the names of {CERTIFICATE_FILE} cannot be read")
            return frozenset(normalize_name(str(name)) for name in names)
    return frozenset()


def _node_steps(
    plan: NodeAddressPlan, wanted: NodeAddress, live: LiveCluster, node: LiveNode
) -> None:
    where = f"node '{node.name}'"
    state = node.state
    if state is None:
        plan.refusals.append(f"{where} could not be read ({node.error or 'no data'})")
        return
    try:
        current = own_line(state.hosts, wanted.node, wanted.fqdn).address
        hosts = replace_address(state.hosts, wanted.node, wanted.fqdn, wanted.address)
    except ValueError as exc:
        plan.refusals.append(f"{where}: {exc}")
        return
    if node.ip is None:
        plan.refusals.append(f"{where}: the cluster does not report its address")
        return

    address = wanted.address
    details: dict[str, str] = {}
    if current != address:
        details[HOSTS] = f"{current} -> {address}"
    if node.ip != address:
        details[PUBLISH] = f"cluster address {node.ip} -> {address}"
    if address not in state.certificate_names:
        old = node.ip if node.ip != address else current
        details[CERTIFICATE] = (
            f"reissue for {address}" if old == address else f"reissue for {old} -> {address}"
        )
    if not details:
        return

    if address not in state.addresses:
        plan.refusals.append(
            f"{where}: {address} is not on one of its interfaces (a token without SDN.Audit "
            "does not see bridges)"
        )
    for other in live.nodes.values():
        if other.name != node.name and other.ip == address:
            plan.refusals.append(f"{where}: {address} is the address of node '{other.name}'")
    if not node.ring_addresses:
        plan.refusals.append(f"{where}: its corosync addresses cannot be read")
    names = {wanted.node.casefold(), wanted.fqdn.casefold()}
    if by_name := sorted(v for v in node.ring_addresses if v.casefold() in names):
        plan.refusals.append(
            f"{where}: corosync uses the name {', '.join(by_name)} for a link, which the "
            "change would move; give the link an IP address first"
        )
    plan.steps.extend(
        Step(kind, wanted.resource_name, node.name, detail) for kind, detail in details.items()
    )
    plan.changes[node.name] = NodeChange(
        wanted.resource_name,
        node.name,
        address,
        node.ip,
        hosts,
        state.digest,
        tuple(details),
    )


def compute_plan(wanted: list[NodeAddress], live: LiveCluster) -> NodeAddressPlan:
    """Compare *wanted* with *live*.

    Args:
        wanted: The declared addresses in scope.
        live: What was read from the cluster.
    """
    plan = NodeAddressPlan(nodes=tuple(sorted(live.nodes)))
    if not live.has_cluster:
        plan.refusals.append("node_address needs a cluster; a standalone node is not supported")
        return plan
    for address in sorted(wanted, key=lambda w: w.node):
        node = live.nodes.get(address.node)
        if node is None:
            plan.refusals.append(f"node '{address.node}' is not in the cluster")
        elif not node.online:
            plan.refusals.append(f"node '{address.node}' is offline; it cannot be read")
        else:
            _node_steps(plan, address, live, node)
    if plan.steps:
        if offline := sorted(n.name for n in live.nodes.values() if not n.online):
            plan.refusals.append(f"offline node(s): {', '.join(offline)}")
        if not live.quorate:
            plan.refusals.append("the cluster is not quorate")
        if len(live.nodes) < 2:
            plan.refusals.append("no other node can check the new address")
    return plan
