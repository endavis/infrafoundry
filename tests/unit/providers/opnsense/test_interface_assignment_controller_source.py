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


def test_set_address_writes_only_ipaddr_and_subnet(php_source: str) -> None:
    body = _action_body(php_source, "setAddressAction")
    assert "$node->{self::CONFIG_KEY_IPADDR} =" in body
    assert "$node->{self::CONFIG_KEY_SUBNET} =" in body
    for forbidden in (
        "CONFIG_KEY_IF}",
        "CONFIG_KEY_DESCR",
        "CONFIG_KEY_ENABLE",
        "CONFIG_KEY_IPADDRV6",
        "CONFIG_KEY_SUBNETV6",
    ):
        assert forbidden not in body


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
