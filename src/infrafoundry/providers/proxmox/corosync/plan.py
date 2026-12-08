"""Diff of the declared corosync links against the live cluster (pure, additive only)."""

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


@dataclass
class CorosyncPlan:
    """The additions a run would make, and the reasons it refuses to make them."""

    add_links: dict[int, int | None] = field(default_factory=dict)
    add_addresses: dict[str, dict[int, str]] = field(default_factory=dict)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        """True when a link or an address would be added."""
        return bool(self.add_links or self.add_addresses)

    @property
    def counts(self) -> dict[str, int]:
        """Creates (links touched), updates and deletes (always 0)."""
        touched = set(self.add_links) | {n for per in self.add_addresses.values() for n in per}
        return {"create": len(touched), "update": 0, "delete": 0}

    def summary_lines(self) -> list[str]:
        """One line per link to touch, naming each node's address."""
        by_link: dict[int, list[str]] = {}
        for node in sorted(self.add_addresses):
            for link, address in sorted(self.add_addresses[node].items()):
                by_link.setdefault(link, []).append(f"{node}={address}")
        for link in self.add_links:
            by_link.setdefault(link, [])
        return [f"add link {link}: {', '.join(by_link[link])}" for link in sorted(by_link)]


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
    for link in sorted(live.links):
        if link not in declared:
            plan.refusals.append(f"would remove link {link}: declare it or remove it by hand")
    for link, priority in sorted(declared.items()):
        if link in live.links and priority is not None and live.links[link] != priority:
            plan.refusals.append(
                f"link {link}: knet_link_priority is {live.links[link]}, "
                f"refusing to change it to {priority} (changes are additive only)"
            )
        if link not in live.links:
            plan.add_links[link] = priority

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
                if current[link] != address:
                    plan.refusals.append(
                        f"node '{name}' link {link} has address {current[link]}, "
                        f"refusing to change it to {address}"
                    )
                continue
            plan.add_addresses.setdefault(name, {})[link] = address
            if not _is_ip(address):
                plan.warnings.append(
                    f"node '{name}' link {link}: '{address}' is not an IP literal; "
                    "not checked against the node's interfaces"
                )
            elif address not in live.interfaces.get(name, set()):
                plan.refusals.append(
                    f"node '{name}' link {link}: {address} is not on any of the node's interfaces"
                )
    return plan
