"""ProxmoxOvaPowerRunner plan, apply and destroy (#1946)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.proxmox_ova_power_runner import ProxmoxOvaPowerRunner
from infrafoundry.providers.mikrotik import MikroTikProvider
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.ova_power import (
    OvaPowerAction,
    OvaPowerApplyResult,
    OvaPowerPlan,
)

pytestmark = pytest.mark.unit


def _vm(name: str = "vm1") -> ResourceConfig:
    return ResourceConfig(name=name, type="vm", provider="proxmox", config={})


def _net() -> ResourceConfig:
    return ResourceConfig(name="lan", type="network", provider="proxmox", config={})


def _provider(tmp_path: Path) -> ProxmoxProvider:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def _runner() -> tuple[ProxmoxOvaPowerRunner, io.StringIO]:
    out = io.StringIO()
    return ProxmoxOvaPowerRunner(Console(file=out, width=200, no_color=True)), out


def _with(resources: list[ResourceConfig]) -> Any:
    return patch.object(ProxmoxOvaPowerRunner, "_load_resources", return_value=resources)


def _start() -> OvaPowerAction:
    return OvaPowerAction("vm1", "pve1", 950, "start")


def test_identity() -> None:
    runner = ProxmoxOvaPowerRunner()
    assert runner.tool_name == "proxmox_ova_power"
    assert runner.priority == -10
    assert runner.is_iac_runner
    assert callable(getattr(ProxmoxProvider, "generate_proxmox_ova_power", None))


def test_non_proxmox_provider_is_a_no_op(tmp_path: Path) -> None:
    runner, _ = _runner()
    provider = MikroTikProvider(tmp_path, tmp_path / "generated")
    assert runner.plan(provider)["success"]
    assert runner.apply(provider)["success"]
    assert runner.destroy(provider)["success"]


def test_environment_without_vms_calls_nothing(tmp_path: Path) -> None:
    runner, out = _runner()
    with _with([_net()]), patch.object(ProxmoxProvider, "ova_power_plan") as plan:
        result = runner.plan(_provider(tmp_path))
    assert result["success"] and not result["has_changes"]
    plan.assert_not_called()
    assert out.getvalue() == ""


def test_target_filter_excluding_the_vm_is_a_no_op(tmp_path: Path) -> None:
    runner, _ = _runner()
    with _with([_vm()]), patch.object(ProxmoxProvider, "ova_power_plan") as plan:
        result = runner.plan(_provider(tmp_path), target_resources=["other"])
    assert not result["has_changes"]
    plan.assert_not_called()


def test_provider_without_config_dir_is_a_no_op() -> None:
    runner, out = _runner()
    provider = Mock(spec=ProxmoxProvider)
    provider.name = "proxmox"
    for call in (runner.plan, runner.apply, runner.destroy):
        assert call(provider)["success"]
    provider.ova_power_plan.assert_not_called()
    provider.ova_power_apply.assert_not_called()
    assert out.getvalue() == ""


def test_plan_with_changes(tmp_path: Path) -> None:
    runner, out = _runner()
    plan = OvaPowerPlan(actions=[_start()], warnings=["power state of vm9 unknown: down"])
    with _with([_vm()]), patch.object(ProxmoxProvider, "ova_power_plan", return_value=plan):
        result = runner.plan(_provider(tmp_path))
    assert result["success"] and result["has_changes"]
    assert "proxmox_ova_power: 1 to start: vm1" in out.getvalue()
    assert "vm9 unknown" in out.getvalue()
    assert "1 to start" in result["changes_summary"]
    assert json.loads(result["output"]) == {"start": 1, "stop": 0}


def test_plan_without_changes(tmp_path: Path) -> None:
    runner, out = _runner()
    with (
        _with([_vm()]),
        patch.object(ProxmoxProvider, "ova_power_plan", return_value=OvaPowerPlan()),
    ):
        result = runner.plan(_provider(tmp_path))
    assert result["success"] and not result["has_changes"]
    assert result["changes_summary"] == "No changes"
    # Printed like terraform's "No changes", so a clean run is not mistaken for no run.
    assert "proxmox_ova_power: No changes" in out.getvalue()


def test_apply_success(tmp_path: Path) -> None:
    runner, _ = _runner()
    outcome = OvaPowerApplyResult(completed=[_start()])
    with _with([_vm()]), patch.object(ProxmoxProvider, "ova_power_apply", return_value=outcome):
        result = runner.apply(_provider(tmp_path))
    assert result["success"]
    assert result["resources_updated"] == 1


def test_apply_failure(tmp_path: Path) -> None:
    runner, _ = _runner()
    outcome = OvaPowerApplyResult(error="start of VM vm1 failed: boom")
    with _with([_vm()]), patch.object(ProxmoxProvider, "ova_power_apply", return_value=outcome):
        result = runner.apply(_provider(tmp_path))
    assert not result["success"]
    assert "boom" in result["error"]


def test_destroy_succeeds_without_power_calls(tmp_path: Path) -> None:
    runner, _ = _runner()
    with (
        _with([_vm()]),
        patch.object(ProxmoxProvider, "ova_power_apply") as apply,
        patch.object(ProxmoxProvider, "ova_power_destroy", return_value=OvaPowerApplyResult()),
    ):
        result = runner.destroy(_provider(tmp_path))
    assert result["success"]
    apply.assert_not_called()
