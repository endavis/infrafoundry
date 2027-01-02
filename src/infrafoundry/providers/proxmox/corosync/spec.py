"""The declared corosync links, parsed from a ``corosync`` resource."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.core.provider import ResourceConfig

RING_KEY_RE = re.compile(r"^ring([0-7])_addr$")
"""``ringN_addr`` keys of a node entry; corosync knet supports links 0 to 7."""


@dataclass(frozen=True)
class LinkSpec:
    """One declared link."""

    link: int
    priority: int | None = None
    allow_readdress: bool = False
    """The link may be removed and added again with new addresses."""


@dataclass(frozen=True)
class NodeSpec:
    """One declared node: its address on each link and where to reach it over SSH."""

    name: str
    addresses: dict[int, str]
    ssh_host: str | None = None

    @property
    def host(self) -> str:
        """The SSH target: ``ssh_host``, else the node name."""
        return self.ssh_host or self.name


@dataclass(frozen=True)
class CorosyncSpec:
    """The declared state of the cluster's links."""

    name: str
    links: list[LinkSpec] = field(default_factory=list)
    nodes: dict[str, NodeSpec] = field(default_factory=dict)
    edit_node: str = ""
    remove_links: tuple[int, ...] = ()
    """Links that may be removed from the cluster."""

    @property
    def link_map(self) -> dict[int, int | None]:
        """``{link: priority}``."""
        return {link.link: link.priority for link in self.links}

    @property
    def address_map(self) -> dict[str, dict[int, str]]:
        """``{node: {link: address}}``."""
        return {name: dict(node.addresses) for name, node in self.nodes.items()}


def spec_from_resource(resource: ResourceConfig) -> CorosyncSpec:
    """Parse a ``corosync`` resource.

    Raises:
        ValueError: If the resource is malformed (the validator reports this at plan time).
    """
    config: dict[str, Any] = resource.config or {}
    links: list[LinkSpec] = []
    for entry in config.get("links") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("link"), int):
            raise ValueError(f"corosync '{resource.name}': each link needs an integer 'link'")
        priority = entry.get("knet_link_priority")
        links.append(
            LinkSpec(
                entry["link"],
                int(priority) if priority is not None else None,
                entry.get("allow_readdress") is True,
            )
        )
    remove_links = config.get("remove_links") or []
    if not isinstance(remove_links, list) or not all(type(n) is int for n in remove_links):
        raise ValueError(f"corosync '{resource.name}': 'remove_links' must be a list of integers")
    nodes: dict[str, NodeSpec] = {}
    raw_nodes = config.get("nodes") or {}
    if not isinstance(raw_nodes, dict):
        raise ValueError(f"corosync '{resource.name}': 'nodes' must be a mapping")
    for name, node in raw_nodes.items():
        node = node or {}
        addresses = {
            int(match.group(1)): str(value)
            for key, value in node.items()
            if (match := RING_KEY_RE.match(str(key)))
        }
        ssh_host = node.get("ssh_host")
        nodes[str(name)] = NodeSpec(str(name), addresses, str(ssh_host) if ssh_host else None)
    edit_node = str(config.get("edit_node") or next(iter(nodes), ""))
    return CorosyncSpec(resource.name, links, nodes, edit_node, tuple(remove_links))
