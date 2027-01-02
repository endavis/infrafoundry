"""Source-contract tests for the shipped ``AssignSettingsController.php`` (#1902).

No PHP runtime runs in CI, so these guard the two properties the Python side relies
on: ``setItem`` updates the config node in place, and only ``setItem`` accepts the
``keep`` stack type.
"""

from __future__ import annotations

import re

import pytest

from infrafoundry.providers.opnsense.extensions.interface_assignments import installer


@pytest.fixture(scope="module")
def php_source() -> str:
    return installer.local_controller_path().read_text(encoding="utf-8")


def _action_body(source: str, name: str) -> str:
    match = re.search(rf"public function {name}\(.*?\n    \}}\n", source, re.DOTALL)
    assert match is not None, name
    return match.group(0)


def test_set_item_does_not_unset_the_interface_node(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert "unset($configHandle->{self::CONFIG_KEY_INTERFACES}->{$uuid})" not in body
    assert "->addChild($uuid)" not in body


def test_keep_is_allowed_in_set_item_only(php_source: str) -> None:
    set_body = _action_body(php_source, "setItemAction")
    add_body = _action_body(php_source, "addItemAction")
    assert "validateIpv4($data, true)" in set_body
    assert "validateIpv6($data, true)" in set_body
    assert "validateIpv4($data)" in add_body
    assert "validateIpv6($data)" in add_body
    assert "validateIpv4($data, true)" not in add_body
    assert "validateIpv6($data, true)" not in add_body


# --- setAddress (#1903) ---------------------------------------------------------------


def test_set_address_writes_only_the_address_pairs(php_source: str) -> None:
    body = _action_body(php_source, "setAddressAction")
    assert "$node->{self::CONFIG_KEY_IPADDR} =" in body
    assert "$node->{self::CONFIG_KEY_SUBNET} =" in body
    assert "$node->{self::CONFIG_KEY_IPADDRV6} =" in body
    assert "$node->{self::CONFIG_KEY_SUBNETV6} =" in body
    for forbidden in (
        "CONFIG_KEY_IF}",
        "CONFIG_KEY_DESCR",
        "CONFIG_KEY_ENABLE",
        "CONFIG_KEY_DHCP6",
        "CONFIG_KEY_TRACK6_INTERFACE",
        "CONFIG_KEY_GATEWAYV6",
    ):
        assert forbidden not in body


def test_set_address_validates_ipv6_as_static(php_source: str) -> None:
    body = _action_body(php_source, "setAddressAction")
    assert "validateIpv6(" in body
    assert "self::IPV6_TYPE_STATIC" in body
    assert "FILTER_FLAG_IPV6" in body


def test_set_address_takes_exactly_one_family(php_source: str) -> None:
    body = _action_body(php_source, "setAddressAction")
    assert "Give either ipv4Address/ipv4Subnet or ipv6Address/ipv6Subnet." in body


def test_set_address_allows_lan_and_wan(php_source: str) -> None:
    body = _action_body(php_source, "setAddressAction")
    assert "'lan', 'wan'" not in body


def test_set_address_passes_detach_to_configd(php_source: str) -> None:
    body = _action_body(php_source, "setAddressAction")
    assert "configdpRun(self::BACKEND_INTERFACE_RECONFIGURE_ONE, [$uuid], $detach)" in body


@pytest.mark.parametrize(
    ("action", "ifname"),
    [("addItemAction", "$ifname"), ("setItemAction", "$uuid"), ("setAddressAction", "$uuid")],
)
def test_writes_reconfigure_the_named_interface(php_source: str, action: str, ifname: str) -> None:
    # configd's 'interface reconfigure' runs rc.configure_interface <ifname>; with 'all'
    # it changes nothing, which left a saved address unapplied on a live box (#1903).
    body = _action_body(php_source, action)
    assert f"configdpRun(self::BACKEND_INTERFACE_RECONFIGURE_ONE, [{ifname}]" in body
    assert "configdRun(self::BACKEND_INTERFACE_RECONFIGURE" not in body
    assert "'interface reconfigure'" in php_source


def test_set_address_never_unsets_or_readds_the_node(php_source: str) -> None:
    body = _action_body(php_source, "setAddressAction")
    assert "unset(" not in body
    assert "->addChild(" not in body


# --- lan and wan in setItem (#2147) ---------------------------------------------------


def test_set_item_accepts_lan_and_wan(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert "'lan', 'wan'" not in body
    assert "not permitted" not in body


def test_set_item_keeps_the_exists_and_device_collision_checks(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert "is already assigned to interface" in body
    assert "Interface '{$uuid}' does not exist." in body


def test_del_item_still_refuses_lan_and_wan(php_source: str) -> None:
    body = _action_body(php_source, "delItemAction")
    assert "['lan', 'wan']" in body
    assert "Deletion of core interfaces" in body


# --- relink apply for a device change (#2147) -----------------------------------------


def _private_body(source: str, name: str) -> str:
    match = re.search(rf"private function {name}\(.*?\n    \}}\n", source, re.DOTALL)
    assert match is not None, name
    return match.group(0)


def test_relink_only_on_device_or_mode_change_with_class_guard(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert "$deviceChanged = $current_device !== $kernel_device;" in body
    assert "$needsReset = $deviceChanged || $modeChanged;" in body
    assert "$hasRelink = class_exists(NetworkInterface::class);" in body
    assert "$relink = $needsReset && $hasRelink;" in body
    assert "if ($relink) {" in body
    assert "relinkInterface(" in body


def test_pending_changes_are_refused_before_the_node_changes(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert body.index("assertNoPendingInterfaceChanges()") < body.index("applyAssignmentToNode(")
    check = _private_body(php_source, "assertNoPendingInterfaceChanges")
    assert "getTodoFilename()" in check
    assert "OPNsense has pending interface changes" in check


def test_relink_applies_before_the_config_save(php_source: str) -> None:
    body = _private_body(php_source, "relinkInterface")
    assert "'pending_action' => self::PENDING_ACTION_RELINK" in body
    assert "PENDING_ACTION_RELINK = 'relink'" in php_source
    assert "BACKEND_INTERFACE_APPLY = 'interface apply'" in php_source
    assert body.index("BACKEND_INTERFACE_APPLY") < body.index("->save()")
    assert "$applyResult === 'OK'" in body


def test_relink_removes_the_todo_file_on_every_path(php_source: str) -> None:
    body = _private_body(php_source, "relinkInterface")
    assert "finally {" in body
    assert body.count("unlink($todoFile)") >= 3
    assert "BACKEND_INTERFACE_RECONFIGURE_ONE" in body
    assert "the configuration was not changed" in _action_body(php_source, "setItemAction")


def test_relink_reloads_the_filter_after_the_save(php_source: str) -> None:
    body = _private_body(php_source, "relinkInterface")
    assert "BACKEND_FILTER_RELOAD = 'filter reload skip_alias'" in php_source
    assert body.index("->save()") < body.index("BACKEND_FILTER_RELOAD")


def test_unchanged_device_path_still_saves_and_reconfigures_once(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    else_part = body[body.index("} else {", body.index("relinkInterface(")) :]
    assert "$config->save();" in else_part
    assert "BACKEND_INTERFACE_RECONFIGURE_ONE, [$uuid]" in else_part


# --- relink apply for a mode change (#2154) -------------------------------------------


def test_mode_change_decided_before_the_node_changes(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert "$modeChanged = $this->stackModeChanged($existingNode, $ipv4, $ipv6);" in body
    assert body.index("stackModeChanged(") < body.index("assertNoPendingInterfaceChanges()")
    assert body.index("assertNoPendingInterfaceChanges()") < body.index("applyAssignmentToNode(")


def test_stack_mode_reads_none_static_and_keywords(php_source: str) -> None:
    body = _private_body(php_source, "stackMode")
    assert "return 'none';" in body
    assert "FILTER_VALIDATE_IP" in body
    assert "return 'static';" in body
    assert "return $value;" in body


def test_keep_never_changes_the_mode(php_source: str) -> None:
    body = _private_body(php_source, "stackModeChanged")
    assert "$ipv4['type'] !== self::TYPE_KEEP" in body
    assert "$ipv6['type'] !== self::TYPE_KEEP" in body


def test_static_to_static_is_not_a_mode_change(php_source: str) -> None:
    body = _private_body(php_source, "stackModeChanged")
    assert "$ipv4['type'] === self::IPV4_TYPE_STATIC ? 'static'" in body
    assert "$ipv6['type'] === self::IPV6_TYPE_STATIC" in body
    assert "$newV4 !== $oldV4" in body
    assert "$newV6 !== $oldV6" in body


def test_mode_change_failure_message_keeps_the_device_text(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert "could not be moved to the new device; the configuration was not changed." in body
    assert "could not be switched to the new address mode" in body
    assert "$deviceChanged" in body[body.index("$failure =") :]


def test_old_firmware_warns_when_a_reset_was_needed(php_source: str) -> None:
    body = _action_body(php_source, "setItemAction")
    assert "if ($needsReset && !$hasRelink) {" in body
    assert "$result['warning']" in body
    assert "until the firewall reboots" in body
    # The old save then one reconfigure path stays for firmware without the class.
    assert "BACKEND_INTERFACE_RECONFIGURE_ONE" in body


# --- stored DHCPv6 keyword (#2148) ----------------------------------------------------


def test_dhcpv6_payload_type_is_dhcp_and_stored_value_is_dhcp6(php_source: str) -> None:
    assert "private const IPV6_TYPE_DHCP = 'dhcp';" in php_source
    assert "private const CONFIG_VALUE_IPADDRV6_DHCP = 'dhcp6';" in php_source
    body = _private_body(php_source, "applyAssignmentToNode")
    assert "{self::CONFIG_KEY_IPADDRV6} = self::CONFIG_VALUE_IPADDRV6_DHCP;" in body
    assert "{self::CONFIG_KEY_IPADDRV6} = self::IPV6_TYPE_DHCP" not in body


def test_unchanged_dhcpv6_is_not_a_mode_change(php_source: str) -> None:
    body = _private_body(php_source, "stackModeChanged")
    assert "$newV6 = self::CONFIG_VALUE_IPADDRV6_DHCP;" in body
    assert "$newV6 = self::IPV6_TYPE_DHCP;" not in body


def test_reader_reports_new_and_old_dhcpv6_values_as_dhcp(php_source: str) -> None:
    body = _private_body(php_source, "nodeToAssignArray")
    assert "private const CONFIG_VALUE_IPADDRV6_DHCP_LEGACY = 'dhcp';" in php_source
    assert (
        "if ($ipaddrv6 === self::CONFIG_VALUE_IPADDRV6_DHCP"
        " || $ipaddrv6 === self::CONFIG_VALUE_IPADDRV6_DHCP_LEGACY) {" in body
    )
    assert "$out['ipv6Type'] = self::IPV6_TYPE_DHCP;" in body
