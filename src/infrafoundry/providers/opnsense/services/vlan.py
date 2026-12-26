"""VLAN service for OPNsense direct-API operations (ADR-0014).

This service manages VLANs by identity ``(device, tag)`` — the
operator-visible YAML ``name`` is for references only, never used for
diff matching.

The service uses the production ``OPNsenseClient`` wrapper at
``infrafoundry.providers.opnsense.api_client``. Calls go through the
``client.request("POST", "interfaces/vlan_settings/<command>", data=...)``
form for cross-service consistency with ``services/kea_dhcp.py``.

The ``lock`` field on a ``VlanConfig`` is a per-resource safety annotation
sourced from the YAML ``config.lock: true`` (ADR-0014 §6). Locked entries
are reported in ``Diff.locked`` and never appear in ``adds``/``updates``/
``deletes`` — useful for partial migrations where the operator wants
visibility of a resource (e.g., a WAN trunk) without IaC asserting authority
over it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, override

from infrafoundry.core.provider import ResourceConfig

from .. import endpoints
from ..plan_details import Delta, DescribesChanges, compare
from ._nested_emit import emit_nested_list_yaml
from .base import BaseService, raise_on_failed_write

# Required fields on every VLAN config. Matches the OPNsense schema:
#   device       — parent NIC name (e.g. "igb0")
#   tag          — 802.1Q VLAN tag (1-4094)
#   description  — free-form label
#   priority     — 802.1p priority code point (0-7)
VLAN_REQUIRED_FIELDS: tuple[str, ...] = ("device", "tag", "description", "priority")

# Device names OPNsense accepts for a VLAN besides ``<device>_vlan<tag>``: the prefix is
# ``vlan``, or ``qinq`` when the parent is itself a VLAN device, then a ``0`` and up to
# ten digits or dots (``vlan01.10``).
_AUTO_NAME_TAIL = r"0[0-9.]{1,10}"


def device_name_error(value: Any, device: str, tag: int) -> str | None:
    """Return why ``value`` is not an allowed VLAN device name, or ``None`` when it is.

    Args:
        value: The configured ``device_name``.
        device: Parent device of the VLAN.
        tag: 802.1Q tag of the VLAN.

    Returns:
        The problem text, listing the allowed forms, or ``None`` for an allowed name.
    """
    prefix = "qinq" if "vlan" in device else "vlan"
    allowed = f"'{device}_vlan{tag}' or '{prefix}0' followed by 1-10 digits or dots"
    if not isinstance(value, str) or not value:
        return f"device_name must be a non-empty string; allowed: {allowed}"
    if value == f"{device}_vlan{tag}":
        return None
    if re.fullmatch(prefix + _AUTO_NAME_TAIL, value):
        return None
    return f"device_name {value!r} is not allowed; allowed: {allowed}"


# ---------------------------------------------------------------------------
# Data classes (lifted from the VLAN spike — domain model is stable)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VlanConfig:
    """Desired-state VLAN configuration.

    The diff key ``(device, tag)`` is the natural identity of a VLAN on an
    OPNsense box; the OPNsense-assigned ``uuid`` is opaque and the resource
    ``name`` is operator-facing only.

    ``lock`` is a meta-property — when ``True``, the diff engine treats the
    entry as "observed but untouchable". The matching live resource is
    recorded in ``Diff.locked`` but never added, updated, or deleted.
    """

    name: str
    device: str
    tag: int
    description: str
    priority: int
    lock: bool = False
    device_name: str | None = None

    @property
    def diff_key(self) -> tuple[str, int]:
        """Identity of this VLAN on the box: parent NIC + 802.1Q tag."""
        return (self.device, self.tag)

    def to_payload(self) -> dict[str, Any]:
        """Serialize to the dict shape OPNsense's ``addItem``/``setItem`` expect.

        The payload is wrapped in a top-level ``vlan`` key; OPNsense follows
        a consistent ``{<resource_key>: {<fields>}}`` envelope across modules.
        Numeric fields are stringified — the API rejects raw integers.
        """
        fields: dict[str, str] = {
            "if": self.device,
            "tag": str(self.tag),
            "descr": self.description,
            "pcp": str(self.priority),
        }
        if self.device_name is not None:
            fields["vlanif"] = self.device_name
        return {"vlan": fields}


@dataclass(frozen=True)
class LiveVlan:
    """A VLAN as currently configured on the OPNsense box.

    ``device_name`` is the VLAN device name (``vlan01.10``); ``assigned`` is True when
    an interface uses the device, which makes OPNsense refuse to rename it.
    """

    uuid: str
    device: str
    tag: int
    description: str
    priority: int
    device_name: str = ""
    assigned: bool = False

    @property
    def diff_key(self) -> tuple[str, int]:
        """Identity of this VLAN on the box: parent NIC + 802.1Q tag."""
        return (self.device, self.tag)


@dataclass
class Diff(DescribesChanges):
    """Result of comparing desired YAML state to live OPNsense state."""

    adds: list[VlanConfig] = field(default_factory=list)
    updates: list[tuple[LiveVlan, VlanConfig]] = field(default_factory=list)
    deletes: list[LiveVlan] = field(default_factory=list)
    unmanaged: list[LiveVlan] = field(default_factory=list)
    # Locked YAML entries paired with their live counterpart (or ``None`` if
    # declared-but-missing). Always reported in the plan output, never acted
    # on by ``apply``.
    locked: list[tuple[VlanConfig, LiveVlan | None]] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """Return True if there are no add/update/delete operations to apply."""
        return not (self.adds or self.updates or self.deletes)

    @override
    def _update_deltas(self, have: Any, want: Any) -> list[Delta]:
        """List the changed fields of an update."""
        return field_deltas(have, want)

    @override
    def _have_name(self, have: Any) -> Any:
        """Name a live VLAN by its parent NIC and tag."""
        return f"{have.device}.{have.tag}"


# ---------------------------------------------------------------------------
# Diff engine (lifted from the VLAN spike with no behavioral changes)
# ---------------------------------------------------------------------------


def field_deltas(have: LiveVlan, want: VlanConfig) -> list[Delta]:
    """List the fields whose live value differs from the desired VLAN."""
    deltas: list[Delta] = []
    compare(deltas, "description", have.description, want.description)
    compare(deltas, "priority", have.priority, want.priority)
    if want.device_name is not None:
        compare(deltas, "device_name", have.device_name, want.device_name)
    return deltas


def find_device_name_conflicts(diff: Diff, live: list[LiveVlan]) -> list[str]:
    """Return messages for VLAN device names OPNsense would refuse to set.

    Checks ``adds`` and ``updates`` only; locked entries never reach either.

    - Renaming a VLAN that an interface is assigned to.
    - A wanted name that another live VLAN holds, including one this run deletes
      or renames (OPNsense keeps device names unique).
    - Renaming the parent of another live VLAN (QinQ).

    Args:
        diff: Pending diff from ``compute_diff``.
        live: Live VLANs the diff was computed against.

    Returns:
        Human-readable conflict messages; empty when there are none.
    """
    msgs: list[str] = []
    holder_by_name: dict[str, LiveVlan] = {v.device_name: v for v in live if v.device_name}
    free_hint = "free the name in an earlier apply"

    for want in diff.adds:
        if want.device_name is None:
            continue
        holder = holder_by_name.get(want.device_name)
        if holder is not None:
            msgs.append(
                f"add {want.name!r}: device name '{want.device_name}' is held by the live "
                f"VLAN {holder.device}.{holder.tag}; {free_hint}"
            )

    for have, want in diff.updates:
        if want.device_name is None or want.device_name == have.device_name:
            continue
        label = f"update {want.name!r}"
        if have.assigned:
            msgs.append(
                f"{label}: the VLAN device is '{have.device_name}' and the YAML wants "
                f"'{want.device_name}', but an interface is assigned to it and OPNsense "
                f"refuses to rename an assigned VLAN device; set device_name to "
                f"'{have.device_name}' or unassign the interface first"
            )
            continue
        holder = holder_by_name.get(want.device_name)
        if holder is not None and holder.uuid != have.uuid:
            msgs.append(
                f"{label}: device name '{want.device_name}' is held by the live VLAN "
                f"{holder.device}.{holder.tag}; {free_hint}"
            )
        if have.device_name and any(v.device == have.device_name for v in live):
            msgs.append(
                f"{label}: '{have.device_name}' is the parent of another live VLAN; "
                f"renaming it is refused"
            )
    return msgs


def compute_diff(
    desired: list[VlanConfig],
    current: list[LiveVlan],
    *,
    add_only: bool = False,
    managed_keys: set[tuple[str, int]] | None = None,
) -> Diff:
    """Compare desired YAML state to live state, keyed by ``(device, tag)``.

    Args:
        desired: VLANs the operator wants to exist.
        current: VLANs the OPNsense box currently has.
        add_only: If ``True``, never emit deletes for live resources that
            don't appear in ``desired``. Adds and updates still happen
            normally. Useful for partial migrations.
        managed_keys: When given, only live objects whose key is in this set may be
            deleted; other live objects missing from ``desired`` go to ``Diff.unmanaged``
            (ADR-0018). ``None`` keeps the legacy full reconcile.

    Returns:
        A ``Diff`` with adds/updates/deletes plus a ``locked`` list of
        observed-but-untouchable pairs. ``updates`` carries the live record
        alongside the desired record so the caller has the UUID.
    """
    desired_by_key: dict[tuple[str, int], VlanConfig] = {v.diff_key: v for v in desired}
    current_by_key: dict[tuple[str, int], LiveVlan] = {v.diff_key: v for v in current}
    locked_keys: set[tuple[str, int]] = {v.diff_key for v in desired if v.lock}

    adds: list[VlanConfig] = []
    updates: list[tuple[LiveVlan, VlanConfig]] = []
    deletes: list[LiveVlan] = []
    unmanaged: list[LiveVlan] = []
    locked: list[tuple[VlanConfig, LiveVlan | None]] = []

    for key, want in desired_by_key.items():
        have = current_by_key.get(key)
        if want.lock:
            locked.append((want, have))
            continue
        if have is None:
            adds.append(want)
        elif field_deltas(have, want):
            updates.append((have, want))

    if not add_only:
        for key, have in current_by_key.items():
            if key in locked_keys:
                # Already recorded above as locked; never emit a delete.
                continue
            if key in desired_by_key:
                continue
            if managed_keys is not None and key not in managed_keys:
                unmanaged.append(have)
                continue
            deletes.append(have)

    return Diff(adds=adds, updates=updates, deletes=deletes, locked=locked, unmanaged=unmanaged)


# ---------------------------------------------------------------------------
# Resource-to-domain conversion
# ---------------------------------------------------------------------------


def vlan_configs_from_resources(resources: list[ResourceConfig]) -> list[VlanConfig]:
    """Convert InfraFoundry ``ResourceConfig`` entries to ``VlanConfig`` instances.

    Args:
        resources: Resources from a ConfigManager load. Non-VLAN entries are
            ignored.

    Returns:
        Validated ``VlanConfig`` list; the same field-level validation that
        ``VLANValidator`` runs at plan time runs here too as a defensive
        second check.

    Raises:
        ValueError: If any VLAN entry is missing a required field, has an
            out-of-range value, or carries a non-bool ``lock``.
    """
    vlans: list[VlanConfig] = []
    for resource in resources:
        if resource.type != "interfaces.vlans":
            continue

        config = resource.config
        if not isinstance(config, dict):
            raise ValueError(f"VLAN '{resource.name}' has non-dict config")

        missing = [f for f in VLAN_REQUIRED_FIELDS if f not in config]
        if missing:
            raise ValueError(
                f"VLAN '{resource.name}' missing required field(s): {', '.join(missing)}"
            )

        try:
            tag = int(config["tag"])
            priority = int(config["priority"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"VLAN '{resource.name}' has non-integer tag or priority") from exc

        if not 1 <= tag <= 4094:
            raise ValueError(f"VLAN '{resource.name}' tag {tag} out of range 1-4094")
        if not 0 <= priority <= 7:
            raise ValueError(f"VLAN '{resource.name}' priority {priority} out of range 0-7")

        device = config["device"]
        description = config["description"]
        if not isinstance(device, str) or not device:
            raise ValueError(f"VLAN '{resource.name}' missing string 'device'")
        if not isinstance(description, str):
            raise ValueError(f"VLAN '{resource.name}' description must be a string")

        # ``lock`` lives under ``config:`` per ADR-0014 §6 amendment.
        # Top-level lock would be silently dropped because ``ResourceConfig``
        # is a Pydantic BaseModel without ``extra="allow"``.
        lock_raw = config.get("lock", False)
        if not isinstance(lock_raw, bool):
            raise ValueError(f"VLAN '{resource.name}' lock must be a boolean (true/false)")

        device_name: str | None = None
        if "device_name" in config:
            problem = device_name_error(config["device_name"], device, tag)
            if problem is not None:
                raise ValueError(f"VLAN '{resource.name}' {problem}")
            device_name = config["device_name"]

        vlans.append(
            VlanConfig(
                name=resource.name,
                device=device,
                tag=tag,
                description=description,
                priority=priority,
                lock=lock_raw,
                device_name=device_name,
            )
        )

    return vlans


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class VlanService(BaseService):
    """Service for OPNsense VLAN operations via direct API.

    Exposes the diff/apply primitives the ``VlanManager`` orchestrates. The
    service is environment-agnostic: it operates on the live OPNsense box
    bound to the ``OPNsenseClient`` it was constructed with.
    """

    # ------------------------------------------------------------------
    # API operations (CRUD + reconfigure)
    # ------------------------------------------------------------------

    def search(self) -> list[LiveVlan]:
        """Fetch the live VLAN list from OPNsense.

        Returns:
            ``LiveVlan`` instances normalized from the search rows.
        """
        # OPNsense's searchItem is a POST despite being a "search" verb.
        response = self.client.request(endpoints.VLAN.search.method, endpoints.VLAN.search.path())

        rows: list[dict[str, Any]] = []
        if isinstance(response, dict):
            raw_rows = response.get("rows")
            if isinstance(raw_rows, list):
                rows = [r for r in raw_rows if isinstance(r, dict)]

        return [_row_to_live_vlan(row) for row in rows]

    def add(self, vlan: VlanConfig) -> dict[str, Any]:
        """Create a VLAN.

        Args:
            vlan: Desired-state VLAN configuration.

        Returns:
            API response dict (typically ``{"result": "saved", "uuid": ...}``).
        """
        response = self.client.request(
            endpoints.VLAN.add.method,
            endpoints.VLAN.add.path(),
            data=vlan.to_payload(),
        )
        raise_on_failed_write(response, f"add vlan {vlan.tag!r}")
        return response

    def update(self, uuid: str, vlan: VlanConfig) -> dict[str, Any]:
        """Update an existing VLAN by UUID.

        Args:
            uuid: OPNsense-assigned VLAN UUID.
            vlan: New desired-state configuration.

        Returns:
            API response dict.
        """
        response = self.client.request(
            endpoints.VLAN.update.method,
            endpoints.VLAN.update.path(uuid=uuid),
            data=vlan.to_payload(),
        )
        raise_on_failed_write(response, f"update vlan {vlan.tag!r}")
        return response

    def delete(self, uuid: str) -> dict[str, Any]:
        """Delete a VLAN by UUID.

        Args:
            uuid: OPNsense-assigned VLAN UUID.

        Returns:
            API response dict.
        """
        response = self.client.request(
            endpoints.VLAN.delete.method, endpoints.VLAN.delete.path(uuid=uuid)
        )
        raise_on_failed_write(response, f"delete vlan {uuid}")
        return response

    def reconfigure(self) -> dict[str, Any]:
        """Apply pending VLAN changes (commit staged config to running system).

        Must be called after add/update/delete operations to activate them.
        """
        response = self.client.request(endpoints.VLAN.apply.method, endpoints.VLAN.apply.path())
        raise_on_failed_write(response, "reconfigure vlans")
        return response

    # ------------------------------------------------------------------
    # Diff + apply orchestration
    # ------------------------------------------------------------------

    def compute_diff(
        self,
        desired: list[VlanConfig],
        live: list[LiveVlan],
        *,
        add_only: bool = False,
        managed_keys: set[tuple[str, int]] | None = None,
    ) -> Diff:
        """Compute the add/update/delete diff between desired and live state.

        Thin wrapper over the module-level ``compute_diff`` for callers that
        prefer the service-method form.
        """
        return compute_diff(desired, live, add_only=add_only, managed_keys=managed_keys)

    def apply_diff(self, diff: Diff) -> dict[str, int]:
        """Dispatch the operations described by ``diff``, then reconfigure.

        Returns:
            Counts of operations actually performed:
            ``{"created": N, "updated": M, "deleted": K}``.
            Reconfigure is called once at the end if any mutation happened.
        """
        created = 0
        updated = 0
        deleted = 0

        # Named VLANs first, so OPNsense's own numbering cannot take a declared name.
        for vlan in sorted(diff.adds, key=lambda v: v.device_name is None):
            self.add(vlan)
            created += 1

        for live, want in diff.updates:
            self.update(live.uuid, want)
            updated += 1

        for live in diff.deletes:
            self.delete(live.uuid)
            deleted += 1

        if created or updated or deleted:
            self.reconfigure()

        return {"created": created, "updated": updated, "deleted": deleted}

    # ------------------------------------------------------------------
    # Migration / export
    # ------------------------------------------------------------------

    def export_to_yaml(self) -> str:
        """Export the current VLAN configuration to InfraFoundry YAML.

        Output is the nested ``opnsense:`` schema defined by ADR-0016
        (#793 Phase 4); VLANs land at ``opnsense.interfaces.vlans`` as a
        YAML sequence.

        Returns:
            YAML string with the nested ``opnsense:`` namespace and an
            ``interfaces.vlans`` list leaf.
        """
        live = self.search()
        entries: list[dict[str, Any]] = []
        for v in live:
            config: dict[str, Any] = {
                "device": v.device,
                "tag": v.tag,
                "description": v.description,
                "priority": v.priority,
            }
            if v.device_name:
                config["device_name"] = v.device_name
            entries.append({"name": f"vlan-{v.device}-{v.tag}", "config": config})
        return emit_nested_list_yaml("interfaces.vlans", entries)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _row_to_live_vlan(row: dict[str, Any]) -> LiveVlan:
    """Normalize a ``searchItem`` row into a ``LiveVlan``.

    The OPNsense API returns ``tag`` and ``pcp`` as strings; we coerce them
    to int and fall back to 0 on parse failure rather than crash.
    """
    uuid = str(row.get("uuid", ""))
    device = str(row.get("if", ""))
    try:
        tag = int(row.get("tag", 0))
    except (TypeError, ValueError):
        tag = 0
    try:
        priority = int(row.get("pcp", 0))
    except (TypeError, ValueError):
        priority = 0
    description = str(row.get("descr", ""))
    # The search result appends the interface description to an assigned device
    # (``vlan01.10 [STAFF]``); strip it, and remember that the device is assigned.
    raw_name = str(row.get("vlanif", ""))
    device_name, separator, _ = raw_name.partition(" [")
    return LiveVlan(
        uuid=uuid,
        device=device,
        tag=tag,
        description=description,
        priority=priority,
        device_name=device_name,
        assigned=bool(separator),
    )
