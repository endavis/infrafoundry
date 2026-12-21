"""Power state of OVA and disk-image VMs (#1946). No live calls."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.ova_power import (
    apply_ova_power,
    declared_power,
    plan_ova_power,
)
from tests.helpers.mocks import proxmox_client_mock

pytestmark = pytest.mark.unit


def _vm(name: str = "vm1", node: str = "pve1", vmid: int = 950, **config: Any) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="vm",
        provider="proxmox",
        config={
            "name": name,
            "target_node": node,
            "vmid": vmid,
            "ova_source": "/var/lib/vz/a.ova",
            **config,
        },
    )


def _client(
    live: dict[str, list[dict[str, Any]]] | None = None,
    *,
    settle: str | None = "running",
    list_errors: dict[str, APIError] | None = None,
    post_error: APIError | None = None,
) -> Any:
    """``live`` maps a node to its qemu listing; ``settle`` is what status/current returns."""
    live = live if live is not None else {"pve1": [{"vmid": 950, "status": "stopped"}]}
    list_errors = list_errors or {}

    def get_json(endpoint: str, **_: Any) -> dict[str, Any]:
        if endpoint.endswith("/status/current"):
            return {"data": {"status": settle}}
        node = endpoint.split("/")[1]
        if node in list_errors:
            raise list_errors[node]
        return {"data": live.get(node, [])}

    client = proxmox_client_mock()
    client.get_json = MagicMock(side_effect=get_json)
    client.post_json = MagicMock(side_effect=post_error)
    return client


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({}, "running"),
        ({"started": True}, "running"),
        ({"started": False}, "stopped"),
        ({"oncreate": False}, None),
        ({"oncreate": True}, "running"),
        ({"started": True, "oncreate": False}, "running"),
    ],
)
def test_declared_power(config: dict[str, Any], expected: str | None) -> None:
    assert declared_power(config) == expected


def test_stopped_vm_declared_running_is_started() -> None:
    plan = plan_ova_power(_client(), [_vm()])
    assert plan.summary_lines() == ["1 to start: vm1"]
    assert plan.has_changes
    assert plan.counts == {"start": 1, "stop": 0}


def test_running_vm_has_no_change() -> None:
    client = _client({"pve1": [{"vmid": 950, "status": "running"}]})
    plan = plan_ova_power(client, [_vm()])
    assert plan.summary_lines() == ["No changes"]
    assert not plan.has_changes


def test_oncreate_false_vm_is_never_touched() -> None:
    stopped = plan_ova_power(_client(), [_vm(oncreate=False)])
    running = plan_ova_power(
        _client({"pve1": [{"vmid": 950, "status": "running"}]}), [_vm(oncreate=False)]
    )
    assert not stopped.has_changes
    assert not running.has_changes


def test_explicit_started_false_stops_a_running_vm() -> None:
    client = _client({"pve1": [{"vmid": 950, "status": "running"}]})
    plan = plan_ova_power(client, [_vm(started=False)])
    assert plan.summary_lines() == ["1 to stop: vm1"]
    assert plan.counts == {"start": 0, "stop": 1}


def test_missing_vmid_gets_no_action() -> None:
    plan = plan_ova_power(_client({"pve1": []}), [_vm()])
    assert not plan.has_changes


def test_vm_without_target_is_a_warning() -> None:
    vm = _vm()
    del vm.config["target_node"]
    plan = plan_ova_power(_client(), [vm])
    assert not plan.has_changes
    assert "vm1" in plan.warnings[0]


def test_one_get_per_node_and_node_error_is_a_warning() -> None:
    client = _client(
        {"pve2": [{"vmid": 951, "status": "stopped"}]},
        list_errors={"pve1": APIError("node down")},
    )
    vms = [_vm("vm1", "pve1", 950), _vm("vm0", "pve1", 949), _vm("vm2", "pve2", 951)]
    plan = plan_ova_power(client, vms)
    listing_calls = [c.args[0] for c in client.get_json.call_args_list]
    assert sorted(listing_calls) == ["nodes/pve1/qemu", "nodes/pve2/qemu"]
    assert [a.vm for a in plan.actions] == ["vm2"]
    assert len(plan.warnings) == 2
    assert "power state of vm1 unknown" in plan.warnings[0]


def test_apply_start_posts_and_polls() -> None:
    client = _client()
    result = apply_ova_power(client, [_vm()], sleep=lambda _: None)
    client.post_json.assert_called_once_with("nodes/pve1/qemu/950/status/start", {})
    polled = [c.args[0] for c in client.get_json.call_args_list]
    assert "nodes/pve1/qemu/950/status/current" in polled
    assert result.success
    assert result.counts == {"start": 1, "stop": 0}


def test_apply_start_that_never_settles_fails() -> None:
    sleeps: list[float] = []
    result = apply_ova_power(
        _client(settle="stopped"), [_vm()], sleep=sleeps.append, start_timeout=6
    )
    assert not result.success
    assert result.error is not None and "vm1" in result.error
    assert sum(sleeps) >= 6


def test_apply_explicit_stop_is_a_graceful_shutdown() -> None:
    client = _client({"pve1": [{"vmid": 950, "status": "running"}]}, settle="stopped")
    result = apply_ova_power(client, [_vm(started=False)], sleep=lambda _: None)
    client.post_json.assert_called_once_with("nodes/pve1/qemu/950/status/shutdown", {})
    assert result.success
    assert result.counts == {"start": 0, "stop": 1}


def test_apply_api_error_stops_later_actions() -> None:
    client = _client(
        {"pve1": [{"vmid": 950, "status": "stopped"}, {"vmid": 951, "status": "stopped"}]},
        post_error=APIError("forbidden"),
    )
    result = apply_ova_power(client, [_vm("vm1", vmid=950), _vm("vm2", vmid=951)])
    assert not result.success
    assert client.post_json.call_count == 1
    assert result.completed == []


# --- provider section --------------------------------------------------------------------


@pytest.fixture
def provider(tmp_path: Path) -> ProxmoxProvider:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    p = ProxmoxProvider(config_dir, tmp_path / "output")
    p.set_environment("test")
    return p


def _regular(name: str = "plain") -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="vm",
        provider="proxmox",
        config={"name": name, "target_node": "pve1", "vmid": 960, "clone": "100"},
    )


def test_provider_plan_filters_vms_and_honours_targets(provider: ProxmoxProvider) -> None:
    image = ResourceConfig(
        name="img",
        type="vm",
        provider="proxmox",
        config={"target_node": "pve1", "vmid": 951, "disk_image_source": "/x/a.img"},
    )
    other = ResourceConfig(name="net", type="network", provider="proxmox", config={})
    client = _client(
        {
            "pve1": [
                {"vmid": 950, "status": "stopped"},
                {"vmid": 951, "status": "stopped"},
                {"vmid": 960, "status": "stopped"},
            ]
        }
    )
    resources = [_vm(), image, _regular(), other]
    with patch.object(ProxmoxProvider, "_api_client", return_value=client):
        plan = provider.ova_power_plan("test", resources)
        targeted = provider.ova_power_plan("test", resources, target_resources=["img"])
    assert sorted(a.vm for a in plan.actions) == ["img", "vm1"]
    assert [a.vm for a in targeted.actions] == ["img"]


def test_provider_without_credentials_skips_with_a_warning(provider: ProxmoxProvider) -> None:
    with patch.object(ProxmoxProvider, "_api_client", return_value=None):
        plan = provider.ova_power_plan("test", [_vm()])
        result = provider.ova_power_apply("test", [_vm()])
    assert not plan.has_changes
    assert "skipped" in plan.warnings[0]
    assert result.success
    assert "skipped" in result.warnings[0]


def test_provider_destroy_changes_nothing(provider: ProxmoxProvider) -> None:
    result = provider.ova_power_destroy("test", [_vm()])
    assert result.success
    assert result.counts == {"start": 0, "stop": 0}


def test_started_never_changes_the_generated_terraform(provider: ProxmoxProvider) -> None:
    def render(**config: Any) -> str:
        vm = provider._normalize_vm_config(_vm(**config))
        return provider.render_template("proxmox/ova_vms.tf.j2", {"ova_vms": [vm]})

    assert render() == render(started=True) == render(started=False)
