"""Read the cluster's corosync state from the Proxmox API and from ``corosync-cfgtool``."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import Any

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.corosync.plan import LiveCluster
from infrafoundry.providers.proxmox.corosync.spec import RING_KEY_RE

logger = logging.getLogger(__name__)

_HA_IDLE = {"disabled", "ignored"}
_LINK_RE = re.compile(r"^\s*LINK ID\s+(\d+)")
_PEER_RE = re.compile(r"^\s*nodeid:\s*(\d+):\s*(\S+)")
_ADDR_RE = re.compile(r"^\s*addr\s*=\s*(\S+)")
_VERSION_RE = re.compile(r"^totem\.config_version \(u\d+\) = (\d+)\s*$", re.MULTILINE)


def _data(client: ProxmoxClient, endpoint: str) -> Any:
    return client.get_json(endpoint).get("data")


def _quorate(status: Any) -> bool:
    if not isinstance(status, list):
        return False
    for entry in status:
        if isinstance(entry, dict) and entry.get("type") == "cluster":
            return str(entry.get("quorate")) == "1"
    return False


def _online(status: Any) -> dict[str, bool]:
    return {
        str(entry["name"]): str(entry.get("online")) == "1"
        for entry in (status if isinstance(status, list) else [])
        if isinstance(entry, dict)
        and entry.get("type") == "node"
        and entry.get("name")
        and entry.get("online") is not None
    }


def _nodes(data: Any) -> dict[str, dict[int, str]]:
    result: dict[str, dict[int, str]] = {}
    for entry in data if isinstance(data, list) else []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") or entry.get("node")
        if not isinstance(name, str):
            continue
        result[name] = {
            int(match.group(1)): str(value)
            for key, value in entry.items()
            if (match := RING_KEY_RE.match(str(key)))
        }
    return result


def _links(totem: Any) -> dict[int, int | None]:
    interfaces = totem.get("interface") if isinstance(totem, dict) else None
    links: dict[int, int | None] = {}
    if isinstance(interfaces, dict):
        for key, value in interfaces.items():
            entry = value if isinstance(value, dict) else {}
            number = str(entry.get("linknumber", key))
            priority = str(entry.get("knet_link_priority"))
            if number.isdigit():
                links[int(number)] = int(priority) if priority.isdigit() else None
    return links


def _addresses(data: Any) -> set[str]:
    found: set[str] = set()
    for entry in data if isinstance(data, list) else []:
        if not isinstance(entry, dict):
            continue
        for key in ("address", "address6"):
            value = entry.get(key)
            if isinstance(value, str) and value:
                found.add(value.split("/")[0])
        for key in ("cidr", "cidr6"):
            value = entry.get(key)
            if isinstance(value, str) and value:
                found.add(value.split("/")[0])
    return found


def read_live(client: ProxmoxClient, node_names: Iterable[str]) -> LiveCluster:
    """Read quorum, online state, node addresses, links and interface addresses.

    Raises:
        APIError: When a request fails.
    """
    nodes = _nodes(_data(client, "cluster/config/nodes"))
    status = _data(client, "cluster/status")
    links = _links(_data(client, "cluster/config/totem"))
    # A link also exists without an interface block, when a node has an address on it.
    for addresses in nodes.values():
        for link in addresses:
            links.setdefault(link, None)
    return LiveCluster(
        quorate=_quorate(status),
        online=_online(status),
        nodes=nodes,
        links=links or {0: None},
        interfaces={n: _addresses(_data(client, f"nodes/{n}/network")) for n in node_names},
    )


def parse_cfgtool_status(text: str) -> dict[int, dict[int, str]]:
    """Parse ``corosync-cfgtool -s`` into ``{link: {nodeid: status}}``.

    Text in any other format gives an empty map (the caller treats it as not verified).
    """
    result: dict[int, dict[int, str]] = {}
    link: int | None = None
    for line in text.splitlines():
        if match := _LINK_RE.match(line):
            link = int(match.group(1))
            result[link] = {}
        elif (peer := _PEER_RE.match(line)) and link is not None:
            result[link][int(peer.group(1))] = peer.group(2)
    return result


def parse_cfgtool_addresses(text: str) -> dict[int, str]:
    """Parse the running address of each link from ``corosync-cfgtool -s``."""
    result: dict[int, str] = {}
    link: int | None = None
    for line in text.splitlines():
        if match := _LINK_RE.match(line):
            link = int(match.group(1))
        elif (addr := _ADDR_RE.match(line)) and link is not None:
            result[link] = addr.group(1)
    return result


def parse_running_version(text: str) -> int | None:
    """Parse ``corosync-cmapctl -g totem.config_version``; None when it is not there."""
    match = _VERSION_RE.search(text)
    return int(match.group(1)) if match else None


def ha_warnings(client: ProxmoxClient) -> list[str]:
    """Return a warning when HA resources are active, or cannot be read."""
    fence = "a node that loses quorum fences itself"
    try:
        data = client.get_json("cluster/ha/resources").get("data")
    except APIError as exc:
        logger.debug("reading HA resources failed: %s", type(exc).__name__)
        data = None
    if not isinstance(data, list):
        return [f"the HA resources could not be read; if any are active, {fence}"]
    active = [
        str(r.get("sid"))
        for r in data
        if isinstance(r, dict) and str(r.get("state")) not in _HA_IDLE
    ]
    if not active:
        return []
    return [f"HA resources are active ({', '.join(active)}): {fence}"]
