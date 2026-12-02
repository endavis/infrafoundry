"""Resource schema for the AIQUM provider: ``admin.datasources.cluster``.

An AIQUM cluster data source: one ONTAP cluster that Unified Manager monitors. YAML fields:

``address`` (required; the cluster management address, a host name or IP without scheme or
path), ``name`` (optional; the name AIQUM shows, used to match an existing data source),
``username`` (default ``admin``; the ONTAP user AIQUM logs in as), ``password`` (required
unless ``absent``; a ``secret://`` reference or a ``package.<key>`` reference, never
plaintext, because resource config is written to the state database), ``port`` (default
443) and ``absent``.

Identity is the normalized ``address``: an IP address in canonical form, a host name in
lower case. Credentials are sent when the data source is added and never compared, because
AIQUM does not return them.
"""

from __future__ import annotations

import ipaddress
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.package_secret_refs import PACKAGE_REF_PREFIX
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel
from infrafoundry.secrets.resolver import is_secret_uri

TYPE_NAME = "admin.datasources.cluster"
SLUG = "admin_datasources_cluster"

DEFAULT_USERNAME = "admin"
DEFAULT_PORT = 443
ALLOWED = frozenset({"address", "name", "username", "password", "port", "absent"})
_ABSENT_ALLOWED = frozenset({"address", "name", "absent"})
_PACKAGE_REF = re.compile(rf"^{re.escape(PACKAGE_REF_PREFIX)}[A-Za-z0-9_.\-]+$")


@dataclass(frozen=True)
class SchemaFinding:
    """One schema problem, for the validation report."""

    resource: str
    level: ValidationLevel
    message: str


@dataclass(frozen=True)
class DesiredSource:
    """One declared AIQUM cluster data source, normalized."""

    resource_name: str
    address: str
    name: str | None
    absent: bool
    username: str = DEFAULT_USERNAME
    password_ref: str | None = None
    """The ``secret://`` or ``package.<key>`` reference, never the password itself."""
    port: int = DEFAULT_PORT

    @property
    def key(self) -> str:
        """The identity: the normalized address."""
        return self.address


def normalize_address(value: Any) -> str:
    """Return a cluster address in canonical form: an IP as ``ipaddress`` prints it, else lowercase.

    Args:
        value: An IP address or a host name.

    Raises:
        ValueError: If the value is empty, holds a scheme, a path, a port or a space.
    """
    text = str(value).strip()
    if not text or any(c in text for c in "/ \t@?#") or "://" in text:
        raise ValueError(f"'{value}' is not a host name or IP address (no scheme, path or port)")
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        pass
    if ":" in text:
        raise ValueError(f"'{value}' is not a host name or IP address (no scheme, path or port)")
    return text.lower().rstrip(".")


def is_password_ref(value: Any) -> bool:
    """Return True for a ``secret://`` URI or a ``package.<key>`` reference."""
    if not isinstance(value, str):
        return False
    return is_secret_uri(value) or bool(_PACKAGE_REF.match(value))


def desired_from_resources(resources: list[ResourceConfig]) -> list[DesiredSource]:
    """Turn the provider's resources into declared data sources.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: If a resource has no usable address (run ``check_resources`` first).
    """
    desired: list[DesiredSource] = []
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        absent = bool(config.get("absent", False))
        if not config.get("address"):
            raise ValueError(f"{TYPE_NAME} '{resource.name}' has no address")
        name = config.get("name")
        password = config.get("password")
        desired.append(
            DesiredSource(
                resource_name=resource.name,
                address=normalize_address(config["address"]),
                name=str(name) if name else None,
                absent=absent,
                username=str(config.get("username") or DEFAULT_USERNAME),
                password_ref=str(password) if password else None,
                port=int(config.get("port", DEFAULT_PORT)),
            )
        )
    return desired


def check_resources(resources: list[ResourceConfig]) -> list[SchemaFinding]:
    """Check each AIQUM resource against the schema.

    Args:
        resources: Resources of any type; only ``admin.datasources.cluster`` is checked.

    Returns:
        Findings; all at ERROR level. Messages name fields, never the password.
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

    addresses: Counter[str] = Counter()
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        absent = config.get("absent", False)
        if not isinstance(absent, bool):
            error(resource, "field 'absent' must be true or false")
            absent = False
        unknown = sorted(set(config) - ALLOWED)
        if unknown:
            error(resource, "unknown field(s): " + ", ".join(unknown))
        if absent:
            extra = sorted(set(config) - _ABSENT_ALLOWED)
            if extra and not unknown:
                error(
                    resource, "'absent' may carry only address and name, got: " + ", ".join(extra)
                )
        address = config.get("address")
        if address in (None, ""):
            error(resource, "missing required field(s): address")
            continue
        try:
            normalized = normalize_address(address)
        except ValueError as exc:
            error(resource, f"field 'address': {exc}")
            continue
        for name in ("name", "username"):
            if name in config and (not isinstance(config[name], str) or not config[name].strip()):
                error(resource, f"field '{name}' must be a non-empty string")
        if "port" in config:
            port = config["port"]
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                error(resource, "field 'port' must be an integer from 1 to 65535")
        if not absent:
            password = config.get("password")
            if password in (None, ""):
                error(resource, "missing required field(s): password")
            elif not is_password_ref(password):
                error(
                    resource,
                    "field 'password' must be a secret:// or package.<key> reference, "
                    "not a plaintext value",
                )
        addresses[normalized] += 1
        if addresses[normalized] == 2:
            error(resource, f"duplicate data source for address '{normalized}'")
    return findings
