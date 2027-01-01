"""Kea high-availability validator for OPNsense (#1392, #2176).

Plan-time checks for ``kea.dhcp4.ha`` and ``kea.dhcp4.ha_peers``, and the same checks on
``kea.dhcp6.ha`` and ``kea.dhcp6.ha_peers``, each family on its own (offline: YAML only).
Messages name fields and peer names, never URLs.

- Settings: unknown keys are ERRORs. ``enabled`` must be a boolean, ``this_server_name``
  a string and ``max_unacked_clients`` an integer >= 0.
- Peers: unknown keys are ERRORs (``uuid`` carries a hint). ``name`` is required,
  non-empty and unique within the type. ``role`` is required (``primary`` or
  ``standby``; there is no silent default for HA). ``url`` is required and an
  ``http(s)://host[:port]`` URL. ``lock`` must be a boolean.
- When ``enabled: true``: the declared peers must be exactly one ``primary`` and exactly
  one ``standby``, and a non-empty ``this_server_name`` must equal a declared peer name.
  An empty ``this_server_name`` is an INFO: each node falls back to its own hostname, so
  the peer names must equal the node hostnames (not checkable offline).
- When ``enabled`` is false or absent the per-row checks still run, but the peer count
  is not enforced.

Two checks look at the whole firewall:

- A DHCPv4 and a DHCPv6 peer URL with the same host and port is an ERROR: both daemons
  would listen there.
- A WARNING per family when ``hasync.settings`` syncs ``kea`` to a target, the family has
  subnets and no ``ha`` resource with ``enabled: true``: both nodes would serve leases.
"""

from __future__ import annotations

import re
from typing import Any, override
from urllib.parse import urlsplit

from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense.ha_sync_scope import syncs_item
from infrafoundry.providers.opnsense.services import kea_dhcp4_ha as ha_svc
from infrafoundry.providers.opnsense.validators.context import OPNsenseValidationContext

_URL = re.compile(r"^https?://[^\s/:]+(:\d+)?(/\S*)?$")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_FAMILIES = (ha_svc.DHCPV4, ha_svc.DHCPV6)


class KeaHAValidator(SpecializedValidator[OPNsenseValidationContext]):
    """Validates the Kea DHCPv4 and DHCPv6 HA resources at plan time."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize the validator.

        Args:
            report: ``ValidationReport`` to add results to.
        """
        self.report = report

    @override
    def validate(self, context: OPNsenseValidationContext) -> None:
        """Validate all Kea HA resources.

        Args:
            context: Context whose ``resources`` hold the HA resources, and whose
                ``managed_kea`` / ``managed_hasync`` hold the firewall-wide ones.
        """
        for family in _FAMILIES:
            self._validate_family(context.resources, family)
        self._check_shared_urls(context.managed_kea or context.resources)
        self._check_synced_without_ha(context.managed_kea, context.managed_hasync)

    def _validate_family(self, resources: list[ResourceConfig], family: ha_svc.KeaHAFamily) -> None:
        settings = [r for r in resources if r.type == family.ha_type]
        peers = [r for r in resources if r.type == family.peer_type]
        for resource in settings:
            self._validate_settings(resource, family)
        self._check_duplicates(peers, family)
        for resource in peers:
            self._validate_peer(resource, family)
        for resource in settings:
            if resource.config.get("enabled") is True:
                self._validate_enabled(resource, peers, family)

    def _error(self, check: str, message: str) -> None:
        self.report.add_check(
            check_name=check, passed=False, message=message, level=ValidationLevel.ERROR
        )

    @staticmethod
    def _peer_name(resource: ResourceConfig) -> Any:
        return resource.config.get("name", resource.name)

    # -- firewall-wide ------------------------------------------------------------

    @staticmethod
    def _listener(url: Any) -> tuple[str, int] | None:
        """Return ``(host, port)`` of a well-formed peer URL, else None."""
        if not isinstance(url, str) or not _URL.match(url.strip()):
            return None
        parts = urlsplit(url.strip())
        try:
            port = parts.port
        except ValueError:
            return None
        return (parts.hostname or "").lower(), port or _DEFAULT_PORTS[parts.scheme]

    def _check_shared_urls(self, resources: list[ResourceConfig]) -> None:
        listeners: list[dict[tuple[str, int], list[str]]] = []
        for family in _FAMILIES:
            found: dict[tuple[str, int], list[str]] = {}
            for peer in resources:
                if peer.type != family.peer_type:
                    continue
                listener = self._listener(peer.config.get("url"))
                if listener is not None:
                    found.setdefault(listener, []).append(peer.name)
            listeners.append(found)
        v4, v6 = listeners
        for listener in v4.keys() & v6.keys():
            names = sorted(v4[listener] + v6[listener])
            self._error(
                f"kea_ha_shared_url_{'_'.join(names)}",
                f"Kea DHCPv4 and DHCPv6 HA peers {names!r} use the same host and port; "
                f"give each family its own port",
            )

    def _check_synced_without_ha(
        self, resources: list[ResourceConfig], hasync: list[ResourceConfig]
    ) -> None:
        if not any(syncs_item(r.config, "kea") for r in hasync):
            return
        for family in _FAMILIES:
            subnets = family.ha_type.removesuffix(".ha") + ".subnets"
            if not any(r.type == subnets for r in resources):
                continue
            if any(r.type == family.ha_type and r.config.get("enabled") is True for r in resources):
                continue
            self.report.add_check(
                check_name=f"{family.check_prefix}_synced_without_ha",
                passed=False,
                message=(
                    f"hasync.settings syncs kea and {subnets} are declared, but no "
                    f"{family.ha_type} has enabled: true: both nodes would serve leases"
                ),
                level=ValidationLevel.WARNING,
            )

    # -- settings -----------------------------------------------------------------

    def _validate_settings(self, resource: ResourceConfig, family: ha_svc.KeaHAFamily) -> None:
        config = resource.config
        for key in sorted(set(config) - set(ha_svc.HA_FIELD_MAP)):
            self._error(
                f"{family.check_prefix}_unknown_key_{key}",
                f"{family.ha_type} has unknown key '{key}'; allowed: {sorted(ha_svc.HA_FIELD_MAP)}",
            )
        for key in ha_svc.HA_FIELD_MAP:
            if key not in config:
                continue
            try:
                ha_svc.serialize_ha_setting(key, config[key], family)
            except InvalidConfigurationError as exc:
                self._error(f"{family.check_prefix}_{key}", str(exc))

    def _validate_enabled(
        self, resource: ResourceConfig, peers: list[ResourceConfig], family: ha_svc.KeaHAFamily
    ) -> None:
        roles = [p.config.get("role") for p in peers]
        primaries = roles.count("primary")
        standbys = roles.count("standby")
        if len(peers) != 2 or primaries != 1 or standbys != 1:
            self._error(
                f"{family.check_prefix}_peer_roles",
                f"{family.ha_type} is enabled: declare exactly one primary and one standby in "
                f"{family.peer_type} (found {primaries} primary, {standbys} standby, "
                f"{len(peers)} total)",
            )
        name = resource.config.get("this_server_name")
        if not isinstance(name, str):
            return
        if name:
            if name not in {self._peer_name(p) for p in peers}:
                self._error(
                    f"{family.check_prefix}_this_server_name",
                    f"{family.ha_type} this_server_name must equal the name of a declared peer",
                )
            return
        self.report.add_check(
            check_name=f"{family.check_prefix}_this_server_name_empty",
            passed=True,
            message=(
                f"{family.ha_type} this_server_name is empty: each node falls back to its own "
                f"hostname, so the peer names must equal the nodes' hostnames "
                f"(not checkable offline)"
            ),
            level=ValidationLevel.INFO,
        )

    # -- peers --------------------------------------------------------------------

    def _check_duplicates(self, peers: list[ResourceConfig], family: ha_svc.KeaHAFamily) -> None:
        seen: set[str] = set()
        dupes: set[str] = set()
        for peer in peers:
            name = self._peer_name(peer)
            if not isinstance(name, str):
                continue
            (dupes if name in seen else seen).add(name)
        if dupes:
            self._error(
                f"{family.check_prefix}_peers_unique_names",
                f"{family.peer_type} resources share names: {sorted(dupes)!r}. "
                f"The name is the identity on the box; make each unique.",
            )

    def _validate_peer(self, resource: ResourceConfig, family: ha_svc.KeaHAFamily) -> None:
        config = resource.config
        label = f"{family.peer_label} '{resource.name}'"
        prefix = f"{family.check_prefix}_peer_{resource.name}"
        for key in sorted(set(config) - ha_svc.PEER_ALLOWED_KEYS):
            if key in ha_svc.PEER_BOX_ASSIGNED_KEYS:
                message = f"{label} must not set '{key}': the box assigns it"
            else:
                message = (
                    f"{label} has unknown key '{key}'; allowed: {sorted(ha_svc.PEER_ALLOWED_KEYS)}"
                )
            self._error(f"{prefix}_unknown_key_{key}", message)
        name = self._peer_name(resource)
        if not isinstance(name, str) or not name.strip():
            self._error(f"{prefix}_name", f"{label} requires a non-empty name")
        if config.get("role") not in ha_svc.PEER_ROLES:
            self._error(
                f"{prefix}_role", f"{label} role must be one of: {', '.join(ha_svc.PEER_ROLES)}"
            )
        url = config.get("url")
        if not isinstance(url, str) or not _URL.match(url.strip()):
            self._error(f"{prefix}_url", f"{label} url must be an http(s)://host[:port] URL")
        if "lock" in config and not isinstance(config["lock"], bool):
            self._error(f"{prefix}_lock", f"{label} lock must be a boolean")
