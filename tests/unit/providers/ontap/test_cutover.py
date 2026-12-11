"""Management LIF steps, ordering and the connect-address cutover (#1915)."""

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
from infrafoundry.providers._netapp.ontap import OntapConnectionError
from infrafoundry.providers.ontap.components.manager import OntapManager
from infrafoundry.providers.ontap.settings import OntapSettings

from .conftest import (
    SETTINGS,
    FakeOntapService,
    lif,
    manager_for,
    mgmt_lif,
    mgmt_record,
    record,
)

pytestmark = pytest.mark.unit

OLD = "192.0.2.1"
NEW = "192.0.2.50"
NODE = "cluster1-01_mgmt1"
RESOLVE = {"cluster1.example.com": NEW, "192.0.2.1": OLD}


@pytest.fixture(autouse=True)
def _clean_override() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def _rows() -> list[dict[str, Any]]:
    return [mgmt_record(), mgmt_record(NODE, address="192.0.2.11")]


def _resources(cluster: str = OLD) -> list[ResourceConfig]:
    return [
        mgmt_lif(address=cluster),
        mgmt_lif("n1", role="node", name=NODE, address="192.0.2.12"),
    ]


def test_steps_run_data_then_node_then_cluster_last(tmp_path: Path) -> None:
    fake = FakeOntapService(
        [record(), mgmt_record(address="192.0.2.77"), mgmt_record(NODE, address="192.0.2.11")]
    )
    manager = manager_for(fake, tmp_path)
    plan = manager.plan(
        "test",
        [
            lif(address="192.0.2.30"),
            mgmt_lif(address="192.0.2.77", netmask=25),
            mgmt_lif("n1", role="node", name=NODE, address="192.0.2.12"),
        ],
    )
    assert not plan.refusals
    assert [(s.management, s.key) for s in plan.steps] == [
        (False, ("svm1", "lif1")),
        (True, ("node", NODE)),
        (True, ("cluster", "cluster_mgmt")),
    ]


def test_a_management_only_plan_has_changes_and_skips_the_data_read(tmp_path: Path) -> None:
    fake = FakeOntapService(_rows())
    plan = manager_for(fake, tmp_path).plan("test", [_resources()[1]])
    assert plan.has_changes and fake.reads == [] and fake.mgmt_reads == 1
    assert plan.counts["update"] == 1
    assert plan.summary_lines() == ["network.ip.management_interface: 1 to update"]


def test_the_connection_lif_is_refused_without_the_override(tmp_path: Path) -> None:
    fake = FakeOntapService(_rows())
    manager = manager_for(fake, tmp_path)
    result = manager.apply("test", manager.plan("test", [mgmt_lif(address=NEW)]))
    assert result.refusals and fake.calls == []


def _cutover_manager(
    tmp_path: Path, old: FakeOntapService, new: FakeOntapService
) -> tuple[OntapManager, list[FakeOntapService], list[float]]:
    built: list[FakeOntapService] = []
    queue = [old, new, new]
    sleeps: list[float] = []

    def factory(_settings: OntapSettings) -> FakeOntapService:
        built.append(queue[len(built)])
        return built[-1]

    clock = [0.0]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    manager = OntapManager(
        tmp_path,
        factory,
        lambda host: RESOLVE.get(host),
        sleep=sleep,
        monotonic=lambda: clock[0],
    )
    return manager, built, sleeps


def _with_override() -> Any:
    override = SETTINGS.__class__(
        host=OLD,
        username=SETTINGS.username,
        password=SETTINGS.password,
        fingerprint=SETTINGS.fingerprint,
        api_spec_dir=SETTINGS.api_spec_dir,
        configured_host="cluster1.example.com",
    )
    return override


def _loader(calls: list[bool]) -> Any:
    def load(_dir: Path, _env: str) -> OntapSettings:
        calls.append(connect_address_for("ontap") is not None)
        return _with_override() if connect_address_for("ontap") else SETTINGS

    return load


def test_the_cutover_sends_the_cluster_lif_last_then_polls_the_new_address(
    tmp_path: Path,
) -> None:
    old = FakeOntapService(_rows())
    new = FakeOntapService([mgmt_record(address=NEW), mgmt_record(NODE, address="192.0.2.12")])
    manager, built, _ = _cutover_manager(tmp_path, old, new)
    loads: list[bool] = []
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader(loads),
        ),
    ):
        plan = manager.plan("test", _resources(NEW))
        assert plan.cutover == (OLD, NEW) and not plan.refusals
        result = manager.apply("test", plan)
        released = connect_address_for("ontap") is None
    assert result.success and result.cutover_to == NEW and released
    assert [c[1] for c in old.calls] == [f"uuid-{NODE}", "uuid-cluster_mgmt"]
    assert len(result.completed) == 2 and loads == [True, False]
    assert built == [old, new]
    # the next use of the manager builds a fresh service at the new address
    assert "test" not in manager._services


def test_a_lost_connection_on_the_cluster_patch_still_cuts_over(tmp_path: Path) -> None:
    class Dropping(FakeOntapService):
        def update_interface(self, uuid: str, **fields: Any) -> None:
            super().update_interface(uuid, **fields)
            if uuid == "uuid-cluster_mgmt":
                raise OntapConnectionError("connection dropped")

    old = Dropping(_rows())
    new = FakeOntapService([mgmt_record(address=NEW), mgmt_record(NODE, address="192.0.2.12")])
    manager, _, _ = _cutover_manager(tmp_path, old, new)
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        result = manager.apply("test", manager.plan("test", _resources(NEW)))
        released = connect_address_for("ontap") is None
    assert result.success and result.cutover_to == NEW and released


def test_a_node_step_failure_keeps_the_override_and_never_patches_the_cluster_lif(
    tmp_path: Path,
) -> None:
    old = FakeOntapService(_rows(), fail_on=lambda kind, f: "ip.address" in f and kind == "update")
    manager, built, _ = _cutover_manager(tmp_path, old, FakeOntapService())
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        result = manager.apply("test", manager.plan("test", _resources(NEW)))
        kept = connect_address_for("ontap") == OLD
    assert not result.success and result.failed is not None and kept
    assert old.calls == [] and built == [old]


def test_a_poll_timeout_returns_the_recovery_hint(tmp_path: Path) -> None:
    old = FakeOntapService(_rows())
    still_old = FakeOntapService(_rows())
    manager, _, sleeps = _cutover_manager(tmp_path, old, still_old)
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        result = manager.apply("test", manager.plan("test", _resources(NEW)))
    assert not result.success and result.cutover_to is None and sleeps
    assert result.error is not None and "--connect-address ontap=192.0.2.1" in result.error
    assert [s.key[1] for s in result.completed] == [NODE]


def test_plan_destroy_never_touches_management_lifs(tmp_path: Path) -> None:
    fake = FakeOntapService([record(), *_rows()])
    manager = manager_for(fake, tmp_path)
    plan = manager.plan_destroy("test", [lif(), *_resources()])
    assert [s.kind for s in plan.steps] == ["delete"] and not any(s.management for s in plan.steps)
    assert fake.mgmt_reads == 0


def test_a_management_row_that_left_the_yaml_is_released_never_deleted(tmp_path: Path) -> None:
    fake = FakeOntapService(_rows())
    manager = manager_for(fake, tmp_path)
    old_row = mgmt_lif("gone", role="node", name=NODE)
    managed = {"network.ip.management_interface": [old_row]}
    plan = manager.plan("test", [mgmt_lif()], managed_resources=managed)
    result = manager.apply("test", plan)
    assert result.success and fake.calls == []
    assert result.released == [{"resource_type": "network.ip.management_interface", "name": "gone"}]


def test_resource_ids_include_management_lifs(tmp_path: Path) -> None:
    fake = FakeOntapService([record(), *_rows()])
    ids = manager_for(fake, tmp_path).resource_ids("test", [lif(), *_resources()])
    assert ids == {
        "lif1": "uuid-svm1-lif1",
        "cluster_mgmt": "uuid-cluster_mgmt",
        "n1": f"uuid-{NODE}",
    }
