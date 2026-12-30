"""Interface-assignment service for OPNsense direct-API operations (ADR-0014, #720).

This service provides full CRUD for OPNsense interface assignments via
the in-tree gist-derived REST controller (see
``providers/opnsense/extensions/interface_assignments/AssignSettingsController.php``).
The OPNsense GUI's "Interfaces → Assignments" page edits ``config.xml``
via legacy PHP form posts; no stock REST write endpoint exists, so we
ship a forked + extended PHP controller and drive it over the standard
``/api/interfaces/assign_settings/<command>`` surface.

Read path: ``client.request("GET", "interfaces/overview/interfacesInfo")``
returns ``{"rows": [...]}`` where each row carries ``identifier``
(logical interface name like ``lan``/``wan``/``opt1``), ``device``
(physical NIC or VLAN child), ``description``, ``ipv4``/``ipv6`` (lists of
runtime CIDR addresses, which only ``find_connection_lockouts`` reads, #2147),
``config`` (the interface's ``config.xml`` node, the source of the configured mode and address),
``is_physical``, and others. Rows with empty ``identifier``
are physical NICs that are not assigned to any logical interface — the
service skips them. ``interfacesInfo`` omits an assignment whose device does
not currently exist (a stopped Tailscale/OpenVPN/WireGuard tunnel), so the
service also reads the controller's config-backed ``searchItem`` and appends
every ``lan``/``wan``/``optN`` assignment missing from ``interfacesInfo``
(#1499). Without the controller it falls back to ``interfacesInfo`` alone.

Write path: the controller exposes ``addItem``, ``setItem`` (in-place
update), ``setAddress`` (address-only, #1903),
``setItem`` and ``setAddress`` both take ``lan``/``wan`` (#2147),
``delItem``, ``getItem``, and ``searchItem``. Each call
triggers ``interface reconfigure all`` on the box server-side via
configd, so there is **no end-of-batch reconfigure step** (differs
from VLAN's pattern).

Diff identity is the logical interface name (``InterfaceAssignmentConfig.
diff_key = name``); that's the intrinsic key on a box. ``lock: true``
in the YAML config block marks an entry as observed-but-untouchable —
the diff engine records the matching live record under ``Diff.locked``
but never adds, updates, or deletes it.
"""

from __future__ import annotations

import contextlib
import ipaddress
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, override

from infrafoundry.core.connect_address import poll_until
from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig

from .. import endpoints
from ..plan_details import Delta, DescribesChanges, compare, make_delta
from ._nested_emit import emit_nested_list_yaml
from .base import BaseService

logger = logging.getLogger(__name__)

#: Identifiers a restricted delete never removes, because the API is usually
#: reached through one of them (ADR-0018). ``find_lockout_conflicts`` checks adds
#: and updates only.
PROTECTED_IDENTIFIERS: frozenset[str] = frozenset({"lan", "wan"})

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

# Closed sets of supported IPv4/IPv6 modes (the fork's PHP controller
# rejects anything outside this set with a server-side 400).
_IPV4_TYPES: tuple[str, ...] = ("static", "dhcp", "none")
_IPV6_TYPES: tuple[str, ...] = ("static", "dhcp", "track-interface", "none")

#: After an update switches a stack to a static address, wait up to this long for the
#: live row to show the address (#2154). The check returns as soon as the address is
#: there, so it proves the address was set. It does not prove that no DHCP client
#: returns later: the relink apply is what stops the client.
_STATIC_VERIFY_TIMEOUT_S: float = 15.0
_STATIC_VERIFY_POLL_S: float = 1.0


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LiveInterfaceAssignment:
    """An interface assignment as currently configured on the OPNsense box.

    Attributes:
        identifier: Logical interface name (e.g., ``"lan"``, ``"wan"``,
            ``"opt1"``). Used as the resource ``name`` in YAML.
        device: Physical NIC or VLAN child device (e.g., ``"vtnet0"``,
            ``"vtnet0_vlan100"``).
        description: Free-form description from the GUI.
        is_physical: ``True`` if ``device`` is a real NIC (not a VLAN
            child).
        ipv4: Subset of the row's ``config.xml`` node that describes the
            IPv4 stack (``ipaddr``, ``subnet``, ``spoofmac``).
        ipv6: Subset of the row's ``config.xml`` node that describes the
            IPv6 stack (``ipaddrv6``, ``subnetv6``, ``track6-interface``,
            ``track6-prefix-id``).
        macaddr: Effective MAC address.
        mtu: Configured MTU (0 if unset).
        enabled: Whether the interface is enabled. ``config.xml`` marks an enabled
            interface with an ``enable`` element and a disabled one by leaving it
            out. ``None`` when the row carries no ``config`` node and no ``enable``
            flag, so the live value is unknown (#2042).
        raw: The row's runtime ``ipv4``/``ipv6`` address lists, under those keys. Only
            ``runtime_addresses`` reads it. It is named ``raw`` and left out of
            comparison so the plan fingerprint ignores it: a DHCP lease can change
            between plan and apply.
    """

    identifier: str
    device: str
    description: str
    is_physical: bool
    ipv4: dict[str, Any]
    ipv6: dict[str, Any]
    macaddr: str
    mtu: int
    enabled: bool | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def diff_key(self) -> str:
        """Identity on the box: the logical interface name (e.g. 'opt3')."""
        return self.identifier

    @property
    def runtime_addresses(self) -> tuple[str, ...]:
        """Addresses the interface holds now, DHCP leases and CARP VIPs included.

        Entries of the row's ``ipv4``/``ipv6`` lists look like ``{"ipaddr": "192.0.2.1/24"}``;
        plain strings are accepted too. The prefix and an IPv6 ``%zone`` are dropped and
        values that are not an IP address are skipped.
        """
        found: list[str] = []
        for key in ("ipv4", "ipv6"):
            entries = self.raw.get(key)
            if not isinstance(entries, list):
                continue
            for entry in entries:
                value = entry.get("ipaddr") if isinstance(entry, dict) else entry
                if not isinstance(value, str):
                    continue
                text = value.split("/", 1)[0].split("%", 1)[0].strip()
                try:
                    found.append(str(ipaddress.ip_address(text)))
                except ValueError:
                    continue
        return tuple(found)


@dataclass(frozen=True)
class InterfaceAssignmentConfig:
    """Desired-state interface-assignment configuration.

    The diff key is the logical interface name (``opt3``, ``lan``,
    etc.); that's the intrinsic identity of an assignment on a box,
    matching the operator-facing YAML ``name``.

    Attributes:
        name: Operator-facing identifier; equals ``identifier`` on the
            box.
        device: Physical NIC or VLAN child device.
        description: Free-form description.
        enabled: Whether the interface is enabled on the box.
            Defaults to ``True``.
        lock: ``True`` marks the entry as observed-but-untouchable;
            the diff engine never adds/updates/deletes a locked
            entry. Defaults to ``False``.
        spoof_mac: Optional MAC override. Emitted as ``spoofMac`` in
            the controller payload when set.
        ipv4_type: IPv4 configuration mode. One of
            ``"static" | "dhcp" | "none"``, or ``None`` when the config leaves
            the stack unmanaged (an absent or empty ``ipv4`` block): an update
            keeps the live mode and address.
        ipv4_address: Required when ``ipv4_type == "static"``.
        ipv4_subnet: Required when ``ipv4_type == "static"``; CIDR
            prefix length.
        ipv6_type: IPv6 configuration mode. One of
            ``"static" | "dhcp" | "track-interface" | "none"``, or ``None``
            when the config leaves the stack unmanaged.
        ipv6_address: Required when ``ipv6_type == "static"``.
        ipv6_subnet: Required when ``ipv6_type == "static"``; CIDR
            prefix length.
        ipv6_track: Required when ``ipv6_type == "track-interface"``;
            name of the upstream interface to track (typically
            ``wan``).
    """

    name: str
    device: str
    description: str
    enabled: bool = True
    lock: bool = False
    spoof_mac: str | None = None
    # IPv4 fields
    ipv4_type: str | None = "none"  # static | dhcp | none | None (unmanaged)
    ipv4_address: str | None = None
    ipv4_subnet: int | None = None
    # IPv6 fields
    ipv6_type: str | None = "none"  # static | dhcp | track-interface | none | None
    ipv6_address: str | None = None
    ipv6_subnet: int | None = None
    ipv6_track: str | None = None

    @property
    def diff_key(self) -> str:
        """Identity on the box: the logical interface name (e.g. 'opt3')."""
        return self.name

    def to_payload(self, *, for_update: bool = False) -> dict[str, Any]:
        """Serialize to the dict shape the PHP controller expects.

        The controller accepts ``{"assign": {<fields>}}`` for both
        ``addItem`` and ``setItem``. ``name`` is forwarded explicitly
        (the controller's explicit-name extension binds the literal
        rather than auto-numbering).

        An unmanaged stack (type ``None``) is sent as ``"keep"`` on an update,
        which leaves the interface's live stack alone, and as ``"none"`` on an
        add, where there is nothing to keep.

        Args:
            for_update: ``True`` for a ``setItem`` payload.

        Returns:
            Dict with a single ``assign`` key whose value carries
            the controller-shape fields.
        """
        unmanaged = "keep" if for_update else "none"
        assign: dict[str, Any] = {
            "device": self.device,
            "description": self.description,
            "enable": self.enabled,
            "name": self.name,
            "ipv4Type": self.ipv4_type or unmanaged,
            "ipv6Type": self.ipv6_type or unmanaged,
        }
        if self.spoof_mac:
            assign["spoofMac"] = self.spoof_mac
        if self.ipv4_type == "static":
            assign["ipv4Address"] = self.ipv4_address
            assign["ipv4Subnet"] = self.ipv4_subnet
        if self.ipv6_type == "static":
            assign["ipv6Address"] = self.ipv6_address
            assign["ipv6Subnet"] = self.ipv6_subnet
        if self.ipv6_type == "track-interface":
            assign["ipv6Track"] = self.ipv6_track
        return {"assign": assign}


@dataclass
class Diff(DescribesChanges):
    """Result of comparing desired YAML state to live OPNsense state.

    Attributes:
        adds: New assignments to create.
        updates: ``(live, want)`` pairs that need a ``setItem`` call.
        deletes: Live assignments to remove.
        unmanaged: Live assignments kept because InfraFoundry never applied them
            (or because they are protected), see ADR-0018.
        locked: Locked YAML entries paired with their live
            counterpart (or ``None`` if declared-but-missing).
            Always reported in the plan output, never acted on by
            apply.
        cutover: The ``(live, want)`` update that changes the address the run
            connects through (#1903); it stays in ``updates`` and is set by the
            manager's ``plan`` when ``--connect-address`` is given.
        cutover_family: The address family the cutover changes, ``"ipv4"`` or
            ``"ipv6"`` (#1908); set together with ``cutover``.
        warnings: Plan warnings, for example an interface whose live enabled flag
            cannot be read (#2042).
    """

    adds: list[InterfaceAssignmentConfig] = field(default_factory=list)
    updates: list[tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig]] = field(
        default_factory=list
    )
    deletes: list[LiveInterfaceAssignment] = field(default_factory=list)
    unmanaged: list[LiveInterfaceAssignment] = field(default_factory=list)
    locked: list[tuple[InterfaceAssignmentConfig, LiveInterfaceAssignment | None]] = field(
        default_factory=list
    )

    cutover: tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig] | None = None
    cutover_family: str = "ipv4"
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """Return ``True`` if there are no add/update/delete operations to apply."""
        return not (self.adds or self.updates or self.deletes)

    @override
    def _update_deltas(self, have: Any, want: Any) -> list[Delta]:
        """List the changed fields of an update."""
        return field_deltas(have, want)

    @override
    def _have_name(self, have: Any) -> Any:
        """Name a live assignment by its logical interface."""
        return have.identifier

    @property
    def cutover_note(self) -> str | None:
        """Plan-summary text for the management address cutover, or ``None``."""
        if self.cutover is None:
            return None
        live, want = self.cutover
        if self.cutover_family == "ipv6":
            _, old_address, old_subnet, _ = _project_live_ipv6(live)
            new_address, new_subnet = want.ipv6_address, want.ipv6_subnet
        else:
            _, old_address, old_subnet = _project_live_ipv4(live)
            new_address, new_subnet = want.ipv4_address, want.ipv4_subnet
        return (
            f"{want.name}: {old_address}/{old_subnet} -> "
            f"{new_address}/{new_subnet} last (management address cutover)"
        )


# ---------------------------------------------------------------------------
# Resource-to-domain conversion
# ---------------------------------------------------------------------------


def interface_assignment_configs_from_resources(
    resources: list[ResourceConfig],
) -> list[InterfaceAssignmentConfig]:
    """Convert ``ResourceConfig`` entries to ``InterfaceAssignmentConfig`` instances.

    Non-matching resource types are silently skipped. Validation runs
    here as a defensive second check after the validator; values that
    pass validation may still be re-checked here for type sanity so
    manager code can rely on the typed dataclass invariants.

    Args:
        resources: All provider resources from ConfigManager.

    Returns:
        Validated ``InterfaceAssignmentConfig`` list.

    Raises:
        ValueError: If an entry has a non-dict config, missing
            ``device``, non-bool ``enabled``/``lock``, malformed
            ``ipv4``/``ipv6`` block, or an out-of-range subnet.
    """
    configs: list[InterfaceAssignmentConfig] = []
    for resource in resources:
        if resource.type != "interfaces.assignments":
            continue

        config = resource.config
        if not isinstance(config, dict):
            raise ValueError(f"interface_assignment '{resource.name}' has non-dict config")

        device = config.get("device")
        if not isinstance(device, str) or not device:
            raise ValueError(f"interface_assignment '{resource.name}' missing string 'device'")

        description = config.get("description", "")
        if not isinstance(description, str):
            raise ValueError(f"interface_assignment '{resource.name}' description must be a string")

        enabled_raw = config.get("enabled", True)
        if not isinstance(enabled_raw, bool):
            raise ValueError(f"interface_assignment '{resource.name}' enabled must be a boolean")

        # ``lock`` lives under ``config:`` per ADR-0014 §6 amendment.
        lock_raw = config.get("lock", False)
        if not isinstance(lock_raw, bool):
            raise ValueError(f"interface_assignment '{resource.name}' lock must be a boolean")

        spoof_mac_raw = config.get("spoof_mac")
        if spoof_mac_raw is not None and not isinstance(spoof_mac_raw, str):
            raise ValueError(f"interface_assignment '{resource.name}' spoof_mac must be a string")

        ipv4_type, ipv4_address, ipv4_subnet = _parse_ipv4_block(config.get("ipv4"), resource.name)
        ipv6_type, ipv6_address, ipv6_subnet, ipv6_track = _parse_ipv6_block(
            config.get("ipv6"), resource.name
        )

        configs.append(
            InterfaceAssignmentConfig(
                name=resource.name,
                device=device,
                description=description,
                enabled=enabled_raw,
                lock=lock_raw,
                spoof_mac=spoof_mac_raw,
                ipv4_type=ipv4_type,
                ipv4_address=ipv4_address,
                ipv4_subnet=ipv4_subnet,
                ipv6_type=ipv6_type,
                ipv6_address=ipv6_address,
                ipv6_subnet=ipv6_subnet,
                ipv6_track=ipv6_track,
            )
        )

    return configs


def _parse_ipv4_block(block: Any, name: str) -> tuple[str | None, str | None, int | None]:
    """Parse the ``ipv4`` sub-block of an interface_assignments config.

    Returns:
        ``(type, address, subnet)``. An absent, ``None`` or empty block is
        unmanaged: ``(None, None, None)``. An explicit ``type: none`` stays
        ``"none"`` and clears the stack.

    Raises:
        ValueError: If the block is non-mapping, the type is
            unsupported, required fields are missing for ``static``,
            or extra fields are supplied for ``dhcp``/``none``.
    """
    # YAML "ipv4:" with no value parses as None — accept and normalize.
    if block is None:
        return (None, None, None)
    if not isinstance(block, dict):
        raise ValueError(f"interface_assignment '{name}' ipv4 must be a mapping")
    if not block:
        return (None, None, None)

    ipv4_type = block.get("type", "none")
    if ipv4_type not in _IPV4_TYPES:
        raise ValueError(
            f"interface_assignment '{name}' ipv4.type must be one of: {', '.join(_IPV4_TYPES)}"
        )

    address = block.get("address")
    subnet = block.get("subnet")

    if ipv4_type == "static":
        if not isinstance(address, str) or not address:
            raise ValueError(
                f"interface_assignment '{name}' ipv4.address required when type is 'static'"
            )
        if subnet is None:
            raise ValueError(
                f"interface_assignment '{name}' ipv4.subnet required when type is 'static'"
            )
        try:
            subnet_int = int(subnet)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"interface_assignment '{name}' ipv4.subnet must be an integer 1-32"
            ) from exc
        if not 1 <= subnet_int <= 32:
            raise ValueError(
                f"interface_assignment '{name}' ipv4.subnet {subnet_int} out of range 1-32"
            )
        return ("static", address, subnet_int)

    # dhcp / none — extra fields not allowed.
    if address or subnet is not None:
        raise ValueError(
            f"interface_assignment '{name}' ipv4.address/subnet only valid when type is 'static'"
        )
    return (ipv4_type, None, None)


def _parse_ipv6_block(
    block: Any, name: str
) -> tuple[str | None, str | None, int | None, str | None]:
    """Parse the ``ipv6`` sub-block of an interface_assignments config.

    Returns:
        ``(type, address, subnet, track)``. An absent, ``None`` or empty block
        is unmanaged: ``(None, None, None, None)``. An explicit ``type: none``
        stays ``"none"`` and clears the stack.

    Raises:
        ValueError: If the block is non-mapping, the type is
            unsupported, required fields are missing for ``static``
            or ``track-interface``, or extra fields are supplied for
            ``dhcp``/``none``.
    """
    # YAML "ipv6:" with no value parses as None — accept and normalize.
    if block is None:
        return (None, None, None, None)
    if not isinstance(block, dict):
        raise ValueError(f"interface_assignment '{name}' ipv6 must be a mapping")
    if not block:
        return (None, None, None, None)

    ipv6_type = block.get("type", "none")
    if ipv6_type not in _IPV6_TYPES:
        raise ValueError(
            f"interface_assignment '{name}' ipv6.type must be one of: {', '.join(_IPV6_TYPES)}"
        )

    address = block.get("address")
    subnet = block.get("subnet")
    track = block.get("track")

    if ipv6_type == "static":
        if not isinstance(address, str) or not address:
            raise ValueError(
                f"interface_assignment '{name}' ipv6.address required when type is 'static'"
            )
        if subnet is None:
            raise ValueError(
                f"interface_assignment '{name}' ipv6.subnet required when type is 'static'"
            )
        try:
            subnet_int = int(subnet)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"interface_assignment '{name}' ipv6.subnet must be an integer 1-128"
            ) from exc
        if not 1 <= subnet_int <= 128:
            raise ValueError(
                f"interface_assignment '{name}' ipv6.subnet {subnet_int} out of range 1-128"
            )
        try:
            address = str(ipaddress.IPv6Address(address))
        except ValueError as exc:
            raise ValueError(
                f"interface_assignment '{name}' ipv6.address {address!r} is not an IPv6 address"
            ) from exc
        return ("static", address, subnet_int, None)

    if ipv6_type == "track-interface":
        if not isinstance(track, str) or not track:
            raise ValueError(
                f"interface_assignment '{name}' ipv6.track required when type is 'track-interface'"
            )
        return ("track-interface", None, None, track)

    # dhcp / none — extra fields not allowed.
    if address or subnet is not None or track:
        raise ValueError(
            f"interface_assignment '{name}' ipv6.address/subnet/track only valid for "
            "type 'static' or 'track-interface'"
        )
    return (ipv6_type, None, None, None)


# ---------------------------------------------------------------------------
# Live → typed projector
# ---------------------------------------------------------------------------


# IPv6 mode tokens that may appear in the ``interfacesInfo`` ``ipaddrv6``
# field. Anything not in this map raises ``ValueError`` (loud failure
# per the #720 plan — operator must explicitly add support or
# exclude).
_IPV6_LIVE_MODE_MAP: dict[str, str] = {
    "": "none",
    "dhcp6": "dhcp",
    "track6": "track-interface",
    "track-interface": "track-interface",
}


def _parse_live_to_config(
    live: LiveInterfaceAssignment, *, lock: bool = False, enabled: bool = True
) -> InterfaceAssignmentConfig:
    """Project a ``LiveInterfaceAssignment`` into a typed ``InterfaceAssignmentConfig``.

    Used by ``_needs_update`` so deep equality compares like-shaped
    typed values rather than mixed live-dict vs. typed-config fields.

    Unmapped IPv4/IPv6 modes (PPPoE, L2TP, GIF, GRE, etc.) raise
    ``ValueError`` rather than silently degrading to ``"none"`` —
    operators must explicitly add support or exclude such interfaces
    from IaC management.

    Args:
        live: Live assignment row from ``interfacesInfo``.
        lock: Forwarded onto the projected typed config (the live
            dict carries no lock metadata).
        enabled: Forwarded onto the projected typed config (an override; the
            live row's own flag is on ``live.enabled``).

    Returns:
        Typed ``InterfaceAssignmentConfig`` with the same identity
        (``name == live.identifier``).

    Raises:
        ValueError: If the IPv4 or IPv6 mode strings on the live row
            are not in the supported set.
    """
    ipv4_type, ipv4_address, ipv4_subnet = _project_live_ipv4(live)
    ipv6_type, ipv6_address, ipv6_subnet, ipv6_track = _project_live_ipv6(live)

    spoof_mac = _project_live_spoof_mac(live)

    return InterfaceAssignmentConfig(
        name=live.identifier,
        device=live.device,
        description=live.description,
        enabled=enabled,
        lock=lock,
        spoof_mac=spoof_mac,
        ipv4_type=ipv4_type,
        ipv4_address=ipv4_address,
        ipv4_subnet=ipv4_subnet,
        ipv6_type=ipv6_type,
        ipv6_address=ipv6_address,
        ipv6_subnet=ipv6_subnet,
        ipv6_track=ipv6_track,
    )


def _project_live_ipv4(
    live: LiveInterfaceAssignment,
) -> tuple[str, str | None, int | None]:
    """Project the ``ipv4`` raw dict on a live row to typed (type, address, subnet)."""
    raw = live.ipv4 or {}
    # Mode tokens we accept on read. Anything else surfaces as a loud
    # ValueError (PPPoE, L2TP, GIF, GRE, ...). The historical
    # ``interfacesInfo`` payload uses ``ipaddr`` to carry either a
    # mode keyword (``"dhcp"``) or an actual IP string for static.
    mode_raw = raw.get("ipaddr", "")
    if not isinstance(mode_raw, str):
        mode_raw = ""

    if mode_raw == "":
        return ("none", None, None)
    if mode_raw == "dhcp":
        return ("dhcp", None, None)

    # Anything that looks like a mode keyword we don't support must
    # surface as a loud ValueError before we try to interpret it as
    # an IP address. PPPoE / L2TP / GIF / GRE / etc. land here.
    if _looks_like_mode_keyword(mode_raw):
        raise ValueError(
            f"interface_assignment '{live.identifier}' has unsupported IPv4 mode "
            f"{mode_raw!r}; add explicit support or exclude this interface from IaC"
        )

    # Treat as static — ``ipaddr`` carries the address; ``subnet`` is
    # a separate field on the live dict (controllers normalize it to
    # a string).
    address = mode_raw
    subnet_raw: Any = raw.get("subnet")
    if subnet_raw is None or subnet_raw == "":
        # The address was supplied without a subnet — refuse to guess.
        raise ValueError(
            f"interface_assignment '{live.identifier}' has IPv4 address "
            f"'{address}' but no subnet on the live row; cannot project to typed config"
        )
    try:
        subnet_int = int(subnet_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"interface_assignment '{live.identifier}' live ipv4 subnet "
            f"{subnet_raw!r} is not an integer"
        ) from exc

    return ("static", address, subnet_int)


def _project_live_ipv6(
    live: LiveInterfaceAssignment,
) -> tuple[str, str | None, int | None, str | None]:
    """Project the ``ipv6`` raw dict on a live row to typed (type, address, subnet, track)."""
    raw = live.ipv6 or {}
    mode_raw = raw.get("ipaddrv6", "")
    if not isinstance(mode_raw, str):
        mode_raw = ""

    # Direct mode-keyword mapping first (none / dhcp / track-interface).
    mapped = _IPV6_LIVE_MODE_MAP.get(mode_raw)
    if mapped == "none":
        return ("none", None, None, None)
    if mapped == "dhcp":
        return ("dhcp", None, None, None)
    if mapped == "track-interface":
        track = raw.get("track6-interface")
        if not isinstance(track, str) or not track:
            raise ValueError(
                f"interface_assignment '{live.identifier}' has IPv6 mode "
                "'track-interface' but no track6-interface on the live row"
            )
        return ("track-interface", None, None, track)

    # Anything else either is a static address or an unmapped mode
    # keyword. We treat IPv6-shaped values as static and raise on
    # anything else.
    if _looks_like_mode_keyword(mode_raw):
        raise ValueError(
            f"interface_assignment '{live.identifier}' has unsupported IPv6 mode "
            f"{mode_raw!r}; add explicit support or exclude this interface from IaC"
        )

    address = mode_raw
    with contextlib.suppress(ValueError):  # unparsable stays raw; it never matches
        address = str(ipaddress.IPv6Address(mode_raw))
    subnet_raw: Any = raw.get("subnetv6")
    if subnet_raw is None or subnet_raw == "":
        raise ValueError(
            f"interface_assignment '{live.identifier}' has IPv6 address "
            f"'{address}' but no subnetv6 on the live row; cannot project to typed config"
        )
    try:
        subnet_int = int(subnet_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"interface_assignment '{live.identifier}' live ipv6 subnet "
            f"{subnet_raw!r} is not an integer"
        ) from exc
    return ("static", address, subnet_int, None)


def _project_live_spoof_mac(live: LiveInterfaceAssignment) -> str | None:
    """Return the spoof MAC if the live row carries one in the ipv4/ipv6 raw dict.

    The ``interfacesInfo`` payload doesn't surface ``spoofmac`` directly;
    operators set it in the GUI and the value lives in
    ``<interfaces>`` XML. For projection purposes we treat absence as
    ``None`` and rely on the controller's ``getItem`` for full
    parity when it's needed.
    """
    raw_v4 = live.ipv4 or {}
    spoof = raw_v4.get("spoofmac")
    if isinstance(spoof, str) and spoof:
        return spoof
    raw_v6 = live.ipv6 or {}
    spoof = raw_v6.get("spoofmac")
    if isinstance(spoof, str) and spoof:
        return spoof
    return None


# Mode keywords we deliberately refuse to silently accept. Anything in
# the live ``ipaddr``/``ipaddrv6`` field that matches this regex but
# isn't in the explicit handled set above raises ``ValueError``. The
# pattern intentionally accepts only the legacy mode keywords (no
# digits, no IP-shaped strings).
_MODE_KEYWORD_RE = re.compile(r"^[a-z][a-z0-9_-]+$")


def _looks_like_mode_keyword(value: str) -> bool:
    """Return ``True`` if the value looks like a mode keyword (vs. an IP address).

    Used by the IPv4/IPv6 projectors to decide whether an unrecognized
    value is an IP we should treat as static, or an unsupported mode
    we should raise on. IPv4/IPv6 addresses contain dots or colons,
    so a lowercase token without those is taken as a mode keyword.
    """
    if "." in value or ":" in value:
        return False
    return bool(_MODE_KEYWORD_RE.match(value))


# ---------------------------------------------------------------------------
# Diff engine
# ---------------------------------------------------------------------------


def field_deltas(have: LiveInterfaceAssignment, want: InterfaceAssignmentConfig) -> list[Delta]:
    """List the fields where a live assignment differs enough from desired to setItem.

    Compares typed-vs-typed values on the fields the controller can write.
    Device, description and the enabled flag are compared; an unknown live enabled
    flag (``have.enabled is None``) is not compared (#2042). ``spoof_mac`` is compared only
    when the config sets it, and a stack only when the config manages it
    (``ipv4_type``/``ipv6_type`` is not ``None``): an unmanaged stack keeps
    whatever the box has, so its live mode is never projected and cannot raise.

    Args:
        have: Live assignment from ``interfacesInfo``.
        want: Desired-state config from YAML.

    Returns:
        One delta per controller-writable field the config manages that differs.

    Raises:
        ValueError: If a managed stack's live mode is unmapped (operator must
            add support explicitly).
    """
    deltas: list[Delta] = []
    compare(deltas, "device", have.device, want.device)
    compare(deltas, "description", have.description, want.description)

    if have.enabled is not None:
        compare(deltas, "enabled", have.enabled, want.enabled)

    if want.spoof_mac is not None:
        compare(deltas, "spoof_mac", _project_live_spoof_mac(have), want.spoof_mac)

    # An unmapped live mode raises only when nothing earlier differed, as before: a plan
    # that already has a change to make never needed the projection.
    if want.ipv4_type is not None:
        try:
            v4 = _project_live_ipv4(have)
        except ValueError:
            if not deltas:
                raise
            deltas.append(make_delta("ipv4_type", None, None))
        else:
            wanted4 = (want.ipv4_type, want.ipv4_address, want.ipv4_subnet)
            for name, old, new in zip(
                ("ipv4_type", "ipv4_address", "ipv4_subnet"), v4, wanted4, strict=True
            ):
                compare(deltas, name, old, new)

    if want.ipv6_type is not None:
        try:
            v6 = _project_live_ipv6(have)
        except ValueError:
            if not deltas:
                raise
            deltas.append(make_delta("ipv6_type", None, None))
        else:
            wanted6 = (want.ipv6_type, want.ipv6_address, want.ipv6_subnet, want.ipv6_track)
            for name, old, new in zip(
                ("ipv6_type", "ipv6_address", "ipv6_subnet", "ipv6_track"),
                v6,
                wanted6,
                strict=True,
            ):
                compare(deltas, name, old, new)

    return deltas


def _needs_update(have: LiveInterfaceAssignment, want: InterfaceAssignmentConfig) -> bool:
    """Return ``True`` if a live assignment differs enough from desired to setItem."""
    return bool(field_deltas(have, want))


def _address_only_family(
    live: LiveInterfaceAssignment, want: InterfaceAssignmentConfig
) -> Literal["ipv4", "ipv6"] | None:
    """Return the family whose static address is the only thing the update changes."""
    if live.device != want.device or live.description != want.description:
        return None
    if live.enabled is not None and live.enabled != want.enabled:
        return None
    if want.spoof_mac is not None and _project_live_spoof_mac(live) != want.spoof_mac:
        return None
    changed: list[Literal["ipv4", "ipv6"]] = []
    if want.ipv4_type is not None:
        v4 = _project_live_ipv4(live)
        if v4 != (want.ipv4_type, want.ipv4_address, want.ipv4_subnet):
            if v4[0] != "static" or want.ipv4_type != "static":
                return None
            changed.append("ipv4")
    if want.ipv6_type is not None:
        v6 = _project_live_ipv6(live)
        if v6 != (want.ipv6_type, want.ipv6_address, want.ipv6_subnet, want.ipv6_track):
            if v6[0] != "static" or want.ipv6_type != "static":
                return None
            changed.append("ipv6")
    return changed[0] if len(changed) == 1 else None


def is_address_only_change(live: LiveInterfaceAssignment, want: InterfaceAssignmentConfig) -> bool:
    """Return ``True`` if the update changes one static IP address or prefix only.

    Such an update goes through the controller's ``setAddress``, which works on
    ``lan`` and ``wan`` too and leaves every other field alone.

    Args:
        live: Live assignment.
        want: Desired-state config.

    Returns:
        ``True`` when device, description, the enabled flag and a set spoof MAC match, every
        managed stack but one matches, and that one is static on both sides with
        a different address or prefix (IPv4 or IPv6).

    Raises:
        ValueError: If a live stack the comparison reads has an unmapped mode.
    """
    return _address_only_family(live, want) is not None


def _same_ip(left: str | None, right: str | None) -> bool:
    """Compare two IP address strings after normalisation; unparsable never match."""
    if not left or not right:
        return False
    try:
        return ipaddress.ip_address(left) == ipaddress.ip_address(right)
    except ValueError:
        return False


def _carries_and_changes(
    live: LiveInterfaceAssignment,
    want: InterfaceAssignmentConfig,
    connect_addresses: set[str],
    family: Literal["ipv4", "ipv6"],
) -> bool:
    """Return ``True`` if the family's live static address is a connect address that changes."""
    if family == "ipv4":
        if want.ipv4_type is None:
            return False
        v4 = _project_live_ipv4(live)
        return (
            v4[0] == "static"
            and any(_same_ip(v4[1], a) for a in connect_addresses)
            and v4 != (want.ipv4_type, want.ipv4_address, want.ipv4_subnet)
        )
    if want.ipv6_type is None:
        return False
    v6 = _project_live_ipv6(live)
    return (
        v6[0] == "static"
        and any(_same_ip(v6[1], a) for a in connect_addresses)
        and v6 != (want.ipv6_type, want.ipv6_address, want.ipv6_subnet, want.ipv6_track)
    )


def management_family(
    live: LiveInterfaceAssignment,
    want: InterfaceAssignmentConfig,
    connect_addresses: set[str],
) -> Literal["ipv4", "ipv6"] | None:
    """Return the address family whose connect address the update changes.

    Args:
        live: Live assignment.
        want: Desired-state config.
        connect_addresses: Addresses this run reaches the firewall at.

    Returns:
        ``"ipv4"`` or ``"ipv6"`` for the stack whose live static address is a
        connect address and whose desired value differs, or ``None``. IPv4 wins
        when both qualify; ``management_update`` rejects that case.
    """
    if _carries_and_changes(live, want, connect_addresses, "ipv4"):
        return "ipv4"
    if _carries_and_changes(live, want, connect_addresses, "ipv6"):
        return "ipv6"
    return None


def management_update(
    diff: Diff, connect_addresses: set[str]
) -> tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig] | None:
    """Find the update that changes the address the run connects through.

    Args:
        diff: Diff from ``compute_diff``.
        connect_addresses: Addresses this run reaches the firewall at.

    Returns:
        The ``(live, want)`` pair whose live static IPv4 or IPv6 address is a
        connect address and whose desired value differs from it, or ``None``.

    Raises:
        ValueError: If that update is not a static-to-static change of one
            family, or both stacks of one interface carry a connect address and
            both change.
    """
    for live, want in diff.updates:
        v4 = _carries_and_changes(live, want, connect_addresses, "ipv4")
        v6 = _carries_and_changes(live, want, connect_addresses, "ipv6")
        if v4 and v6:
            raise ValueError(
                f"interface_assignment '{want.name}' carries the connect address on both "
                "IPv4 and IPv6 and both change; change one management address per run"
            )
        if v4:
            if want.ipv4_type != "static":
                raise ValueError(
                    f"interface_assignment '{want.name}' carries the connect address; "
                    "only a static-to-static IPv4 management address change is supported"
                )
            return (live, want)
        if v6:
            if want.ipv6_type != "static":
                raise ValueError(
                    f"interface_assignment '{want.name}' carries the connect address; "
                    "only a static-to-static IPv6 management address change is supported"
                )
            return (live, want)
    return None


def compute_diff(
    desired: list[InterfaceAssignmentConfig],
    current: list[LiveInterfaceAssignment],
    *,
    add_only: bool = False,
    managed_keys: set[str] | None = None,
    protected_keys: frozenset[str] = PROTECTED_IDENTIFIERS,
) -> Diff:
    """Compare desired YAML state to live state, keyed by logical name.

    Args:
        desired: Assignments the operator wants to exist.
        current: Assignments the OPNsense box currently has.
        add_only: If ``True``, never emit deletes for live resources
            that don't appear in ``desired``. Adds and updates still
            happen normally. Useful for partial migrations.
        managed_keys: When given, only live assignments whose identifier is in this
            set may be deleted; others missing from ``desired`` go to
            ``Diff.unmanaged`` (ADR-0018). ``None`` keeps the legacy full reconcile.
        protected_keys: Identifiers never deleted in restricted mode (``managed_keys``
            given): they go to ``Diff.unmanaged`` with a warning, because removing
            the assignment the API is reached through would lock the operator out.

    Returns:
        ``Diff`` describing what apply would do. Locked YAML entries
        (``lock: true``) are recorded in ``Diff.locked`` and never
        appear in ``adds``/``updates``/``deletes``.
    """
    desired_by_key: dict[str, InterfaceAssignmentConfig] = {v.diff_key: v for v in desired}
    current_by_key: dict[str, LiveInterfaceAssignment] = {v.diff_key: v for v in current}
    locked_keys: set[str] = {v.diff_key for v in desired if v.lock}

    adds: list[InterfaceAssignmentConfig] = []
    updates: list[tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig]] = []
    deletes: list[LiveInterfaceAssignment] = []
    unmanaged: list[LiveInterfaceAssignment] = []
    locked: list[tuple[InterfaceAssignmentConfig, LiveInterfaceAssignment | None]] = []
    warnings: list[str] = []

    for key, want in desired_by_key.items():
        have = current_by_key.get(key)
        if want.lock:
            locked.append((want, have))
            continue
        if have is None:
            adds.append(want)
            continue
        if have.enabled is None:
            warnings.append(
                f"interface_assignment '{key}': the enabled flag is not readable from the "
                f"firewall, so 'enabled: {str(want.enabled).lower()}' is not compared; "
                "check it in the web interface."
            )
        if _needs_update(have, want):
            updates.append((have, want))

    if not add_only:
        for key, have in current_by_key.items():
            if key in locked_keys:
                continue
            if key in desired_by_key:
                continue
            if managed_keys is not None:
                if key not in managed_keys:
                    unmanaged.append(have)
                    continue
                if key in protected_keys:
                    logger.warning(
                        "interface_assignments: not deleting '%s'; it is protected because the "
                        "API may be reached through it. Keep it in YAML with lock: true.",
                        key,
                    )
                    unmanaged.append(have)
                    continue
            deletes.append(have)

    return Diff(
        adds=adds,
        updates=updates,
        deletes=deletes,
        locked=locked,
        unmanaged=unmanaged,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Lockout-prevention
# ---------------------------------------------------------------------------


def find_lockout_conflicts(diff: Diff, current: list[LiveInterfaceAssignment]) -> list[str]:
    """Return human-readable messages for any apply-time lockout risks.

    Refuses to apply if a planned ``add`` targets a ``device`` that is
    already bound to another logical interface. For ``setItem``
    (updates), only flags when the device is changing AND the new
    device is bound to a *different* interface than the one being
    updated.

    Args:
        diff: Pending diff from ``compute_diff``.
        current: Current live state (used to look up device bindings).

    Returns:
        List of human-readable conflict messages; empty when no
        conflicts.
    """
    msgs: list[str] = []
    by_device: dict[str, str] = {entry.device: entry.identifier for entry in current}

    for want in diff.adds:
        existing_holder = by_device.get(want.device)
        if existing_holder is not None:
            msgs.append(
                f"add {want.name!r}: device '{want.device}' is already bound to "
                f"'{existing_holder}'. Refusing to apply."
            )

    for live, want in diff.updates:
        if live.device == want.device:
            continue  # device isn't changing
        existing_holder = by_device.get(want.device)
        if existing_holder is not None and existing_holder != want.name:
            msgs.append(
                f"update {want.name!r}: new device '{want.device}' is already bound "
                f"to '{existing_holder}'. Refusing to apply."
            )

    return msgs


def find_disable_lockouts(diff: Diff, connect_addresses: set[str]) -> list[str]:
    """Return messages for updates that disable the interface the run connects through.

    Disabling an interface takes its address down, so an interface whose live static
    address is one this run reaches the firewall at must not be disabled (#2042).

    Args:
        diff: Pending diff from ``compute_diff``.
        connect_addresses: Addresses this run reaches the firewall at.

    Returns:
        One message per update that disables such an interface; empty otherwise.

    Raises:
        ValueError: If a live stack the check reads has an unmapped mode.
    """
    msgs: list[str] = []
    for live, want in diff.updates:
        if want.enabled or live.enabled is False:
            continue
        v4 = _project_live_ipv4(live)
        v6 = _project_live_ipv6(live)
        carried = [
            address
            for kind, address in ((v4[0], v4[1]), (v6[0], v6[1]))
            if kind == "static" and any(_same_ip(address, a) for a in connect_addresses)
        ]
        if carried:
            msgs.append(
                f"update {want.name!r}: 'enabled: false' would disable the interface that "
                f"carries the address this run connects through ({carried[0]}). Refusing to apply."
            )
    return msgs


def _configured_static(
    live: LiveInterfaceAssignment, family: Literal["ipv4", "ipv6"]
) -> str | None:
    """Return the family's configured static address, or ``None`` (read without projection)."""
    value = (live.ipv4 if family == "ipv4" else live.ipv6).get(
        "ipaddr" if family == "ipv4" else "ipaddrv6"
    )
    if not isinstance(value, str):
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def _configured_mode(live: LiveInterfaceAssignment, family: Literal["ipv4", "ipv6"]) -> str:
    """Return the family's configured mode token, ``"other"`` when it is not modelled."""
    if family == "ipv4":
        value = live.ipv4.get("ipaddr", "")
        if value in ("", None):
            return "none"
        if value == "dhcp":
            return "dhcp"
        return "static" if _configured_static(live, "ipv4") else "other"
    value = live.ipv6.get("ipaddrv6", "")
    if value in ("", None):
        return "none"
    if isinstance(value, str) and value in _IPV6_LIVE_MODE_MAP:
        return _IPV6_LIVE_MODE_MAP[value]
    return "static" if _configured_static(live, "ipv6") else "other"


def find_connection_lockouts(diff: Diff, connect_addresses: set[str]) -> list[str]:
    """Return messages for updates that move or re-mode the interface the run connects through.

    An interface carries a connect address when it is the configured static address of
    either family, or any runtime address of the row (a DHCP lease, a CARP VIP). Moving
    such an interface to another device, or changing the mode of a runtime address to
    something that does not keep it, cuts the connection with no way back from this run.
    An address-only change of a static address is the management cutover and is not
    reported here. A connect address on no interface (NAT, tunnel, unresolved host) never
    matches, so the run goes on.

    Args:
        diff: Pending diff from ``compute_diff``.
        connect_addresses: Addresses this run reaches the firewall at.

    Returns:
        One message per update that would cut the connection; empty otherwise.
    """
    hint = (
        "Connect through another interface: set api_url to an address there, or pass "
        "--connect-address <provider-id>=<that address>. Refusing to apply."
    )
    msgs: list[str] = []
    for live, want in diff.updates:
        carried: list[tuple[Literal["ipv4", "ipv6"], str, bool]] = []
        static_by_family = {f: _configured_static(live, f) for f in ("ipv4", "ipv6")}
        for address in (*(a for a in static_by_family.values() if a), *live.runtime_addresses):
            if not any(_same_ip(address, c) for c in connect_addresses):
                continue
            family: Literal["ipv4", "ipv6"] = (
                "ipv4" if ipaddress.ip_address(address).version == 4 else "ipv6"
            )
            carried.append((family, address, _same_ip(static_by_family[family], address) is False))
        if not carried:
            continue
        address = carried[0][1]
        if live.device != want.device:
            msgs.append(
                f"update {want.name!r}: changing the device from '{live.device}' to "
                f"'{want.device}' would cut the interface that carries the address this "
                f"run connects through ({address}). {hint}"
            )
            continue
        changed = {d.field for d in field_deltas(live, want)}
        for family, matched, runtime in carried:
            if not runtime:
                continue
            if family == "ipv4":
                names = {"ipv4_type"}
                new_type, new_address = want.ipv4_type, want.ipv4_address
            else:
                names = {"ipv6_type", "ipv6_track"}
                new_type, new_address = want.ipv6_type, want.ipv6_address
            if not names & changed:
                continue
            if new_type == "static" and _same_ip(new_address, matched):
                continue
            msgs.append(
                f"update {want.name!r}: changing the {family} mode from "
                f"'{_configured_mode(live, family)}' to '{new_type}' would drop the address "
                f"this run connects through ({matched}). {hint}"
            )
            break
    return msgs


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class InterfaceAssignmentService(BaseService):
    """Full-CRUD service for OPNsense interface assignments via direct API.

    The service is environment-agnostic: it operates on the live
    OPNsense box bound to the ``OPNsenseClient`` it was constructed
    with. The PHP controller installed by
    ``providers.opnsense.extensions.interface_assignments.installer``
    must already be present on the box; the manager (one layer up)
    handles ``ensure_installed()`` before the first service call.

    Method names follow ``VlanService`` for cross-component
    consistency. There is no ``reconfigure`` method — each
    ``addItem``/``setItem``/``delItem`` triggers ``interface
    reconfigure all`` server-side via configd.
    """

    # ------------------------------------------------------------------
    # Read paths
    # ------------------------------------------------------------------

    # NOTE: ``list`` and ``search`` are defined at the *end* of the class
    # body to avoid shadowing the ``list`` builtin in subsequent type
    # annotations (mypy resolves ``list[...]`` referenced after a
    # ``def list()`` to the method itself with PEP 563 deferred
    # evaluation, breaking type-check). Those methods live below
    # ``export_to_yaml`` for that reason.

    def get(self, identifier: str) -> dict[str, Any]:
        """Fetch a single assignment via the controller's ``getItem`` endpoint.

        Args:
            identifier: Logical interface name (e.g., ``"opt3"``).

        Returns:
            Raw response dict from the controller.
        """
        return self.client.request(
            endpoints.ASSIGN_SETTINGS.read.method,
            endpoints.ASSIGN_SETTINGS.read.path(uuid=identifier),
        )

    # ------------------------------------------------------------------
    # Write paths
    # ------------------------------------------------------------------

    def add(self, config: InterfaceAssignmentConfig) -> dict[str, Any]:
        """Create a new interface assignment via the controller's ``addItem`` endpoint.

        Args:
            config: Desired-state configuration.

        Returns:
            API response dict (typically
            ``{"result": "saved", "ifname": "opt5"}``).
        """
        return self.client.request(
            endpoints.ASSIGN_SETTINGS.add.method,
            endpoints.ASSIGN_SETTINGS.add.path(),
            data=config.to_payload(),
        )

    def update(self, identifier: str, config: InterfaceAssignmentConfig) -> dict[str, Any]:
        """Update an existing assignment via the controller's ``setItem`` endpoint.

        Args:
            identifier: Logical interface name (e.g., ``"opt3"``).
            config: New desired-state configuration.

        Returns:
            API response dict.
        """
        return self.client.request(
            endpoints.ASSIGN_SETTINGS.update.method,
            endpoints.ASSIGN_SETTINGS.update.path(uuid=identifier),
            data=config.to_payload(for_update=True),
        )

    def set_address(
        self, identifier: str, address: str, subnet: int, *, detach: bool = False
    ) -> dict[str, Any]:
        """Change only the static IPv4 or IPv6 address of an interface via ``setAddress``.

        The family follows the address; the controller writes ``ipaddr``/``subnet``
        or ``ipaddrv6``/``subnetv6`` and nothing else.

        Args:
            identifier: Logical interface name (``lan``, ``wan`` or ``optN``).
            address: New IPv4 or IPv6 address.
            subnet: New prefix length.
            detach: ``True`` to reconfigure in the background so the reply goes
                out before the address moves (the management cutover).

        Returns:
            API response dict.
        """
        ep = endpoints.ASSIGN_SET_ADDRESS
        assign: dict[str, Any]
        if ipaddress.ip_address(address).version == 6:
            assign = {"ipv6Address": address, "ipv6Subnet": subnet, "detach": detach}
        else:
            assign = {"ipv4Address": address, "ipv4Subnet": subnet, "detach": detach}
        return self.client.request(ep.method, ep.path(uuid=identifier), data={"assign": assign})

    def delete(self, identifier: str) -> dict[str, Any]:
        """Delete an assignment via the controller's ``delItem`` endpoint.

        Args:
            identifier: Logical interface name (e.g., ``"opt3"``).

        Returns:
            API response dict.
        """
        return self.client.request(
            endpoints.ASSIGN_SETTINGS.delete.method,
            endpoints.ASSIGN_SETTINGS.delete.path(uuid=identifier),
        )

    # ------------------------------------------------------------------
    # Diff + apply orchestration
    # ------------------------------------------------------------------

    def compute_diff(
        self,
        desired: list[InterfaceAssignmentConfig],
        live: list[LiveInterfaceAssignment],
        *,
        add_only: bool = False,
        managed_keys: set[str] | None = None,
        protected_keys: frozenset[str] = PROTECTED_IDENTIFIERS,
    ) -> Diff:
        """Compute the add/update/delete diff between desired and live state.

        Thin wrapper over the module-level ``compute_diff`` for
        callers that prefer the service-method form.
        """
        return compute_diff(
            desired,
            live,
            add_only=add_only,
            managed_keys=managed_keys,
            protected_keys=protected_keys,
        )

    def apply_diff(
        self,
        diff: Diff,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> ApplyDiffResult:
        """Dispatch the operations described by ``diff`` to the controller.

        Each ``add``/``update``/``delete`` call triggers ``interface
        reconfigure all`` server-side via configd; there is **no
        end-of-batch reconfigure step**. An address-only update goes through
        ``setAddress`` (a fourth write action), everything else through ``setItem``.

        Per ADR-0014 §6 (option-c rollback semantics), the first
        controller failure (HTTP 400 with ``"result": "failed"``)
        stops further ops and returns the partial-success counts in
        the ``ApplyDiffResult``. Operators get a coherent failure
        mode and an explicit list of what succeeded so manual
        continuation is possible.

        After the updates, each update that switched a stack of an enabled interface
        to a static address is checked against the live row (#2154): the row must
        hold the declared address within a short wait, or the apply fails. A row
        that reports no runtime addresses is not checked, and neither is an update
        for which the controller returned a warning.

        Args:
            diff: Pending diff from ``compute_diff``.
            sleep: Sleep function of the verification wait; a test seam.
            monotonic: Clock of the verification wait; a test seam.

        Returns:
            ``ApplyDiffResult`` with per-operation counts plus a
            ``failure_message`` populated when partial application
            occurred.
        """
        result = ApplyDiffResult()
        to_verify: list[tuple[str, str]] = []

        for cfg in diff.adds:
            response = self.add(cfg)
            if not _is_success(response):
                result.failure_message = _describe_failure(response, f"add {cfg.name}")
                return result
            result.created += 1

        for live, want in diff.updates:
            family = _address_only_family(live, want)
            if family == "ipv4" and want.ipv4_address is not None and want.ipv4_subnet is not None:
                response = self.set_address(live.identifier, want.ipv4_address, want.ipv4_subnet)
                label = f"setAddress {want.name}"
            elif (
                family == "ipv6" and want.ipv6_address is not None and want.ipv6_subnet is not None
            ):
                response = self.set_address(live.identifier, want.ipv6_address, want.ipv6_subnet)
                label = f"setAddress {want.name}"
            else:
                response = self.update(live.identifier, want)
                label = f"setItem {want.name}"
            if not _is_success(response):
                result.failure_message = _describe_failure(response, label)
                return result
            result.updated += 1
            warning = response.get("warning") if isinstance(response, dict) else None
            if isinstance(warning, str) and warning:
                result.warnings.append(f"{want.name}: {warning}")
            else:
                to_verify.extend(_static_switches(live, want))

        if to_verify:
            problem = self._verify_static_addresses(to_verify, sleep, monotonic)
            if problem is not None:
                result.failure_message = problem
                return result

        for live in diff.deletes:
            response = self.delete(live.identifier)
            if not _is_success(response):
                result.failure_message = _describe_failure(response, f"delItem {live.identifier}")
                return result
            result.deleted += 1

        return result

    def _verify_static_addresses(
        self,
        pending: list[tuple[str, str]],
        sleep: Callable[[float], None],
        monotonic: Callable[[], float],
    ) -> str | None:
        """Wait until every ``(name, address)`` shows on its live row (#2154).

        Returns:
            ``None`` when all rows hold their address or report no runtime addresses;
            otherwise an error naming the interface, the declared address and the
            addresses the row holds.
        """
        last_unmet: list[tuple[str, str, tuple[str, ...]]] = []

        def all_present() -> bool:
            rows = {row.identifier: row for row in self.list()}
            unmet: list[tuple[str, str, tuple[str, ...]]] = []
            for name, address in pending:
                row = rows.get(name)
                addresses = row.runtime_addresses if row is not None else ()
                # No addresses at all means the box does not report them: unknown.
                if addresses and not any(_same_ip(address, a) for a in addresses):
                    unmet.append((name, address, addresses))
            last_unmet[:] = unmet
            return not unmet

        if poll_until(
            all_present,
            timeout=_STATIC_VERIFY_TIMEOUT_S,
            interval=_STATIC_VERIFY_POLL_S,
            retry_on=(APIError, OSError),
            label="interface_assignments",
            sleep=sleep,
            monotonic=monotonic,
        ):
            return None
        if not last_unmet:
            return "interface address check failed: the live interfaces could not be read"
        return "; ".join(
            f"interface '{name}' does not hold the declared static address {address} "
            f"after {_STATIC_VERIFY_TIMEOUT_S:.0f} s; it holds {', '.join(held)}"
            for name, address, held in last_unmet
        )

    # ------------------------------------------------------------------
    # Migration / export
    # ------------------------------------------------------------------

    def export_to_yaml(self) -> str:
        """Export the current interface assignments to InfraFoundry YAML.

        Each row's ``identifier`` becomes both ``name`` (operator-facing)
        and the future-state binding key. ``ipv4``/``ipv6`` are emitted as typed
        blocks projected from the row's ``config`` node. A stack that projects
        to ``none``, or whose mode is unsupported, is left out: an absent block
        means unmanaged, so an apply keeps the live value.

        Output is the nested ``opnsense:`` schema defined by ADR-0016
        (#793 Phase 4); assignments land at
        ``opnsense.interfaces.assignments`` as a YAML sequence.

        Returns:
            YAML string with the nested ``opnsense:`` namespace and an
            ``interfaces.assignments`` list leaf, suitable for placement
            under ``envs/<env>/resources/``.
        """
        live = self.list()
        entries = [
            {
                "name": entry.identifier,
                "config": {
                    "device": entry.device,
                    "description": entry.description,
                    "enabled": entry.enabled is not False,
                    **_export_stack_blocks(entry),
                },
            }
            for entry in live
        ]
        return emit_nested_list_yaml("interfaces.assignments", entries)

    # ------------------------------------------------------------------
    # Read paths (``list`` is defined LAST so it doesn't shadow the
    # builtin in earlier annotations; ``search`` aliases it but must
    # also precede the ``def list()`` so its ``list[...]`` annotation
    # binds to the builtin too)
    # ------------------------------------------------------------------

    def _config_assignments(self) -> list[LiveInterfaceAssignment]:
        """Read assignments from the controller's config-backed ``searchItem``.

        Returns:
            Assignments named ``lan``/``wan``/``optN``. Empty when the controller
            is absent (an ``APIError``) or the reply has no ``rows`` list.
        """
        ep = endpoints.ASSIGN_SETTINGS.search
        response: Any
        try:
            response = self.client.request(ep.method, ep.path())
        except APIError as exc:
            logger.warning(
                "Could not read interface assignments from the controller (%s); an "
                "assignment whose device is absent stays invisible until the first "
                "assignment write installs it",
                exc,
            )
            return []
        if not isinstance(response, dict):
            return []
        raw_rows = response.get("rows")
        if not isinstance(raw_rows, list):
            return []
        return [
            _search_row_to_live_assignment(row)
            for row in raw_rows
            if isinstance(row, dict) and _ASSIGNABLE_NAME_RE.match(str(row.get("name", "")))
        ]

    def search(self) -> list[LiveInterfaceAssignment]:
        """Alias for ``list()`` — VLAN-style call name for cross-service parity."""
        return self.list()

    def list(self) -> list[LiveInterfaceAssignment]:
        """Return all interface assignments currently configured on the box.

        Skips rows with an empty ``identifier`` — those are physical
        NICs that are not assigned to any logical interface.

        Assignments whose device does not exist are missing from
        ``interfacesInfo``; they are appended from the controller's
        ``searchItem`` (#1499).

        Returns:
            ``LiveInterfaceAssignment`` entries normalized from the
            ``interfacesInfo`` API, plus config-only assignments.
        """
        response = self.client.request(
            endpoints.INTERFACES_INFO.method, endpoints.INTERFACES_INFO.path()
        )

        rows: list[dict[str, Any]] = []
        if isinstance(response, dict):
            raw_rows = response.get("rows")
            if isinstance(raw_rows, list):
                rows = [r for r in raw_rows if isinstance(r, dict)]

        live = [_row_to_live_assignment(row) for row in rows if row.get("identifier")]
        seen = {entry.identifier for entry in live}
        live.extend(entry for entry in self._config_assignments() if entry.identifier not in seen)
        return live


# ---------------------------------------------------------------------------
# ApplyDiffResult
# ---------------------------------------------------------------------------


@dataclass
class ApplyDiffResult:
    """Counts + optional failure message returned by ``apply_diff``.

    Attributes:
        created: Number of ``addItem`` calls that succeeded.
        updated: Number of ``setItem`` calls that succeeded.
        deleted: Number of ``delItem`` calls that succeeded.
        failure_message: Human-readable description of the first
            failure encountered (option-c rollback). ``None`` when
            apply completed without errors.
        warnings: Warnings the controller returned (for example an older
            firmware that cannot reset the interface before a mode change).
    """

    created: int = 0
    updated: int = 0
    deleted: int = 0
    failure_message: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        """Return ``True`` if every planned operation completed without failure."""
        return self.failure_message is None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _export_stack_blocks(live: LiveInterfaceAssignment) -> dict[str, Any]:
    """Build the typed ``ipv4``/``ipv6`` YAML blocks for one live assignment.

    A stack that projects to ``none`` or raises ``ValueError`` (unsupported
    mode) is omitted, which the parser reads as unmanaged.
    """
    blocks: dict[str, Any] = {}
    try:
        v4_type, v4_addr, v4_subnet = _project_live_ipv4(live)
    except ValueError as exc:
        logger.info("Leaving ipv4 out of the export of '%s': %s", live.identifier, exc)
    else:
        if v4_type == "static":
            blocks["ipv4"] = {"type": "static", "address": v4_addr, "subnet": v4_subnet}
        elif v4_type == "dhcp":
            blocks["ipv4"] = {"type": "dhcp"}
    try:
        v6_type, v6_addr, v6_subnet, v6_track = _project_live_ipv6(live)
    except ValueError as exc:
        logger.info("Leaving ipv6 out of the export of '%s': %s", live.identifier, exc)
    else:
        if v6_type == "static":
            blocks["ipv6"] = {"type": "static", "address": v6_addr, "subnet": v6_subnet}
        elif v6_type == "dhcp":
            blocks["ipv6"] = {"type": "dhcp"}
        elif v6_type == "track-interface":
            blocks["ipv6"] = {"type": "track-interface", "track": v6_track}
    return blocks


#: ``config.xml`` keys of an ``interfacesInfo`` row's ``config`` node that describe
#: each address stack.
_IPV4_CONFIG_KEYS: tuple[str, ...] = ("ipaddr", "subnet", "spoofmac")
_IPV6_CONFIG_KEYS: tuple[str, ...] = (
    "ipaddrv6",
    "subnetv6",
    "track6-interface",
    "track6-prefix-id",
)


def _row_to_live_assignment(row: dict[str, Any]) -> LiveInterfaceAssignment:
    """Normalize an ``interfacesInfo`` row into a ``LiveInterfaceAssignment``."""
    identifier = str(row.get("identifier", ""))
    device = str(row.get("device", ""))
    description = str(row.get("description", "") or "")
    is_physical = bool(row.get("is_physical", False))
    macaddr = str(row.get("macaddr", "") or "")

    ipv4: dict[str, Any]
    ipv6: dict[str, Any]
    config_node = row.get("config")
    if isinstance(config_node, dict):
        # The row's ``ipv4``/``ipv6`` are lists of runtime CIDR addresses (CARP
        # VIPs included) that cannot tell static from DHCP; the ``config.xml``
        # node can.
        ipv4 = {k: config_node[k] for k in _IPV4_CONFIG_KEYS if k in config_node}
        ipv6 = {k: config_node[k] for k in _IPV6_CONFIG_KEYS if k in config_node}
    else:
        ipv4_raw = row.get("ipv4", {})
        ipv4 = ipv4_raw if isinstance(ipv4_raw, dict) else {}
        ipv6_raw = row.get("ipv6", {})
        ipv6 = ipv6_raw if isinstance(ipv6_raw, dict) else {}

    try:
        mtu = int(row.get("mtu", 0) or 0)
    except (TypeError, ValueError):
        mtu = 0

    # config.xml marks an enabled interface with an ``enable`` element; a disabled one
    # has none. Without a config node the flag is unknown.
    enabled: bool | None = None
    if isinstance(config_node, dict) and config_node:
        enabled = _config_flag_set(config_node.get("enable"))

    runtime = {k: row[k] for k in ("ipv4", "ipv6") if isinstance(row.get(k), list)}

    return LiveInterfaceAssignment(
        identifier=identifier,
        device=device,
        description=description,
        is_physical=is_physical,
        ipv4=ipv4,
        ipv6=ipv6,
        macaddr=macaddr,
        mtu=mtu,
        enabled=enabled,
        raw=runtime,
    )


def _config_flag_set(value: Any) -> bool:
    """Return ``True`` when a ``config.xml`` flag element holds an enabled value."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


#: Names the merge accepts from ``searchItem``; other ``<interfaces>`` children
#: (groups, internal nodes) are not assignments.
_ASSIGNABLE_NAME_RE = re.compile(r"^(lan|wan|opt\d+)$")


def _search_row_to_live_assignment(row: dict[str, Any]) -> LiveInterfaceAssignment:
    """Rebuild an ``interfacesInfo``-shaped assignment from a ``searchItem`` row."""
    ipv4: dict[str, Any] = {}
    v4_type = row.get("ipv4Type")
    if v4_type == "dhcp":
        ipv4 = {"ipaddr": "dhcp"}
    elif v4_type == "static":
        ipv4 = {"ipaddr": row.get("ipv4Address"), "subnet": str(row.get("ipv4Subnet"))}
    spoof = row.get("spoofMac")
    if isinstance(spoof, str) and spoof:
        ipv4["spoofmac"] = spoof

    ipv6: dict[str, Any] = {}
    v6_type = row.get("ipv6Type")
    if v6_type == "dhcp":
        ipv6 = {"ipaddrv6": "dhcp6"}
    elif v6_type == "track-interface":
        ipv6 = {"ipaddrv6": "track6", "track6-interface": row.get("ipv6Track")}
    elif v6_type == "static":
        ipv6 = {"ipaddrv6": row.get("ipv6Address"), "subnetv6": str(row.get("ipv6Subnet"))}

    return LiveInterfaceAssignment(
        identifier=str(row.get("name", "")),
        device=str(row.get("device", "") or ""),
        description=str(row.get("description", "") or ""),
        is_physical=False,
        ipv4=ipv4,
        ipv6=ipv6,
        macaddr="",
        mtu=0,
        enabled=_config_flag_set(row["enable"]) if "enable" in row else None,
    )


_SUCCESS_TOKENS: frozenset[str] = frozenset({"saved", "deleted", "ok"})


def _static_switches(
    live: LiveInterfaceAssignment, want: InterfaceAssignmentConfig
) -> list[tuple[str, str]]:
    """Return ``(name, address)`` for each stack an update switches to static (#2154).

    Only an enabled interface counts. A stack already static on the live row, or one
    the config leaves unmanaged, is not a switch.
    """
    if not want.enabled:
        return []
    found: list[tuple[str, str]] = []
    if (
        want.ipv4_type == "static"
        and want.ipv4_address
        and _configured_mode(live, "ipv4") != "static"
    ):
        found.append((want.name, want.ipv4_address))
    if (
        want.ipv6_type == "static"
        and want.ipv6_address
        and _configured_mode(live, "ipv6") != "static"
    ):
        found.append((want.name, want.ipv6_address))
    return found


def _is_success(response: dict[str, Any] | Any) -> bool:
    """Return ``True`` if a controller response indicates success."""
    if not isinstance(response, dict):
        return False
    return response.get("result") in _SUCCESS_TOKENS


def _describe_failure(response: dict[str, Any] | Any, action: str) -> str:
    """Return a human-readable description of a controller failure response."""
    if isinstance(response, dict):
        msg = response.get("errorMessage")
        if isinstance(msg, str) and msg:
            return f"{action}: {msg}"
        return f"{action}: {response}"
    return f"{action}: {response!r}"
