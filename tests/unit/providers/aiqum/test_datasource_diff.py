"""The pure diff of declared AIQUM data sources against the live list."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.aiqum.components.datasource import (
    CREATE,
    DELETE,
    SourceDiff,
    compute_source_diff,
    is_deleting,
    is_stale,
)
from infrafoundry.providers.aiqum.schema import DesiredSource, desired_from_resources

from .conftest import record, source

pytestmark = pytest.mark.unit

ADDR = "192.0.2.80"
DELETING = {"type": "deletion", "state": "in_progress"}


def _diff(
    resources: list[ResourceConfig],
    live: list[dict[str, Any]],
    *,
    reachable: bool = True,
    add_only: bool = False,
    managed_names: dict[str, str] | None = None,
) -> SourceDiff:
    return compute_source_diff(
        desired_from_resources(resources),
        live,
        reachable=lambda _d: reachable,
        add_only=add_only,
        managed_names=managed_names,
    )


def test_healthy_match_by_address_or_by_name_is_a_no_op() -> None:
    assert _diff([source()], [record()]).is_empty
    assert _diff([source()], [record(address="198.51.100.9")]).is_empty  # name match
    assert _diff([source(name=None)], [record(name="other")]).is_empty  # address match


def test_missing_data_source_is_created() -> None:
    diff = _diff([source()], [])
    (change,) = diff.changes
    assert (change.kind, change.resource_name, change.key) == (CREATE, "cluster1-aiqum", ADDR)
    assert diff.deferred == []


def test_unreachable_create_is_deferred_and_not_a_change() -> None:
    diff = _diff([source()], [], reachable=False)
    assert diff.is_empty
    assert [c.resource_name for c in diff.deferred] == ["cluster1-aiqum"]


def test_reachability_is_asked_only_for_creates() -> None:
    asked: list[str] = []

    def reachable(desired: DesiredSource) -> bool:
        asked.append(desired.address)
        return True

    compute_source_diff(desired_from_resources([source()]), [record()], reachable=reachable)
    assert asked == []


def test_error_status_is_replaced_and_keeps_the_stale_record() -> None:
    stale = record(status="error")
    (change,) = _diff([source()], [stale]).changes
    assert change.kind == CREATE and change.records == (stale,)


def test_a_deletion_in_progress_is_waited_out_before_the_add() -> None:
    stale = record(operation=DELETING)
    assert is_deleting(stale) and is_stale(stale)
    (change,) = _diff([source()], [stale]).changes
    assert change.kind == CREATE and change.records == (stale,)


def test_a_healthy_source_beats_a_stale_duplicate() -> None:
    assert _diff([source()], [record(key="k1", status="error"), record(key="k2")]).is_empty


def test_finished_deletion_states_are_not_deleting() -> None:
    assert not is_deleting(record(operation={"type": "deletion", "state": "completed"}))
    assert not is_deleting(record(operation={"type": "addition", "state": "in_progress"}))


def test_absent_deletes_a_live_match_and_ignores_a_missing_one() -> None:
    (change,) = _diff([source(absent=True)], [record()]).changes
    assert change.kind == DELETE
    assert _diff([source(absent=True)], []).is_empty


def test_add_only_suppresses_deletes() -> None:
    assert _diff([source(absent=True)], [record()], add_only=True).is_empty


def test_managed_undeclared_source_is_deleted_and_others_are_listed_as_unmanaged() -> None:
    live = [record("mine", address="192.0.2.90"), record("theirs", address="192.0.2.91")]
    diff = _diff([], live, managed_names={"192.0.2.90": "old-row"})
    (change,) = diff.changes
    assert (change.kind, change.resource_name, change.key) == (DELETE, "old-row", "192.0.2.90")
    assert diff.unmanaged == ["theirs"]


def test_without_a_managed_set_nothing_undeclared_is_deleted() -> None:
    diff = _diff([], [record()])
    assert diff.is_empty and diff.unmanaged == ["cluster1"]


def test_managed_delete_is_suppressed_by_add_only() -> None:
    diff = _diff([], [record()], managed_names={ADDR: "old"}, add_only=True)
    assert diff.is_empty and diff.unmanaged == ["cluster1"]


def test_a_declared_source_is_never_listed_as_unmanaged_or_managed_delete() -> None:
    diff = _diff([source()], [record()], managed_names={ADDR: "cluster1-aiqum"})
    assert diff.is_empty and diff.unmanaged == []
