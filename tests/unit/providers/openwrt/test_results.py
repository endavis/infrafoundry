"""Tests for parsing the JSON callback output of a run."""

from typing import Any

import pytest

from infrafoundry.core.managed_set import ReleasedResource
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.openwrt.components.results import (
    ResultsError,
    RunSpec,
    interpret,
    parse_output,
)
from infrafoundry.providers.openwrt.schema import Desired, desired_from_resources

from .conftest import MGMT_IP, doc, fixture_text, lan, printer, res, task, web

_LAN = {"ipaddr": "192.0.2.1", "netmask": "255.255.255.0"}


def _items(*resources: Any) -> list[Desired]:
    return desired_from_resources(list(resources))


def _spec(*resources: Any, managed: set[tuple[str, str]] | None = None, **kw: Any) -> RunSpec:
    return RunSpec(mode="apply", items=_items(*resources), managed_names=managed or set(), **kw)


def _run(fixture: str, spec: RunSpec, check: bool = True) -> Any:
    return interpret(
        parse_output(fixture_text(fixture)),
        spec,
        address=MGMT_IP,
        check=check,
        resolve=lambda host: host,
    )


ALL = ("network.interface", "lan"), ("dhcp.host", "printer"), ("firewall.redirect", "web")


def test_clean_check_has_no_changes_and_adopts_unmanaged_resources() -> None:
    result = _run("check_clean", _spec(lan(), printer(), web()))
    assert result.success
    assert not result.has_changes
    assert result.counts == {"create": 0, "update": 0, "delete": 0}
    assert result.summary_lines() == []
    assert [(o.action, o.resource_name) for o in result.outcomes] == [
        ("create", "lan"),
        ("create", "printer"),
        ("create", "web"),
    ]


def test_clean_check_with_everything_managed_has_no_outcomes() -> None:
    result = _run("check_clean", _spec(lan(), printer(), web(), managed=set(ALL)))
    assert result.outcomes == []
    assert not result.has_changes


def test_changed_check_splits_create_and_update_by_the_managed_set() -> None:
    managed = {("firewall.redirect", "web"), ("network.interface", "lan")}
    result = _run("check_changed", _spec(lan(), printer(), web(), managed=managed))
    assert result.counts == {"create": 1, "update": 1, "delete": 0}
    assert result.has_changes
    assert {(o.resource_name, o.action) for o in result.outcomes} == {
        ("printer", "create"),
        ("web", "update"),
    }
    assert result.outcomes[0] == ResourceOutcome("openwrt_dhcp_host.printer", "create", "printer")
    assert "create: 1" in result.summary_lines()


def test_diffs_are_extracted_per_resource() -> None:
    result = _run("check_changed", _spec(printer(), web()))
    assert result.diffs["infrafoundry|dhcp.host|printer"] == {
        "before": {},
        "after": {"mac": "02:00:00:00:00:0a", "ip": "192.0.2.50"},
    }
    assert result.diffs["infrafoundry|firewall.redirect|web"]["after"] == {"dest_port": "80"}


def test_a_non_dict_diff_is_unknown_not_empty() -> None:
    output = doc(task("infrafoundry|network.interface|lan", changed=True, diff="text diff"))
    result = interpret(
        parse_output(output), _spec(lan()), address=MGMT_IP, check=True, resolve=lambda h: h
    )
    assert result.diffs == {}
    assert result.refusals, "an unreadable interface change must be refused"


def test_management_change_is_refused_in_a_check_pass_only() -> None:
    result = _run("check_management", _spec(lan(ipaddr="198.51.100.1")))
    assert any("management network" in r for r in result.refusals)
    real = _run("check_management", _spec(lan(ipaddr="198.51.100.1")), check=False)
    assert real.refusals == []


def test_management_change_with_the_flag_reconnects_to_the_new_address() -> None:
    spec = _spec(lan(ipaddr="198.51.100.1", confirm_management_change=True))
    tasks = parse_output(fixture_text("check_management"))
    # The settings address is the interface's own current address.
    result = interpret(tasks, spec, address="192.0.2.1", check=True, resolve=lambda h: h)
    assert result.refusals == []
    assert result.reconnect_host == "198.51.100.1"
    # A settings address elsewhere in the subnet stays reachable only if the subnet is kept.
    other = interpret(tasks, spec, address=MGMT_IP, check=True, resolve=lambda h: h)
    assert other.refusals == [] and other.reconnect_host is None


def test_apply_ok_reports_outcomes() -> None:
    result = _run("apply_ok", _spec(lan(), printer(), web()), check=False)
    assert result.success
    assert result.counts == {"create": 2, "update": 0, "delete": 0}


def test_failed_lease_guard_surfaces_a_clear_error() -> None:
    result = _run("lease_duplicate", _spec(printer()))
    assert not result.success
    assert "more than one dhcp host section has MAC 02:00:00:00:00:0a" in (result.error or "")
    assert "infrafoundry|guard|printer|duplicate-fail" in (result.error or "")


def test_rollback_marker_gives_the_rollback_pending_message() -> None:
    result = _run("apply_rollback", _spec(printer()), check=False)
    assert not result.success
    assert result.rollback_pending
    assert "reverts it by itself" in (result.error or "")


def _tail_results(*tasks: dict[str, Any]) -> Any:
    return interpret(parse_output(doc(*tasks)), _spec(printer()), address=MGMT_IP, check=False)


def test_lost_connection_after_the_confirm_does_not_fail_a_confirmed_apply() -> None:
    result = _tail_results(
        task("infrafoundry|dhcp.host|printer", changed=True),
        task("infrafoundry|commit|confirm", changed=True),
        task("infrafoundry|commit|destroy-session", unreachable=True, msg="connection lost"),
    )
    assert result.success
    assert not result.rollback_pending
    assert [(o.action, o.resource_name) for o in result.outcomes] == [("create", "printer")]


def test_lost_connection_during_the_confirm_is_not_reported_as_confirmed() -> None:
    result = _tail_results(
        task("infrafoundry|dhcp.host|printer", changed=True),
        task("infrafoundry|commit|confirm", unreachable=True, msg="connection lost"),
        task(
            "infrafoundry|commit|confirm-unknown",
            failed=True,
            msg="whether it confirmed is unknown",
        ),
    )
    assert not result.success
    assert not result.rollback_pending
    assert "confirm" in (result.error or "")


def test_lost_connection_during_the_apply_is_expected() -> None:
    result = _tail_results(
        task("infrafoundry|dhcp.host|printer", changed=True),
        task("infrafoundry|commit|apply-with-rollback", unreachable=True, msg="dropped"),
        task("infrafoundry|commit|confirm", changed=True),
    )
    assert result.success


def test_unreachable_host_is_a_failure() -> None:
    output = doc(task("infrafoundry|preflight|network", unreachable=True, msg="no route to host"))
    result = interpret(parse_output(output), _spec(lan()), address=MGMT_IP, check=True)
    assert not result.success
    assert "unreachable" in (result.error or "")
    assert "no route to host" in (result.error or "")


@pytest.mark.parametrize("raw", ["", "not json", "[]", '{"plays": 3}'])
def test_malformed_output_raises_results_error_not_anything_else(raw: str) -> None:
    with pytest.raises(ResultsError):
        parse_output(raw)


def test_absent_resources_count_as_deletes_and_release_managed_rows() -> None:
    items = _items(printer())
    gone = Desired(items[0].spec, "printer", items[0].key, {}, absent=True)
    spec = RunSpec(
        mode="apply",
        items=[gone],
        managed_names={("dhcp.host", "printer")},
        removal_names={"printer"},
    )
    output = doc(task("infrafoundry|absent|dhcp.host|printer", changed=True))
    result = interpret(parse_output(output), spec, address=MGMT_IP, check=False)
    assert result.counts["delete"] == 1
    assert result.released == [ReleasedResource(resource_type="dhcp.host", name="printer")]
    assert result.outcomes == []


def test_a_declared_absent_resource_reports_a_delete_outcome_when_it_changes() -> None:
    items = _items(printer(absent=True))
    spec = RunSpec(mode="apply", items=items, managed_names=set())
    result = interpret(
        parse_output(doc(task("infrafoundry|absent|dhcp.host|printer", changed=True))),
        spec,
        address=MGMT_IP,
        check=False,
    )
    assert [(o.action, o.resource_name) for o in result.outcomes] == [("delete", "printer")]
    unchanged = interpret(
        parse_output(doc(task("infrafoundry|absent|dhcp.host|printer", changed=False))),
        spec,
        address=MGMT_IP,
        check=False,
    )
    assert unchanged.outcomes == []
    assert unchanged.counts["delete"] == 0


def test_destroy_reports_delete_outcomes_and_forgets_the_rest() -> None:
    declared = _items(printer(), lan())
    absent = Desired(declared[0].spec, "printer", declared[0].key, {}, absent=True)
    spec = RunSpec(mode="destroy", items=[absent], forgotten_items=[declared[1]])
    output = doc(task("infrafoundry|absent|dhcp.host|printer", changed=False))
    result = interpret(parse_output(output), spec, address=MGMT_IP, check=False)
    assert [(o.action, o.resource_name) for o in result.outcomes] == [
        ("delete", "printer"),
        ("delete", "lan"),
    ]
    assert result.released == []


def test_forgotten_rows_are_released_without_a_device_change() -> None:
    forgotten = [ReleasedResource(resource_type="dhcp.pool", name="lan")]
    spec = RunSpec(mode="apply", items=[], forgotten=forgotten)
    result = interpret(parse_output(doc()), spec, address=MGMT_IP, check=False)
    assert result.released == forgotten
    assert not result.has_changes


def test_tasks_missing_from_the_output_are_ignored() -> None:
    result = interpret(parse_output(doc()), _spec(printer()), address=MGMT_IP, check=True)
    assert result.outcomes == []
    assert result.success


def test_a_check_recorded_on_stock_openwrt_is_interpreted() -> None:
    # Recorded with `ansible-playbook --check --diff` and the ansible.posix.json
    # callback against stock OpenWrt 25.12.6; addresses and paths replaced with
    # documentation values. The interface matches the device; the pool limit, the
    # lease and the port forward differ.
    items = (
        res("network.interface", "lan-interface", interface="lan", **_LAN),
        res("dhcp.pool", "lan-dhcp", interface="lan", start=100, limit=151, leasetime="12h"),
        printer(hostname="printer-1"),
        web(),
    )
    managed = {("network.interface", "lan-interface"), ("dhcp.pool", "lan-dhcp")}
    result = _run("recorded_check_stock_25_12", _spec(*items, managed=managed))

    assert result.success
    assert result.has_changes
    assert result.counts == {"create": 2, "update": 1, "delete": 0}
    assert {(o.resource_name, o.action) for o in result.outcomes} == {
        ("lan-dhcp", "update"),
        ("printer", "create"),
        ("web", "create"),
    }
    # Measured: for a section matched with `find` the collection reports an empty
    # `before` in check mode, and the whole section, not only the change, as `after`.
    diff = result.diffs["infrafoundry|dhcp.pool|lan-dhcp"]
    assert diff["before"] == {}
    assert diff["after"]["limit"] == "151"
    assert diff["after"]["interface"] == "lan"


def test_a_recorded_interface_change_is_refused_without_the_flag() -> None:
    # Recorded on stock OpenWrt 25.12.6: moving the LAN address from .1 to .3 while
    # the settings address is .1. A real device fills `before` for a named section.
    spec = _spec(res("network.interface", "lan-interface", interface="lan", ipaddr="192.0.2.3"))
    tasks = parse_output(fixture_text("recorded_check_management_stock_25_12"))
    refused = interpret(tasks, spec, address="192.0.2.1", check=True, resolve=lambda h: h)
    assert any("management network" in r for r in refused.refusals)

    flagged = _spec(
        res(
            "network.interface",
            "lan-interface",
            interface="lan",
            ipaddr="192.0.2.3",
            confirm_management_change=True,
        )
    )
    allowed = interpret(tasks, flagged, address="192.0.2.1", check=True, resolve=lambda h: h)
    assert allowed.refusals == []
    assert allowed.reconnect_host == "192.0.2.3"


def _allow_spec() -> RunSpec:
    return _spec(res("glinet.host_allowlist", "names", hosts=["router-a", "router-b"]))


_ALLOW_TASK = "infrafoundry|glinet.host_allowlist|names"


def _report(before: str, after: str, **extra: Any) -> dict[str, Any]:
    """A plain-uci report task: the ``debug`` result that carries the before/after."""
    msg = {
        "infrafoundry_diff": {"before": {"allowed_host": before}, "after": {"allowed_host": after}}
    }
    return task(_ALLOW_TASK, changed=True, msg=msg, **extra)


def _allow_result(before: str, after: str) -> Any:
    return interpret(
        parse_output(doc(_report(before, after))), _allow_spec(), address=MGMT_IP, check=True
    )


def test_host_allowlist_plan_lists_added_and_removed_names() -> None:
    result = _allow_result("router-a old", "router-a router-b")
    assert result.details == [
        "glinet.host_allowlist|names: add router-b",
        "glinet.host_allowlist|names: remove old",
    ]
    assert result.summary_lines()[-2:] == result.details
    assert result.counts["create"] == 1


def test_host_allowlist_dict_msg_is_not_kept_as_message_text() -> None:
    (parsed,) = parse_output(doc(_report("a", "b")))
    assert parsed.msg == ""
    assert parsed.before == {"allowed_host": "a"}
    assert parsed.after == {"allowed_host": "b"}


def test_host_allowlist_from_an_empty_device_adds_every_name() -> None:
    result = _allow_result("", "router-a router-b")
    assert result.details == [
        "glinet.host_allowlist|names: add router-a",
        "glinet.host_allowlist|names: add router-b",
    ]


def test_host_allowlist_reorder_only() -> None:
    result = _allow_result("router-b router-a", "router-a router-b")
    assert result.details == ["glinet.host_allowlist|names: reorder"]


def test_host_allowlist_converged_device_plans_clean() -> None:
    output = doc(task(_ALLOW_TASK, changed=False, msg={"infrafoundry_diff": {}}))
    result = interpret(parse_output(output), _allow_spec(), address=MGMT_IP, check=True)
    assert not result.has_changes
    assert result.details == []


def test_a_dict_msg_without_the_diff_key_is_ignored() -> None:
    (parsed,) = parse_output(doc(task("infrafoundry|x", changed=True, msg={"other": 1})))
    assert parsed.msg == ""
    assert parsed.before is None and parsed.after is None


def test_failed_guard_surfaces_a_clear_error() -> None:
    output = doc(
        task(
            "infrafoundry|host-allowlist|names|guard-missing",
            failed=True,
            msg="device has no oui-httpd.main section (not a GL.iNet firmware); "
            "glinet.host_allowlist needs it",
        )
    )
    result = interpret(parse_output(output), _allow_spec(), address=MGMT_IP, check=True)
    assert not result.success
    assert "not a GL.iNet firmware" in (result.error or "")
