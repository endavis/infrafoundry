"""Tests for the DHCP guest restart of a renumbered subnet (#2000)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.proxmox.dhcp_guests import Guest, guests_by_mac, reboot_guests
from tests.helpers.mocks import proxmox_client_mock

MAC_Q = "02:00:00:00:00:01"
MAC_L = "02:00:00:00:00:02"


def _client(
    resources: list[dict[str, Any]],
    configs: dict[str, dict[str, Any]],
    *,
    fail_post: set[str] | None = None,
) -> Any:
    def get_json(endpoint: str, **_: Any) -> dict[str, Any]:
        if endpoint == "cluster/resources":
            return {"data": resources}
        return {"data": configs[endpoint]}

    def post_json(endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        if fail_post and endpoint in fail_post:
            raise APIError("boom")
        return {}

    client = proxmox_client_mock()
    client.get_json = MagicMock(side_effect=get_json)
    client.post_json = MagicMock(side_effect=post_json)
    return client


def _vm(vmid: int, kind: str, **extra: Any) -> dict[str, Any]:
    return {"vmid": vmid, "type": kind, "node": "pve1", "status": "running", "name": "g", **extra}


def test_guests_by_mac_matches_qemu_and_lxc() -> None:
    client = _client(
        [_vm(100, "qemu"), _vm(101, "lxc")],
        {
            "nodes/pve1/qemu/100/config": {"net0": f"virtio={MAC_Q.upper()},bridge=vmbr0"},
            "nodes/pve1/lxc/101/config": {"net0": f"name=eth0,hwaddr={MAC_L},bridge=vmbr0"},
        },
    )
    found = guests_by_mac(client, [MAC_Q, MAC_L])
    assert found[MAC_Q] == Guest("pve1", "qemu", 100, "g", MAC_Q)
    assert found[MAC_L].kind == "lxc"
    client.get_json.assert_any_call("cluster/resources", params={"type": "vm"})


def test_guests_by_mac_ignores_stopped_and_templates() -> None:
    client = _client(
        [_vm(100, "qemu", status="stopped"), _vm(101, "qemu", template=1)],
        {
            "nodes/pve1/qemu/100/config": {"net0": f"virtio={MAC_Q}"},
            "nodes/pve1/qemu/101/config": {"net0": f"virtio={MAC_Q}"},
        },
    )
    assert guests_by_mac(client, [MAC_Q]) == {}


def test_reboot_guests_posts_the_right_path_per_kind() -> None:
    client = _client([], {})
    outcome = reboot_guests(
        client, [Guest("pve1", "qemu", 100, "a", MAC_Q), Guest("pve1", "lxc", 101, "b", MAC_L)]
    )
    client.post_json.assert_any_call("nodes/pve1/qemu/100/status/reboot", {})
    client.post_json.assert_any_call("nodes/pve1/lxc/101/status/reboot", {})
    assert outcome.restarted == {MAC_Q, MAC_L}


def test_one_failing_reboot_does_not_stop_the_others() -> None:
    client = _client([], {}, fail_post={"nodes/pve1/qemu/100/status/reboot"})
    outcome = reboot_guests(
        client, [Guest("pve1", "qemu", 100, "a", MAC_Q), Guest("pve1", "lxc", 101, "b", MAC_L)]
    )
    assert outcome.restarted == {MAC_L}
    assert any("Could not reboot qemu 100" in line for line in outcome.lines)


def test_provider_hook_without_credentials_returns_a_skip_line(tmp_path: Path) -> None:
    from infrafoundry.core.config.models import EnvironmentConfig
    from infrafoundry.providers.proxmox import ProxmoxProvider

    provider = ProxmoxProvider(tmp_path / "config", tmp_path / "output")
    outcome = provider.restart_dhcp_guests([MAC_Q], EnvironmentConfig(name="dev"))
    assert outcome.restarted == set()
    assert "skipped" in outcome.lines[0]
    assert provider.restart_dhcp_guests([MAC_Q], None).restarted == set()


def test_guests_by_mac_counts_unreadable_configs(caplog: pytest.LogCaptureFixture) -> None:
    """An unreadable guest config is skipped and logged as a count, never per guest."""

    def get_json(endpoint: str, **_: Any) -> dict[str, Any]:
        if endpoint == "cluster/resources":
            return {"data": [_vm(100, "qemu"), _vm(101, "lxc")]}
        if endpoint == "nodes/pve1/qemu/100/config":
            raise APIError("secret-bearing detail")
        return {"data": {"net0": f"name=eth0,hwaddr={MAC_L}"}}

    client = proxmox_client_mock()
    client.get_json = MagicMock(side_effect=get_json)
    with caplog.at_level(logging.WARNING):
        found = guests_by_mac(client, [MAC_Q, MAC_L])
    assert set(found) == {MAC_L}
    assert "could not read the config of 1 running guest(s)" in caplog.text
    assert "secret-bearing detail" not in caplog.text
    assert "100" not in caplog.text
