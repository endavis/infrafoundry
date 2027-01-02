"""Diff the declared VLAN interfaces against the nodes, and refuse what could cut one off.

Pure code: the caller reads the cluster into a :class:`LiveCluster` and passes the name
resolver. Anything that cannot be decided is a refusal.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .spec import TYPE_NAME, Key, NodeVlan

CREATE = "create"
UPDATE = "update"
DELETE = "delete"

Resolver = Callable[[str], list[str]]
"""Return the addresses of a host name; raises ``OSError`` when it cannot."""

_VOLATILE = ("active", "priority")
_VLAN_NAME_RE = re.compile(r"vlan(\d+)\Z")


def _ip(value: str) -> str:
    return str(ipaddress.ip_address(value.split("/")[0].split("%")[0]))


@dataclass(frozen=True)
class LiveInterface:
    """One row of ``GET nodes/{node}/network``."""

    name: str
    type: str
    cidr: str | None
    gateway: str | None
    mtu: int | None
    comment: str
    autostart: bool
    active: bool
    addresses: frozenset[str]
    row: Mapping[str, Any]

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> LiveInterface:
        """Parse one row.

        Args:
            row: A data item of the network list.

        Raises:
            ValueError: If an address or the MTU cannot be read.
            KeyError: If the row has no name.
        """

        def text(name: str) -> str:
            return str(row.get(name) or "")

        cidr = text("cidr")
        if not cidr and text("address"):
            netmask = text("netmask")
            cidr = f"{text('address')}/{netmask}" if netmask else text("address")
        addresses = {
            _ip(value) for name in ("cidr", "cidr6", "address", "address6") if (value := text(name))
        }
        return cls(
            name=str(row["iface"]),
            type=text("type"),
            cidr=str(ipaddress.ip_interface(cidr)) if cidr else None,
            gateway=text("gateway") or None,
            mtu=int(text("mtu")) if text("mtu") else None,
            comment=text("comments").strip(),
            autostart=text("autostart") == "1",
            active=text("active") == "1",
            addresses=frozenset(addresses),
            row=dict(row),
        )

    @property
    def stable_row(self) -> dict[str, Any]:
        """The row without the fields that change on their own."""
        return {k: v for k, v in self.row.items() if k not in _VOLATILE}


@dataclass(frozen=True)
class LiveNode:
    """One node; ``interfaces`` is empty when it is offline."""

    name: str
    online: bool
    ip: str | None = None
    ring_addresses: tuple[str, ...] = ()
    """The corosync ``ringN_addr`` values of the node."""
    interfaces: Mapping[str, LiveInterface] = field(default_factory=dict)
    pending: bool = False
    """True when the node has staged network changes."""


@dataclass(frozen=True)
class LiveCluster:
    """The nodes, and what tells which of their addresses are needed to reach them."""

    nodes: Mapping[str, LiveNode]
    has_cluster: bool
    quorate: bool
    api_host: str | None


@dataclass(frozen=True)
class Step:
    """One staged write."""

    kind: str
    resource_name: str
    node: str
    interface: str
    params: dict[str, Any]
    detail: str
    replaces: bool = False
    """True for a write that belongs to a changed identity of ``resource_name``."""

    @property
    def line(self) -> str:
        """The plan line of this step."""
        return (
            f"{self.kind} {TYPE_NAME} '{self.resource_name}' {self.node} {self.interface}"
            f": {self.detail}"
        )

    @property
    def order(self) -> int:
        """Deletes, updates that drop a gateway, other updates, creates."""
        if self.kind == DELETE:
            return 0
        if self.kind == CREATE:
            return 3
        return 1 if "delete" in self.params else 2


@dataclass
class NodeNetworkPlan:
    """The planned writes and what the plan noticed."""

    steps: list[Step] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    """Nodes in scope with staged changes."""
    live: LiveCluster | None = None

    @property
    def has_changes(self) -> bool:
        """True when something would be written."""
        return bool(self.steps)

    @property
    def counts(self) -> dict[str, int]:
        """Creates, updates and deletes."""
        return count_steps(self.steps)

    def summary_lines(self) -> list[str]:
        """One line per step."""
        return [step.line for step in self.steps]


def count_steps(steps: list[Step]) -> dict[str, int]:
    """Count the steps by kind."""
    return {kind: sum(1 for s in steps if s.kind == kind) for kind in (CREATE, UPDATE, DELETE)}


def deletions(
    desired: list[NodeVlan],
    managed: Mapping[str, Key],
    targets: set[str],
    add_only: bool,
) -> list[tuple[str, Key, bool]]:
    """Return ``(resource name, identity, replaced)`` of the managed interfaces to delete.

    A changed identity of a selected resource counts in every mode, unless another resource
    declares the old one. A row that left the config counts only in a full, not add-only run.
    """
    handled = {d.key for d in desired}
    result: list[tuple[str, Key, bool]] = []
    for vlan in desired:
        if targets and vlan.resource_name not in targets:
            continue
        old = managed.get(vlan.resource_name)
        if old is not None and old not in handled:
            handled.add(old)
            result.append((vlan.resource_name, old, True))
    if not add_only and not targets:
        for name, key in managed.items():
            if key not in handled:
                handled.add(key)
                result.append((name, key, False))
    return result


def scope_nodes(
    desired: list[NodeVlan],
    managed: Mapping[str, Key],
    targets: set[str],
    add_only: bool,
) -> set[str]:
    """The nodes a run looks at; empty means no API call is needed."""
    return {d.node for d in desired if not targets or d.resource_name in targets} | {
        key[0] for _, key, _ in deletions(desired, managed, targets, add_only)
    }


def differences(vlan: NodeVlan, live: LiveInterface) -> list[str]:
    """Return the fields of *live* that are not as declared."""
    found: list[str] = []
    if live.cidr != vlan.address:
        found.append(f"address {live.cidr or '-'} -> {vlan.address}")
    if live.gateway != vlan.gateway:
        found.append(f"gateway {live.gateway or '-'} -> {vlan.gateway or '-'}")
    if vlan.mtu is not None and live.mtu != vlan.mtu:
        found.append(f"mtu {live.mtu or '-'} -> {vlan.mtu}")
    if vlan.comment is not None and live.comment != vlan.comment:
        found.append(f"comment '{live.comment}' -> '{vlan.comment}'")
    if not live.autostart:
        found.append("autostart off -> on")
    return found


def _params(vlan: NodeVlan) -> dict[str, Any]:
    params: dict[str, Any] = {"type": "vlan", "cidr": vlan.address, "autostart": 1}
    if vlan.gateway is not None:
        params["gateway"] = vlan.gateway
    if vlan.mtu is not None:
        params["mtu"] = vlan.mtu
    if vlan.comment is not None:
        params["comments"] = vlan.comment
    return params


def _vlan_identity(live: LiveInterface) -> tuple[str, str] | None:
    """Return ``(raw device, tag)`` of a live VLAN interface, as far as it is told."""
    raw = str(live.row.get("vlan-raw-device") or "")
    tag = str(live.row.get("vlan-id") or "")
    if "." in live.name:
        parent, suffix = live.name.rsplit(".", 1)
        raw, tag = raw or parent, tag or suffix
    elif match := _VLAN_NAME_RE.match(live.name):
        tag = tag or match.group(1)
    return (raw, tag) if raw and tag else None


def _users(node: LiveNode, interface: str) -> list[str]:
    return sorted(
        other.name
        for other in node.interfaces.values()
        if other.name != interface
        and (
            interface in str(other.row.get("bridge_ports") or "").split()
            or interface in str(other.row.get("slaves") or "").split()
            or other.row.get("vlan-raw-device") == interface
        )
    )


class _Lockout:
    """The addresses a node is reached by: its own, corosync's and the API URL's."""

    def __init__(self, live: LiveCluster, resolve: Resolver) -> None:
        self._live = live
        self._resolve = resolve
        self._cache: dict[str, tuple[set[str], str | None]] = {}

    def _addresses_of(self, host: str) -> set[str]:
        try:
            return {_ip(host)}
        except ValueError:
            pass
        found = {_ip(a) for a in self._resolve(host)}
        if not found:
            raise OSError(f"no address for {host}")
        return found

    def _collect(self, node: LiveNode) -> tuple[set[str], str | None]:
        if not node.ip:
            return set(), "the cluster does not report the node's own address"
        if self._live.has_cluster and not node.ring_addresses:
            return set(), "the node's corosync addresses cannot be read"
        if not self._live.api_host:
            return set(), "the API URL has no host"
        found: set[str] = set()
        for host in (node.ip, *node.ring_addresses, self._live.api_host):
            try:
                found |= self._addresses_of(host)
            except OSError, ValueError:
                return set(), f"'{host}' cannot be resolved"
        return found, None

    def check(self, node: LiveNode, interface: LiveInterface, action: str) -> str | None:
        """Return why *action* on *interface* is refused, or None."""
        if node.name not in self._cache:
            self._cache[node.name] = self._collect(node)
        addresses, problem = self._cache[node.name]
        where = f"{node.name} {interface.name}"
        if problem:
            return f"cannot tell whether {where} is needed to reach the node ({problem})"
        if held := sorted(addresses & interface.addresses):
            return (
                f"refusing to {action} {where}: it holds {', '.join(held)}, which the node is "
                "reached by (node address, corosync link or API URL)"
            )
        return None


def _check_node(live: LiveCluster, name: str, plan: NodeNetworkPlan) -> LiveNode | None:
    node = live.nodes.get(name)
    if node is None:
        plan.refusals.append(f"node '{name}' is not in the cluster")
        return None
    if not node.online:
        plan.refusals.append(f"node '{name}' is offline; its network cannot be read")
        return None
    if node.pending:
        plan.pending.append(name)
        plan.warnings.append(
            f"node '{name}' has pending network changes; an apply is refused until they are "
            "applied or reverted"
        )
    return node


def _delete(
    plan: NodeNetworkPlan,
    lockout: _Lockout,
    node: LiveNode,
    resource_name: str,
    interface: str,
    replaces: bool,
) -> None:
    found = node.interfaces.get(interface)
    if found is None:
        return
    if found.type != "vlan":
        plan.refusals.append(
            f"refusing to delete {node.name} {interface}: it is a {found.type}, not a VLAN"
        )
        return
    if users := _users(node, interface):
        plan.refusals.append(
            f"refusing to delete {node.name} {interface}: used by {', '.join(users)}"
        )
    if problem := lockout.check(node, found, "delete"):
        plan.refusals.append(problem)
    detail = f"address {found.cidr or '-'}"
    if cidr6 := found.row.get("cidr6"):
        detail += f" {cidr6}"
    if found.gateway:
        detail += f" gateway {found.gateway}"
    plan.steps.append(
        Step(DELETE, resource_name, node.name, interface, {}, detail, replaces=replaces)
    )


def _declared(
    plan: NodeNetworkPlan,
    lockout: _Lockout,
    node: LiveNode,
    vlan: NodeVlan,
    replaces: bool,
) -> None:
    where = f"{node.name} {vlan.interface}"
    parent = node.interfaces.get(vlan.parent)
    if parent is None:
        plan.refusals.append(
            f"{where}: parent interface '{vlan.parent}' does not exist, or it is a bridge the API "
            "token may not see (that needs SDN.Audit)"
        )
        return
    if others := sorted(
        other.name
        for other in node.interfaces.values()
        if other.name != vlan.interface and _vlan_identity(other) == (vlan.parent, str(vlan.tag))
    ):
        plan.refusals.append(
            f"{where}: VLAN {vlan.tag} on {vlan.parent} already exists as {', '.join(others)}"
        )
        return
    if vlan.mtu is not None and parent.mtu is not None and vlan.mtu > parent.mtu:
        plan.warnings.append(f"{where}: mtu {vlan.mtu} is above the {parent.mtu} of {vlan.parent}")

    found = node.interfaces.get(vlan.interface)
    if found is None:
        detail = f"address {vlan.address}"
        if vlan.gateway:
            detail += f" gateway {vlan.gateway}"
        params = {"iface": vlan.interface, **_params(vlan)}
        plan.steps.append(
            Step(CREATE, vlan.resource_name, node.name, vlan.interface, params, detail, replaces)
        )
        return
    if found.type != "vlan":
        plan.refusals.append(f"{where}: an interface of that name is a {found.type}, not a VLAN")
        return
    changed = differences(vlan, found)
    if not changed:
        if not found.active:
            plan.warnings.append(f"{where}: matches the config but is not active")
        return
    if str(found.row.get("method") or "") == "dhcp":
        plan.refusals.append(
            f"{where}: it is configured by DHCP, so its address and gateway cannot be checked"
        )
        return
    if (method6 := str(found.row.get("method6") or "")) in ("auto", "dhcp"):
        plan.refusals.append(
            f"{where}: its IPv6 is set to '{method6}', which an update over the API would remove"
        )
        return
    if found.cidr != vlan.address and (
        problem := lockout.check(node, found, "change the address of")
    ):
        plan.refusals.append(problem)
    params = _params(vlan)
    # An update keeps every field it omits except this one (Proxmox VE 9.3.1).
    if cidr6 := found.row.get("cidr6"):
        params["cidr6"] = str(cidr6)
    if found.gateway and vlan.gateway is None:
        params["delete"] = "gateway"
    plan.steps.append(
        Step(
            UPDATE,
            vlan.resource_name,
            node.name,
            vlan.interface,
            params,
            ", ".join(changed),
            replaces,
        )
    )


def _check_gateways(plan: NodeNetworkPlan, node: LiveNode) -> None:
    """Refuse a final state with two default gateways, or with none where there is one."""
    now = {i.name for i in node.interfaces.values() if i.gateway}
    final = set(now)
    steps = [s for s in plan.steps if s.node == node.name]
    for step in steps:
        if "gateway" in step.params:
            final.add(step.interface)
        else:
            final.discard(step.interface)
    if not steps:
        return
    if len(final) > 1:
        plan.refusals.append(
            f"node '{node.name}' would have a default gateway on {', '.join(sorted(final))}; "
            "declare the interface that loses it in the same run"
        )
    elif now and not final:
        plan.refusals.append(
            f"node '{node.name}' would be left without a default gateway "
            f"(it is on {', '.join(sorted(now))} now)"
        )


def _check_addresses(plan: NodeNetworkPlan, live: LiveCluster, selected: list[NodeVlan]) -> None:
    """Refuse a declared address that another interface has."""
    gone = {(s.node, s.interface) for s in plan.steps if s.kind == DELETE}
    now: dict[Key, frozenset[str]] = {
        (node.name, i.name): i.addresses
        for node in live.nodes.values()
        for i in node.interfaces.values()
    }
    final = {key: value for key, value in now.items() if key not in gone}
    for vlan in selected:
        # Static IPv6 stays on an updated interface.
        kept = {a for a in now.get(vlan.key, frozenset()) if ":" in a}
        final[vlan.key] = frozenset(kept | {vlan.ip})
    for vlan in selected:
        holders = {key for key, value in final.items() if vlan.ip in value}
        holders |= {key for key, value in now.items() if key[0] != vlan.node and vlan.ip in value}
        if others := sorted(holders - {vlan.key}):
            plan.refusals.append(
                f"{vlan.node} {vlan.interface}: address {vlan.ip} is already on "
                + ", ".join(f"{node} {interface}" for node, interface in others)
            )


def _finish(plan: NodeNetworkPlan, live: LiveCluster, scope: set[str]) -> NodeNetworkPlan:
    for name in sorted(scope):
        node = live.nodes.get(name)
        if node is not None and node.online:
            _check_gateways(plan, node)
    if plan.steps and not live.quorate:
        plan.refusals.append("the cluster is not quorate")
    plan.steps.sort(key=lambda s: (s.node, s.order, s.interface))
    return plan


def compute_plan(
    desired: list[NodeVlan],
    live: LiveCluster,
    managed: Mapping[str, Key],
    *,
    resolve: Resolver,
    targets: set[str] | None = None,
    add_only: bool = False,
) -> NodeNetworkPlan:
    """Plan the writes of an apply.

    Args:
        desired: Every declared interface, also those a targeted run does not select.
        live: The cluster.
        managed: Managed row name to identity.
        resolve: Resolves host names; used only for a delete or an address change.
        targets: Restrict to these resource names.
        add_only: Suppress the delete of interfaces that left the config.

    Returns:
        The plan, with everything that refuses it.
    """
    targets = targets or set()
    selected = [d for d in desired if not targets or d.resource_name in targets]
    stale = deletions(desired, managed, targets, add_only)
    scope = scope_nodes(desired, managed, targets, add_only)
    plan = NodeNetworkPlan(live=live)
    if not scope:
        return plan
    nodes = {name: _check_node(live, name, plan) for name in sorted(scope)}
    for name, other in sorted(live.nodes.items()):
        if name not in scope and not other.online:
            plan.warnings.append(f"node '{name}' is offline; its addresses were not checked")

    lockout = _Lockout(live, resolve)
    for resource_name, (node_name, interface), replaced in stale:
        if node := nodes[node_name]:
            _delete(plan, lockout, node, resource_name, interface, replaced)
    replaced_names = {name for name, _, replaced in stale if replaced}
    readable: list[NodeVlan] = []
    for vlan in selected:
        if node := nodes[vlan.node]:
            readable.append(vlan)
            _declared(plan, lockout, node, vlan, vlan.resource_name in replaced_names)
    _check_addresses(plan, live, readable)
    return _finish(plan, live, scope)


def compute_destroy(
    desired: list[NodeVlan],
    live: LiveCluster,
    *,
    resolve: Resolver,
    targets: set[str] | None = None,
) -> NodeNetworkPlan:
    """Plan the delete of the selected declared interfaces that exist.

    Args:
        desired: The declared interfaces.
        live: The cluster.
        resolve: Resolves host names.
        targets: Restrict to these resource names.

    Returns:
        The plan, with everything that refuses it.
    """
    selected = [d for d in desired if not targets or d.resource_name in targets]
    plan = NodeNetworkPlan(live=live)
    scope = {d.node for d in selected}
    nodes = {name: _check_node(live, name, plan) for name in sorted(scope)}
    lockout = _Lockout(live, resolve)
    for vlan in selected:
        if node := nodes[vlan.node]:
            _delete(plan, lockout, node, vlan.resource_name, vlan.interface, False)
    return _finish(plan, live, scope)
