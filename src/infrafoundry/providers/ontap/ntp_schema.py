"""Resource schema for the ONTAP provider: ``cluster.ntp.server`` (#1927).

YAML fields: ``server`` (an IP address or a host name) and ``absent``.

Identity is the normalized server. NTP servers are created and deleted, never updated: a
changed address is a create of the new server plus a delete of the old one. The NTP version
and authentication keys are not managed.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel

from .schema import SchemaFinding, normalize_address

TYPE_NAME = "cluster.ntp.server"
SLUG = "cluster_ntp_server"

# ``name`` is accepted and ignored: the resource loader copies the resource name into
# ``config`` (as for the other ONTAP types); an NTP server's identity is ``server``.
ALLOWED = frozenset({"server", "name", "absent"})
REQUIRED = ("server",)

NtpKey = tuple[str]

_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_MAX_NAME = 253


@dataclass(frozen=True)
class DesiredNtpServer:
    """One declared NTP server, normalized."""

    resource_name: str
    server: str
    absent: bool = False

    @property
    def key(self) -> NtpKey:
        """The identity: ``(server,)``."""
        return (self.server,)


def normalize_server(value: Any) -> str:
    """Return an NTP server as a canonical IP address or a lowercase host name.

    Raises:
        ValueError: If the value is neither an IP address nor a valid host name.
    """
    text = str(value).strip()
    try:
        return normalize_address(text)
    except ValueError:
        pass
    name = text.lower().removesuffix(".")
    labels = name.split(".")
    # An all-numeric last label is a malformed IPv4 address, not a host name.
    if (
        not name
        or len(name) > _MAX_NAME
        or not all(_LABEL.match(label) for label in labels)
        or labels[-1].isdigit()
    ):
        raise ValueError(f"'{value}' is not an IP address or a host name")
    return name


def ntp_label(key: NtpKey) -> str:
    """Return the server of an identity key."""
    return key[0]


def desired_from_resources(resources: list[ResourceConfig]) -> list[DesiredNtpServer]:
    """Turn the provider's resources into declared NTP servers.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: On an unreadable value (run ``check_resources`` first).
        KeyError: If a required field is missing.
    """
    return [
        DesiredNtpServer(
            resource.name,
            normalize_server(dict(resource.config or {})["server"]),
            bool((resource.config or {}).get("absent", False)),
        )
        for resource in resources
        if resource.type == TYPE_NAME
    ]


def check_resources(resources: list[ResourceConfig]) -> list[SchemaFinding]:
    """Check each NTP server resource against the schema.

    Args:
        resources: Resources of any type; only ``cluster.ntp.server`` is checked.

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

    keys: Counter[NtpKey] = Counter()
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
        if unknown or missing:
            continue
        try:
            key: NtpKey = (normalize_server(config["server"]),)
        except ValueError as exc:
            error(resource, str(exc))
            continue
        keys[key] += 1
        if keys[key] == 2:
            error(resource, f"duplicate NTP server {ntp_label(key)}")
    return findings


def live_view(row: dict[str, Any]) -> dict[str, Any]:
    """Reduce a live REST NTP server to its comparison fields.

    Args:
        row: One ``cluster/ntp/servers`` record.
    """
    server = row.get("server")
    if not server:
        return {"server": None}
    try:
        return {"server": normalize_server(server)}
    except ValueError:
        return {"server": str(server)}
