"""Kea high-availability services for OPNsense direct-API operations (#1392, #2176).

Both address families share this code; a :class:`KeaHAFamily` record holds what differs.
The DHCPv4 classes live here, the DHCPv6 subclasses in :mod:`.kea_dhcp6_ha`. The text
below names DHCPv4; DHCPv6 uses ``kea/dhcpv6``, ``dhcpv6.ha`` and ``kea.dhcp6.*``.

Two surfaces on the ``kea/dhcpv4`` controller:

- :class:`KeaHASettingsService` manages the ``dhcpv4.ha`` section through
  ``GET kea/dhcpv4/get`` and ``POST kea/dhcpv4/set`` (``kea.dhcp4.ha``, a singleton).
- :class:`KeaHAPeerService` manages the peer grid through
  ``kea/dhcpv4/{searchPeer,getPeer,addPeer,setPeer,delPeer}`` (``kea.dhcp4.ha_peers``, a
  managed-set list keyed by the peer ``name``).

Both are applied by the shared ``kea_reconfigure`` finalization hook
(``kea/service/reconfigure``).

Settings YAML keys (all optional; only declared keys are compared and written):

- ``enabled``              -> ``enabled`` (bool)
- ``this_server_name``     -> ``this_server_name`` (string, ``""`` = the node's hostname)
- ``max_unacked_clients``  -> ``max_unacked_clients`` (non-negative int)

The write body is ``{"dhcpv4": {"ha": {...}}}`` only: MVC ``set`` updates just the nodes
posted, so ``general`` and ``lexpire`` are never echoed. Read-only ``%``-prefixed display
values (``%this_server_name``) are dropped from the write.

Peer YAML keys: ``name``, ``role`` (``primary`` or ``standby``), ``url`` and ``lock``.
The box assigns ``uuid``; it is not a YAML field.

What is verified and what is not
--------------------------------

- Verified by a read-only probe (#1392): the ``dhcpv4.ha`` section of ``get`` and the
  ``searchPeer`` grid; the ``getPeer`` template returns envelope ``peer`` with ``name``,
  ``role`` (an option dict) and ``url``. The 26.1.x OpenAPI specs list every action above.
- Not verified until the #1392 live test: the ``{"peer": {...}}`` write envelope on
  ``addPeer`` / ``setPeer``, the ``delPeer`` reply, and ``set`` leaving ``general`` alone.
- DHCPv6 (#2176): ``addPeer`` and ``set`` verified on a 26.7.11 pair; ``setPeer`` and
  ``delPeer`` are not.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from typing import Any, ClassVar, override

from infrafoundry.core.exceptions import APIError, InvalidConfigurationError
from infrafoundry.core.provider import ResourceConfig

from .. import endpoints
from ..plan_details import Delta, DescribesChanges, compare, mapping_deltas
from ._identity import OpnsenseDriftError
from ._nested_emit import emit_nested_list_yaml, emit_nested_singleton_yaml
from .base import BaseService, raise_on_failed_write
from .openvpn_instances import flatten_option

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class KeaHAFamily:
    """What differs between the DHCPv4 and DHCPv6 HA types.

    Attributes:
        api_version: Controller name, also the root key of the settings document.
        ha_type: Resource type of the settings singleton.
        peer_type: Resource type of the peer list.
        peer_label: How messages name a peer.
        check_prefix: Prefix of the validator check names.
        address_prefix: Prefix of the outcome addresses.
        handle_suffix: Appended to the resource handle of an exported peer, because a
            resource name is unique across types and both families use the node
            hostname as the peer name.
        settings_get: Endpoint that reads the settings document.
        settings_set: Endpoint that writes it.
    """

    api_version: str
    ha_type: str
    peer_type: str
    peer_label: str
    check_prefix: str
    address_prefix: str
    handle_suffix: str
    settings_get: endpoints.Endpoint
    settings_set: endpoints.Endpoint


DHCPV4 = KeaHAFamily(
    api_version="dhcpv4",
    ha_type="kea.dhcp4.ha",
    peer_type="kea.dhcp4.ha_peers",
    peer_label="kea ha peer",
    check_prefix="kea_ha",
    address_prefix="opnsense_kea_ha",
    handle_suffix="",
    settings_get=endpoints.KEA_DHCPV4_GET,
    settings_set=endpoints.KEA_DHCPV4_SET,
)
DHCPV6 = KeaHAFamily(
    api_version="dhcpv6",
    ha_type="kea.dhcp6.ha",
    peer_type="kea.dhcp6.ha_peers",
    peer_label="kea dhcpv6 ha peer",
    check_prefix="kea_dhcp6_ha",
    address_prefix="opnsense_kea_dhcp6_ha",
    handle_suffix="-v6",
    settings_get=endpoints.KEA_DHCPV6_GET,
    settings_set=endpoints.KEA_DHCPV6_SET,
)

#: YAML key -> wire key under ``dhcpv4.ha`` / ``dhcpv6.ha``.
HA_FIELD_MAP: dict[str, str] = {
    "enabled": "enabled",
    "this_server_name": "this_server_name",
    "max_unacked_clients": "max_unacked_clients",
}
HA_BOOL_FIELDS: frozenset[str] = frozenset({"enabled"})
HA_STRING_FIELDS: frozenset[str] = frozenset({"this_server_name"})
HA_INT_FIELDS: frozenset[str] = frozenset({"max_unacked_clients"})

#: Every config key a peer resource of either family accepts (parser and validator).
PEER_ALLOWED_KEYS: frozenset[str] = frozenset({"name", "role", "url", "lock"})
#: Keys the box assigns itself.
PEER_BOX_ASSIGNED_KEYS: frozenset[str] = frozenset({"uuid"})
PEER_ROLES: tuple[str, ...] = ("primary", "standby")

__all__ = [
    "DHCPV4",
    "DHCPV6",
    "HA_BOOL_FIELDS",
    "HA_FIELD_MAP",
    "HA_INT_FIELDS",
    "HA_STRING_FIELDS",
    "PEER_ALLOWED_KEYS",
    "PEER_BOX_ASSIGNED_KEYS",
    "PEER_ROLES",
    "Diff",
    "KeaHAFamily",
    "KeaHAPeerConfig",
    "KeaHAPeerService",
    "KeaHASettingsService",
    "LiveKeaHAPeer",
    "changed_fields",
    "compute_diff",
    "peer_configs_from_resources",
    "serialize_ha_setting",
]


def serialize_ha_setting(key: str, value: Any, family: KeaHAFamily = DHCPV4) -> str:
    """Serialize one HA settings value to its wire string.

    Raises:
        InvalidConfigurationError: On a wrong type or out-of-range value (no value shown).
    """
    label = f"{family.ha_type} {key}"
    if key in HA_BOOL_FIELDS:
        if not isinstance(value, bool):
            raise InvalidConfigurationError(f"{label} must be a boolean")
        return "1" if value else "0"
    if key in HA_STRING_FIELDS:
        if not isinstance(value, str):
            raise InvalidConfigurationError(f"{label} must be a string")
        return value
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidConfigurationError(f"{label} must be an integer")
    if value < 0:
        raise InvalidConfigurationError(f"{label} must be a non-negative integer")
    return str(value)


class KeaHASettingsService(BaseService):
    """Service for the ``dhcpv4.ha`` settings singleton."""

    FAMILY: ClassVar[KeaHAFamily] = DHCPV4

    def get_settings(self) -> Any:
        """Fetch the Kea settings document of this family."""
        ep = self.FAMILY.settings_get
        return self.client.request(ep.method, ep.path())

    def set_settings(self, payload: dict[str, Any]) -> Any:
        """Write the HA section.

        Raises:
            APIError: If OPNsense answers ``{"result": "failed"}``.
        """
        ep = self.FAMILY.settings_set
        response = self.client.request(ep.method, ep.path(), data=payload)
        return raise_on_failed_write(response, f"set kea {self.FAMILY.api_version} ha settings")

    def live_ha(self, response: Any) -> dict[str, Any]:
        """Return ``response["dhcpv4"]["ha"]`` (``dhcpv6`` for DHCPv6).

        Raises:
            APIError: If the section is missing, so a write is never built from nothing.
        """
        root = self.FAMILY.api_version
        section = response.get(root) if isinstance(response, dict) else None
        ha = section.get("ha") if isinstance(section, dict) else None
        if not isinstance(ha, dict):
            raise APIError(
                f"OPNsense kea/{root}/get returned no {root}.ha section",
                response=str(sorted(response)) if isinstance(response, dict) else "",
                provider="opnsense",
            )
        return ha

    def build_desired(self, resource: ResourceConfig) -> dict[str, str]:
        """Build the desired wire strings for the declared keys only.

        Raises:
            InvalidConfigurationError: On unknown keys or wrongly typed values.
        """
        config = resource.config
        unknown = sorted(set(config) - set(HA_FIELD_MAP))
        if unknown:
            raise InvalidConfigurationError(
                f"{self.FAMILY.ha_type} has unknown key(s): {', '.join(unknown)}"
            )
        return {
            key: serialize_ha_setting(key, config[key], self.FAMILY)
            for key in HA_FIELD_MAP
            if key in config
        }

    def extract_live(self, ha: dict[str, Any], keys: Iterable[str]) -> dict[str, str]:
        """Extract the given YAML keys from the live section, as wire strings.

        Raises:
            APIError: For an absent field.
        """
        live: dict[str, str] = {}
        for key in keys:
            wire = HA_FIELD_MAP[key]
            if wire not in ha:
                raise APIError(
                    f"OPNsense kea/{self.FAMILY.api_version}/get returned no ha '{wire}' field",
                    response=str(sorted(ha))[:200],
                    provider="opnsense",
                )
            live[key] = flatten_option(ha[wire])
        return live

    def drift(self, live: dict[str, str], desired: dict[str, str]) -> dict[str, str] | None:
        """Compare declared keys; return ``desired`` on any difference."""
        return desired if self.deltas(live, desired) else None

    def deltas(self, live: dict[str, str], desired: dict[str, str]) -> list[Delta]:
        """List the declared keys whose live value differs (the plan details, #2080)."""
        return mapping_deltas(live, desired)

    def build_set_payload(self, ha: dict[str, Any], desired: dict[str, str]) -> dict[str, Any]:
        """Build the write body: the flattened live ``ha`` section, declared fields set.

        ``%``-prefixed read-only display values are dropped. Only the ``ha`` section is sent.
        """
        flat = {key: flatten_option(value) for key, value in ha.items() if not key.startswith("%")}
        for key, value in desired.items():
            flat[HA_FIELD_MAP[key]] = value
        return {self.FAMILY.api_version: {"ha": flat}}

    def export_to_yaml(self) -> str:
        """Export every mapped field present on the box as nested YAML."""
        ha = self.live_ha(self.get_settings())
        present = [key for key, wire in HA_FIELD_MAP.items() if wire in ha]
        live = self.extract_live(ha, present)
        clean: dict[str, Any] = {}
        for key in present:
            text = live[key]
            if key in HA_BOOL_FIELDS:
                clean[key] = text == "1"
            elif key in HA_STRING_FIELDS:
                clean[key] = text
            elif text.isascii() and text.isdigit():
                clean[key] = int(text)
            else:
                logger.warning("%s: non-integer %s; omitted", self.FAMILY.ha_type, key)
        return emit_nested_singleton_yaml(self.FAMILY.ha_type, clean)


@dataclass(frozen=True)
class KeaHAPeerConfig:
    """Desired-state HA peer.

    Attributes:
        name: Peer name; the identity (Kea requires it unique).
        role: ``primary`` or ``standby``.
        url: Peer control-agent URL.
        lock: Per-resource safety annotation (ADR-0014 section 6).
        resource_name: Handle of the declaring resource, when it differs from ``name``.
    """

    name: str
    role: str
    url: str
    lock: bool = False
    resource_name: str = field(default="", compare=False)

    @property
    def handle(self) -> str:
        """The resource handle that outcomes and stored ids are reported under."""
        return self.resource_name or self.name

    @property
    def diff_key(self) -> str:
        """Identity of this peer: its name."""
        return self.name

    def to_payload(self) -> dict[str, Any]:
        """Serialize to the ``add``/``set`` envelope."""
        return {"peer": {"name": self.name, "role": self.role, "url": self.url}}


@dataclass(frozen=True)
class LiveKeaHAPeer:
    """A peer as currently on the box."""

    uuid: str
    name: str
    role: str = ""
    url: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def diff_key(self) -> str:
        """Identity of this peer: its name."""
        return self.name


@dataclass
class Diff(DescribesChanges):
    """Result of comparing desired peers to live ones."""

    adds: list[KeaHAPeerConfig] = field(default_factory=list)
    updates: list[tuple[LiveKeaHAPeer, KeaHAPeerConfig]] = field(default_factory=list)
    deletes: list[LiveKeaHAPeer] = field(default_factory=list)
    unmanaged: list[LiveKeaHAPeer] = field(default_factory=list)
    locked: list[tuple[KeaHAPeerConfig, LiveKeaHAPeer | None]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """Return True if there is nothing to add, update or delete."""
        return not (self.adds or self.updates or self.deletes)

    @override
    def _update_deltas(self, have: Any, want: Any) -> list[Delta]:
        """List the changed fields of an update."""
        return field_deltas(have, want)

    @override
    def _want_name(self, want: Any) -> Any:
        """Name a desired entry by its identity."""
        return want.diff_key

    @override
    def _have_name(self, have: Any) -> Any:
        """Name a live entry by its identity."""
        return have.diff_key


def field_deltas(have: LiveKeaHAPeer, want: KeaHAPeerConfig) -> list[Delta]:
    """Return the fields whose live value differs; the name is the identity."""
    deltas: list[Delta] = []
    compare(deltas, "role", have.role, want.role)
    compare(deltas, "url", have.url, want.url)
    return deltas


def changed_fields(have: LiveKeaHAPeer, want: KeaHAPeerConfig) -> list[str]:
    """Return the field names whose live value differs; the name is the identity."""
    return [d.field for d in field_deltas(have, want)]


def compute_diff(
    desired: list[KeaHAPeerConfig],
    current: list[LiveKeaHAPeer],
    *,
    add_only: bool = False,
    managed_keys: set[str] | None = None,
    family: KeaHAFamily = DHCPV4,
) -> Diff:
    """Compare desired peers to live ones, keyed by name.

    Args:
        desired: Peers the operator wants.
        current: Peers currently on the box.
        add_only: Suppress deletes.
        managed_keys: When given, only live peers in this set may be deleted
            (ADR-0018); others land in ``Diff.unmanaged``.
        family: Address family, named in errors.

    Raises:
        OpnsenseDriftError: If two live peers share a name that is desired or managed
            (or any name, when ``managed_keys`` is ``None``).
    """
    desired_by_key = {c.diff_key: c for c in desired}
    locked_keys = {c.diff_key for c in desired if c.lock}

    rows: dict[str, list[LiveKeaHAPeer]] = {}
    for live in current:
        rows.setdefault(live.diff_key, []).append(live)
    current_by_key: dict[str, LiveKeaHAPeer] = {}
    for key, group in rows.items():
        if len(group) > 1:
            related = key in desired_by_key or managed_keys is None or key in managed_keys
            if related:
                raise OpnsenseDriftError(
                    f"{family.peer_label}s: more than one live peer is named {key!r}; "
                    f"remove the extra on the box before planning"
                )
            continue
        current_by_key[key] = group[0]

    diff = Diff()
    for key, want in desired_by_key.items():
        have = current_by_key.get(key)
        if want.lock:
            diff.locked.append((want, have))
        elif have is None:
            diff.adds.append(want)
        elif changed_fields(have, want):
            diff.updates.append((have, want))

    if add_only:
        return diff
    for key, have in current_by_key.items():
        if key in locked_keys or key in desired_by_key:
            continue
        if managed_keys is not None and key not in managed_keys:
            diff.unmanaged.append(have)
        else:
            diff.deletes.append(have)
    return diff


def peer_configs_from_resources(
    resources: list[ResourceConfig], family: KeaHAFamily = DHCPV4
) -> list[KeaHAPeerConfig]:
    """Convert the family's peer resources to :class:`KeaHAPeerConfig`.

    Raises:
        ValueError: On a non-dict config, an unknown key, a missing name, role or url, a
            bad role, or a mistyped value. Messages name the resource.
    """
    configs: list[KeaHAPeerConfig] = []
    for resource in resources:
        if resource.type != family.peer_type:
            continue
        config = resource.config
        if not isinstance(config, dict):
            raise ValueError(f"{family.peer_label} '{resource.name}' has non-dict config")
        configs.append(_build_config(resource.name, config, family))
    return configs


def _build_config(
    resource_name: str, config: dict[str, Any], family: KeaHAFamily
) -> KeaHAPeerConfig:
    label = f"{family.peer_label} '{resource_name}'"
    unknown = sorted(set(config) - PEER_ALLOWED_KEYS)
    if unknown:
        raise ValueError(f"{label} has unknown keys: {unknown}")
    name = config.get("name", resource_name)
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{label} requires a name")
    role = config.get("role")
    if role not in PEER_ROLES:
        raise ValueError(f"{label} role must be one of: {', '.join(PEER_ROLES)}")
    url = config.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ValueError(f"{label} requires a url")
    if not isinstance(config.get("lock", False), bool):
        raise ValueError(f"{label} lock must be a boolean")
    return KeaHAPeerConfig(
        name=name.strip(),
        role=role,
        url=url.strip(),
        lock=bool(config.get("lock", False)),
        resource_name=resource_name,
    )


def _slug(text: str, fallback: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or fallback


class KeaHAPeerService(BaseService):
    """Service for HA peers via ``kea/dhcpv4/*Peer``."""

    FAMILY: ClassVar[KeaHAFamily] = DHCPV4

    def search(self) -> list[LiveKeaHAPeer]:
        """Fetch every live peer: one search, then ``getPeer/{uuid}`` per row.

        The search rows may carry display labels, so they supply only ``uuid`` and
        ``name``; ``role`` (an option dict on ``get``) and ``url`` come from ``getPeer``.
        """
        crud = endpoints.KEA_CRUD[(self.FAMILY.api_version, "Peer")]
        response = self.client.request(crud.search.method, crud.search.path())
        raw_rows = response.get("rows") if isinstance(response, dict) else None
        if not isinstance(raw_rows, list):
            return []
        assert crud.get is not None
        peers: list[LiveKeaHAPeer] = []
        for row in raw_rows:
            if not isinstance(row, dict):
                continue
            uuid = str(row.get("uuid", ""))
            detail = self.client.request(crud.get.method, crud.get.path(uuid=uuid))
            body = detail.get("peer") if isinstance(detail, dict) else None
            if not isinstance(body, dict):
                body = row
            peers.append(
                LiveKeaHAPeer(
                    uuid=uuid,
                    name=flatten_option(row.get("name", body.get("name"))).strip(),
                    role=flatten_option(body.get("role")),
                    url=flatten_option(body.get("url")).strip(),
                    raw=row,
                )
            )
        return peers

    def add(self, config: KeaHAPeerConfig) -> dict[str, Any]:
        """Create a peer; raises when OPNsense rejects it."""
        ep = endpoints.KEA_CRUD[(self.FAMILY.api_version, "Peer")].add
        response = self.client.request(ep.method, ep.path(), data=config.to_payload())
        raise_on_failed_write(response, f"add {self.FAMILY.peer_label} {config.name!r}")
        return response

    def update(self, uuid: str, config: KeaHAPeerConfig) -> dict[str, Any]:
        """Update a peer by UUID; raises when OPNsense rejects it."""
        ep = endpoints.KEA_CRUD[(self.FAMILY.api_version, "Peer")].update
        response = self.client.request(ep.method, ep.path(uuid=uuid), data=config.to_payload())
        raise_on_failed_write(response, f"update {self.FAMILY.peer_label} {config.name!r}")
        return response

    def delete(self, live: LiveKeaHAPeer) -> None:
        """Delete a peer by UUID.

        Raises:
            APIError: On a failed write or a reply other than ``{"result": "deleted"}``.
        """
        ep = endpoints.KEA_CRUD[(self.FAMILY.api_version, "Peer")].delete
        response = self.client.request(ep.method, ep.path(uuid=live.uuid))
        action = f"delete {self.FAMILY.peer_label} '{live.name}'"
        raise_on_failed_write(response, action)
        if not isinstance(response, dict) or response.get("result") != "deleted":
            raise APIError(
                f"OPNsense did not confirm {action}: unexpected reply",
                response=str(response),
                provider="opnsense",
            )

    def reconfigure(self) -> Any:
        """Apply the saved Kea configuration (used by a manager's destroy)."""
        ep = endpoints.KEA_RECONFIGURE
        response = self.client.request(ep.method, ep.path())
        return raise_on_failed_write(response, "reconfigure kea")

    def compute_diff(
        self,
        desired: list[KeaHAPeerConfig],
        live: list[LiveKeaHAPeer],
        *,
        add_only: bool = False,
        managed_keys: set[str] | None = None,
    ) -> Diff:
        """Service-method form of :func:`compute_diff`."""
        return compute_diff(
            desired, live, add_only=add_only, managed_keys=managed_keys, family=self.FAMILY
        )

    def apply_diff(self, diff: Diff) -> dict[str, int]:
        """Dispatch the diff. Reconfigure is left to the finalization hook.

        Returns:
            ``{"created": N, "updated": M, "deleted": K}``.
        """
        created = updated = deleted = 0
        for config in diff.adds:
            self.add(config)
            created += 1
        for live, want in diff.updates:
            logger.info(
                "opnsense %s: updating %s (fields: %s)",
                self.FAMILY.peer_type,
                want.name,
                changed_fields(live, want),
            )
            self.update(live.uuid, want)
            updated += 1
        for live in diff.deletes:
            self.delete(live)
            deleted += 1
        return {"created": created, "updated": updated, "deleted": deleted}

    def export_to_yaml(self, reserved: Collection[str] = ()) -> str:
        """Export the live peers to InfraFoundry YAML.

        The handle is a slug of the name, plus ``-v6`` for DHCPv6 (``-2``, ``-3`` ... on a
        collision with ``reserved`` or an earlier row).
        """
        taken: set[str] = set(reserved)
        entries: list[dict[str, Any]] = []
        for live in self.search():
            base = _slug(live.name, "peer") + self.FAMILY.handle_suffix
            handle, n = base, 1
            while handle in taken:
                n += 1
                handle = f"{base}-{n}"
            taken.add(handle)
            config: dict[str, Any] = {"name": live.name, "role": live.role, "url": live.url}
            entries.append({"name": handle, "config": config})
        return emit_nested_list_yaml(self.FAMILY.peer_type, entries)
