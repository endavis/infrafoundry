"""NTP server steps in the manager: ordering, apply, release, destroy, cutover (#1927)."""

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
    ntp,
    ntp_record,
    record,
    route,
    route_record,
)
from .test_cutover import NEW, NODE, OLD, _cutover_manager, _loader

pytestmark = pytest.mark.unit

OLD_SERVER = "ntp-old.example.com"
NEW_SERVER = "198.51.100.123"
OLD_GW = "192.0.2.254"
NEW_GW = "198.51.100.254"


@pytest.fixture(autouse=True)
def _clean_override() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def _fake(*servers: str, rows: list[dict[str, Any]] | None = None) -> FakeOntapService:
    fake = FakeOntapService(rows)
    fake.ntp_servers = [ntp_record(s) for s in servers]
    return fake


def _writes(fake: FakeOntapService) -> list[tuple[str, str | None]]:
    return [(c[0], c[1]) for c in fake.calls]


def test_a_plan_reads_ntp_once_and_only_when_it_is_in_play(tmp_path: Path) -> None:
    fake = _fake(OLD_SERVER)
    manager = manager_for(fake, tmp_path)
    manager.plan("test", [ntp()])
    assert fake.ntp_reads == 1
    manager.plan("test", [lif()])
    assert fake.ntp_reads == 1
    plan = manager.plan(
        "test", [lif()], managed_resources={"cluster.ntp.server": [ntp(server=NEW_SERVER)]}
    )
    assert fake.ntp_reads == 2 and plan.ntp.is_empty


def test_steps_run_after_every_lif_and_route_step(tmp_path: Path) -> None:
    fake = FakeOntapService(
        [record(), mgmt_record(address="192.0.2.77"), mgmt_record(NODE, address="192.0.2.11")]
    )
    fake.routes = [route_record(gateway=OLD_GW, uuid="uuid-old-route")]
    fake.ntp_servers = [ntp_record(OLD_SERVER)]
    plan = manager_for(fake, tmp_path).plan(
        "test",
        [
            lif(address="192.0.2.30"),
            mgmt_lif(address="192.0.2.77", netmask=25),
            mgmt_lif("n1", role="node", name=NODE, address="192.0.2.12"),
            route("new", gateway=NEW_GW),
            route("old", absent=True),
            ntp("new-ntp", server=NEW_SERVER),
            ntp("old-ntp", server=OLD_SERVER, absent=True),
        ],
    )
    kinds = [("ntp" if s.ntp else "route" if s.route else "lif", s.kind) for s in plan.steps]
    assert kinds[-2:] == [("ntp", "create"), ("ntp", "delete")]
    assert max(i for i, (t, _k) in enumerate(kinds) if t != "ntp") < len(kinds) - 2
    assert plan.summary_lines()[-1] == "cluster.ntp.server: 1 to create, 1 to delete"
    assert plan.counts["create"] >= 2 and plan.has_changes


def test_apply_sends_the_servers_and_names_the_outcomes(tmp_path: Path) -> None:
    fake = _fake(OLD_SERVER)
    manager = manager_for(fake, tmp_path)
    plan = manager.plan(
        "test", [ntp("new", server=NEW_SERVER), ntp("old", server=OLD_SERVER, absent=True)]
    )
    result = manager.apply("test", plan)
    assert result.success
    assert _writes(fake) == [("create_ntp", None), ("delete_ntp", OLD_SERVER)]
    assert fake.calls[0][2] == {"server": NEW_SERVER}
    assert {(o.address, o.action) for o in result.outcomes} == {
        ("ontap_cluster_ntp_server.new", "create"),
        ("ontap_cluster_ntp_server.old", "delete"),
    }
    assert result.counts == {"create": 1, "update": 0, "delete": 1}


def test_a_managed_server_dropped_from_the_yaml_is_deleted_and_released(tmp_path: Path) -> None:
    fake = _fake(OLD_SERVER)
    manager = manager_for(fake, tmp_path)
    managed = {"cluster.ntp.server": [ntp("gone", server=OLD_SERVER)]}
    result = manager.apply(
        "test", manager.plan("test", [ntp("keep", server=NEW_SERVER)], managed_resources=managed)
    )
    assert result.success
    assert _writes(fake) == [("create_ntp", None), ("delete_ntp", OLD_SERVER)]
    assert [o.resource_name for o in result.outcomes if o.action == "delete"] == ["gone"]
    assert result.released == [{"resource_type": "cluster.ntp.server", "name": "gone"}]


def test_an_unparsable_managed_server_is_neither_deleted_nor_released(tmp_path: Path) -> None:
    fake = _fake(OLD_SERVER)
    manager = manager_for(fake, tmp_path)
    broken = ResourceConfig(
        name="broken", type="cluster.ntp.server", provider="ontap", config={"server": "bad host!"}
    )
    plan = manager.plan(
        "test",
        [ntp("keep", server=OLD_SERVER)],
        managed_resources={"cluster.ntp.server": [broken]},
    )
    result = manager.apply("test", plan)
    assert result.success and fake.calls == [] and result.released == []


def test_drift_and_target_runs_never_delete_servers(tmp_path: Path) -> None:
    fake = _fake(OLD_SERVER)
    manager = manager_for(fake, tmp_path)
    managed = {"cluster.ntp.server": [ntp("gone", server=OLD_SERVER)]}
    resources = [ntp("keep", server=NEW_SERVER), ntp("old", server=OLD_SERVER, absent=True)]
    drift = manager.plan("test", resources, add_only=True, managed_resources=managed)
    assert [s.kind for s in drift.steps] == ["create"]
    targeted = manager.plan("test", resources, managed_resources=managed, target_resources=["keep"])
    assert [s.kind for s in targeted.steps] == ["create"]


def test_a_create_failure_names_the_server_and_the_completed_steps(tmp_path: Path) -> None:
    fake = _fake()
    fake.fail_on = lambda kind, fields: kind == "create_ntp" and fields["server"] == NEW_SERVER
    manager = manager_for(fake, tmp_path)
    resources = [ntp("a"), ntp("b", server=NEW_SERVER)]
    result = manager.apply("test", manager.plan("test", resources))
    assert not result.success and result.error is not None
    assert f"cluster.ntp.server '{NEW_SERVER}'" in result.error
    assert "1 step(s) completed before it:" in result.error
    assert "- create cluster.ntp.server 'ntp.example.com' (ntp)" in result.error


def test_plan_destroy_deletes_declared_live_servers(tmp_path: Path) -> None:
    fake = _fake(OLD_SERVER, NEW_SERVER)
    manager = manager_for(fake, tmp_path)
    plan = manager.plan_destroy(
        "test",
        [ntp("a", server=OLD_SERVER), ntp("b", server="ntp.example.net"), ntp("c", absent=True)],
    )
    assert [(s.kind, s.key) for s in plan.steps] == [("delete", (OLD_SERVER,))]
    result = manager.apply("test", plan)
    assert result.success and _writes(fake) == [("delete_ntp", OLD_SERVER)]


def test_resource_ids_include_ntp_servers(tmp_path: Path) -> None:
    fake = _fake(OLD_SERVER)
    ids = manager_for(fake, tmp_path).resource_ids(
        "test", [ntp("a", server=OLD_SERVER), ntp("b", server=NEW_SERVER)]
    )
    assert ids == {"a": OLD_SERVER}


def _mgmt_rows() -> list[dict[str, Any]]:
    return [mgmt_record(), mgmt_record(NODE, address="192.0.2.11")]


def _new_rows() -> list[dict[str, Any]]:
    return [mgmt_record(address=NEW), mgmt_record(NODE, address="192.0.2.12")]


def test_the_cutover_runs_the_ntp_steps_at_the_new_address(tmp_path: Path) -> None:
    old = _fake(OLD_SERVER, rows=_mgmt_rows())
    new = _fake(OLD_SERVER, rows=_new_rows())
    manager, built, _ = _cutover_manager(tmp_path, old, new)
    resources = [
        mgmt_lif(address=NEW),
        mgmt_lif("n1", role="node", name=NODE, address="192.0.2.12"),
        ntp("new", server=NEW_SERVER),
        ntp("old", server=OLD_SERVER, absent=True),
    ]
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        plan = manager.plan("test", resources)
        assert not plan.refusals and plan.cutover == (OLD, NEW)
        result = manager.apply("test", plan)
        released = connect_address_for("ontap") is None
    assert result.success and result.cutover_to == NEW and released
    assert _writes(old) == [("update", f"uuid-{NODE}"), ("update", "uuid-cluster_mgmt")]
    assert _writes(new) == [("create_ntp", None), ("delete_ntp", OLD_SERVER)]
    assert built == [old, new, new] and len(result.completed) == 4
