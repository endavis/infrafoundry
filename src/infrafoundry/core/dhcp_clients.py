"""Move DHCP clients onto their new leases after a subnet is renumbered (#2000, ADR-0058).

A Kea DHCPv4 subnet whose CIDR changes is deleted and re-added. Its clients keep the
old address until they rebind. After the providers apply, :func:`settle_dhcp_clients`:

1. restarts the guests of the clients whose new subnet sets ``restart_guests_on_renumber``,
   through the providers' ``restart_dhcp_guests`` hook, and polls the leases until each
   restarted client holds its reservation or the timeout passes;
2. checks the leases against the reservations through the providers'
   ``dhcp_lease_mismatches`` hook and reports what is still wrong as warnings.

The OPNsense side reports the moved clients in its ``ApplyResult``; the guest provider
never imports it. Every hook call is best effort: a failure becomes a warning and never
fails the apply.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rich.console import Console
from rich.markup import escape

from infrafoundry.core.warnings import emit_warning

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig
    from infrafoundry.core.provider import ProviderBase

logger = logging.getLogger(__name__)

#: Seconds to wait for restarted clients to take their reservation.
DEFAULT_TIMEOUT = 300.0

#: Seconds between lease polls.
DEFAULT_INTERVAL = 10.0


@dataclass
class DhcpGuestRestart:
    """What a provider's ``restart_dhcp_guests`` did."""

    restarted: set[str] = field(default_factory=set)
    """Lowercase, colon-separated MACs of the clients whose guest was rebooted."""

    lines: list[str] = field(default_factory=list)
    """Plain-text lines to print."""


def _collect(
    results: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Return the moved clients by MAC and the provider ids that asked for a lease check."""
    moved: dict[str, dict[str, Any]] = {}
    check_pids: set[str] = set()
    for pid, by_tool in results.items():
        if not isinstance(by_tool, dict):
            continue
        for tool_result in by_tool.values():
            if not isinstance(tool_result, dict):
                continue
            clients = tool_result.get("moved_dhcp_clients")
            if isinstance(clients, list):
                for client in clients:
                    if isinstance(client, dict) and client.get("mac"):
                        moved.setdefault(str(client["mac"]).lower(), client)
                        check_pids.add(pid)
            if tool_result.get("dhcp_lease_check"):
                check_pids.add(pid)
    return moved, check_pids


def _warn(console: Console, source: str, message: str) -> None:
    """Print ``message`` and queue it; it must already be Rich-escaped, never escaped twice."""
    console.print(f"  [yellow]{message}[/yellow]")
    emit_warning(source, message)


def _mismatches(
    providers: dict[str, ProviderBase],
    pids: set[str],
    env_name: str,
    macs: set[str],
    console: Console,
) -> dict[str, tuple[str, str]]:
    """Ask each provider for its lease mismatches; return MAC to ``(pid, message)``."""
    found: dict[str, tuple[str, str]] = {}
    for pid in sorted(pids):
        provider = providers.get(pid)
        hook = getattr(provider, "dhcp_lease_mismatches", None)
        if not callable(hook):
            continue
        try:
            for mac, message in hook(env_name, macs).items():
                found[mac] = (pid, message)
        except Exception as exc:
            logger.warning("dhcp lease check on %s failed: %s", pid, exc)
            _warn(
                console,
                f"provider:{pid}",
                f"could not check the DHCP leases on {escape(pid)}: {escape(str(exc))}",
            )
    return found


def _restart_guests(
    console: Console,
    env_config: EnvironmentConfig | None,
    providers: dict[str, ProviderBase],
    macs: set[str],
) -> set[str]:
    """Reboot the guests that hold ``macs`` through every provider; return the MACs restarted."""
    restarted: set[str] = set()
    for pid, provider in providers.items():
        hook = getattr(provider, "restart_dhcp_guests", None)
        if not callable(hook):
            continue
        try:
            outcome = hook(macs, env_config)
        except Exception as exc:
            _warn(
                console,
                f"provider:{pid}",
                f"could not restart DHCP guests on {escape(pid)}: {escape(str(exc))}",
            )
            continue
        for line in outcome.lines:
            console.print(f"  {line}", markup=False)
        restarted |= {m.lower() for m in outcome.restarted}
    return restarted


def settle_dhcp_clients(
    console: Console,
    env_name: str,
    env_config: EnvironmentConfig | None,
    providers: dict[str, ProviderBase],
    results: dict[str, Any],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    interval: float = DEFAULT_INTERVAL,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Restart opted-in guests, wait for their leases, then warn about leftovers.

    Does nothing when the results carry neither ``moved_dhcp_clients`` nor
    ``dhcp_lease_check``. Never raises.

    Args:
        console: Console that receives the report.
        env_name: The environment that was applied.
        env_config: The environment configuration, or None when not loaded.
        providers: Provider id to provider.
        results: The apply results, ``results[provider_id][tool]``.
        timeout: Seconds to wait for restarted clients to hold their reservation.
        interval: Seconds between lease polls.
        sleep: Sleep function, replaced in tests.
        clock: Monotonic clock, replaced in tests.
    """
    try:
        moved, check_pids = _collect(results)
        if not check_pids:
            return
        # Only a MAC with a Kea reservation is operator-declared; a lease MAC is
        # client-claimed and must never reach a guest reboot.
        wanted = {
            mac for mac, client in moved.items() if client.get("restart") and client.get("reserved")
        }
        restarted = _restart_guests(console, env_config, providers, wanted) if wanted else set()

        if restarted:
            console.print(
                f"  Waiting up to {int(timeout)} s for {len(restarted)} restarted DHCP "
                "client(s) to take their reservation..."
            )
            start = clock()
            while True:
                pending = set(_mismatches(providers, check_pids, env_name, restarted, console))
                if not pending & restarted or clock() - start >= timeout:
                    break
                sleep(interval)

        for pid, message in _mismatches(
            providers, check_pids, env_name, set(moved), console
        ).values():
            _warn(console, f"provider:{pid}", message)
        for mac, client in moved.items():
            if mac in restarted:
                continue
            _warn(
                console,
                "dhcp_clients",
                f"{escape(mac)} ({client.get('hostname') or 'no hostname'}) still holds "
                f"{client.get('address')} from {client.get('subnet')}; it moves to "
                f"{client.get('new_subnet')} when it rebinds",
            )
    except Exception as exc:
        logger.warning("dhcp client settle failed: %s", exc)
        _warn(console, "dhcp_clients", f"could not settle the DHCP clients: {escape(str(exc))}")
