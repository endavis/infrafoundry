"""AiqumManager: plan, apply, destroy, deferral and the waits, against a stateful fake."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.connect_address import connect_addresses, reset_for_tests
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers._netapp.aiqum import AiqumAPIError, AiqumConnectionError
from infrafoundry.providers.aiqum.components.manager import (
    AiqumManager,
    StuckDeletionError,
)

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


# -- retry of a create AIQUM answers with HTTP 5xx (#2099) --------------------------


def _http(status: int) -> AiqumAPIError:
    return AiqumAPIError(f"AIQUM rejected the request (HTTP {status})", status)


def _retry_apply(
    fake: FakeAiqumService,
    tmp_path: Path,
    resources: list[ResourceConfig] | None = None,
    **options: Any,
) -> tuple[Any, FakeClock, list[str]]:
    clock = FakeClock()
    lines: list[str] = []
    manager = manager_for(
        fake, tmp_path, reachable=lambda _a, _p: True, clock=clock, progress=lines.append, **options
    )
    plan = manager.plan("test", resources or [source()])
    return manager.apply("test", plan, retry_deferred=True), clock, lines


def test_a_5xx_create_is_retried_until_it_succeeds_and_each_wait_is_reported(
    tmp_path: Path,
) -> None:
    fake = FakeAiqumService(add_errors=[_http(503), _http(502)])
    result, clock, lines = _retry_apply(fake, tmp_path)
    assert result.success and fake.add_attempts == 3 and fake.writes == ["add"]
    assert clock.sleeps == [10.0, 10.0]
    assert len(lines) == 2 and "HTTP 503" in lines[0] and "cluster1-aiqum" in lines[0]
    assert "attempt 1" in lines[0] and "attempt 2" in lines[1]
    assert [o.action for o in result.outcomes] == ["create"]


def test_a_5xx_create_that_took_effect_is_never_created_twice(tmp_path: Path) -> None:
    fake = FakeAiqumService(add_errors=[_http(504)], land_on_error=True)
    result, _clock, _lines = _retry_apply(fake, tmp_path)
    assert result.success and fake.add_attempts == 1
    assert len(fake.rows) == 1


def test_a_stale_source_on_read_back_does_not_count_as_created(tmp_path: Path) -> None:
    fake = FakeAiqumService(add_errors=[_http(500)], land_on_error=True)
    clock = FakeClock()
    manager = manager_for(fake, tmp_path, clock=clock, progress=lambda _m: None)
    plan = manager.plan("test", [source()])
    fake.rows = []  # the create that follows "lands" as an errored source
    original = fake.add_cluster_source

    def add(**kwargs: Any) -> bool:
        try:
            return original(**kwargs)
        finally:
            for row in fake.rows:
                row["status"] = "error"

    fake.add_cluster_source = add  # type: ignore[method-assign]
    result = manager.apply("test", plan, retry_deferred=True)
    assert result.success and fake.add_attempts == 2


def test_a_stale_leftover_of_a_failed_create_is_removed_before_the_re_send(
    tmp_path: Path,
) -> None:
    fake = FakeAiqumService(
        add_errors=[_http(500)], land_on_error=True, landed_row=record(status="error")
    )
    result, _clock, _lines = _retry_apply(fake, tmp_path)
    assert result.success and fake.add_attempts == 2
    assert fake.events[:2] == ["add", "list"]
    assert fake.events.index("delete") < len(fake.events) - 1
    assert fake.events[-1] == "add" and fake.events.count("add") == 2
    assert fake.writes == ["delete", "add"]
    assert len(fake.rows) == 1 and fake.rows[0]["status"] == "ok"


def test_a_stale_leftover_is_never_listed_when_the_create_is_re_sent(tmp_path: Path) -> None:
    fake = FakeAiqumService(
        add_errors=[_http(500)], land_on_error=True, landed_row=record(status="error")
    )
    seen: list[int] = []
    original = fake.add_cluster_source

    def add(**kwargs: Any) -> bool:
        seen.append(len([r for r in fake.rows if r["status"] == "error"]))
        return original(**kwargs)

    fake.add_cluster_source = add  # type: ignore[method-assign]
    result, _clock, _lines = _retry_apply(fake, tmp_path)
    assert result.success and seen == [0, 0]


def test_a_leftover_already_being_deleted_is_waited_out_without_a_second_delete(
    tmp_path: Path,
) -> None:
    deleting = record(
        status="error", operation={"type": "deletion", "state": "in_progress"}, key="key-old"
    )
    fake = FakeAiqumService(
        add_errors=[_http(500)], land_on_error=True, landed_row=deleting, delete_polls=2
    )
    result, clock, _lines = _retry_apply(fake, tmp_path)
    assert result.success and fake.add_attempts == 2
    assert fake.writes == ["add"]
    assert len(clock.sleeps) >= 2
    assert [r["key"] for r in fake.rows] == ["key-added-192.0.2.80"]


def test_a_failing_read_back_is_retried_and_the_create_waits_for_a_successful_one(
    tmp_path: Path,
) -> None:
    fake = FakeAiqumService(add_errors=[_http(500)], list_errors=[_http(503), _http(502)])
    result, clock, lines = _retry_apply(fake, tmp_path)
    assert result.success
    assert fake.events == ["add", "list", "list", "list", "add"]
    assert clock.sleeps == [10.0, 10.0, 10.0]
    assert any("reading the data sources back" in line for line in lines)


def test_a_read_back_that_keeps_failing_raises_and_never_re_sends(tmp_path: Path) -> None:
    fake = FakeAiqumService(add_errors=[_http(500)], list_errors=[_http(503)] * 100)
    result, clock, _lines = _retry_apply(fake, tmp_path, create_retry_wait=30.0)
    assert not result.success and "HTTP 503" in str(result.error)
    assert fake.add_attempts == 1 and fake.writes == []
    assert clock.now == 30.0


def test_a_4xx_read_back_raises_at_once(tmp_path: Path) -> None:
    fake = FakeAiqumService(add_errors=[_http(500)], list_errors=[_http(401)])
    result, clock, _lines = _retry_apply(fake, tmp_path)
    assert not result.success and "HTTP 401" in str(result.error)
    assert fake.add_attempts == 1 and clock.sleeps == [10.0]


@pytest.mark.parametrize("error", [_http(400), _http(401), AiqumAPIError("no status")])
def test_a_4xx_or_unclassified_error_is_not_retried(tmp_path: Path, error: Exception) -> None:
    fake = FakeAiqumService(add_errors=[error])
    result, clock, lines = _retry_apply(fake, tmp_path)
    assert not result.success and fake.add_attempts == 1
    assert clock.sleeps == [] and lines == []


def test_a_connection_error_is_not_retried(tmp_path: Path) -> None:
    fake = FakeAiqumService(add_errors=[AiqumConnectionError("cannot reach")])
    result, clock, _lines = _retry_apply(fake, tmp_path)
    assert not result.success and fake.add_attempts == 1 and clock.sleeps == []


def test_the_retry_gives_up_when_the_budget_is_used_up(tmp_path: Path) -> None:
    fake = FakeAiqumService(add_errors=[_http(503)] * 100)
    result, clock, lines = _retry_apply(fake, tmp_path, create_retry_wait=30.0)
    assert not result.success and "HTTP 503" in str(result.error)
    assert clock.now == 30.0 and fake.add_attempts == 4 and len(lines) == 3


def test_every_deferred_create_gets_its_own_budget_and_all_failures_are_named(
    tmp_path: Path,
) -> None:
    other = source("cluster2-aiqum", address="192.0.2.81", name="cluster2")
    fake = FakeAiqumService(add_errors=[_http(503)] * 100)
    result, _clock, _lines = _retry_apply(fake, tmp_path, [source(), other], create_retry_wait=20.0)
    assert not result.success
    assert "192.0.2.80" in str(result.error) and "192.0.2.81" in str(result.error)
    assert result.completed == []


def test_one_failed_create_does_not_stop_the_next_one(tmp_path: Path) -> None:
    other = source("cluster2-aiqum", address="192.0.2.81", name="cluster2")
    fake = FakeAiqumService(add_errors=[_http(401)])
    result, _clock, _lines = _retry_apply(fake, tmp_path, [source(), other])
    assert not result.success and fake.added[0]["address"] == "192.0.2.81"
    assert [s.resource_name for s in result.completed] == ["cluster2-aiqum"]
    assert result.failed is not None and result.failed.resource_name == "cluster1-aiqum"


def test_a_stuck_stale_removal_in_a_create_fails_it_without_the_destroy_hint_and_goes_on(
    tmp_path: Path,
) -> None:
    other = source("cluster2-aiqum", address="192.0.2.81", name="cluster2")
    fake = FakeAiqumService()
    manager = manager_for(fake, tmp_path, reachable=lambda _a, _p: True)
    plan = manager.plan("test", [source(), other])
    # the first create fails with a stuck removal; the second one must still be attempted
    original = manager._add_with_retry
    calls: list[str] = []

    def add(service: Any, name: str, obj: Any, password: str) -> None:
        calls.append(name)
        if name == "cluster1-aiqum":
            raise StuckDeletionError("AIQUM is still deleting 'cluster1'")
        original(service, name, obj, password)

    manager._add_with_retry = add  # type: ignore[method-assign]
    result = manager.apply("test", plan, retry_deferred=True)
    assert calls == ["cluster1-aiqum", "cluster2-aiqum"]
    assert not result.success and result.failed is not None
    assert result.failed.resource_name == "cluster1-aiqum"
    assert [s.resource_name for s in result.completed] == ["cluster2-aiqum"]
    assert "still deleting" in str(result.error) and FLAG not in str(result.error)


def test_without_retry_mode_a_5xx_fails_at_once_and_stops(tmp_path: Path) -> None:
    other = source("cluster2-aiqum", address="192.0.2.81", name="cluster2")
    fake = FakeAiqumService(add_errors=[_http(503)])
    clock = FakeClock()
    manager = manager_for(fake, tmp_path, clock=clock)
    result = manager.apply("test", manager.plan("test", [source(), other]))
    assert not result.success and fake.add_attempts == 1 and fake.added == []
    assert clock.sleeps == []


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


# -- destroy past a stuck deletion (#2097) -------------------------------------------

FLAG = "--allow-aiqum-leftover"
SECOND = {"address": "192.0.2.81", "name": "cluster2"}


def _stubborn(fake: FakeAiqumService) -> None:
    """Make every DELETE start an operation that ends ``failed``, so the retry fails too."""
    states: list[dict[str, str]] = []

    def stubborn_delete(key: str) -> None:
        fake.calls.append(("delete", key))
        n = len(fake.calls)
        states[:] = [
            {"type": "deletion", "state": "in_progress", "start_time": f"t{n}a"},
            {"type": "deletion", "state": "failed", "start_time": f"t{n}b"},
        ]

    original = fake.list_cluster_sources

    def list_with_progress() -> list[dict[str, Any]]:
        rows = original()
        if states and rows:
            rows[0]["operation"] = states.pop(0)
        return rows

    fake.delete_cluster_source = stubborn_delete  # type: ignore[method-assign]
    fake.list_cluster_sources = list_with_progress  # type: ignore[method-assign]


def test_failed_twice_stops_without_the_flag_and_names_it(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(status="error")])
    _stubborn(fake)
    result = manager_for(fake, tmp_path).destroy("test", [source()])
    assert not result.success and result.leftovers == []
    assert result.error is not None
    assert "failed again after a retry" in result.error and FLAG in result.error


def test_failed_twice_with_the_flag_leaves_the_source_and_reports_it(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(status="error")])
    _stubborn(fake)
    result = manager_for(fake, tmp_path).destroy("test", [source()], allow_leftover=True)
    assert result.success and result.error is None
    assert result.outcomes == [] and result.counts["delete"] == 0
    assert [lo["name"] for lo in result.leftovers] == ["cluster1-aiqum"]
    message = result.leftovers[0]["message"]
    assert "'cluster1'" in message and "--env test --resource cluster1-aiqum" in message
    assert [r["name"] for r in fake.rows] == ["cluster1"]


def test_a_deletion_that_outlasts_the_wait_needs_the_flag(tmp_path: Path) -> None:
    def build() -> AiqumManager:
        fake = FakeAiqumService([record()], delete_polls=10_000)
        return manager_for(fake, tmp_path, delete_wait=60)

    refused = build().destroy("test", [source()])
    assert not refused.success and FLAG in (refused.error or "")
    allowed = build().destroy("test", [source()], allow_leftover=True)
    assert allowed.success and [lo["name"] for lo in allowed.leftovers] == ["cluster1-aiqum"]
    assert allowed.outcomes == []


def test_an_http_error_with_the_source_still_listed_is_a_stuck_deletion(tmp_path: Path) -> None:
    refused = manager_for(FakeAiqumService([record()], delete_status=500), tmp_path).destroy(
        "test", [source()]
    )
    assert not refused.success and FLAG in (refused.error or "")
    fake = FakeAiqumService([record()], delete_status=500)
    allowed = manager_for(fake, tmp_path).destroy("test", [source()], allow_leftover=True)
    assert allowed.success and len(allowed.leftovers) == 1
    assert fake.writes == ["delete"] and allowed.outcomes == []


@pytest.mark.parametrize("status", [401, 403])
def test_unauthorized_still_stops_with_the_flag_and_does_not_name_it(
    tmp_path: Path, status: int
) -> None:
    fake = FakeAiqumService([record()], delete_status=status)
    result = manager_for(fake, tmp_path).destroy("test", [source()], allow_leftover=True)
    assert not result.success and result.leftovers == []
    assert FLAG not in (result.error or "")


def test_a_connection_error_still_stops_with_the_flag_and_does_not_name_it(
    tmp_path: Path,
) -> None:
    error = AiqumConnectionError("cannot reach 'aiqum.example.com': ConnectionError")
    fake = FakeAiqumService([record()], delete_error=error)
    result = manager_for(fake, tmp_path).destroy("test", [source()], allow_leftover=True)
    assert not result.success and result.leftovers == []
    assert FLAG not in (result.error or "")


def _two_sources(
    tmp_path: Path, *, second_error: Exception | None = None
) -> tuple[FakeAiqumService, AiqumManager]:
    fake = FakeAiqumService([record(), record("cluster2", address="192.0.2.81")])
    original = fake.delete_cluster_source

    def delete(key: str) -> None:
        if key == "key-cluster1":
            fake.calls.append(("delete", key))
            raise AiqumAPIError("AIQUM rejected the request (HTTP 500): boom", 500)
        if second_error is not None:
            fake.calls.append(("delete", key))
            raise second_error
        original(key)

    fake.delete_cluster_source = delete  # type: ignore[method-assign]
    return fake, manager_for(fake, tmp_path)


def test_a_stuck_source_does_not_stop_the_next_one(tmp_path: Path) -> None:
    fake, manager = _two_sources(tmp_path)
    result = manager.destroy(
        "test", [source(), source("cluster2-aiqum", **SECOND)], allow_leftover=True
    )
    assert result.success
    assert [lo["name"] for lo in result.leftovers] == ["cluster1-aiqum"]
    assert [(o.action, o.resource_name) for o in result.outcomes] == [("delete", "cluster2-aiqum")]
    assert [r["name"] for r in fake.rows] == ["cluster1"]


def test_a_later_error_names_its_own_step_and_keeps_the_leftover(tmp_path: Path) -> None:
    error = AiqumConnectionError("cannot reach 'aiqum.example.com': ConnectionError")
    _, manager = _two_sources(tmp_path, second_error=error)
    result = manager.destroy(
        "test", [source(), source("cluster2-aiqum", **SECOND)], allow_leftover=True
    )
    assert not result.success and result.error is not None
    assert "step 2 of 2" in result.error and FLAG not in result.error
    assert [lo["name"] for lo in result.leftovers] == ["cluster1-aiqum"]


def test_a_source_gone_before_the_final_listing_is_not_a_leftover(tmp_path: Path) -> None:
    fake = FakeAiqumService([record()])
    manager = manager_for(fake, tmp_path)

    def stuck(*_args: object, **_kwargs: object) -> None:
        raise StuckDeletionError("AIQUM is still deleting 'cluster1'")

    manager._wait_gone = stuck  # type: ignore[method-assign]
    result = manager.destroy("test", [source()], allow_leftover=True)
    assert result.success and result.leftovers == []
    assert [(o.action, o.resource_name) for o in result.outcomes] == [("delete", "cluster1-aiqum")]


def test_a_failing_final_listing_fails_the_step(tmp_path: Path) -> None:
    fake = FakeAiqumService([record()], delete_polls=10_000)
    manager = manager_for(fake, tmp_path)

    def stuck(*_args: object, **_kwargs: object) -> None:
        raise StuckDeletionError("AIQUM is still deleting 'cluster1'")

    def unreachable() -> list[dict[str, Any]]:
        raise AiqumConnectionError("cannot reach 'aiqum.example.com': ConnectionError")

    real_list = fake.list_cluster_sources
    manager._wait_gone = stuck  # type: ignore[method-assign]
    result_holder: dict[str, Any] = {}
    plan = manager.plan_destroy("test", [source()])
    plan.allow_leftover = True
    fake.list_cluster_sources = unreachable  # type: ignore[method-assign]
    result_holder["result"] = manager.apply("test", plan)
    fake.list_cluster_sources = real_list  # type: ignore[method-assign]
    result = result_holder["result"]
    assert not result.success and result.leftovers == []
    assert "cannot reach" in (result.error or "") and FLAG not in (result.error or "")


def test_destroy_again_after_the_source_is_gone_writes_nothing(tmp_path: Path) -> None:
    fake = FakeAiqumService()
    result = manager_for(fake, tmp_path).destroy("test", [source()], allow_leftover=True)
    assert result.success and result.leftovers == [] and fake.writes == []


def test_a_rebuild_over_an_error_leftover_waits_for_the_cluster_then_replaces_it(
    tmp_path: Path,
) -> None:
    fake = FakeAiqumService([record(status="error")])
    down = manager_for(fake, tmp_path, reachable=False)
    plan = down.plan("test", [source()])
    assert plan.deferred == ["cluster1-aiqum"] and not plan.has_changes
    assert down.apply("test", plan).success and fake.writes == []
    up = manager_for(fake, tmp_path)
    assert up.apply("test", up.plan("test", [source()])).success
    assert fake.writes == ["delete", "add"]


def test_apply_never_names_the_leftover_flag(tmp_path: Path) -> None:
    fake = FakeAiqumService([record(status="error")])
    _stubborn(fake)
    manager = manager_for(fake, tmp_path)
    result = manager.apply("test", manager.plan("test", [source()]))
    assert not result.success and FLAG not in (result.error or "")
    stuck = FakeAiqumService([record()], delete_status=500)
    manager = manager_for(stuck, tmp_path)
    result = manager.apply("test", manager.plan("test", [source(absent=True, password=None)]))
    assert not result.success and FLAG not in (result.error or "")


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
