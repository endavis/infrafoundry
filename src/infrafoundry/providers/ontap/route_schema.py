"""Resource schema for the ONTAP provider: ``network.ip.route`` (#1923).

YAML fields: ``svm`` (optional; omitted means cluster scope), ``destination`` (a CIDR such
as ``0.0.0.0/0``), ``gateway`` and ``absent``.

Identity is ``(svm or "", destination, gateway)``. Routes are created and deleted, never
updated: a route whose gateway changes is a create of the new route plus a delete of the old
one.
"""

from __future__ import annotations

import ipaddress
from collections import Counter
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel

from .schema import SchemaFinding, _dig, normalize_address, normalize_netmask

TYPE_NAME = "network.ip.route"
SLUG = "network_ip_route"

KEY_FIELDS = ("svm", "destination", "gateway")
# ``name`` is accepted and ignored: the resource loader copies the resource name into
# ``config`` (as for the other ONTAP types); a route's identity is its key fields.
ALLOWED = frozenset({*KEY_FIELDS, "name", "absent"})
REQUIRED = ("destination", "gateway")

RouteKey = tuple[str, str, str]


@dataclass(frozen=True)
class DesiredRoute:
    """One declared route, normalized."""

    resource_name: str
    svm: str
    destination: str
    gateway: str
    absent: bool = False

    @property
    def key(self) -> RouteKey:
        """The identity: ``(svm or "", destination, gateway)``."""
        return (self.svm, self.destination, self.gateway)


def normalize_destination(value: Any) -> str:
    """Return a destination as a canonical CIDR string.

    Raises:
        ValueError: If the value is not a CIDR or has host bits set.
    """
    try:
        text = str(value).strip()
        if "/" not in text:
            raise ValueError(text)
        return str(ipaddress.ip_network(text, strict=True))
    except ValueError:
        raise ValueError(f"'{value}' is not a destination network in CIDR form") from None


def route_label(key: RouteKey) -> str:
    """Return ``scope:destination via gateway`` for an identity key."""
    return f"{key[0] or 'cluster'}:{key[1]} via {key[2]}"


def desired_from_resources(resources: list[ResourceConfig]) -> list[DesiredRoute]:
    """Turn the provider's resources into declared routes.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: On an unreadable value (run ``check_resources`` first).
        KeyError: If a required field is missing.
    """
    desired: list[DesiredRoute] = []
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        desired.append(
            DesiredRoute(
                resource.name,
                str(config.get("svm") or ""),
                normalize_destination(config["destination"]),
                normalize_address(config["gateway"]),
                bool(config.get("absent", False)),
            )
        )
    return desired


def check_resources(resources: list[ResourceConfig]) -> list[SchemaFinding]:
    """Check each route resource against the schema.

    Args:
        resources: Resources of any type; only ``network.ip.route`` is checked.

    Returns:
        Findings; all at ERROR level.
    """
    findings: list[SchemaFinding] = []

    def error(resource: ResourceConfig, message: str) -> None:
        findings.append(
            SchemaFinding(
                resource.name,
                ValidationLevel.ERROR,
                f"{resource.type} '{resource.name}': {message}",
            )
        )

    keys: Counter[RouteKey] = Counter()
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        config.pop("absent", None)
        unknown = sorted(set(config) - ALLOWED)
        if unknown:
            error(resource, "unknown field(s): " + ", ".join(unknown))
        missing = [n for n in REQUIRED if config.get(n) in (None, "")]
        if missing:
            error(resource, "missing required field(s): " + ", ".join(missing))
        bad = bool(unknown or missing)
        if "svm" in config and not isinstance(config["svm"], str):
            error(resource, "field 'svm' must be a string")
            bad = True
        if bad:
            continue
        try:
            destination = ipaddress.ip_network(normalize_destination(config["destination"]))
            gateway = ipaddress.ip_address(normalize_address(config["gateway"]))
        except ValueError as exc:
            error(resource, str(exc))
            continue
        if destination.version != gateway.version:
            error(
                resource,
                f"gateway '{gateway}' is not in the same address family as destination "
                f"'{destination}'",
            )
            continue
        key = (str(config.get("svm") or ""), str(destination), str(gateway))
        keys[key] += 1
        if keys[key] == 2:
            error(resource, f"duplicate route {route_label(key)}")
    return findings


def to_api_kwargs(route: DesiredRoute) -> dict[str, Any]:
    """Map a route to the flat dotted names the ONTAP REST client expects.

    ``svm.name`` is sent only for an SVM-scope route; a cluster-scope route omits ``svm``.
    """
    network = ipaddress.ip_network(route.destination)
    kwargs: dict[str, Any] = {
        "destination.address": str(network.network_address),
        "destination.netmask": str(network.prefixlen),
        "gateway": route.gateway,
    }
    if route.svm:
        kwargs["svm.name"] = route.svm
    return kwargs


def live_view(row: dict[str, Any]) -> dict[str, Any]:
    """Flatten a live REST route to comparison fields.

    Args:
        row: One ``network/ip/routes`` record (nested, as the REST API returns it).
    """
    scope = row.get("scope")
    svm = str(_dig(row, "svm", "name") or "") if scope == "svm" else ""
    address = _dig(row, "destination", "address")
    netmask = _dig(row, "destination", "netmask")
    destination: str | None
    try:
        prefix = normalize_netmask(netmask) if netmask not in (None, "") else None
        destination = (
            str(ipaddress.ip_network(f"{normalize_address(address)}/{prefix}", strict=False))
            if address and prefix is not None
            else (str(address) if address else None)
        )
    except ValueError:
        destination = str(address) if address else None
    gateway = row.get("gateway")
    try:
        canonical = normalize_address(gateway) if gateway else None
    except ValueError:
        canonical = str(gateway)
    return {
        "uuid": row.get("uuid"),
        "svm": svm,
        "destination": destination,
        "gateway": canonical,
    }
