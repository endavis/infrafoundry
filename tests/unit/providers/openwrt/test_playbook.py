"""Tests for the generated OpenWrt playbook."""

import dataclasses
import shlex
from typing import Any

import yaml

from infrafoundry.providers.openwrt.components.playbook import (
    ROLLBACK_MARKER,
    absent_task,
    build_playbook,
    commit_tail,
    dump_playbook,
    host_allowlist_tasks,
    lease_guard_tasks,
    preflight_tasks,
    rescue_tasks,
    staging_task,
    task_name,
)
from infrafoundry.providers.openwrt.schema import Desired, desired_from_resources
from infrafoundry.providers.openwrt.settings import OpenWrtSettings

from .conftest import SETTINGS, lan, printer, res, web

UCI = "community.openwrt.uci"

HELPER = "/tmp/infrafoundry-handover-{{ infrafoundry_session | default('none') }}.uc"


def _item(resource: Any) -> Desired:
    return desired_from_resources([resource])[0]


def _absent(resource: Any) -> Desired:
    item = _item(resource)
    return Desired(item.spec, item.name, item.key, {}, absent=True)


def _block(items: list[Desired], settings: OpenWrtSettings = SETTINGS) -> dict[str, Any]:
    block: dict[str, Any] = build_playbook(settings, items)[0]["tasks"][-1]
    return block


def test_interface_task_is_a_named_section_without_replace_or_autocommit() -> None:
    task = staging_task(_item(lan()))
    assert task == {
        "name": "infrafoundry|network.interface|lan",
        UCI: {
            "command": "section",
            "config": "network",
            "type": "interface",
            "value": {"ipaddr": "192.0.2.1", "netmask": "255.255.255.0"},
            "replace": False,
            "name": "lan",
        },
        "tags": ["lan"],
    }
    assert "autocommit" not in task[UCI]


def test_pool_is_found_by_interface() -> None:
    task = staging_task(_item(res("dhcp.pool", "lan", start=100, limit=150, leasetime="12h")))
    assert task[UCI]["find"] == {"interface": "lan"}
    assert task[UCI]["type"] == "dhcp"
    assert task[UCI]["value"] == {
        "interface": "lan",
        "start": "100",
        "limit": "150",
        "leasetime": "12h",
    }
    assert "name" not in task[UCI]


def test_lease_is_matched_by_mac_and_never_named() -> None:
    task = staging_task(_item(printer()))
    args = task[UCI]
    assert args["find"] == {"mac": "02:00:00:00:00:0a"}
    assert "name" not in args
    assert (args["config"], args["type"], args["replace"]) == ("dhcp", "host", False)
    assert task["name"] == "infrafoundry|dhcp.host|printer"
    assert task["tags"] == ["printer"]


def test_redirect_is_matched_by_its_name_option_not_a_section_name() -> None:
    task = staging_task(_item(web()))
    assert task[UCI]["find"] == {"name": "web"}
    assert "name" not in task[UCI]
    assert task[UCI]["value"]["src"] == "wan"


def test_absent_tasks_delete_by_the_same_match() -> None:
    task = absent_task(_absent(printer()))
    assert task["name"] == "infrafoundry|absent|dhcp.host|printer"
    assert task[UCI] == {
        "command": "absent",
        "config": "dhcp",
        "type": "host",
        "find": {"mac": "02:00:00:00:00:0a"},
    }
    assert task_name(_absent(web())) == "infrafoundry|absent|firewall.redirect|web"


def test_lease_guards_cover_duplicates_and_other_case_forms() -> None:
    guards = lease_guard_tasks(_item(printer()), 3)
    finds = [g[UCI]["find"]["mac"] for g in guards if UCI in g]
    assert finds == ["02:00:00:00:00:0a", "02:00:00:00:00:0A"]
    fails = [g for g in guards if "ansible.builtin.fail" in g]
    assert "length > 1" in fails[0]["when"]
    assert "length > 0" in fails[1]["when"]
    assert all(g["tags"] == ["printer"] for g in guards)


def test_lease_guard_skips_case_variants_for_caseless_macs() -> None:
    guards = lease_guard_tasks(_item(printer(mac="02:00:00:00:00:01")), 0)
    assert [g[UCI]["find"]["mac"] for g in guards if UCI in g] == ["02:00:00:00:00:01"]


def test_guards_run_only_for_leases() -> None:
    names = [t["name"] for t in _block([_item(lan()), _item(web())])["block"]]
    assert not any("|guard|" in n for n in names)
    names = [t["name"] for t in _block([_item(printer())])["block"]]
    assert any("|guard|printer|duplicate" in n for n in names)


def test_preflight_is_tagged_always_and_fails_on_pending_changes() -> None:
    tasks = preflight_tasks()
    assert all(t["tags"] == ["always"] for t in tasks)
    assert [t[UCI]["config"] for t in tasks if UCI in t] == ["network", "dhcp", "firewall"]
    fail = tasks[-1]
    assert "ansible.builtin.fail" in fail
    assert all(f"infrafoundry_pending_{c}" in fail["when"] for c in ("network", "dhcp", "firewall"))


def test_preflight_registers_take_only_identifier_characters() -> None:
    """Ansible rejects a variable name with ``-``; ``oui-httpd`` has one (#1724)."""
    tasks = preflight_tasks(("network", "oui-httpd"))
    registers = [t["register"] for t in tasks if "register" in t]
    assert registers == ["infrafoundry_pending_network", "infrafoundry_pending_oui_httpd"]
    assert all(r.isidentifier() for r in registers)
    assert "infrafoundry_pending_oui_httpd.changes" in tasks[-1]["when"]
    assert "oui-httpd.changes" not in tasks[-1]["when"]


def _tail() -> dict[str, Any]:
    tasks = commit_tail(SETTINGS)
    return next(t for t in tasks if t["name"].endswith("|commit|tail"))


def test_commit_tail_runs_only_outside_check_mode_and_when_staged() -> None:
    tail = _tail()
    assert tail["tags"] == ["always"]
    assert "not ansible_check_mode" in tail["when"]
    assert "infrafoundry_staged" in tail["when"]
    for task in commit_tail(SETTINGS)[:2]:
        assert task["when"] == "not ansible_check_mode"
        assert task["tags"] == ["always"]


def test_commit_tail_follows_the_measured_ubus_sequence() -> None:
    steps = [t["name"].split("|")[-1] for t in _tail()["block"]]
    assert steps == [
        "create-session",
        "remember-session",
        "grant-session",
        "copy-helper",
        "replay-staged",
        "apply-with-rollback",
        "record-apply",
        "apply-failed",
        "use-new-address",
        "reset-connection",
        "wait-for-device",
        "confirm",
        "record-confirm",
        "confirm-unknown",
        "destroy-session",
    ]


def _by_step(step: str) -> dict[str, Any]:
    task: dict[str, Any] = next(t for t in _tail()["block"] if t["name"].endswith(f"|{step}"))
    return task


def test_session_is_created_with_a_timeout_beyond_the_rollback_and_validated() -> None:
    task = _by_step("create-session")
    command = task["ansible.builtin.raw"]
    assert command.startswith("ubus call session create '{\"timeout\":390}'")
    assert "jsonfilter -e @.ubus_rpc_session" in command
    assert "[0-9a-f]{32}" in task["failed_when"]


def test_session_is_granted_the_uci_scope() -> None:
    command = _by_step("grant-session")["ansible.builtin.raw"]
    assert command.startswith("ubus call session grant '")
    assert '"scope":"uci"' in command
    assert '"objects":[["*","read"],["*","write"]]' in command
    assert '"ubus_rpc_session":"{{ infrafoundry_session }}"' in command


def test_helper_is_copied_then_replayed_into_the_session_then_removed() -> None:
    copy = next(t for t in _tail()["block"] if t["name"].endswith("|copy-helper"))
    args = copy["community.openwrt.copy"]
    assert args["dest"] == HELPER
    assert args["mode"] == "0600"
    assert "ubus_rpc_session" in args["content"]
    assert args["content"].startswith("{% raw %}")
    command = _by_step("replay-staged")["ansible.builtin.raw"]
    # The helper is removed in the same step, before the apply can cut the link.
    assert command == (
        f"ucode {HELPER} {{{{ infrafoundry_session }}}} network,dhcp,firewall; "
        f"rc=$?; rm -f {HELPER}; exit $rc"
    )
    always = _tail()["always"]
    assert always[0]["ansible.builtin.raw"] == f"rm -f {HELPER}"


def test_no_task_touches_the_rpcd_save_dir() -> None:
    text = dump_playbook(build_playbook(SETTINGS, [_item(lan())]))
    assert "/var/run/rpcd" not in text
    assert "cp /tmp/.uci" not in text


def test_apply_uses_rollback_with_the_configured_timeout_and_session() -> None:
    settings = OpenWrtSettings(address="192.0.2.2", rollback_timeout=45)
    task = next(
        t for t in commit_tail(settings)[2]["block"] if t["name"].endswith("apply-with-rollback")
    )
    command = task["ansible.builtin.raw"]
    assert command.startswith("ubus call uci apply '")
    assert '"rollback":true' in command
    assert '"timeout":45' in command
    assert '"ubus_rpc_session":"{{ infrafoundry_session }}"' in command
    assert task["ignore_unreachable"] is True


def test_apply_is_recorded_only_when_it_ran() -> None:
    record = _by_step("record-apply")["ansible.builtin.set_fact"]["infrafoundry_applied"]
    assert "unreachable" in record
    assert "rc | default(1)) == 0" in record
    assert _by_step("apply-failed")["when"] == "not (infrafoundry_applied | bool)"


def test_wait_timeout_is_the_rollback_timeout_minus_fifteen() -> None:
    wait = _by_step("wait-for-device")["community.openwrt.wait_for_connection"]
    assert wait["timeout"] == 75
    settings = OpenWrtSettings(address="192.0.2.2", rollback_timeout=30)
    tail = commit_tail(settings)[2]["block"]
    waiting = next(t for t in tail if t["name"].endswith("wait-for-device"))
    assert waiting["community.openwrt.wait_for_connection"]["timeout"] == 15


def test_reconnect_resets_the_connection_before_waiting_and_confirms_last() -> None:
    names = [t["name"].split("|")[-1] for t in _tail()["block"]]
    assert names.index("use-new-address") < names.index("reset-connection")
    assert names.index("reset-connection") < names.index("wait-for-device")
    assert names.index("wait-for-device") < names.index("confirm")
    assert names.index("confirm") < names.index("destroy-session")
    assert _by_step("reset-connection")["ansible.builtin.meta"] == "reset_connection"
    assert _by_step("use-new-address")["when"] == "infrafoundry_reconnect_host is defined"
    assert _by_step("confirm")["ansible.builtin.raw"].startswith("ubus call uci confirm '")


def test_confirm_survives_a_lost_connection_and_records_what_happened() -> None:
    confirm = _by_step("confirm")
    assert confirm["ignore_unreachable"] is True
    assert confirm["register"] == "infrafoundry_confirm"
    assert _by_step("record-confirm")["ansible.builtin.set_fact"] == {
        "infrafoundry_confirmed": True
    }
    assert "unreachable" in _by_step("record-confirm")["when"]
    unknown = _by_step("confirm-unknown")
    assert ROLLBACK_MARKER not in unknown["ansible.builtin.fail"]["msg"]
    assert "unreachable" in unknown["when"]


def test_session_cleanup_after_the_confirm_ignores_a_lost_connection() -> None:
    destroy = _by_step("destroy-session")
    assert destroy["ignore_unreachable"] is True
    assert destroy["failed_when"] is False


def test_rescue_reverts_only_when_apply_was_not_reached() -> None:
    revert, session_revert, destroy, cleanup, pending, unknown, after, failed = rescue_tasks(
        SETTINGS
    )
    assert session_revert["ansible.builtin.raw"].startswith("ubus call uci revert '")
    assert '"config":"{{ item }}"' in session_revert["ansible.builtin.raw"]
    assert session_revert["loop"] == ["network", "dhcp", "firewall"]
    assert "not (infrafoundry_applied" in session_revert["when"]
    assert "infrafoundry_session is defined" in session_revert["when"]
    assert cleanup["ansible.builtin.raw"] == f"rm -f {HELPER}"
    assert revert[UCI] == {"command": "revert", "config": "{{ item }}"}
    assert revert["loop"] == ["network", "dhcp", "firewall"]
    assert "not (infrafoundry_applied" in revert["when"]
    assert destroy["ansible.builtin.raw"].startswith("ubus call session destroy '")
    assert "infrafoundry_session is defined" in destroy["when"]
    assert "not (infrafoundry_applied" in destroy["when"]
    assert ROLLBACK_MARKER in pending["ansible.builtin.fail"]["msg"]
    assert "90 s" in pending["ansible.builtin.fail"]["msg"]
    assert pending["when"] == (
        "(infrafoundry_applied | default(false) | bool)"
        " and not (infrafoundry_confirmed | default(false) | bool)"
        " and not (infrafoundry_confirm.unreachable | default(false) | bool)"
    )
    assert ROLLBACK_MARKER not in unknown["ansible.builtin.fail"]["msg"]
    assert "unknown" in unknown["ansible.builtin.fail"]["msg"]
    assert unknown["when"].endswith(
        "and (infrafoundry_confirm.unreachable | default(false) | bool)"
    )
    assert ROLLBACK_MARKER not in after["ansible.builtin.fail"]["msg"]
    assert after["when"].endswith("and (infrafoundry_confirmed | default(false) | bool)")
    assert failed["when"] == "not (infrafoundry_applied | default(false) | bool)"


def test_play_orders_types_and_puts_deletes_last() -> None:
    items = [_item(web()), _absent(printer()), _item(lan()), _item(res("dhcp.pool", "lan"))]
    names = [t["name"] for t in _block(items)["block"] if "|commit|" not in t["name"]]
    assert names == [
        "infrafoundry|network.interface|lan",
        "infrafoundry|dhcp.pool|lan",
        "infrafoundry|firewall.redirect|web",
        "infrafoundry|absent|dhcp.host|printer",
    ]


def test_play_structure_and_yaml_round_trip() -> None:
    play = build_playbook(SETTINGS, [_item(lan()), _item(printer())])
    assert play[0]["hosts"] == "all"
    assert play[0]["gather_facts"] is False
    assert play[0]["tasks"][-1]["rescue"]
    text = dump_playbook(play)
    assert yaml.safe_load(text) == play
    assert "autocommit" not in text


def test_user_values_cannot_break_the_yaml() -> None:
    nasty = printer(hostname='x: [y] # \'"quoted" & more')
    play = build_playbook(SETTINGS, [_item(nasty)])
    assert yaml.safe_load(dump_playbook(play)) == play
    stage = next(t for t in play[0]["tasks"][-1]["block"] if t["name"].endswith("|printer"))
    assert stage[UCI]["value"]["name"] == 'x: [y] # \'"quoted" & more'


def _allow() -> Desired:
    return _item(res("glinet.host_allowlist", "router-admin-names", hosts=["router-b", "router-a"]))


def _allow_tasks(item: Desired | None = None) -> list[dict[str, Any]]:
    return host_allowlist_tasks(item or _allow(), 0)


def _step(tasks: list[dict[str, Any]], suffix: str) -> dict[str, Any]:
    return next(t for t in tasks if t["name"].endswith(f"|{suffix}"))


def test_allowlist_only_run_has_no_module_task_and_no_generic_block() -> None:
    tasks = build_playbook(SETTINGS, [_allow()])[0]["tasks"]
    assert [t["name"] for t in tasks] == ["infrafoundry|host-allowlist|router-admin-names"]
    text = dump_playbook(build_playbook(SETTINGS, [_allow()]))
    assert "community.openwrt" not in text
    assert "ucode" not in text
    assert "infrafoundry|preflight|" not in text
    assert "infrafoundry|commit|" not in text


def test_allowlist_block_order_and_tags() -> None:
    inner = _allow_tasks()
    assert [t["name"] for t in inner] == [
        "infrafoundry|host-allowlist|router-admin-names|guard",
        "infrafoundry|host-allowlist|router-admin-names|guard-missing",
        "infrafoundry|host-allowlist|router-admin-names|guard-error",
        "infrafoundry|host-allowlist|router-admin-names|preflight",
        "infrafoundry|host-allowlist|router-admin-names|preflight-fail",
        "infrafoundry|host-allowlist|router-admin-names|read",
        "infrafoundry|glinet.host_allowlist|router-admin-names",
        "infrafoundry|host-allowlist|router-admin-names|apply",
    ]
    assert all(t["tags"] == ["router-admin-names"] for t in inner)
    block = build_playbook(SETTINGS, [_allow()])[0]["tasks"][0]
    assert block["tags"] == ["router-admin-names"]


def test_allowlist_read_tasks_run_in_check_mode_and_never_change() -> None:
    inner = _allow_tasks()
    for suffix in ("guard", "preflight", "read"):
        task = _step(inner, suffix)
        assert task["check_mode"] is False and task["changed_when"] is False
    assert _step(inner, "guard")["failed_when"] is False
    assert shlex.split(_step(inner, "guard")["ansible.builtin.raw"]) == [
        "uci",
        "-q",
        "get",
        "oui-httpd.main",
    ]
    assert shlex.split(_step(inner, "preflight")["ansible.builtin.raw"]) == [
        "uci",
        "-q",
        "changes",
        "oui-httpd",
    ]
    assert _step(inner, "read")["ansible.builtin.raw"].endswith("|| [ $? -eq 1 ]")


def test_allowlist_guard_messages_and_conditions() -> None:
    inner = _allow_tasks()
    missing, error = _step(inner, "guard-missing"), _step(inner, "guard-error")
    assert missing["when"].endswith("| default(0) == 1")
    assert "not a GL.iNet firmware" in missing["ansible.builtin.fail"]["msg"]
    assert "not in [0, 1]" in error["when"]
    assert "could not run uci on the device (rc" in error["ansible.builtin.fail"]["msg"]
    fail = _step(inner, "preflight-fail")
    assert "already pending" in fail["ansible.builtin.fail"]["msg"]
    assert "length > 0" in fail["when"]


def test_allowlist_report_carries_the_diff_and_the_ordered_change_test() -> None:
    report = _step(_allow_tasks(), "router-admin-names")
    diff = report["ansible.builtin.debug"]["msg"]["infrafoundry_diff"]
    assert diff["after"] == {"allowed_host": "router-b router-a"}
    assert "infrafoundry_allowlist_0_current.stdout" in diff["before"]["allowed_host"]
    assert report["changed_when"].endswith('.split() != ["router-b", "router-a"]')
    assert "check_mode" not in report


def test_allowlist_apply_deletes_adds_in_order_commits_and_reverts() -> None:
    apply_task = _step(_allow_tasks(), "apply")
    assert apply_task["when"].startswith("not ansible_check_mode and (")
    words = shlex.split(apply_task["ansible.builtin.raw"])
    adds = [w for w in words if w.startswith("oui-httpd.main.allowed_host=")]
    assert adds == [
        "oui-httpd.main.allowed_host=router-b",
        "oui-httpd.main.allowed_host=router-a",
    ]
    assert words[:6] == ["{", "uci", "-q", "delete", "oui-httpd.main.allowed_host", "||"]
    assert words.index("commit") > max(i for i, w in enumerate(words) if w == "add_list")
    tail = words[words.index("commit") :]
    assert tail[:3] == ["commit", "oui-httpd", "||"]
    assert tail[3:] == ["{", "rc=$?;", "uci", "-q", "revert", "oui-httpd;", "exit", "$rc;", "}"]


def test_allowlist_values_are_shell_quoted() -> None:
    item = dataclasses.replace(_allow(), entries=("a.example.com; reboot",))
    command = _step(_allow_tasks(item), "apply")["ansible.builtin.raw"]
    assert "'oui-httpd.main.allowed_host=a.example.com; reboot'" in command
    assert "oui-httpd.main.allowed_host=a.example.com; reboot" in shlex.split(command)


def test_allowlist_reload_task_only_when_the_spec_sets_a_service() -> None:
    item = _allow()
    assert not any(t["name"].endswith("|reload") for t in _allow_tasks(item))
    spec = dataclasses.replace(item.spec, reload_service="oui-httpd")
    inner = _allow_tasks(dataclasses.replace(item, spec=spec))
    reload = _step(inner, "reload")
    assert reload["ansible.builtin.raw"] == "/etc/init.d/oui-httpd reload"
    assert reload["when"] == _step(inner, "apply")["when"]
    assert inner[-1] is reload


def test_mixed_run_puts_the_allowlist_first_and_leaves_the_generic_block_unchanged() -> None:
    mixed = build_playbook(SETTINGS, [_allow(), _item(lan())])[0]["tasks"]
    plain = build_playbook(SETTINGS, [_item(lan())])[0]["tasks"]
    assert mixed[0]["name"] == "infrafoundry|host-allowlist|router-admin-names"
    assert mixed[1:] == plain
    assert "oui-httpd" not in dump_playbook([{"tasks": mixed[1:]}])


def test_run_without_the_allowlist_has_no_allowlist_task() -> None:
    text = dump_playbook(build_playbook(SETTINGS, [_item(lan())]))
    assert "oui-httpd" not in text and "host-allowlist" not in text


def test_host_allowlist_playbook_round_trips_through_yaml() -> None:
    for items in ([_allow()], [_allow(), _item(lan())]):
        play = build_playbook(SETTINGS, items)
        assert yaml.safe_load(dump_playbook(play)) == play


def test_an_absent_plain_uci_item_is_never_rendered() -> None:
    """The schema forbids ``absent`` on the allowlist; the renderer refuses it too."""
    import pytest

    with pytest.raises(ValueError, match="cannot be absent"):
        build_playbook(SETTINGS, [dataclasses.replace(_allow(), absent=True)])
