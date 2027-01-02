"""Resource schema of ``node_address``: the address a Proxmox node uses for itself (#2188).

Fields: ``node``, ``fqdn``, ``address`` (IPv4, without prefix) and the optional ``ssh_host``.
The identity is ``node``. ``fqdn`` is a check: the node's line in the hosts file must already
hold it. Names are never added or changed.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.provider import ResourceConfig

TYPE_NAME = "node_address"

# ``name`` is accepted and ignored: the resource loader copies the resource name into ``config``.
ALLOWED = frozenset({"node", "fqdn", "address", "ssh_host", "name"})
REQUIRED = ("node", "fqdn", "address")

# The node name goes into API paths and remote commands.
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_NODE_RE = re.compile(rf"{_LABEL}\Z")
_FQDN_RE = re.compile(rf"{_LABEL}(?:\.{_LABEL})+\Z")
_SSH_HOST_RE = re.compile(r"[A-Za-z0-9\[:][A-Za-z0-9.:\[\]%_-]*\Z")


@dataclass(frozen=True)
class NodeAddress:
    """The declared address of one node."""

    resource_name: str
    node: str
    fqdn: str
    address: str
    ssh_host: str | None = None


def _address(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return None
    if address.is_loopback or address.is_unspecified or address.is_multicast:
        return None
    return str(address)


def _parse(name: str, config: Mapping[str, Any]) -> tuple[NodeAddress | None, list[str]]:
    problems: list[str] = []
    if "import_id" in config:
        problems.append("'import_id' is not used: a matching node is adopted as it is")
    if unknown := sorted(set(config) - ALLOWED - {"import_id"}):
        problems.append(f"unknown field(s): {', '.join(unknown)}")
    if missing := [f for f in REQUIRED if config.get(f) is None]:
        problems.append(f"missing field(s): {', '.join(missing)}")
        return None, problems

    node, fqdn, ssh_host = config["node"], config["fqdn"], config.get("ssh_host")
    if not isinstance(node, str) or not _NODE_RE.match(node):
        problems.append("'node' must be a node name")
    if not isinstance(fqdn, str) or not _FQDN_RE.match(fqdn):
        problems.append(f"'fqdn' must be a fully qualified host name, got {fqdn!r}")
    elif isinstance(node, str) and fqdn.split(".")[0].casefold() != node.casefold():
        problems.append(f"'fqdn' must start with the node name '{node}', got {fqdn!r}")
    address = _address(config["address"])
    if address is None:
        problems.append(
            f"'address' must be an IPv4 host address without a prefix, got {config['address']!r}"
        )
    if ssh_host is not None and (not isinstance(ssh_host, str) or not _SSH_HOST_RE.match(ssh_host)):
        problems.append(f"'ssh_host' must be a host name or address, got {ssh_host!r}")

    if problems or address is None:
        return None, problems
    return NodeAddress(name, str(node), str(fqdn), address, ssh_host), []


def check_resources(resources: list[ResourceConfig]) -> list[tuple[str, str]]:
    """Check the ``node_address`` resources, each and against each other.

    Args:
        resources: Resources of any type; only ``node_address`` is checked.

    Returns:
        ``(resource name, message)`` errors.
    """
    findings: list[tuple[str, str]] = []
    nodes: dict[str, str] = {}
    addresses: dict[str, str] = {}
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        name = resource.name
        parsed, problems = _parse(name, resource.config or {})
        if parsed is not None:
            if (other := nodes.setdefault(parsed.node.casefold(), name)) != name:
                problems.append(f"node '{parsed.node}' is already declared by '{other}'")
            if (other := addresses.setdefault(parsed.address, name)) != name:
                problems.append(f"address {parsed.address} is already used by '{other}'")
        findings.extend((name, f"{TYPE_NAME} '{name}': {problem}") for problem in problems)
    return findings


def addresses_from_resources(resources: list[ResourceConfig]) -> list[NodeAddress]:
    """Return the declared node addresses.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: If any ``node_address`` resource fails a check.
    """
    if findings := check_resources(resources):
        raise ValueError("; ".join(message for _, message in findings))
    parsed = (_parse(r.name, r.config or {})[0] for r in resources if r.type == TYPE_NAME)
    return [address for address in parsed if address is not None]
