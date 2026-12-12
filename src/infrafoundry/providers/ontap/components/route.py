"""Pure diff of declared routes against live ONTAP routes (#1923).

Routes are created and deleted, never updated. An undeclared live route is deleted only when
InfraFoundry applied it before (ADR-0018) and the run is not add-only; otherwise it is
reported as kept when its scope is one the YAML mentions. A cluster-scope delete that would
leave no cluster route to the same destination is refused: it could cut the connection
InfraFoundry runs over.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from typing import Any

from ..route_schema import DesiredRoute, RouteKey, live_view, route_label
from .interface import CREATE, DELETE


@dataclass(frozen=True)
class RouteChange:
    """One planned create or delete of one route."""

    kind: str
    key: RouteKey
    resource_name: str
    uuid: str | None = None
    before: dict[str, Any] = field(default_factory=dict)
    """The live view (empty for a create)."""


@dataclass
class RouteDiff:
    """The route changes, plus what was left alone."""

    changes: list[RouteChange] = field(default_factory=list)
    unmanaged: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """True when there is nothing to change."""
        return not self.changes

    def count(self, kind: str) -> int:
        """Number of changes of a kind."""
        return sum(1 for c in self.changes if c.kind == kind)


def route_lockout_refusals(
    changes: Iterable[RouteChange], live_by_key: dict[RouteKey, dict[str, Any]]
) -> list[str]:
    """Refuse deleting the last cluster-scope route to a destination.

    Args:
        changes: The planned changes.
        live_by_key: The live routes by identity key.
    """
    changes = list(changes)
    deleted = {c.key for c in changes if c.kind == DELETE}
    created = {c.key for c in changes if c.kind == CREATE}
    refusals: list[str] = []
    for change in changes:
        if change.kind != DELETE or change.key[0]:
            continue
        destination = change.key[1]
        remaining = {k for k in live_by_key if k not in deleted} | created
        if not any(not k[0] and k[1] == destination for k in remaining):
            refusals.append(
                f"refusing to delete cluster route '{route_label(change.key)}': no other "
                f"cluster-scope route to {destination} would remain, so the change could cut "
                "the connection InfraFoundry runs over; declare its replacement"
            )
    return refusals


def compute_route_diff(
    desired: list[DesiredRoute],
    live_rows: list[dict[str, Any]],
    *,
    add_only: bool,
    managed_keys: Collection[RouteKey] | None,
    report_scopes: Collection[str],
) -> RouteDiff:
    """Diff the declared routes against the live routes.

    Args:
        desired: Declared routes.
        live_rows: Live ``network/ip/routes`` records.
        add_only: Suppress every delete.
        managed_keys: Keys InfraFoundry applied before (ADR-0018), or ``None`` when the
            caller gave no managed set. Only these are deleted when undeclared.
        report_scopes: Scopes (``""`` for the cluster) whose undeclared routes are reported.

    Returns:
        The changes, the undeclared routes kept, warnings and lock-out refusals.
    """
    diff = RouteDiff()
    rows: dict[RouteKey, dict[str, Any]] = {}
    for record in live_rows:
        view = live_view(record)
        if not view["destination"] or not view["gateway"]:
            continue
        rows.setdefault((view["svm"], view["destination"], view["gateway"]), view)

    declared: set[RouteKey] = set()
    for obj in desired:
        declared.add(obj.key)
        current = rows.get(obj.key)
        if obj.absent:
            if current is None:
                continue
            if add_only:
                diff.unmanaged.append(f"{route_label(obj.key)} (absent: true, skipped: add-only)")
            else:
                diff.changes.append(
                    RouteChange(DELETE, obj.key, obj.resource_name, current["uuid"], current)
                )
        elif current is None:
            diff.changes.append(RouteChange(CREATE, obj.key, obj.resource_name))

    for key, view in rows.items():
        if key in declared:
            continue
        if managed_keys is not None and not add_only and key in managed_keys:
            diff.changes.append(RouteChange(DELETE, key, route_label(key), view["uuid"], view))
        elif key[0] in report_scopes:
            diff.unmanaged.append(route_label(key))

    diff.refusals.extend(route_lockout_refusals(diff.changes, rows))
    return diff
