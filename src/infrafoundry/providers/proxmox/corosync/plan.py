"""Diff of the declared corosync links against the live cluster (pure).

Additive by default. A link with ``allow_readdress`` may get new addresses and a link in
``remove_links`` may be removed, one link per run.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

from infrafoundry.providers.proxmox.corosync.spec import CorosyncSpec


@dataclass
class LiveCluster:
    """What the Proxmox API reports about the cluster."""

    quorate: bool
    nodes: dict[str, dict[int, str]] = field(default_factory=dict)
    links: dict[int, int | None] = field(default_factory=dict)
    interfaces: dict[str, set[str]] = field(default_factory=dict)
    online: dict[str, bool] = field(default_factory=dict)


@dataclass
class CorosyncPlan:
    """The changes a run would make, and the reasons it refuses to make them."""

    add_links: dict[int, int | None] = field(default_factory=dict)
    add_addresses: dict[str, dict[int, str]] = field(default_factory=dict)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    readdress: dict[int, dict[str, tuple[str, str]]] = field(default_factory=dict)
    """``{link: {node: (old address, new address)}}``."""
    remove: list[int] = field(default_factory=list)
    removed_addresses: dict[int, dict[str, str]] = field(default_factory=dict)
    re_add: list[int] = field(default_factory=list)
    """Missing links with ``allow_readdress``; they are also in ``add_links``."""

    @property
    def has_changes(self) -> bool:
        """True when a link or an address would be added, changed or removed."""
        return bool(self.add_links or self.add_addresses or self.readdress or self.remove)

    @property
    def guarded(self) -> set[int]:
        """Links whose change needs the checks of a re-address or removal."""
        return {*self.readdress, *self.remove, *self.re_add}

    @property
    def counts(self) -> dict[str, int]:
        """Links added, re-addressed and removed."""
        touched = set(self.add_links) | {n for per in self.add_addresses.values() for n in per}
        return {
            "create": len(touched - set(self.readdress)),
            "update": len(self.readdress),
            "delete": len(self.remove),
        }

    def summary_lines(self) -> list[str]:
        """One line per link to touch, naming each node's address."""
        by_link: dict[int, list[str]] = {}
        for node in sorted(self.add_addresses):
            for link, address in sorted(self.add_addresses[node].items()):
                by_link.setdefault(link, []).append(f"{node}={address}")
        for link in self.add_links:
            by_link.setdefault(link, [])
        lines = [f"add link {link}: {', '.join(by_link[link])}" for link in sorted(by_link)]
        for link, nodes in sorted(self.readdress.items()):
            changes = ", ".join(f"{n} {old} -> {new}" for n, (old, new) in sorted(nodes.items()))
            lines.append(f"re-address link {link} (removed, then added again): {changes}")
        for link in self.remove:
            current = sorted(self.removed_addresses.get(link, {}).items())
            lines.append(f"remove link {link}: {', '.join(f'{n}={a}' for n, a in current)}")
        return lines


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def diff(spec: CorosyncSpec, live: LiveCluster) -> CorosyncPlan:
    """Compare the declared links with the live cluster."""
    plan = CorosyncPlan()
    if not live.quorate:
        plan.refusals.append("the cluster is not quorate; refusing to change corosync links")

    declared = spec.link_map
    allowed = {link.link for link in spec.links if link.allow_readdress}
    if 0 in spec.remove_links:
        plan.refusals.append(
            "link 0 cannot be removed: every node needs a ring0_addr and link numbers start at "
            "0; to move it, set allow_readdress: true on link 0"
        )
    for link in sorted(set(spec.remove_links) & set(declared)):
        plan.refusals.append(f"link {link} is both declared and in remove_links")
    for link in sorted(live.links):
        if link in declared:
            continue
        if link != 0 and link in spec.remove_links:
            plan.remove.append(link)
            plan.removed_addresses[link] = {
                name: current[link] for name, current in live.nodes.items() if link in current
            }
            continue
        hint = "" if link == 0 else " (or list it in remove_links)"
        plan.refusals.append(f"would remove link {link}: declare it or remove it by hand{hint}")
    for link, priority in sorted(declared.items()):
        if link in live.links and priority is not None and live.links[link] != priority:
            plan.refusals.append(
                f"link {link}: knet_link_priority is {live.links[link]}, "
                f"refusing to change it to {priority} (changes are additive only)"
            )
        if link not in live.links:
            plan.add_links[link] = priority
            if link in allowed:
                plan.re_add.append(link)

    for name in sorted(set(spec.nodes) - set(live.nodes)):
        plan.refusals.append(f"node '{name}' is declared but not in the cluster")
    for name in sorted(set(live.nodes) - set(spec.nodes)):
        plan.refusals.append(f"node '{name}' is in the cluster but not declared")

    for name, node in spec.nodes.items():
        current = live.nodes.get(name)
        if current is None:
            continue
        for link, address in sorted(node.addresses.items()):
            if link in current:
                if current[link] == address:
                    continue
                if link in allowed:
                    plan.readdress.setdefault(link, {})[name] = (current[link], address)
                else:
                    plan.refusals.append(
                        f"node '{name}' link {link} has address {current[link]}, "
                        f"refusing to change it to {address} (set allow_readdress: true on "
                        f"link {link} to remove it and add it again)"
                    )
                continue
            plan.add_addresses.setdefault(name, {})[link] = address
            if link in plan.re_add:
                continue  # checked below
            if not _is_ip(address):
                plan.warnings.append(
                    f"node '{name}' link {link}: '{address}' is not an IP literal; "
                    "not checked against the node's interfaces"
                )
            elif address not in live.interfaces.get(name, set()):
                plan.refusals.append(
                    f"node '{name}' link {link}: {address} is not on any of the node's interfaces"
                )
    _check_guarded(spec, live, plan)
    _check_online(live, plan)
    return plan


def _check_guarded(spec: CorosyncSpec, live: LiveCluster, plan: CorosyncPlan) -> None:
    """Add the refusals that only concern a re-address or a removal."""
    changed = plan.guarded
    if not changed:
        return
    if len(changed) > 1:
        plan.refusals.append(
            f"links {sorted(changed)} would change; re-address or remove one link per run"
        )
    added = set(plan.add_links) | {link for per in plan.add_addresses.values() for link in per}
    if added - changed:
        plan.refusals.append(
            f"links {sorted(added - changed)} would be added in the same run as a re-address "
            "or removal; do that in a run of its own"
        )
    for link in sorted(changed):
        if not set(live.links) - {link}:
            plan.refusals.append(
                f"link {link} is the only link; nothing else would carry the cluster"
            )
    for link in sorted({*plan.readdress, *plan.re_add}):
        for name, node in spec.nodes.items():
            address = node.addresses.get(link)
            if address is None:
                plan.refusals.append(f"node '{name}' has no ring{link}_addr")
            elif not _is_ip(address):
                plan.refusals.append(
                    f"node '{name}' link {link}: '{address}' is not an IP address; a re-address "
                    "needs one, to check it against the node's interfaces"
                )
            elif address not in live.interfaces.get(name, set()):
                plan.refusals.append(
                    f"node '{name}' link {link}: {address} is not on any of the node's interfaces"
                )


def _check_online(live: LiveCluster, plan: CorosyncPlan) -> None:
    """Refuse any change while a node is offline: it could not rejoin afterwards."""
    if not plan.has_changes:
        return
    for name in sorted(set(live.nodes) | set(live.online)):
        # A plain addition tolerates a missing status; a re-address or removal does not.
        if not live.online.get(name, not plan.guarded):
            plan.refusals.append(
                f"node '{name}' is offline or reports no status; it could not rejoin the "
                "cluster after a change"
            )
