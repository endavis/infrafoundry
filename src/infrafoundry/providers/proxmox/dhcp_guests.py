"""Reboot the Proxmox guests whose NIC MAC held a lease on a renumbered subnet (#2000).

Opt-in through ``restart_guests_on_renumber`` on the new Kea subnet (ADR-0058). The
guests are found by the MAC in their ``net<N>`` config line, so the DHCP provider never
needs to know about Proxmox. Only running guests that are not templates are rebooted.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection
from dataclasses import dataclass

from infrafoundry.core.dhcp_clients import DhcpGuestRestart
from infrafoundry.core.exceptions import APIError

from .api_client import ProxmoxClient

logger = logging.getLogger(__name__)

_NET_KEY = re.compile(r"^net\d+$")
_MAC = re.compile(r"^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.IGNORECASE)


@dataclass(frozen=True)
class Guest:
    """A running guest that holds one of the wanted MACs."""

    node: str
    kind: str
    vmid: int
    name: str
    mac: str


def _normalize(value: str) -> str:
    return value.strip().lower().replace("-", ":")


def _config_macs(config: dict[str, object]) -> set[str]:
    """Return the MACs in the ``net<N>`` lines of a guest config.

    QEMU writes ``<model>=<MAC>,bridge=...``; LXC writes ``hwaddr=<MAC>,...``.
    """
    found: set[str] = set()
    for key, value in config.items():
        if not _NET_KEY.match(key) or not isinstance(value, str):
            continue
        for part in value.split(","):
            _, _, candidate = part.partition("=")
            if _MAC.match(candidate.strip()):
                found.add(_normalize(candidate))
    return found


def guests_by_mac(client: ProxmoxClient, macs: Collection[str]) -> dict[str, Guest]:
    """Find the running guests that hold ``macs``.

    Args:
        client: An authenticated Proxmox API client.
        macs: Lowercase, colon-separated MACs.

    Returns:
        MAC to guest; a MAC no running, non-template guest holds is absent.
    """
    wanted = {_normalize(m) for m in macs}
    found: dict[str, Guest] = {}
    unreadable = 0
    resources = client.get_json("cluster/resources", params={"type": "vm"}).get("data", [])
    for entry in resources:
        if entry.get("status") != "running" or entry.get("template"):
            continue
        kind = str(entry.get("type", ""))
        node = str(entry.get("node", ""))
        vmid = entry.get("vmid")
        if kind not in ("qemu", "lxc") or not node or vmid is None:
            continue
        try:
            config = client.get_json(f"nodes/{node}/{kind}/{vmid}/config").get("data", {})
        except APIError:
            # Counted, not logged per guest: values read through the authenticated client
            # stay out of the log. A MAC on an unreadable guest is reported as not found.
            unreadable += 1
            continue
        for mac in _config_macs(config) & wanted:
            found.setdefault(
                mac, Guest(node, kind, int(vmid), str(entry.get("name", "") or vmid), mac)
            )
    if unreadable:
        logger.warning("could not read the config of %d running guest(s)", unreadable)
    return found


def reboot_guests(client: ProxmoxClient, guests: Collection[Guest]) -> DhcpGuestRestart:
    """Reboot each guest; a failure becomes a line and does not stop the others.

    Args:
        client: An authenticated Proxmox API client.
        guests: The guests to reboot.

    Returns:
        The MACs whose guest was rebooted and the lines to print.
    """
    outcome = DhcpGuestRestart()
    for guest in sorted(guests, key=lambda g: (g.node, g.vmid, g.mac)):
        try:
            client.post_json(f"nodes/{guest.node}/{guest.kind}/{guest.vmid}/status/reboot", {})
        except APIError as exc:
            outcome.lines.append(f"Could not reboot {guest.kind} {guest.vmid}: {exc.message}")
            continue
        outcome.restarted.add(guest.mac)
        outcome.lines.append(
            f"Rebooted {guest.kind} {guest.vmid} ({guest.name}) on {guest.node} for {guest.mac}"
        )
    return outcome
