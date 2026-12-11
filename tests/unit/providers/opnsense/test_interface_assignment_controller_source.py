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
