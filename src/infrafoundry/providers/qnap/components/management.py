"""Pure logic for the QNAP management address: diff, lock-out rules and the write step (ADR-0039).

The address write ends the connection it is sent over, so it runs in its own stage (phase
``J``) after every other step was written and read back. The rules here decide, before any
write, whether the run could confirm the result afterwards; ``allow_lockout_risk`` never
overrides them.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse

from ..management_schema import (
    CONFIG_PATH,
    MANAGEMENT_TYPE,
    DesiredManagement,
    LiveManagement,
    management_body,
)
from ..settings import QnapSettings
from .diff import UPDATE, Change, TypeDiff
from .ordering import Step

MANAGEMENT_PHASE = "J"
HostResolver = Callable[[str], frozenset[str]]

NOT_CHANGED_NOTE = "The management address was not changed."
DHCP_NEEDS_DNS = (
    "the switch gets its address by DHCP and has no static DNS server to keep; declare 'dns' "
    "in the management.address resource"
)
NEEDS_OVERRIDE = (
    "the plan changes the management address from {old} to {new}, but this run connects "
    "through {url} without --connect-address, so the result could not be confirmed. Rerun "
    "with --connect-address qnap={old} (see docs/guides/renumbering.md)"
)
URL_NOT_NEW = (
    "the plan changes the management address to {new}, but api_url {url} does not name it "
    "({found}); the result could not be confirmed after the write. Update DNS first, or put "
    "the IP in api_url"
)
URL_UNRESOLVED = (
    "the plan changes the management address to {new}, but api_url host {host} does not "
    "resolve, so the result could not be confirmed after the write. Update DNS first, or put "
    "the IP in api_url"
)


@dataclass(frozen=True)
class ManagementPlan:
    """What the apply stage needs from the plan."""

    desired: DesiredManagement
    dns: str | None
    """The DNS server the switch must show afterwards (declared, or the kept live one)."""
    old_address: str
    """The address the switch had when it was planned."""


def resolve_ipv4(host: str) -> frozenset[str]:
    """Return every IPv4 address ``host`` resolves to (empty when it does not resolve)."""
    try:
        info = socket.getaddrinfo(host, None, socket.AF_INET)
    except OSError:
        return frozenset()
    return frozenset(str(item[4][0]) for item in info)


def _addresses(host: str, resolver: HostResolver) -> frozenset[str]:
    try:
        return frozenset({str(ipaddress.ip_address(host))})
    except ValueError:
        return resolver(host)


def diff_management(desired: DesiredManagement, live: LiveManagement) -> TypeDiff:
    """Compare the declared address with the live one; one update change, or none."""
    diff = TypeDiff(MANAGEMENT_TYPE)
    notes: list[str] = []
    if desired.address != live.address or desired.prefix != live.prefix:
        notes.append(f"{live.address}/{live.prefix} → {desired.address}/{desired.prefix}")
    if desired.gateway not in live.gateways:
        shown = ", ".join(live.gateways) or "none"
        notes.append(f"gateway {shown} → {desired.gateway}")
    if desired.dns is not None and desired.dns != live.dns:
        notes.append(f"dns {live.dns or 'none'} → {desired.dns}")
    if live.dhcp:
        notes.append("DHCP client → static")
    if notes:
        diff.changes.append(
            Change(
                UPDATE,
                MANAGEMENT_TYPE,
                desired.key,
                desired.resource_name,
                before=live,
                after=desired,
                notes=tuple(notes),
            )
        )
    return diff


def management_mismatches(
    desired: DesiredManagement, live: LiveManagement, dns: str | None
) -> list[str]:
    """Name the fields of ``live`` that differ from the declared end state."""
    bad: list[str] = []
    if live.address != desired.address:
        bad.append("address")
    if live.prefix != desired.prefix:
        bad.append("prefix")
    if desired.gateway not in live.gateways:
        bad.append("gateway")
    if live.dns != dns:
        bad.append("dns")
    if live.dhcp:
        bad.append("dhcp")
    return bad


def extra_gateway_warning(desired: DesiredManagement, live: LiveManagement) -> str | None:
    """Warn about default routes other than the declared gateway."""
    extra = [g for g in live.gateways if g != desired.gateway]
    if desired.gateway not in live.gateways or not extra:
        return None
    return (
        "the switch has more than one default route; besides the declared gateway: "
        + ", ".join(extra)
        + ". Remove the others in the switch's web UI"
    )


def dns_subnet_warning(desired: DesiredManagement, live: LiveManagement) -> str | None:
    """Warn when the kept live DNS server lies in a subnet the switch is leaving."""
    if desired.dns is not None or live.dns is None:
        return None
    if desired.network == live.network:
        return None
    server = ipaddress.IPv4Address(live.dns)
    if server in live.network and server not in desired.network:
        return (
            f"dns is not declared and the kept DNS server {live.dns} lies in the old subnet "
            f"{live.network}; it probably goes away in the renumbering. Declare 'dns'"
        )
    return None


def check_cutover(
    desired: DesiredManagement,
    live: LiveManagement,
    settings: QnapSettings,
    resolver: HostResolver,
) -> list[str]:
    """Return the refusals for a management write the run could not confirm.

    Args:
        desired: The declared address.
        live: The address the switch has now.
        settings: The connection settings (with the override, when one is active).
        resolver: Resolves a host name to IPv4 addresses.
    """
    refusals: list[str] = []
    if live.dhcp and desired.dns is None:
        refusals.append(DHCP_NEEDS_DNS)
    override = settings.configured_api_url is not None
    url = settings.target_api_url
    if desired.address != live.address and not override:
        refusals.append(NEEDS_OVERRIDE.format(old=live.address, new=desired.address, url=url))
    if override:
        host = urlparse(url).hostname or ""
        found = _addresses(host, resolver)
        if not found:
            refusals.append(URL_UNRESOLVED.format(new=desired.address, host=host))
        elif found != {desired.address}:
            refusals.append(
                URL_NOT_NEW.format(new=desired.address, url=url, found=", ".join(sorted(found)))
            )
    return refusals


def api_url_problem(desired: DesiredManagement, api_url: str | None) -> str | None:
    """Return a problem when an IP-literal ``api_url`` does not name the declared address."""
    host = urlparse(str(api_url or "")).hostname
    if not host:
        return None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        return None  # a host name is checked against DNS at plan time
    if str(literal) == desired.address:
        return None
    return (
        f"management.address '{desired.resource_name}' declares {desired.address}, but "
        "provider_settings.qnap.api_url names a different IP address; set api_url to the "
        "declared address and use --connect-address while the switch is moving"
    )


def management_step(desired: DesiredManagement, live_dns: str | None) -> Step:
    """Return the phase ``J`` step: one ``PUT ip/ipv4/config`` with the whole configuration."""
    return Step(
        MANAGEMENT_PHASE,
        UPDATE,
        MANAGEMENT_TYPE,
        desired.key,
        desired.resource_name,
        "PUT",
        CONFIG_PATH,
        management_body(desired, live_dns),
    )
