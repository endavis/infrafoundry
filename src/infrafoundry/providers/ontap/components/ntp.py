"""Pure diff of declared NTP servers against live ONTAP NTP servers (#1927).

NTP servers are created and deleted, never updated. An undeclared live server is deleted only
when InfraFoundry applied it before (ADR-0018) and the run is not add-only; otherwise it is
reported as kept, but only when the YAML declares at least one NTP server. NTP never carries
the management connection, so there is no lock-out refusal.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from ..ntp_schema import DesiredNtpServer, NtpKey, live_view, ntp_label
from .interface import CREATE, DELETE


@dataclass(frozen=True)
class NtpChange:
    """One planned create or delete of one NTP server."""

    kind: str
    key: NtpKey
    resource_name: str
    before: dict[str, Any] = field(default_factory=dict)
    """The live view (empty for a create)."""


@dataclass
class NtpDiff:
    """The NTP server changes, plus what was left alone."""

    changes: list[NtpChange] = field(default_factory=list)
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


def compute_ntp_diff(
    desired: list[DesiredNtpServer],
    live_rows: list[dict[str, Any]],
    *,
    add_only: bool,
    managed_keys: Collection[NtpKey] | None,
    report_unmanaged: bool,
) -> NtpDiff:
    """Diff the declared NTP servers against the live ones.

    Args:
        desired: Declared NTP servers.
        live_rows: Live ``cluster/ntp/servers`` records.
        add_only: Suppress every delete.
        managed_keys: Keys InfraFoundry applied before (ADR-0018), or ``None`` when the
            caller gave no managed set. Only these are deleted when undeclared.
        report_unmanaged: Report undeclared live servers (true when the YAML declares any).

    Returns:
        The changes and the undeclared servers kept.
    """
    diff = NtpDiff()
    rows: dict[NtpKey, dict[str, Any]] = {}
    for record in live_rows:
        view = live_view(record)
        if view["server"]:
            rows.setdefault((view["server"],), view)

    declared: set[NtpKey] = set()
    for obj in desired:
        declared.add(obj.key)
        current = rows.get(obj.key)
        if obj.absent:
            if current is None:
                continue
            if add_only:
                diff.unmanaged.append(f"{ntp_label(obj.key)} (absent: true, skipped: add-only)")
            else:
                diff.changes.append(NtpChange(DELETE, obj.key, obj.resource_name, current))
        elif current is None:
            diff.changes.append(NtpChange(CREATE, obj.key, obj.resource_name))

    for key, view in rows.items():
        if key in declared:
            continue
        if managed_keys is not None and not add_only and key in managed_keys:
            diff.changes.append(NtpChange(DELETE, key, ntp_label(key), view))
        elif report_unmanaged:
            diff.unmanaged.append(ntp_label(key))
    return diff
