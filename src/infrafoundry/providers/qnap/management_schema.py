"""The ``management.address`` type of the QNAP provider: checks, parsers and write body (ADR-0039).

A singleton settings resource for the switch's static IPv4 management address, prefix,
default gateway and DNS server. It always exists on the switch, so it is never created or
deleted: removing it from YAML only releases the row.

The reads (``ip/ipv4/interface``, ``ip/ipv4/route``, ``dns/server``) were run on a real
switch. The write (``PUT ip/ipv4/config``) comes from the web UI's JavaScript and has not
been sent to a switch.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.provider import ResourceConfig

from .client import QnapApiDriftError

MANAGEMENT_TYPE = "management.address"
MANAGEMENT_ADDRESS_PREFIX = "qnap_management_address"
INTERFACE_INDEX = "1"
DEFAULT_NETWORK = "0.0.0.0"  # nosec B104  # a default route, not a bind address
"""The interface index of the management address, also its identity key."""
CONFIG_PATH = "ip/ipv4/config"
MIN_PREFIX = 1
MAX_PREFIX = 30
DNS_SERVER_INDEX = "1"
"""The ``dns/server`` entry of a static configuration (``99`` is the DHCP one)."""

_FIELDS = ("address", "prefix", "gateway", "dns")
_REQUIRED = ("address", "prefix", "gateway")

ErrorFn = Callable[[ResourceConfig, str], None]


@dataclass(frozen=True)
class DesiredManagement:
    """The declared management address. ``dns`` ``None`` keeps the live DNS server."""

    resource_name: str
    address: str
    prefix: int
    gateway: str
    dns: str | None = None

    @property
    def key(self) -> tuple[Any, ...]:
        """Identity key of the object (the interface index)."""
        return (INTERFACE_INDEX,)

    @property
    def type_name(self) -> str:
        """The resource type."""
        return MANAGEMENT_TYPE

    @property
    def mask(self) -> str:
        """The subnet mask as dotted quad."""
        return str(ipaddress.IPv4Network(f"0.0.0.0/{self.prefix}").netmask)

    @property
    def network(self) -> ipaddress.IPv4Network:
        """The declared subnet."""
        return ipaddress.IPv4Network(f"{self.address}/{self.prefix}", strict=False)


@dataclass(frozen=True)
class LiveManagement:
    """The switch's management address as read."""

    address: str
    prefix: int
    dhcp: bool
    gateways: tuple[str, ...]
    """The next hops of the default routes (more than one is possible)."""
    dns: str | None
    """The static DNS server, ``None`` when there is none."""

    @property
    def network(self) -> ipaddress.IPv4Network:
        """The live subnet."""
        return ipaddress.IPv4Network(f"{self.address}/{self.prefix}", strict=False)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _ipv4(value: Any) -> ipaddress.IPv4Address | None:
    if not isinstance(value, str):
        return None
    try:
        return ipaddress.IPv4Address(value.strip())
    except ValueError:
        return None


def _unicast(addr: ipaddress.IPv4Address) -> bool:
    return not (
        addr.is_multicast
        or addr.is_unspecified
        or addr.is_loopback
        or addr.is_reserved
        or addr.is_link_local
    )


def desired_management(resources: Iterable[ResourceConfig]) -> list[DesiredManagement]:
    """Return the declared management addresses (at most one is valid).

    Raises:
        ValueError: If a resource has no usable field (run ``check_management`` first).
    """
    out: list[DesiredManagement] = []
    for resource in resources:
        if resource.type != MANAGEMENT_TYPE:
            continue
        config = dict(resource.config or {})
        config.pop("name", None)  # the loaders copy the resource name into the config
        address, gateway, dns = _ipv4(config.get("address")), _ipv4(config.get("gateway")), None
        prefix = config.get("prefix")
        if address is None or gateway is None or not isinstance(prefix, int):
            raise ValueError(f"{MANAGEMENT_TYPE} '{resource.name}' has no usable address")
        if config.get("dns") is not None:
            parsed = _ipv4(config["dns"])
            if parsed is None:
                raise ValueError(f"{MANAGEMENT_TYPE} '{resource.name}' has no usable dns")
            dns = str(parsed)
        out.append(DesiredManagement(resource.name, str(address), prefix, str(gateway), dns))
    return out


def check_management(
    resource: ResourceConfig, config: dict[str, Any], error: ErrorFn, seen: list[str]
) -> None:
    """Check one ``management.address`` resource and report problems through ``error``.

    Args:
        resource: The resource.
        config: Its config without the copied ``name``.
        error: Reports one message for the resource.
        seen: Names of the management resources checked so far (a second one is an error).
    """
    unknown = sorted(set(config) - set(_FIELDS))
    if "absent" in unknown:
        error(resource, "'absent' is not allowed: the management address is never deleted")
        unknown.remove("absent")
    if unknown:
        error(resource, "unknown field(s): " + ", ".join(unknown))
    seen.append(resource.name)
    if len(seen) == 2:
        error(resource, "only one management.address is allowed per environment")
    missing = [n for n in _REQUIRED if config.get(n) in (None, "")]
    if missing:
        error(resource, "missing required field(s): " + ", ".join(missing))
    address = _ipv4(config.get("address")) if config.get("address") not in (None, "") else None
    if config.get("address") not in (None, "") and address is None:
        error(resource, "'address' must be an IPv4 address")
    gateway = _ipv4(config.get("gateway")) if config.get("gateway") not in (None, "") else None
    if config.get("gateway") not in (None, "") and gateway is None:
        error(resource, "'gateway' must be an IPv4 address")
    prefix = config.get("prefix")
    prefix_ok = prefix is not None and _is_int(prefix) and MIN_PREFIX <= prefix <= MAX_PREFIX
    if prefix is not None and not prefix_ok:
        error(resource, f"'prefix' must be an integer within {MIN_PREFIX}-{MAX_PREFIX}")
    if config.get("dns") is not None:
        dns = _ipv4(config["dns"])
        if dns is None or not _unicast(dns):
            error(resource, "'dns' must be a unicast IPv4 address")
    if address is None:
        return
    if not _unicast(address):
        error(resource, "'address' must be a unicast host address")
        return
    if not prefix_ok:
        return
    network = ipaddress.IPv4Network(f"{address}/{prefix}", strict=False)
    if address in (network.network_address, network.broadcast_address):
        error(resource, "'address' must not be the network or broadcast address of the subnet")
    if gateway is None:
        return
    if not _unicast(gateway):
        error(resource, "'gateway' must be a unicast host address")
    elif gateway not in network:
        error(resource, "'gateway' must be inside the subnet of 'address'")
    elif gateway in (network.network_address, network.broadcast_address):
        error(resource, "'gateway' must not be the network or broadcast address of the subnet")
    elif gateway == address:
        error(resource, "'gateway' must differ from 'address'")


# -- live parsers


def _drift(what: str) -> QnapApiDriftError:
    return QnapApiDriftError(f"the switch's '{what}' reply has an unexpected shape")


def _prefix_of(mask: Any) -> int:
    """Return the prefix length of a dotted-quad subnet mask; a wildcard mask is drift."""
    parsed = _ipv4(mask)
    if parsed is None:
        raise _drift("ip/ipv4/interface")
    value = int(parsed)
    inverted = ~value & 0xFFFFFFFF
    if inverted & (inverted + 1):  # not ones followed by zeros
        raise _drift("ip/ipv4/interface")
    return value.bit_count()


def _entry(rows: Any, key: str, what: str) -> dict[str, Any] | None:
    """Return the ``val`` of the row whose key is ``key`` (compared as text), else ``None``."""
    if not isinstance(rows, list):
        raise _drift(what)
    found: dict[str, Any] | None = None
    for item in rows:
        if not isinstance(item, dict) or "key" not in item or not isinstance(item.get("val"), dict):
            raise _drift(what)
        if str(item["key"]) == key and found is None:
            found = item["val"]
    return found


def _gateways(route: Any) -> tuple[str, ...]:
    if not isinstance(route, list):
        raise _drift("ip/ipv4/route")
    hops: list[str] = []
    for item in route:
        key = item.get("key") if isinstance(item, dict) else None
        if not isinstance(key, dict) or not isinstance(item.get("val"), dict):
            raise _drift("ip/ipv4/route")
        hop = _ipv4(key.get("nextHop"))
        if hop is None:
            raise _drift("ip/ipv4/route")
        if (
            str(key.get("networkAddress")) == DEFAULT_NETWORK
            and str(key.get("networkPrefixSize")) == "0"
        ):
            hops.append(str(hop))
    return tuple(hops)


def parse_management(interface: Any, route: Any, dns: Any) -> LiveManagement:
    """Parse the three reads into the live management address.

    A missing DNS entry ``1``, or one whose ``State`` is not ``0``, means no static server.

    Args:
        interface: The ``result`` of ``GET ip/ipv4/interface``.
        route: The ``result`` of ``GET ip/ipv4/route``.
        dns: The ``result`` of ``GET dns/server``.

    Raises:
        QnapApiDriftError: If interface ``1`` is missing or any reply has another shape.
    """
    row = _entry(interface, INTERFACE_INDEX, "ip/ipv4/interface")
    if row is None or not isinstance(row.get("enableDhcpClient"), bool):
        raise _drift("ip/ipv4/interface")
    address = _ipv4(row.get("ipv4Address"))
    if address is None:
        raise _drift("ip/ipv4/interface")
    gateways = _gateways(route)
    server = _entry(dns, DNS_SERVER_INDEX, "dns/server")
    dns_address: str | None = None
    if server is not None and server.get("State") == 0:
        parsed = _ipv4(server.get("IpAddress"))
        if parsed is None:
            raise _drift("dns/server")
        dns_address = str(parsed)
    return LiveManagement(
        str(address),
        _prefix_of(row.get("subnetMask")),
        row["enableDhcpClient"],
        gateways,
        dns_address,
    )


# -- write body


def management_body(desired: DesiredManagement, live_dns: str | None) -> dict[str, Any]:
    """Return the body of ``PUT ip/ipv4/config``: the whole static configuration in one call.

    Args:
        desired: The declared address.
        live_dns: The live DNS server, kept when ``desired.dns`` is ``None``.
    """
    dns = desired.dns if desired.dns is not None else live_dns
    return {
        "idx": INTERFACE_INDEX,
        "data": {
            "enableDhcpClient": False,
            "enableInterface": True,
            "dnsAddress": [dns] if dns else [],
            "ipv4Address": desired.address,
            "subnetMask": desired.mask,
            "networkPrefixAddress": DEFAULT_NETWORK,
            "networkPrefixSize": 0,
            "nextHop": desired.gateway,
            "distance": 1,
        },
    }


__all__ = [
    "CONFIG_PATH",
    "INTERFACE_INDEX",
    "MANAGEMENT_ADDRESS_PREFIX",
    "MANAGEMENT_TYPE",
    "DesiredManagement",
    "LiveManagement",
    "check_management",
    "desired_management",
    "management_body",
    "parse_management",
]
