"""Resource schema of ``node_vlan``: a VLAN interface of a Proxmox node (#2186).

Fields: ``node``, ``interface`` (``<parent>.<tag>``), ``address`` (IPv4 with prefix) and the
optional ``gateway``, ``mtu`` and ``comment``. The identity is ``(node, interface)``. An
undeclared ``mtu`` or ``comment`` is unmanaged; an undeclared ``gateway`` is removed.
"""

from __future__ import annotations

import ipaddress
import logging
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.provider import ResourceConfig

logger = logging.getLogger(__name__)

TYPE_NAME = "node_vlan"
MAX_INTERFACE_NAME = 15
MIN_MTU, MAX_MTU = 1280, 65520

# ``name`` is accepted and ignored: the resource loader copies the resource name into ``config``.
ALLOWED = frozenset({"node", "interface", "address", "gateway", "mtu", "comment", "name"})
REQUIRED = ("node", "interface", "address")

# Both go into API paths, so neither may hold a slash or a dot-dot.
_NODE_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_INTERFACE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\.([1-9][0-9]{0,3})\Z")

Key = tuple[str, str]


@dataclass(frozen=True)
class NodeVlan:
    """One declared VLAN interface."""

    resource_name: str
    node: str
    interface: str
    address: str
    """Canonical ``a.b.c.d/prefix``."""
    gateway: str | None = None
    mtu: int | None = None
    comment: str | None = None

    @property
    def key(self) -> Key:
        """The identity: ``(node, interface)``."""
        return (self.node, self.interface)

    @property
    def parent(self) -> str:
        """The interface the VLAN is on."""
        return self.interface.rsplit(".", 1)[0]

    @property
    def tag(self) -> int:
        """The VLAN tag."""
        return int(self.interface.rsplit(".", 1)[1])

    @property
    def ip(self) -> str:
        """The address without its prefix."""
        return self.address.split("/")[0]


def _identity(config: Mapping[str, Any]) -> tuple[Key | None, list[str]]:
    problems: list[str] = []
    node = config.get("node")
    interface = config.get("interface")
    if not isinstance(node, str) or not _NODE_RE.match(node):
        problems.append("'node' must be a node name")
    match = _INTERFACE_RE.match(interface) if isinstance(interface, str) else None
    if match is None or int(match.group(1)) > 4094 or len(str(interface)) > MAX_INTERFACE_NAME:
        problems.append(
            f"'interface' must be <parent>.<tag> with a tag from 1 to 4094 and at most "
            f"{MAX_INTERFACE_NAME} characters, got {interface!r}"
        )
    if problems:
        return None, problems
    return (str(node), str(interface)), []


def _address(value: Any) -> ipaddress.IPv4Interface | None:
    if not isinstance(value, str) or "/" not in value:
        return None
    try:
        address = ipaddress.IPv4Interface(value)
    except ValueError:
        return None
    network = address.network
    if network.prefixlen < 31 and address.ip in (
        network.network_address,
        network.broadcast_address,
    ):
        return None
    return address


def _parse(name: str, config: Mapping[str, Any]) -> tuple[NodeVlan | None, list[str]]:
    problems: list[str] = []
    if "import_id" in config:
        problems.append("'import_id' is not used: a matching interface is adopted as it is")
    if unknown := sorted(set(config) - ALLOWED - {"import_id"}):
        problems.append(f"unknown field(s): {', '.join(unknown)}")
    if missing := [f for f in REQUIRED if config.get(f) is None]:
        problems.append(f"missing field(s): {', '.join(missing)}")
        return None, problems

    key, identity_problems = _identity(config)
    problems.extend(identity_problems)
    address = _address(config["address"])
    if address is None:
        problems.append(
            f"'address' must be an IPv4 host address with a prefix, got {config['address']!r}"
        )

    gateway = config.get("gateway")
    if gateway is not None:
        try:
            parsed = ipaddress.IPv4Address(gateway) if isinstance(gateway, str) else None
        except ValueError:
            parsed = None
        if parsed is None:
            problems.append(f"'gateway' must be an IPv4 address, got {gateway!r}")
        elif address is not None and (parsed not in address.network or parsed == address.ip):
            problems.append(
                f"'gateway' {gateway} must be inside {address.network} and differ from the address"
            )
        else:
            gateway = str(parsed)

    mtu = config.get("mtu")
    if mtu is not None and (
        not isinstance(mtu, int) or isinstance(mtu, bool) or not MIN_MTU <= mtu <= MAX_MTU
    ):
        problems.append(f"'mtu' must be an integer from {MIN_MTU} to {MAX_MTU}, got {mtu!r}")

    comment = config.get("comment")
    if comment is not None and (not isinstance(comment, str) or not comment.strip()):
        problems.append("'comment' must be a non-empty string")

    if problems or key is None or address is None:
        return None, problems
    return (
        NodeVlan(
            name,
            key[0],
            key[1],
            str(address),
            gateway,
            mtu,
            None if comment is None else comment.strip(),
        ),
        [],
    )


def check_resources(resources: list[ResourceConfig]) -> list[tuple[str, str]]:
    """Check the ``node_vlan`` resources, each and against each other.

    Args:
        resources: Resources of any type; only ``node_vlan`` is checked.

    Returns:
        ``(resource name, message)`` errors.
    """
    findings: list[tuple[str, str]] = []
    keys: Counter[Key] = Counter()
    addresses: dict[str, str] = {}
    gateways: dict[str, str] = {}
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        name = resource.name
        vlan, problems = _parse(name, resource.config or {})
        if vlan is not None:
            keys[vlan.key] += 1
            if keys[vlan.key] == 2:
                problems.append(f"{vlan.node} {vlan.interface} is declared twice")
            if (other := addresses.setdefault(vlan.ip, name)) != name:
                problems.append(f"address {vlan.ip} is already used by '{other}'")
            if vlan.gateway is not None and (other := gateways.setdefault(vlan.node, name)) != name:
                problems.append(f"node '{vlan.node}' already has a gateway on '{other}'")
        findings.extend((name, f"{TYPE_NAME} '{name}': {problem}") for problem in problems)
    return findings


def vlans_from_resources(resources: list[ResourceConfig]) -> list[NodeVlan]:
    """Return the declared interfaces.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: If any ``node_vlan`` resource fails a check.
    """
    if findings := check_resources(resources):
        raise ValueError("; ".join(message for _, message in findings))
    parsed = (_parse(r.name, r.config or {})[0] for r in resources if r.type == TYPE_NAME)
    return [vlan for vlan in parsed if vlan is not None]


def managed_keys(rows: list[ResourceConfig]) -> tuple[dict[str, Key], set[str]]:
    """Return the identities of the managed rows, and the names of the unreadable rows.

    Only ``node`` and ``interface`` are read. An unreadable row is never deleted or released.

    Args:
        rows: Managed ``node_vlan`` rows.
    """
    keys: dict[str, Key] = {}
    unreadable: set[str] = set()
    for row in rows:
        key, problems = _identity(row.config or {})
        if key is None:
            logger.warning(
                "proxmox: managed node_vlan row %r could not be read (%s); it will not be "
                "deleted or released",
                row.name,
                "; ".join(problems),
            )
            unreadable.add(row.name)
        else:
            keys[row.name] = key
    return keys, unreadable
