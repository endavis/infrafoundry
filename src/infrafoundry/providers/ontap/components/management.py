"""Pure diff of declared management LIFs against the cluster-scope live interfaces (#1915).

Update only: a declared LIF that is missing on the cluster is refused, an undeclared one is
ignored, and nothing is created or deleted. Changing the LIF the connection runs over cuts
that connection, so it is refused unless ``--connect-address`` names the address the run
connects through and the change moves the cluster management LIF to the configured host.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from ..management_schema import CLUSTER, COMPARED, DesiredManagementInterface
from ..schema import live_view

_LOCKOUT = (
    "refusing to change management LIF '{name}': its address is the management host '{host}', "
    "so the change could cut the connection InfraFoundry runs over. Set host to the new "
    "address and rerun with --connect-address ontap={old} (see docs/guides/renumbering.md)."
)


@dataclass(frozen=True)
class ManagementChange:
    """One planned update of one management LIF."""

    resource_name: str
    name: str
    role: str
    uuid: str
    before: dict[str, Any]
    """The live view."""
    after: dict[str, Any]
    """The declared fields."""
    changed: tuple[str, ...]
    """The declared fields whose live value differs."""

    @property
    def label(self) -> str:
        """``role/name`` for messages."""
        return f"{self.role}/{self.name}"


@dataclass
class ManagementDiff:
    """The management LIF updates, plus warnings and refusals."""

    changes: list[ManagementChange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    cutover: ManagementChange | None = None
    """The cluster LIF update that moves the management connection (``--connect-address``)."""

    @property
    def is_empty(self) -> bool:
        """True when there is nothing to change."""
        return not self.changes


def _outside_subnet(change: ManagementChange, route_gateways: Collection[str] = ()) -> bool:
    """True when the new address is not in the subnet the LIF has now.

    A declared cluster-scope route whose gateway is in the new subnet makes the move
    reachable, so it is not outside.
    """
    if "address" not in change.changed:
        return False
    live_address, live_prefix = change.before.get("address"), change.before.get("netmask")
    if not live_address or live_prefix is None:
        return False
    try:
        network = ipaddress.ip_interface(f"{live_address}/{live_prefix}").network
        if ipaddress.ip_address(change.after["address"]) in network:
            return False
        return not any(ipaddress.ip_address(g) in _new_network(change) for g in route_gateways)
    except ValueError:
        return False


def _new_network(change: ManagementChange) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    """The network the LIF has after the change."""
    prefix = change.after.get("netmask", change.before.get("netmask"))
    return ipaddress.ip_interface(f"{change.after['address']}/{prefix}").network


def compute_management_diff(
    desired: list[DesiredManagementInterface],
    live_rows: list[dict[str, Any]],
    *,
    connection_ip: str | None,
    target_ip: str | None,
    host: str,
    route_gateways: Collection[str] = (),
) -> ManagementDiff:
    """Diff the declared management LIFs against the live cluster-scope interfaces.

    Args:
        desired: Declared management LIFs.
        live_rows: Live cluster-scope ``network/ip/interfaces`` records.
        connection_ip: The address this run connects through, or ``None`` when unresolved.
        target_ip: The address the configured host resolves to (equal to ``connection_ip``
            without ``--connect-address``), or ``None`` when unresolved.
        host: The configured host, for messages.
        route_gateways: Gateways of the declared cluster-scope routes; one in a LIF's new
            subnet silences the "outside its current subnet" warning.

    Returns:
        The updates, warnings, refusals and the cutover change when there is one.
    """
    diff = ManagementDiff()
    rows: dict[str, dict[str, Any]] = {}
    for record in live_rows:
        view = live_view(record)
        if view["scope"] == "cluster" and view["name"]:
            rows.setdefault(view["name"], view)

    for obj in desired:
        current = rows.get(obj.name)
        if current is None:
            diff.refusals.append(
                f"management LIF '{obj.name}' is not on the cluster; InfraFoundry changes "
                "management LIFs, it never creates them"
            )
            continue
        differing = [n for n in COMPARED if n in obj.fields and obj.fields[n] != current.get(n)]
        if differing:
            diff.changes.append(
                ManagementChange(
                    obj.resource_name,
                    obj.name,
                    obj.role,
                    str(current["uuid"]),
                    current,
                    dict(obj.fields),
                    tuple(differing),
                )
            )

    for change in diff.changes:
        if _outside_subnet(change, route_gateways):
            diff.warnings.append(
                f"management LIF '{change.label}' moves to {change.after['address']}, outside "
                "its current subnet; no declared cluster-scope network.ip.route has a gateway "
                f"in {_new_network(change)}, so the cluster may not answer off-subnet clients "
                "there"
            )

    moving = connection_ip is not None and target_ip is not None and connection_ip != target_ip
    if diff.changes and (connection_ip is None or target_ip is None):
        diff.refusals.append(
            f"cannot resolve the management host '{host}', so the plan cannot prove it keeps "
            "the management connection"
        )
        return diff
    for change in diff.changes:
        if change.before.get("address") != connection_ip:
            continue
        if not moving:
            diff.refusals.append(_LOCKOUT.format(name=change.label, host=host, old=connection_ip))
        elif change.role != CLUSTER or change.after.get("address") != target_ip:
            diff.refusals.append(
                f"refusing to change management LIF '{change.label}': it carries the "
                f"connection at {connection_ip}, and --connect-address is only for moving the "
                f"cluster management LIF to the configured host '{host}'"
            )
        else:
            diff.cutover = change
    if moving and diff.cutover is None and not diff.refusals:
        diff.refusals.append(
            f"--connect-address ontap={connection_ip} is set but no declared cluster "
            f"management LIF moves from {connection_ip} to the configured host '{host}'"
        )
    return diff
