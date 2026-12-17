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


def sanitize(value: object, limit: int = _MAX_TEXT) -> str:
    """Make a lease or reservation field safe to print through a Rich console.

    A DHCP client chooses its own hostname (and can claim any MAC), so the text is
    untrusted: control characters are dropped, the length is capped and Rich markup is
    escaped. Print the result with markup enabled; do not escape it again.

    Args:
        value: The raw field.
        limit: Maximum characters kept before escaping.

    Returns:
        The printable, markup-escaped text.
    """
    text = "".join(ch for ch in str(value or "") if not unicodedata.category(ch).startswith("C"))
    return escape(text[:limit])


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
        interface: The interface both subnets sit on.
        old_cidr: The live subnet being deleted.
        new_cidr: The subnet being added.
        leases: Active leases on the old network.
        reservations: Reservations on the old network.
        valid_lifetime: The old subnet's lifetime in seconds, ``None`` when unset.
        restart: Whether ``restart_guests_on_renumber`` is set on the new subnet.
        reserved_macs: MACs with a Kea reservation, the only ones restarted. Defaults to
            the MACs of ``reservations``.

    Returns:
        The one-line warning. Every lease-derived field is sanitized for Rich.
    """
    lifetime = valid_lifetime if valid_lifetime else DEFAULT_VALID_LIFETIME
    reserved = reserved_set(reservations, reserved_macs)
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
        f"kea subnet on {interface} moves {old_cidr} -> {new_cidr}: {len(leases)} active "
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
