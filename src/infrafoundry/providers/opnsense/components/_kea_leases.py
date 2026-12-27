"""Pure helpers for the DHCPv4 leases of a renumbered Kea subnet (#2000, ADR-0058).

When a subnet's CIDR changes, clients keep the address from the old subnet until
they rebind. These helpers read lease and reservation rows, pick those on a
network, word the plan warning and find the clients that hold an address other
than their reservation. No I/O: the callers fetch the rows.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from rich.markup import escape

#: Cap on the clients named in one warning.
_MAX_NAMED = 5

#: Kea's valid lifetime when the subnet leaves it unset, in seconds.
DEFAULT_VALID_LIFETIME = 4000


@dataclass(frozen=True)
class Lease:
    """One live DHCPv4 lease."""

    mac: str
    address: str
    hostname: str
    expire: str


_MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")

#: Longest lease-derived text kept in a message (a DNS label).
_MAX_TEXT = 63


def sanitize(value: object, limit: int = _MAX_TEXT, *, escape_markup: bool = True) -> str:
    """Make a lease or reservation field safe to print through a Rich console.

    A DHCP client chooses its own hostname (and can claim any MAC), so the text is
    untrusted: control characters are dropped, the length is capped and Rich markup is
    escaped. Print the result with markup enabled; do not escape it again.

    Args:
        value: The raw field.
        limit: Maximum characters kept before escaping.
        escape_markup: ``False`` for text a later step escapes itself (the runner's
            warning printer does), so it is not escaped twice.

    Returns:
        The printable text, markup-escaped unless ``escape_markup`` is ``False``.
    """
    text = "".join(ch for ch in str(value or "") if not unicodedata.category(ch).startswith("C"))
    text = text[:limit]
    return escape(text) if escape_markup else text


def normalize_mac(value: object) -> str:
    """Return ``value`` lowercase and colon-separated."""
    return str(value or "").strip().lower().replace("-", ":")


def active_leases(rows: list[dict[str, Any]], now: float) -> list[Lease]:
    """Return the leases in ``rows`` that have not expired at ``now``.

    A row whose ``hwaddr`` is not a MAC is dropped: the MAC is a client claim that later
    selects a guest to reboot.

    A row whose ``expire`` is not an integer is kept: better a stale entry than a
    hidden client.

    Args:
        rows: Rows from ``search_dhcpv4_leases``.
        now: Current epoch seconds.

    Returns:
        The active leases, in row order.
    """
    leases: list[Lease] = []
    for row in rows:
        expire = str(row.get("expire", "") or "")
        try:
            if int(expire) <= now:
                continue
        except ValueError:
            pass
        mac = normalize_mac(row.get("hwaddr"))
        address = str(row.get("address", "") or "")
        if not _MAC.match(mac) or not address:
            continue
        leases.append(Lease(mac, address, str(row.get("hostname", "") or ""), expire))
    return leases


def _in_network(address: str, network: ipaddress.IPv4Network) -> bool:
    try:
        return ipaddress.ip_address(address) in network
    except ValueError:
        return False


def on_network(rows: list[Any], cidr: str, address_key: str) -> list[Any]:
    """Return the rows whose address lies inside ``cidr``.

    Args:
        rows: ``Lease`` objects (``address_key="address"``) or reservation dicts
            (``address_key="ip_address"``).
        cidr: The network, e.g. ``192.0.2.0/24``.
        address_key: The attribute or key holding the address.

    Returns:
        The matching rows; empty when ``cidr`` does not parse.
    """
    try:
        network = ipaddress.IPv4Network(cidr, strict=False)
    except ValueError:
        return []
    found: list[Any] = []
    for row in rows:
        address = getattr(row, address_key, None) if isinstance(row, Lease) else None
        if address is None and isinstance(row, dict):
            address = row.get(address_key)
        if _in_network(str(address or ""), network):
            found.append(row)
    return found


def reserved_set(
    reservations: list[dict[str, Any]], extra: Collection[str] | None = None
) -> set[str]:
    """Return the normalized MACs of ``reservations`` plus ``extra``."""
    macs = {normalize_mac(row.get("hw_address")) for row in reservations}
    macs |= {normalize_mac(m) for m in extra or ()}
    macs.discard("")
    return macs


def renumber_warning(
    interface: str,
    old_cidr: str,
    new_cidr: str,
    leases: list[Lease],
    reservations: list[dict[str, Any]],
    valid_lifetime: int | None,
    restart: bool,
    reserved_macs: Collection[str] | None = None,
) -> str:
    """Build the plan warning for a subnet that moves to a new CIDR.

    Args:
        interface: The interface both subnets sit on; empty when the box does not return it.
        old_cidr: The live subnet being deleted.
        new_cidr: The subnet being added.
        leases: Active leases on the old network.
        reservations: Reservations on the old network.
        valid_lifetime: The old subnet's lifetime in seconds, ``None`` when unset.
        restart: Whether ``restart_guests_on_renumber`` is set on the new subnet.
        reserved_macs: MACs with a Kea reservation, the only ones restarted. When given,
            it alone decides; defaults to the MACs of ``reservations``.

    Returns:
        The one-line warning. Every lease-derived field is sanitized for Rich.
    """
    lifetime = valid_lifetime if valid_lifetime else DEFAULT_VALID_LIFETIME
    reserved = reserved_set(reservations if reserved_macs is None else [], reserved_macs)
    on = f" on {sanitize(interface)}" if interface else ""
    named = [
        f"{sanitize(lease.mac)} {sanitize(lease.address)} {sanitize(lease.hostname)}".strip()
        for lease in leases
    ]
    named += [
        f"reserved {sanitize(normalize_mac(row.get('hw_address')))} "
        f"{sanitize(row.get('ip_address', ''))}".strip()
        for row in reservations
    ]
    shown = ", ".join(named[:_MAX_NAMED])
    if len(named) > _MAX_NAMED:
        shown += f", +{len(named) - _MAX_NAMED} more"
    text = (
        f"kea subnet{on} moves {old_cidr} -> {new_cidr}: {len(leases)} active "
        f"lease(s) and {len(reservations)} reservation(s) on the old subnet ({shown}); "
        f"hosts keep the old address until they rebind, within {lifetime} s"
    )
    if restart:
        rebooted = sorted({lease.mac for lease in leases if lease.mac in reserved})
        pool_only = len({lease.mac for lease in leases} - reserved)
        names = ", ".join(sanitize(mac) for mac in rebooted) or "none"
        suffix = (
            f"; restart_guests_on_renumber is set, so after the apply the Proxmox guests with "
            f"these reserved MACs will be rebooted: {names}"
        )
        if pool_only:
            suffix += (
                f"; {pool_only} pool-only client(s) without a reservation are not restarted "
                "and rebind by lease expiry"
            )
        return text + suffix
    return (
        text + "; set restart_guests_on_renumber on the new subnet or see "
        "docs/guides/renumbering.md"
    )


def lease_mismatches(
    leases: list[Lease],
    reservations: list[dict[str, Any]],
    macs: set[str] | frozenset[str] | list[str] | tuple[str, ...],
) -> dict[str, str]:
    """Find clients that do not hold the address they reserved.

    Args:
        leases: Active leases.
        reservations: Live reservation rows (``hw_address``, ``ip_address``).
        macs: MACs that must already hold their reservation, even with no lease yet.

    Returns:
        MAC to message. A MAC with active leases is flagged only when none is at its
        reserved address, so a stale old-subnet row beside the reserved one is fine.
        A MAC in ``macs`` with no lease at its reservation is flagged. MACs without a
        reservation are ignored.
    """
    reserved: dict[str, str] = {}
    for row in reservations:
        mac = normalize_mac(row.get("hw_address"))
        address = str(row.get("ip_address", "") or "")
        if mac and address:
            reserved[mac] = address
    held: dict[str, list[str]] = {}
    for lease in leases:
        held.setdefault(lease.mac, []).append(lease.address)
    wanted = {normalize_mac(m) for m in macs}

    found: dict[str, str] = {}
    for mac, address in reserved.items():
        addresses = held.get(mac, [])
        if address in addresses:
            continue
        if addresses:
            found[mac] = (
                f"{sanitize(mac)} is reserved {sanitize(address)} but holds "
                f"{', '.join(sanitize(a) for a in addresses)}; "
                "it keeps that address until it rebinds"
            )
        elif mac in wanted:
            found[mac] = (
                f"{sanitize(mac)} has no lease at its reserved address {sanitize(address)} yet"
            )
    return found


@dataclass(frozen=True)
class LeaseSubnetFix:
    """One active lease whose ``subnet-id`` is not the ID of the subnet holding its address.

    Attributes:
        address: The lease's IPv4 address.
        mac: The lease's hardware address.
        hostname: The client-chosen hostname (untrusted text).
        old_id: The ``subnet-id`` the lease carries.
        new_id: The ID of the subnet that holds the address, ``None`` when no subnet does.
        cidr: That subnet's CIDR, ``None`` when no subnet holds the address.
        command: The Kea command that fixes it: ``lease4-update``, or ``lease4-del`` when
            ``new_id`` is ``None``.
    """

    address: str
    mac: str
    hostname: str
    old_id: int
    new_id: int | None
    cidr: str | None
    command: dict[str, Any]


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _subnet_networks(
    subnets: list[Any],
) -> list[tuple[int, str, ipaddress.IPv4Network]]:
    found: list[tuple[int, str, ipaddress.IPv4Network]] = []
    for row in subnets:
        if not isinstance(row, dict):
            continue
        subnet_id = _as_int(row.get("id"))
        cidr = str(row.get("subnet", "") or "")
        try:
            network = ipaddress.IPv4Network(cidr, strict=False)
        except ValueError:
            continue
        if subnet_id is not None:
            found.append((subnet_id, cidr, network))
    return found


#: Lease fields copied unchanged into a ``lease4-update`` when the row has them.
_COPIED_FIELDS = ("hw-address", "client-id", "fqdn-fwd", "fqdn-rev", "hostname", "user-context")


def subnet_id_fixes(subnets: list[Any], leases: list[Any], now: float) -> list[LeaseSubnetFix]:
    """Find the active leases whose ``subnet-id`` differs from the subnet holding the address.

    The subnet in Kea's running config that holds the address decides the right ID, so no
    old-to-new mapping is needed (#2105). When subnets overlap, the longest prefix wins.
    Only active leases are considered: ``state`` 0 and ``cltt + valid-lft`` after ``now``.
    A malformed row is skipped.

    The ``expire`` of a ``lease4-update`` is ``cltt + valid-lft``. That parameter comes
    from Kea's command reference, not from a measurement on the installed Kea.

    Args:
        subnets: ``{"id", "subnet"}`` rows from the running config.
        leases: Rows of ``lease4-get-all`` (hyphenated Kea keys).
        now: Current epoch seconds.

    Returns:
        One fix per mismatched lease, in lease order.
    """
    networks = _subnet_networks(subnets)
    fixes: list[LeaseSubnetFix] = []
    for row in leases:
        if not isinstance(row, dict):
            continue
        address = str(row.get("ip-address", "") or "")
        cltt = _as_int(row.get("cltt"))
        valid = _as_int(row.get("valid-lft"))
        old_id = _as_int(row.get("subnet-id"))
        if (
            _as_int(row.get("state")) != 0
            or cltt is None
            or valid is None
            or old_id is None
            or cltt + valid <= now
        ):
            continue
        try:
            ip = ipaddress.IPv4Address(address)
        except ValueError:
            continue
        holders = [item for item in networks if ip in item[2]]
        best = max(holders, key=lambda item: item[2].prefixlen, default=None)
        if best is not None and best[0] == old_id:
            continue
        command: dict[str, Any]
        if best is None:
            command = {"command": "lease4-del", "arguments": {"ip-address": address}}
        else:
            arguments: dict[str, Any] = {
                "ip-address": address,
                "subnet-id": best[0],
                "valid-lft": valid,
                "expire": cltt + valid,
            }
            for name in _COPIED_FIELDS:
                if name in row:
                    arguments[name] = row[name]
            state = _as_int(row.get("state"))
            if state is not None:
                arguments["state"] = state
            command = {"command": "lease4-update", "arguments": arguments}
        fixes.append(
            LeaseSubnetFix(
                address=address,
                mac=str(row.get("hw-address", "") or ""),
                hostname=str(row.get("hostname", "") or ""),
                old_id=old_id,
                new_id=None if best is None else best[0],
                cidr=None if best is None else best[1],
                command=command,
            )
        )
    return fixes


def describe_fix(fix: LeaseSubnetFix, *, done: bool) -> str:
    """Word one lease fix for the plan or apply output.

    The text is sanitized but not markup-escaped: the runner escapes it when it prints.

    Args:
        fix: The fix.
        done: ``True`` after the apply corrected it, ``False`` in a plan.

    Returns:
        A one-line description.
    """
    who = " ".join(
        part
        for part in (
            sanitize(fix.mac, escape_markup=False),
            sanitize(fix.address, escape_markup=False),
            sanitize(fix.hostname, escape_markup=False),
        )
        if part
    )
    if fix.new_id is None:
        verb = "removed" if done else "will remove"
        return (
            f"dhcp lease {who} carries subnet id {fix.old_id} and is in no subnet: {verb} the lease"
        )
    verb = "moved" if done else "will move"
    return (
        f"dhcp lease {who} carries subnet id {fix.old_id} but is in "
        f"{sanitize(fix.cidr, escape_markup=False)} (id {fix.new_id}): {verb} it to id {fix.new_id}"
    )
