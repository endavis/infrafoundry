"""Route steps in the manager: ordering, apply, release, destroy and the cutover (#1923)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.connect_address import (
    connect_address_for,
    connect_addresses,
    reset_for_tests,
)
from infrafoundry.core.provider import ResourceConfig

from .conftest import (
    FakeOntapService,
    lif,
    manager_for,
    mgmt_lif,
    mgmt_record,
    record,
    route,
    route_record,
)
from .test_cutover import NEW, NODE, OLD, _cutover_manager, _loader

pytestmark = pytest.mark.unit

OLD_GW = "192.0.2.254"
NEW_GW = "198.51.100.254"
OLD_ROUTE = route_record(gateway=OLD_GW, uuid="uuid-old-route")


@pytest.fixture(autouse=True)
def _clean_override() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def _fake(*routes: dict[str, Any], rows: list[dict[str, Any]] | None = None) -> FakeOntapService:
    fake = FakeOntapService(rows)
    fake.routes = list(routes)
    return fake


def _writes(fake: FakeOntapService) -> list[tuple[str, str | None]]:
    return [(c[0], c[1]) for c in fake.calls]


def test_a_plan_reads_routes_once_and_only_when_they_are_in_play(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE)
    manager = manager_for(fake, tmp_path)
    manager.plan("test", [route()])
    assert fake.route_reads == 1
    manager.plan("test", [lif()])
    assert fake.route_reads == 1
    plan = manager.plan(
        "test", [lif()], managed_resources={"network.ip.route": [route(gateway=NEW_GW)]}
    )
    assert fake.route_reads == 2 and plan.routes.is_empty


def test_steps_run_data_node_route_creates_cluster_then_route_deletes(tmp_path: Path) -> None:
    fake = _fake(
        OLD_ROUTE,
        rows=[record(), mgmt_record(address="192.0.2.77"), mgmt_record(NODE, address="192.0.2.11")],
    )
    plan = manager_for(fake, tmp_path).plan(
        "test",
        [
            lif(address="192.0.2.30"),
            mgmt_lif(address="192.0.2.77", netmask=25),
            mgmt_lif("n1", role="node", name=NODE, address="192.0.2.12"),
            route("new", gateway=NEW_GW),
            route("new-svm", svm="svm1", gateway=NEW_GW),
            route("old", absent=True),
        ],
    )
    assert not plan.refusals
    assert [(s.kind, s.key) for s in plan.steps] == [
        ("update", ("svm1", "lif1")),
        ("update", ("node", NODE)),
        ("create", ("", "0.0.0.0/0", NEW_GW)),
        ("create", ("svm1", "0.0.0.0/0", NEW_GW)),
        ("update", ("cluster", "cluster_mgmt")),
        ("delete", ("", "0.0.0.0/0", OLD_GW)),
    ]


def test_apply_sends_the_routes_and_names_the_outcomes(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE)
    manager = manager_for(fake, tmp_path)
    plan = manager.plan("test", [route("new", gateway=NEW_GW), route("old", absent=True)])
    assert plan.summary_lines() == ["network.ip.route: 1 to create, 1 to delete"]
    result = manager.apply("test", plan)
    assert result.success
    assert fake.calls[0][2] == {
        "destination.address": "0.0.0.0",
        "destination.netmask": "0",
        "gateway": NEW_GW,
    }
    assert _writes(fake)[1] == ("delete_route", "uuid-old-route")
    assert {(o.address, o.action) for o in result.outcomes} == {
        ("ontap_network_ip_route.new", "create"),
        ("ontap_network_ip_route.old", "delete"),
    }
    assert result.counts == {"create": 1, "update": 0, "delete": 1}


def test_a_managed_route_dropped_from_the_yaml_is_deleted_and_released(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE)
    manager = manager_for(fake, tmp_path)
    managed = {"network.ip.route": [route("gone", gateway=OLD_GW)]}
    keep = route("keep", gateway=NEW_GW)
    result = manager.apply("test", manager.plan("test", [keep], managed_resources=managed))
    assert result.success
    assert _writes(fake) == [("create_route", None), ("delete_route", "uuid-old-route")]
    assert [o.resource_name for o in result.outcomes if o.action == "delete"] == ["gone"]
    assert result.released == [{"resource_type": "network.ip.route", "name": "gone"}]


def test_an_unparsable_managed_route_is_neither_deleted_nor_released(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE)
    manager = manager_for(fake, tmp_path)
    broken = ResourceConfig(
        name="broken", type="network.ip.route", provider="ontap", config={"gateway": "x"}
    )
    plan = manager.plan(
        "test",
        [route("keep", gateway=OLD_GW)],
        managed_resources={"network.ip.route": [broken]},
    )
    result = manager.apply("test", plan)
    assert result.success and fake.calls == [] and result.released == []


def test_drift_and_target_runs_never_delete_routes(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE)
    manager = manager_for(fake, tmp_path)
    managed = {"network.ip.route": [route("gone", gateway=OLD_GW)]}
    resources = [route("keep", gateway=NEW_GW), route("old", absent=True)]
    drift = manager.plan("test", resources, add_only=True, managed_resources=managed)
    assert [s.kind for s in drift.steps] == ["create"]
    targeted = manager.plan("test", resources, managed_resources=managed, target_resources=["keep"])
    assert [s.kind for s in targeted.steps] == ["create"]


def test_a_lockout_refusal_makes_no_writes(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE)
    manager = manager_for(fake, tmp_path)
    result = manager.apply("test", manager.plan("test", [route("old", absent=True)]))
    assert result.refusals and not result.success and fake.calls == []


def test_a_route_create_failure_names_the_route_and_the_completed_steps(tmp_path: Path) -> None:
    fake = _fake()
    fake.fail_on = lambda kind, _f: kind == "create_route"
    manager = manager_for(fake, tmp_path)
    resources = [route("a"), route("b", gateway=NEW_GW, destination="198.51.100.0/24")]
    result = manager.apply("test", manager.plan("test", resources))
    assert not result.success and result.error is not None
    assert "network.ip.route 'cluster:0.0.0.0/0 via 192.0.2.254'" in result.error
    assert "No step completed before it." in result.error


def test_plan_destroy_deletes_declared_live_routes_with_the_lockout(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE, route_record(gateway=NEW_GW))
    manager = manager_for(fake, tmp_path)
    both = manager.plan_destroy(
        "test", [route("a", gateway=OLD_GW), route("b", gateway=NEW_GW), route("gone", absent=True)]
    )
    assert [s.kind for s in both.steps] == ["delete", "delete"] and both.refusals
    only = manager.plan_destroy("test", [route("a", gateway=OLD_GW)])
    assert [s.key[2] for s in only.steps] == [OLD_GW] and not only.refusals


def test_resource_ids_include_route_uuids(tmp_path: Path) -> None:
    fake = _fake(OLD_ROUTE)
    ids = manager_for(fake, tmp_path).resource_ids(
        "test", [route("a", gateway=OLD_GW), route("b", gateway=NEW_GW)]
    )
    assert ids == {"a": "uuid-old-route"}


def _cutover_resources() -> list[ResourceConfig]:
    return [
        mgmt_lif(address=NEW),
        mgmt_lif("n1", role="node", name=NODE, address="192.0.2.12"),
        route("new", gateway=NEW_GW),
        route("old", absent=True),
    ]


def _mgmt_rows() -> list[dict[str, Any]]:
    return [mgmt_record(), mgmt_record(NODE, address="192.0.2.11")]


def _new_rows() -> list[dict[str, Any]]:
    return [mgmt_record(address=NEW), mgmt_record(NODE, address="192.0.2.12")]


def test_the_cutover_creates_the_route_first_and_deletes_the_old_one_at_the_new_address(
    tmp_path: Path,
) -> None:
    old = _fake(OLD_ROUTE, rows=_mgmt_rows())
    new = _fake(OLD_ROUTE, rows=_new_rows())
    manager, built, _ = _cutover_manager(tmp_path, old, new)
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        plan = manager.plan("test", _cutover_resources())
        assert not plan.refusals and plan.cutover == (OLD, NEW)
        result = manager.apply("test", plan)
        released = connect_address_for("ontap") is None
    assert result.success and result.cutover_to == NEW and released
    assert _writes(old) == [
        ("update", f"uuid-{NODE}"),
        ("create_route", None),
        ("update", "uuid-cluster_mgmt"),
    ]
    assert _writes(new) == [("delete_route", "uuid-old-route")]
    assert built == [old, new, new] and len(result.completed) == 4


def test_a_route_create_failure_stops_the_cutover_before_the_cluster_patch(
    tmp_path: Path,
) -> None:
    old = _fake(OLD_ROUTE, rows=_mgmt_rows())
    old.fail_on = lambda kind, _f: kind == "create_route"
    manager, built, _ = _cutover_manager(tmp_path, old, _fake())
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        result = manager.apply("test", manager.plan("test", _cutover_resources()))
        kept = connect_address_for("ontap") == OLD
    assert not result.success and kept and built == [old]
    assert [c[0] for c in old.calls] == ["update"]


def test_a_failed_route_delete_after_the_poll_is_reported_and_the_cutover_stands(
    tmp_path: Path,
) -> None:
    old = _fake(OLD_ROUTE, rows=_mgmt_rows())
    new = _fake(OLD_ROUTE, rows=_new_rows())
    new.fail_on = lambda kind, _f: kind == "delete_route"
    manager, _, _ = _cutover_manager(tmp_path, old, new)
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        result = manager.apply("test", manager.plan("test", _cutover_resources()))
    assert not result.success and result.failed is not None and result.failed.route
    assert result.cutover_to == NEW
