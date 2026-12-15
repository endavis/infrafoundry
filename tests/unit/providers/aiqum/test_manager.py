"""AiqumManager: plan, apply, destroy, deferral and the waits, against a stateful fake."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.connect_address import connect_addresses, reset_for_tests
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.aiqum.components.manager import AiqumManager

from .conftest import ADDRESS, PASSWORD, FakeAiqumService, FakeClock, manager_for, record, source

pytestmark = pytest.mark.unit

DELETING = {"type": "deletion", "state": "in_progress"}
MANAGED = {"admin.datasources.cluster": [source("old-row", address="192.0.2.90")]}


def test_create_adds_the_data_source_with_the_resolved_password(tmp_path: Path) -> None:
    fake = FakeAiqumService()
    manager = manager_for(fake, tmp_path)
    plan = manager.plan("test", [source()])
    assert plan.counts == {"create": 1, "update": 0, "delete": 0}
    assert fake.calls == []  # plan writes nothing
    result = manager.apply("test", plan)
    assert result.success and fake.writes == ["add"]
    assert fake.added == [
        {"address": ADDRESS, "username": "admin", "password": PASSWORD, "port": 443}
    ]
    assert [(o.action, o.resource_name) for o in result.outcomes] == [("create", "cluster1-aiqum")]
    assert result.outcomes[0].address == "aiqum_admin_datasources_cluster.cluster1-aiqum"


def test_second_apply_is_a_no_op(fake: FakeAiqumService, tmp_path: Path) -> None:
    manager = manager_for(fake, tmp_path)
    plan = manager.plan("test", [source()])
    assert not plan.has_changes and plan.summary_lines() == []
    result = manager.apply("test", plan)
    assert result.success and fake.calls == [] and result.outcomes == []


def test_nothing_declared_and_nothing_managed_never_connects(tmp_path: Path) -> None:
    def boom(_settings: object) -> FakeAiqumService:
        raise AssertionError("must not connect")

    manager = AiqumManager(tmp_path, boom)
    assert not manager.plan("test", []).has_changes


def test_absent_deletes_and_does_not_wait_outside_destroy(tmp_path: Path) -> None:
    fake = FakeAiqumService([record()], delete_polls=5)
    clock = FakeClock()
    manager = manager_for(fake, tmp_path, clock=clock)
    result = manager.apply("test", manager.plan("test", [source(absent=True, password=None)]))
    assert result.success and fake.writes == ["delete"] and clock.sleeps == []


def test_managed_set_delete_releases_the_row(tmp_path: Path) -> None:
    fake = FakeAiqumService([record("gone", address="192.0.2.90", key="k90")])
    manager = manager_for(fake, tmp_path)
    plan = manager.plan("test", [], managed_resources=MANAGED)
    result = manager.apply("test", plan)
    assert fake.writes == ["delete"]
    assert [(o.action, o.resource_name) for o in result.outcomes] == [("delete", "old-row")]
    assert result.released == [{"resource_type": "admin.datasources.cluster", "name": "old-row"}]


def test_unmanaged_sources_are_kept_and_listed(fake: FakeAiqumService, tmp_path: Path) -> None:
    manager = manager_for(fake, tmp_path)
    plan = manager.plan("test", [source("x", address="192.0.2.99", name="x")])
    assert plan.unmanaged == {"admin.datasources.cluster": ["cluster1"]}
    assert "1 unmanaged (kept)" in plan.summary_lines()[0]
    assert manager.apply("test", plan).success and "delete" not in fake.writes


def test_add_only_and_target_resources_never_delete(tmp_path: Path) -> None:
    fake = FakeAiqumService([record()])
    manager = manager_for(fake, tmp_path)
    absent = source(absent=True, password=None)
    assert not manager.plan("test", [absent], add_only=True).has_changes
    assert not manager.plan("test", [absent], target_resources=["cluster1-aiqum"]).has_changes
    assert not manager.plan("test", [absent], target_resources=["other"]).has_changes


def test_error_status_is_replaced_by_delete_wait_then_add(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(status="error")], delete_polls=2)
    manager = manager_for(fake, tmp_path)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert result.success and fake.writes == ["delete", "add"]
    assert any("removed stale AIQUM data source" in w for w in result.warnings)
    assert [(o.action, o.resource_name) for o in result.outcomes] == [("create", "cluster1-aiqum")]


def test_a_deletion_in_progress_is_waited_out_without_a_second_delete(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(operation=DELETING)])
    fake.countdown["key-cluster1"] = 2
    manager = manager_for(fake, tmp_path)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert result.success and fake.writes == ["add"]
    assert any("waited for AIQUM to finish deleting" in w for w in result.warnings)


def test_a_wait_that_outlasts_the_bound_fails_with_rerun_advice(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(operation=DELETING)])
    fake.countdown["key-cluster1"] = 10_000
    manager = manager_for(fake, tmp_path, delete_wait=60)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert not result.success and "add" not in fake.writes
    assert result.error is not None
    assert "still deleting" in result.error and "re-run apply" in result.error


def test_failed_deletion_mid_wait_is_retried_once_then_reported(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(status="error")])
    states: list[dict[str, str]] = []

    def stubborn_delete(key: str) -> None:
        fake.calls.append(("delete", key))
        states[:] = [
            {"type": "deletion", "state": "in_progress", "start_time": f"t{len(fake.calls)}a"},
            {"type": "deletion", "state": "failed", "start_time": f"t{len(fake.calls)}b"},
        ]

    original_list = fake.list_cluster_sources

    def list_with_progress() -> list[dict[str, Any]]:
        rows = original_list()
        if states:
            rows[0]["operation"] = states.pop(0)
        return rows

    fake.delete_cluster_source = stubborn_delete  # type: ignore[method-assign]
    fake.list_cluster_sources = list_with_progress  # type: ignore[method-assign]
    manager = manager_for(fake, tmp_path)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert not result.success and result.error is not None
    assert "failed again after a retry" in result.error and "by hand" in result.error
    assert fake.writes.count("delete") == 2 and "add" not in fake.writes


def test_a_delete_error_with_the_source_gone_counts_as_removed(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(status="error")])
    clock = FakeClock()

    def delete_then_error(key: str) -> None:
        fake.calls.append(("delete", key))
        fake.rows = []
        from infrafoundry.providers._netapp.aiqum import AiqumAPIError

        raise AiqumAPIError("AIQUM rejected the request (HTTP 500): boom")

    fake.delete_cluster_source = delete_then_error  # type: ignore[method-assign]
    manager = manager_for(fake, tmp_path, clock=clock)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert result.success and fake.writes == ["delete", "add"]


def test_a_delete_error_with_the_source_still_there_fails(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(status="error")], fail_delete=True)
    clock = FakeClock()
    manager = manager_for(fake, tmp_path, clock=clock)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert not result.success and result.failed is not None
    assert "HTTP 500" in (result.error or "") and "add" not in fake.writes
    assert clock.sleeps == [10.0, 10.0]  # three read-backs, 10 s apart


def test_a_conflict_on_add_counts_as_present(tmp_path: Path) -> None:
    fake = FakeAiqumService(conflict=True)
    manager = manager_for(fake, tmp_path)
    assert manager.apply("test", manager.plan("test", [source()])).success


def test_apply_stops_at_the_first_error(tmp_path: Path) -> None:
    fake = FakeAiqumService(fail_add=True)
    manager = manager_for(fake, tmp_path)
    resources = [
        source("a", address="192.0.2.1", name="a"),
        source("b", address="192.0.2.2", name="b"),
    ]
    result = manager.apply("test", manager.plan("test", resources))
    assert not result.success and result.error is not None
    assert "step 1 of 2" in result.error and "No step completed before it." in result.error
    assert result.released == []


def test_secret_uri_passwords_resolve_through_the_environment_secrets(tmp_path: Path) -> None:
    from unittest.mock import patch

    fake = FakeAiqumService()
    manager = AiqumManager(tmp_path, lambda _s: fake, probe=lambda _a, _p: True)
    resource = source(password="secret://env_secrets/aiqum/cluster")
    env = _env_with({"aiqum": {"cluster": PASSWORD}})
    with patch("infrafoundry.core.config.ConfigManager.load_environment", return_value=env):
        result = manager.apply("test", manager.plan("test", [resource]))
    assert result.success and fake.added[0]["password"] == PASSWORD


def _env_with(secrets: dict[str, object]):  # type: ignore[no-untyped-def]
    from .conftest import make_env

    return make_env({}, secrets)


def test_package_passwords_resolve_from_the_package_secrets(tmp_path: Path) -> None:
    fake = FakeAiqumService()
    manager = AiqumManager(tmp_path, lambda _s: fake, probe=lambda _a, _p: True)
    resource = source().model_copy(
        update={"package_path": "p", "package_secrets": {"ontap_password": PASSWORD}}
    )
    assert manager.apply("test", manager.plan("test", [resource])).success
    assert fake.added[0]["password"] == PASSWORD


def test_a_package_password_that_is_a_secret_uri_sends_the_resolved_value(
    tmp_path: Path,
) -> None:
    from unittest.mock import patch

    fake = FakeAiqumService()
    manager = AiqumManager(tmp_path, lambda _s: fake, probe=lambda _a, _p: True)
    resource = source().model_copy(
        update={
            "package_path": "p",
            "package_secrets": {"ontap_password": "secret://env_secrets/aiqum/cluster"},
        }
    )
    env = _env_with({"aiqum": {"cluster": PASSWORD}})
    with patch("infrafoundry.core.config.ConfigManager.load_environment", return_value=env):
        result = manager.apply("test", manager.plan("test", [resource]))
    assert result.success and fake.added[0]["password"] == PASSWORD


def test_an_unresolvable_package_password_uri_fails_without_a_value(tmp_path: Path) -> None:
    from unittest.mock import patch

    fake = FakeAiqumService()
    manager = AiqumManager(tmp_path, lambda _s: fake, probe=lambda _a, _p: True)
    resource = source().model_copy(
        update={
            "package_path": "p",
            "package_secrets": {"ontap_password": "secret://env_secrets/aiqum/missing"},
        }
    )
    env = _env_with({"aiqum": {"cluster": PASSWORD}})
    with patch("infrafoundry.core.config.ConfigManager.load_environment", return_value=env):
        result = manager.apply("test", manager.plan("test", [resource]))
    assert not result.success and fake.writes == []
    assert "package.ontap_password" in (result.error or "")
    assert PASSWORD not in (result.error or "")


def test_an_unresolvable_package_password_fails_without_a_value(tmp_path: Path) -> None:
    fake = FakeAiqumService()
    manager = AiqumManager(tmp_path, lambda _s: fake, probe=lambda _a, _p: True)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert not result.success and fake.writes == []
    assert "package.ontap_password" in (result.error or "")


def test_the_password_never_reaches_logs_results_or_reprs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake = FakeAiqumService(fail_add=True)
    manager = manager_for(fake, tmp_path)
    plan = manager.plan("test", [source()])
    result = manager.apply("test", plan)
    blob = " ".join([caplog.text, repr(plan), repr(result), str(result.error), repr(plan.steps)])
    assert PASSWORD not in blob


# -- deferral (#1378) ----------------------------------------------------------------


def test_an_unreachable_create_is_deferred_sends_no_write_and_is_not_a_change(
    tmp_path: Path,
) -> None:
    fake = FakeAiqumService()
    manager = manager_for(fake, tmp_path, reachable=False)
    plan = manager.plan("test", [source()])
    assert not plan.has_changes and plan.deferred == ["cluster1-aiqum"]
    assert plan.summary_lines() == [
        "admin.datasources.cluster 'cluster1-aiqum': deferred until the cluster answers "
        "(retried after on_create)"
    ]
    result = manager.apply("test", plan)
    assert result.success and fake.calls == [] and result.deferred == ["cluster1-aiqum"]
    assert result.outcomes == [] and result.counts["create"] == 0
    assert any("deferred until after on_create" in w for w in result.warnings)


def test_the_first_pass_does_not_wait_for_the_cluster(tmp_path: Path) -> None:
    clock = FakeClock()
    manager = manager_for(FakeAiqumService(), tmp_path, reachable=False, clock=clock)
    manager.apply("test", manager.plan("test", [source()]))
    assert clock.sleeps == []


def test_the_retry_creates_once_the_cluster_answers_on_the_third_poll(tmp_path: Path) -> None:
    fake = FakeAiqumService()
    clock = FakeClock()
    probes: list[str] = []

    def probe(address: str, _port: int) -> bool:
        probes.append(address)
        return len(probes) >= 4  # one in plan, then polls 1 and 2 fail, poll 3 answers

    manager = manager_for(fake, tmp_path, reachable=probe, clock=clock)
    plan = manager.plan("test", [source()])
    assert plan.deferred
    result = manager.apply("test", plan, retry_deferred=True)
    assert result.success and fake.writes == ["add"] and result.deferred == []
    assert clock.sleeps == [10.0, 10.0]
    assert [o.action for o in result.outcomes] == ["create"]


def test_the_retry_defers_again_when_the_cluster_never_answers(tmp_path: Path) -> None:
    fake = FakeAiqumService()
    clock = FakeClock()
    manager = manager_for(fake, tmp_path, reachable=False, clock=clock)
    result = manager.apply("test", manager.plan("test", [source()]), retry_deferred=True)
    assert result.success and fake.calls == [] and result.deferred == ["cluster1-aiqum"]
    assert clock.now >= 300 and clock.sleeps[0] == 10.0
    assert any("the next apply adds it" in w for w in result.warnings)


# -- destroy -------------------------------------------------------------------------


def test_destroy_deletes_the_declared_source_and_waits_for_the_deletion(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(), record("other", address="192.0.2.99")], delete_polls=3)
    clock = FakeClock()
    manager = manager_for(fake, tmp_path, clock=clock)
    result = manager.destroy("test", [source()])
    assert result.success and fake.writes == ["delete"]
    assert [r["name"] for r in fake.rows] == ["other"] and clock.sleeps
    assert result.counts["delete"] == 1


def test_destroy_skips_absent_entries_and_a_missing_source(tmp_path: Path) -> None:
    fake = FakeAiqumService()
    manager = manager_for(fake, tmp_path)
    assert manager.destroy("test", [source()]).success
    assert manager.destroy("test", [source(absent=True, password=None)]).success
    assert fake.calls == []


def test_destroy_times_out_with_destroy_advice(tmp_path: Path) -> None:
    fake = FakeAiqumService([record()], delete_polls=10_000)
    manager = manager_for(fake, tmp_path, delete_wait=60)
    result = manager.destroy("test", [source()])
    assert not result.success and "re-run destroy" in (result.error or "")


def test_destroy_does_not_delete_again_while_a_deletion_runs(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(operation=DELETING)])
    fake.countdown["key-cluster1"] = 1
    manager = manager_for(fake, tmp_path)
    assert manager.destroy("test", [source()]).success and fake.writes == []


def test_resource_ids_map_declared_sources_to_their_keys(
    fake: FakeAiqumService, tmp_path: Path
) -> None:
    manager = manager_for(fake, tmp_path)
    resources: list[ResourceConfig] = [source(), source("gone", address="192.0.2.5", name="gone")]
    assert manager.resource_ids("test", resources) == {"cluster1-aiqum": "key-cluster1"}
    assert manager.resource_ids("test", []) == {}


@pytest.fixture(autouse=True)
def _clean_overrides() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def _redeploy_notes(warnings: list[str]) -> list[str]:
    return [w for w in warnings if "redeploy" in w]


def test_plan_notes_the_redeploy_while_the_connect_address_is_set(
    fake: FakeAiqumService, tmp_path: Path
) -> None:
    manager = manager_for(fake, tmp_path)
    with connect_addresses({"aiqum": "192.0.2.10"}):
        plan = manager.plan("test", [source()])
    notes = _redeploy_notes(plan.warnings)
    assert len(notes) == 1 and "192.0.2.10" in notes[0]
    assert not plan.has_changes


def test_the_note_shows_when_nothing_is_declared_or_managed(tmp_path: Path) -> None:
    manager = manager_for(FakeAiqumService(), tmp_path)
    with connect_addresses({"aiqum": "192.0.2.10"}):
        plan = manager.plan("test", [])
    assert len(_redeploy_notes(plan.warnings)) == 1


def test_no_note_without_a_connect_address(fake: FakeAiqumService, tmp_path: Path) -> None:
    plan = manager_for(fake, tmp_path).plan("test", [source()])
    assert _redeploy_notes(plan.warnings) == []


def test_apply_carries_the_note_into_the_result(fake: FakeAiqumService, tmp_path: Path) -> None:
    manager = manager_for(fake, tmp_path)
    with connect_addresses({"aiqum": "192.0.2.10"}):
        plan = manager.plan("test", [source()])
    assert len(_redeploy_notes(manager.apply("test", plan).warnings)) == 1
