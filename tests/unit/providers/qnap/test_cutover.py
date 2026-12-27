"""management.address: planning, lock-out refusals and the one-shot cut-over."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.connect_address import (
    connect_address_for,
    connect_addresses,
    reset_for_tests,
)
from infrafoundry.providers.qnap.client import QnapAuthError, QnapUnreachableError
from infrafoundry.providers.qnap.components.diff import QnapPlanError
from infrafoundry.providers.qnap.components.manager import QnapConfigManager, QnapPlan

from .config_fake import FakeQnapConfig
from .conftest import cutover_manager, management, vlan

pytestmark = pytest.mark.unit

OLD, NEW = "192.0.2.10", "198.51.100.10"


@pytest.fixture(autouse=True)
def _reset_override() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def _mgr(fake: FakeQnapConfig, mp: pytest.MonkeyPatch, tmp_path: Path, **kw: Any) -> Any:
    return cutover_manager(fake, mp, tmp_path, **kw)


def _plan(mgr: QnapConfigManager, *extra: Any, **kw: Any) -> QnapPlan:
    return mgr.plan("test", [management(), *extra], **kw)


def test_unchanged_switch_gives_an_empty_plan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.address, fake.gateways, fake.dns = NEW, ["198.51.100.1"], "198.51.100.53"
    plan = _plan(_mgr(fake, monkeypatch, tmp_path))
    assert not plan.has_changes and plan.steps == [] and plan.refusals == []
    assert fake.writes() == []


def test_address_only_plan_makes_no_vlan_reads_and_needs_no_management_vlan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path, management_vlan=None)
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr)
    paths = {p for _, p, _ in fake.calls}
    assert paths == {"ip/ipv4/interface", "ip/ipv4/route", "dns/server"}
    assert plan.refusals == [] and [s.phase for s in plan.steps] == ["J"]
    assert plan.summary_lines()[0] == "management.address: 0 to create, 1 to update, 0 to delete"
    assert "management.address sw-management: 192.0.2.10/24 → 198.51.100.10/24" in (
        plan.summary_lines()
    )
    assert "phase J (change the management address): 1 step(s)" in plan.summary_lines()


def test_omitted_dns_keeps_the_live_server_in_the_body(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    with connect_addresses({"qnap": OLD}):
        plan = cutover_manager(fake, monkeypatch, tmp_path).plan("test", [management(dns=None)])
    assert plan.steps[0].body["data"]["dnsAddress"] == ["192.0.2.53"]
    assert any("old subnet" in w for w in plan.warnings)


def test_dhcp_without_dns_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = FakeQnapConfig()
    fake.dhcp = True
    with connect_addresses({"qnap": OLD}):
        plan = cutover_manager(fake, monkeypatch, tmp_path).plan("test", [management(dns=None)])
    assert any("declare 'dns'" in r for r in plan.refusals)


def test_refused_without_the_override_and_never_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.address = OLD
    mgr = _mgr(fake, monkeypatch, tmp_path, api_host=OLD, allow_lockout_risk=True)
    plan = _plan(mgr)
    assert any(f"--connect-address qnap={OLD}" in r for r in plan.refusals)
    result = mgr.apply("test", plan)
    assert result.refusals and fake.writes() == []


def test_refused_when_api_url_still_names_the_old_address(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path, api_host=OLD, allow_lockout_risk=True)
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr)
    assert any("does not name it" in r for r in plan.refusals)
    assert fake.writes() == []


@pytest.mark.parametrize(
    ("answers", "text"),
    [
        (frozenset(), "does not resolve"),
        (frozenset({OLD}), "does not name it"),
        (frozenset({OLD, NEW}), "does not name it"),
    ],
)
def test_host_name_api_url_that_does_not_resolve_to_the_new_address_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answers: frozenset[str], text: str
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(
        fake,
        monkeypatch,
        tmp_path,
        api_host="sw.example.com",
        resolver=lambda _host: answers,
        allow_lockout_risk=True,
    )
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr)
    assert any(text in r and "pdate DNS first" in r for r in plan.refusals)


def test_host_name_that_resolves_to_the_new_address_is_accepted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(
        fake, monkeypatch, tmp_path, api_host="sw.example.com", resolver=lambda _h: frozenset({NEW})
    )
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr)
    assert plan.refusals == []


def test_apply_writes_the_address_once_last_and_releases_the_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr, vlan("v30", id=30, tagged=[1]))
        result = mgr.apply("test", plan)
        assert connect_address_for("qnap") is None
    assert result.success, result.error
    assert [(m, p) for m, p, _ in fake.writes()] == [
        ("POST", "vlan"),
        ("PUT", "ip/ipv4/config"),
    ]
    assert fake.address == NEW and len(fake.mgmt_writes()) == 1
    assert {o.address for o in result.outcomes} == {
        "qnap_vlan.v30",
        "qnap_management_address.sw-management",
    }
    assert result.counts == {"create": 1, "update": 1, "delete": 0}


@pytest.mark.parametrize("mode", ["lost", "applied"])
def test_a_lost_reply_is_not_a_failure_when_the_switch_moved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    fake = FakeQnapConfig()
    fake.mgmt_mode = mode
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr))
    assert result.success, result.error
    assert len(fake.mgmt_writes()) == 1


def test_a_timed_out_write_that_applied_is_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from infrafoundry.providers.qnap.client import QnapTimeoutError

    fake = FakeQnapConfig()
    fake.mgmt_mode, fake.mgmt_put_error = "lost", QnapTimeoutError("timed out")
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        assert mgr.apply("test", _plan(mgr)).success


@pytest.mark.parametrize("mode", ["dropped", "ignored"])
def test_a_write_that_did_not_take_effect_fails_naming_both_addresses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    fake = FakeQnapConfig()
    fake.mgmt_mode = mode
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr))
    assert not result.success and result.error is not None
    assert OLD in result.error and "not repeated" in result.error
    assert len(fake.mgmt_writes()) == 1 and result.outcomes == []
    assert fake.address == OLD


def test_a_rejected_write_keeps_the_override_and_does_not_poll(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.mgmt_mode = "rejected"
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr))
        assert connect_address_for("qnap") == OLD
    assert not result.success and "was not changed" in str(result.error)
    assert fake.clock is not None and fake.clock.now == 0.0 and result.outcomes == []


def test_a_failed_login_before_the_write_keeps_the_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr)
        fake.mgmt_login_error = QnapAuthError("refused")
        result = mgr.apply("test", plan)
        assert connect_address_for("qnap") == OLD
    assert not result.success and fake.mgmt_writes() == []


def test_a_failure_in_an_earlier_step_stops_before_the_address_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from infrafoundry.providers.qnap.client import QnapApiError

    fake = FakeQnapConfig()
    fake.fail_write[0] = QnapApiError("vlan", 400)
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr, vlan("v30", id=30, tagged=[1])))
    assert not result.success and "was not changed" in str(result.error)
    assert fake.mgmt_writes() == [] and fake.address == OLD


def test_a_read_back_mismatch_in_an_earlier_step_stops_before_the_address_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.ignore_writes.add(("POST", "vlan"))
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr, vlan("v30", id=30, tagged=[1])))
    assert not result.success and "differs from the plan" in str(result.error)
    assert fake.mgmt_writes() == []


def test_a_pin_mismatch_at_the_new_address_is_never_a_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from infrafoundry.providers.qnap.client import QnapTlsPinError

    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr)
        original = fake.client_for

        def after_write(settings: Any) -> Any:
            client = original(settings)
            if settings.host == NEW:
                fake.mgmt_login_error = QnapTlsPinError("pin")
            return client

        fake_factory = mgr._client_factory
        mgr._client_factory = lambda s: after_write(s) if s.host == NEW else fake_factory(s)
        result = mgr.apply("test", plan)
    assert not result.success and "pin" in str(result.error)
    assert len(fake.mgmt_writes()) == 1


def test_a_refused_login_at_the_new_address_is_tried_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr)
        sessions: list[str] = []
        base = mgr._client_factory

        def factory(settings: Any) -> Any:
            client = base(settings)
            if settings.host == NEW:
                real = client.session

                def session() -> Any:
                    sessions.append(settings.host)
                    fake.mgmt_login_error = QnapAuthError("refused")
                    return real()

                client.session = session
            return client

        mgr._client_factory = factory
        result = mgr.apply("test", plan)
    assert not result.success and sessions == [NEW]


def test_late_settings_are_polled_until_they_match(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.mgmt_mode, fake.late_reads = "late", 3
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr))
    assert result.success, result.error
    assert fake.clock is not None and fake.clock.now > 0


def test_a_lasting_difference_names_the_field(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.mgmt_mode, fake.late_reads = "late", 10_000
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr))
    assert not result.success
    assert "gateway" in str(result.error) and "dns" in str(result.error)
    assert len(fake.mgmt_writes()) == 1


def test_an_extra_default_route_warns_and_the_next_plan_is_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.mgmt_mode = "keep_route"
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}):
        result = mgr.apply("test", _plan(mgr))
    assert result.success, result.error
    assert any("more than one default route" in w for w in result.warnings)
    again = _plan(mgr)
    assert not again.has_changes
    assert any("more than one default route" in w for w in again.warnings)


def test_gateway_and_dns_only_changes_need_no_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.address = NEW
    mgr = _mgr(fake, monkeypatch, tmp_path)
    plan = _plan(mgr)
    assert plan.refusals == [] and plan.has_changes
    result = mgr.apply("test", plan)
    assert result.success, result.error
    assert fake.gateways == ["198.51.100.1"] and fake.dns == "198.51.100.53"


def test_stale_override_with_nothing_answering_hints_to_rerun_without_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.address = NEW
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": OLD}), pytest.raises(QnapPlanError, match="rerun without"):
        _plan(mgr)


def test_unreachable_without_an_override_hints_to_pass_the_current_address(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with pytest.raises(QnapPlanError, match="--connect-address qnap=<current address>"):
        _plan(mgr)


def test_unreachable_without_a_management_resource_keeps_the_original_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path, api_host="203.0.113.7")
    with pytest.raises(QnapUnreachableError):
        mgr.plan("test", [vlan("v30", id=30, tagged=[1])])


def test_stale_override_that_still_answers_at_the_declared_address_is_no_move(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.address, fake.gateways, fake.dns = NEW, ["198.51.100.1"], "198.51.100.53"
    mgr = _mgr(fake, monkeypatch, tmp_path)
    with connect_addresses({"qnap": NEW}):
        plan = _plan(mgr)
    assert not plan.has_changes and plan.refusals == []


def test_moved_with_the_gateway_still_wrong_plans_an_address_unchanged_update(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    fake.address, fake.dns = NEW, "198.51.100.53"
    mgr = _mgr(fake, monkeypatch, tmp_path)
    plan = _plan(mgr)
    assert plan.refusals == []
    assert (
        plan.summary_lines()[1]
        == "management.address sw-management: gateway 192.0.2.1 → 198.51.100.1"
    )


def test_a_row_leaving_the_yaml_is_released_and_destroy_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path, api_host=OLD)
    managed = {"management.address": [management("old-row")]}
    plan = mgr.plan("test", [vlan("v30", id=30, tagged=[1])], managed_resources=managed)
    result = mgr.apply("test", plan)
    assert {"resource_type": "management.address", "name": "old-row"} in result.released
    assert fake.mgmt_writes() == []
    fake.calls.clear()
    destroyed = mgr.destroy("test", [management()])
    assert destroyed.success and fake.calls == []


def test_resource_ids_is_the_interface_index_with_no_device_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path)
    assert mgr.resource_ids("test", [management()]) == {"sw-management": "1"}
    assert fake.calls == []


def test_targeting_skips_a_management_resource_that_is_not_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeQnapConfig()
    mgr = _mgr(fake, monkeypatch, tmp_path)
    assert not _plan(mgr, target_resources=["zzz"]).has_changes and fake.calls == []
    with connect_addresses({"qnap": OLD}):
        plan = _plan(mgr, target_resources=["sw-management"])
    assert plan.add_only and plan.has_changes
