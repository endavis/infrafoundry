"""Pure diff of declared routes against live routes (#1923)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.ontap import route_schema
from infrafoundry.providers.ontap.components.route import RouteDiff, compute_route_diff

from .conftest import route, route_record

pytestmark = pytest.mark.unit

OLD_GW = "192.0.2.254"
NEW_GW = "198.51.100.254"


def _diff(
    resources: list[ResourceConfig],
    rows: list[dict[str, Any]],
    *,
    add_only: bool = False,
    managed: set[route_schema.RouteKey] | None = None,
    scopes: set[str] | None = None,
) -> RouteDiff:
    return compute_route_diff(
        route_schema.desired_from_resources(resources),
        rows,
        add_only=add_only,
        managed_keys=managed,
        report_scopes={""} if scopes is None else scopes,
    )


def _kinds(diff: RouteDiff) -> list[tuple[str, str]]:
    return [(c.kind, c.key[2]) for c in diff.changes]


def test_a_converged_route_plans_nothing() -> None:
    diff = _diff([route()], [route_record()])
    assert diff.is_empty and not diff.unmanaged and not diff.refusals


def test_a_missing_route_is_a_create() -> None:
    assert _kinds(_diff([route()], [])) == [("create", OLD_GW)]


def test_absent_deletes_a_live_route_unless_add_only() -> None:
    rows = [route_record(), route_record(gateway=NEW_GW)]
    resources = [route(absent=True), route("keep", gateway=NEW_GW)]
    assert _kinds(_diff(resources, rows)) == [("delete", OLD_GW)]
    skipped = _diff(resources, rows, add_only=True)
    assert skipped.is_empty
    assert skipped.unmanaged == [
        f"cluster:0.0.0.0/0 via {OLD_GW} (absent: true, skipped: add-only)"
    ]


def test_a_gateway_change_of_a_managed_route_is_a_create_plus_a_delete() -> None:
    old_key = ("", "0.0.0.0/0", OLD_GW)
    diff = _diff([route(gateway=NEW_GW)], [route_record()], managed={old_key})
    assert sorted(_kinds(diff)) == [("create", NEW_GW), ("delete", OLD_GW)]
    assert not diff.refusals


def test_an_undeclared_route_is_kept_in_a_reported_scope_only() -> None:
    other = route_record("198.51.100.0/24", gateway=OLD_GW)
    svm_row = route_record(svm="svm1")
    diff = _diff([route()], [route_record(), other, svm_row])
    assert diff.is_empty
    assert diff.unmanaged == [f"cluster:198.51.100.0/24 via {OLD_GW}"]


def test_drift_runs_never_delete_a_managed_route() -> None:
    old_key = ("", "0.0.0.0/0", OLD_GW)
    diff = _diff([route(gateway=NEW_GW)], [route_record()], add_only=True, managed={old_key})
    assert _kinds(diff) == [("create", NEW_GW)]


def test_deleting_the_only_cluster_default_route_is_refused() -> None:
    [refusal] = _diff([route(absent=True)], [route_record()]).refusals
    assert "refusing to delete cluster route" in refusal and "0.0.0.0/0" in refusal


def test_a_replacement_in_the_plan_or_live_avoids_the_refusal() -> None:
    replaced = _diff([route(absent=True), route("new", gateway=NEW_GW)], [route_record()])
    assert not replaced.refusals
    live = _diff([route(absent=True)], [route_record(), route_record(gateway=NEW_GW)])
    assert not live.refusals


def test_an_svm_scope_delete_is_never_refused() -> None:
    diff = _diff([route(svm="svm1", absent=True)], [route_record(svm="svm1")], scopes={"svm1"})
    assert _kinds(diff) == [("delete", OLD_GW)] and not diff.refusals
