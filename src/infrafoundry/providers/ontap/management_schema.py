"""Resource schema for the ONTAP provider: ``network.ip.management_interface`` (#1915).

The cluster and node management LIFs. YAML fields:

``name`` (defaults to the resource name), ``role`` (``cluster`` or ``node``), ``address`` and
``netmask`` (prefix length or dotted mask).

Identity is the LIF ``name``. The type is update-only: InfraFoundry changes the address and
netmask of a management LIF that exists, and never creates or deletes one. ONTAP REST has no
field that tells the two kinds apart, so ``role`` is declared. At most one LIF is the
cluster management LIF.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel

from .schema import (
    SchemaFinding,
    _check_family,
    normalize_address,
    normalize_netmask,
)

TYPE_NAME = "network.ip.management_interface"
SLUG = "network_ip_management_interface"

CLUSTER = "cluster"
NODE = "node"
ROLES = (CLUSTER, NODE)

COMPARED = ("address", "netmask")
REQUIRED = ("role", "address", "netmask")
ALLOWED = frozenset({"name", "role", *COMPARED})


@dataclass(frozen=True)
class DesiredManagementInterface:
    """One declared management LIF, normalized."""

    resource_name: str
    name: str
    role: str
    fields: dict[str, Any] = field(default_factory=dict)
    """The declared compared fields, normalized (``netmask`` as a prefix length)."""

    @property
    def key(self) -> str:
        """The identity: the LIF name."""
        return self.name


def _effective_config(resource: ResourceConfig) -> dict[str, Any]:
    config = dict(resource.config or {})
    if not config.get("name"):
        config["name"] = resource.name
    return config


def _normalized_fields(config: dict[str, Any]) -> dict[str, Any]:
    """Normalize the declared compared fields.

    Raises:
        ValueError: On an unreadable value.
    """
    values: dict[str, Any] = {}
    for name in COMPARED:
        raw = config.get(name)
        if raw in (None, ""):
            continue
        values[name] = normalize_address(raw) if name == "address" else normalize_netmask(raw)
    return values


def desired_from_resources(resources: list[ResourceConfig]) -> list[DesiredManagementInterface]:
    """Turn the provider's resources into declared management LIFs.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: On an unreadable value (run ``check_resources`` first).
    """
    desired: list[DesiredManagementInterface] = []
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = _effective_config(resource)
        desired.append(
            DesiredManagementInterface(
                resource.name,
                str(config["name"]),
                str(config.get("role", "")),
                _normalized_fields(config),
            )
        )
    return desired


def check_resources(resources: list[ResourceConfig]) -> list[SchemaFinding]:
    """Check each management LIF resource against the schema.

    Args:
        resources: Resources of any type; only ``network.ip.management_interface`` is checked.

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

    names: Counter[str] = Counter()
    cluster_lifs: list[str] = []
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = _effective_config(resource)
        if "absent" in config:
            error(resource, "'absent' is not supported: management LIFs are changed, never deleted")
            config.pop("absent")
        unknown = sorted(set(config) - ALLOWED)
        if unknown:
            error(resource, "unknown field(s): " + ", ".join(unknown))
        missing = [n for n in REQUIRED if config.get(n) in (None, "")]
        if missing:
            error(resource, "missing required field(s): " + ", ".join(missing))
        bad = bool(unknown or missing)
        if config.get("role") not in (None, "") and config["role"] not in ROLES:
            error(resource, f"role must be one of {', '.join(ROLES)}")
            bad = True
        if not isinstance(config.get("name"), str):
            error(resource, "field 'name' must be a string")
            bad = True
        if not bad:
            try:
                values = _normalized_fields(config)
            except ValueError as exc:
                error(resource, str(exc))
                bad = True
            else:
                _check_family(resource, values, error)
        if bad:
            continue
        names[config["name"]] += 1
        if names[config["name"]] == 2:
            error(resource, f"duplicate management interface '{config['name']}'")
        if config["role"] == CLUSTER:
            cluster_lifs.append(resource.name)
            if len(cluster_lifs) == 2:
                error(resource, "only one management interface can have role 'cluster'")
    return findings


def to_api_kwargs(fields: dict[str, Any]) -> dict[str, Any]:
    """Map normalized fields to the flat dotted names the ONTAP REST client expects."""
    kwargs: dict[str, Any] = {}
    if "address" in fields:
        kwargs["ip.address"] = fields["address"]
    if "netmask" in fields:
        kwargs["ip.netmask"] = str(fields["netmask"])
    return kwargs
