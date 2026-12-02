"""Pure diff of declared AIQUM cluster data sources against the live list.

No I/O: the caller passes the live records and a ``reachable`` probe. A declared data
source is matched by normalized address, or by ``name`` when one is declared. A healthy
match is left alone. A match in ``status: error`` or with a deletion in progress is stale:
the add waits for the deletion (deleting the data source first when it is in error). A
create whose cluster does not answer yet is *deferred*, not a change: the executor retries
it after package ``on_create`` has built the cluster (#1378).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..schema import DesiredSource

CREATE = "create"
DELETE = "delete"

# Only ``in_progress`` has been observed for ``operation.state``; these two are assumed to
# mean the deletion is over.
DELETION_DONE_STATES = frozenset({"completed", "failed"})

Reachable = Callable[[DesiredSource], bool]


def is_deleting(record: dict[str, Any]) -> bool:
    """Return True when AIQUM is deleting the data source."""
    op = record.get("operation")
    if not isinstance(op, dict):
        return False
    return (
        str(op.get("type") or "").lower() == "deletion"
        and str(op.get("state") or "").lower() not in DELETION_DONE_STATES
    )


def is_stale(record: dict[str, Any]) -> bool:
    """Return True when the data source is in error or being deleted."""
    return str(record.get("status") or "").lower() == "error" or is_deleting(record)


def failed_deletion(record: dict[str, Any]) -> bool:
    """Return True when the data source's last operation is a failed deletion."""
    op = record.get("operation")
    return (
        isinstance(op, dict)
        and str(op.get("type") or "").lower() == "deletion"
        and str(op.get("state") or "").lower() == "failed"
    )


def describe(record: dict[str, Any]) -> str:
    """Name a live data source for messages (never holds a credential)."""
    return f"'{record.get('name')}' (status {record.get('status')}: {record.get('status_message')})"


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def matches(desired: DesiredSource, record: dict[str, Any]) -> bool:
    """Return True when the live record is the declared data source."""
    if _norm(record.get("address")) == desired.address:
        return True
    return bool(desired.name) and _norm(record.get("name")) == _norm(desired.name)


@dataclass(frozen=True)
class Change:
    """One change to the live data sources."""

    kind: str
    resource_name: str
    key: str
    """Normalized address of the declared (or managed) data source."""
    desired: DesiredSource | None = None
    """The declaration a create is built from; ``None`` for an undeclared managed delete."""
    records: tuple[dict[str, Any], ...] = ()
    """Live records involved: the ones a delete removes, or the stale ones a create replaces."""


@dataclass
class SourceDiff:
    """What differs between the declared and the live data sources."""

    changes: list[Change] = field(default_factory=list)
    deferred: list[Change] = field(default_factory=list)
    """Creates whose cluster does not answer yet; not changes."""
    unmanaged: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """True when there is no change (deferred creates are not changes)."""
        return not self.changes

    def count(self, kind: str) -> int:
        """Return the number of changes of one kind."""
        return sum(1 for c in self.changes if c.kind == kind)


def _label(record: dict[str, Any]) -> str:
    return str(record.get("name") or record.get("address") or record.get("key") or "")


def compute_source_diff(
    desired: list[DesiredSource],
    live: list[dict[str, Any]],
    *,
    reachable: Reachable,
    add_only: bool = False,
    managed_names: dict[str, str] | None = None,
) -> SourceDiff:
    """Diff the declared data sources against AIQUM's live list.

    Args:
        desired: The declared data sources (``absent`` ones included).
        live: AIQUM's cluster data sources.
        reachable: Tells whether a data source's cluster answers on its address and port; asked
            only for creates.
        add_only: Suppress deletes (drift and filtered runs).
        managed_names: Managed rows by normalized address; only these undeclared live data
            sources are deleted (ADR-0018). ``None``: nothing undeclared is deleted.

    Returns:
        The diff. Declared data sources come first, in declaration order.
    """
    diff = SourceDiff()
    claimed: set[str] = set()
    declared_addresses = {d.address for d in desired}

    def claim(records: list[dict[str, Any]]) -> None:
        claimed.update(str(r.get("key") or id(r)) for r in records)

    for obj in desired:
        found = [r for r in live if matches(obj, r)]
        claim(found)
        if obj.absent:
            if found and not add_only:
                diff.changes.append(Change(DELETE, obj.resource_name, obj.key, obj, tuple(found)))
            continue
        if any(not is_stale(r) for r in found):
            continue
        change = Change(CREATE, obj.resource_name, obj.key, obj, tuple(found))
        if reachable(obj):
            diff.changes.append(change)
        else:
            diff.deferred.append(change)
    for record in live:
        if str(record.get("key") or id(record)) in claimed:
            continue
        address = _norm(record.get("address"))
        owner = (managed_names or {}).get(address)
        if owner is not None and address not in declared_addresses and not add_only:
            diff.changes.append(Change(DELETE, owner, address, None, (record,)))
        else:
            diff.unmanaged.append(_label(record))
    return diff
