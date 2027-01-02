"""ProxmoxCorosyncRunner plan, apply and destroy (#1830)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.proxmox_corosync_runner import ProxmoxCorosyncRunner
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.mikrotik import MikroTikProvider
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.corosync.manager import CorosyncApplyResult
from infrafoundry.providers.proxmox.corosync.plan import CorosyncPlan

pytestmark = pytest.mark.unit


def _corosync() -> ResourceConfig:
    return ResourceConfig(name="cluster", type="corosync", provider="proxmox", config={})


def _vm() -> ResourceConfig:
    return ResourceConfig(name="vm", type="vm", provider="proxmox", config={})


def _provider(tmp_path: Path) -> ProxmoxProvider:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def _runner() -> tuple[ProxmoxCorosyncRunner, io.StringIO]:
    out = io.StringIO()
    return ProxmoxCorosyncRunner(Console(file=out, width=200, no_color=True)), out


def _with(resources: list[ResourceConfig]) -> Any:
    return patch.object(ProxmoxCorosyncRunner, "_load_resources", return_value=resources)


def _changes() -> CorosyncPlan:
    return CorosyncPlan(add_links={1: None}, add_addresses={"pve1": {1: "198.51.100.11"}})


def test_non_proxmox_provider_is_a_no_op(tmp_path: Path) -> None:
    runner, _ = _runner()
    provider = MikroTikProvider(tmp_path, tmp_path / "generated")
    assert runner.plan(provider)["success"]
    assert runner.apply(provider)["success"]
    assert runner.destroy(provider)["success"]


def test_environment_without_corosync_calls_nothing(tmp_path: Path) -> None:
    runner, out = _runner()
    with _with([_vm()]), patch.object(ProxmoxProvider, "corosync_plan") as plan:
        result = runner.plan(_provider(tmp_path))
    assert result["success"] and not result["has_changes"]
    assert result["changes_summary"] == "No changes"
    plan.assert_not_called()
    assert out.getvalue() == ""


def test_provider_without_config_dir_is_a_no_op_before_needing_an_environment() -> None:
    """A proxmox provider with no config directory and no environment set runs nothing.

    The runner sees every proxmox provider; one that cannot hold corosync resources must not
    fail for want of an environment (orchestrator runs use spec mocks shaped like this).
    """
    runner, out = _runner()
    provider = Mock(spec=ProxmoxProvider)
    provider.name = "proxmox"
    for call in (runner.plan, runner.apply, runner.destroy):
        result = call(provider)
        assert result["success"]
    provider.corosync_plan.assert_not_called()
    provider.corosync_apply.assert_not_called()
    assert out.getvalue() == ""


def test_plan_with_changes(tmp_path: Path) -> None:
    runner, out = _runner()
    with (
        _with([_corosync()]),
        patch.object(ProxmoxProvider, "corosync_plan", return_value=_changes()),
    ):
        result = runner.plan(_provider(tmp_path))
    assert result["success"] and result["has_changes"]
    assert "proxmox_corosync: add link 1" in out.getvalue()
    assert json.loads(result["output"])["create"] == 1


def test_plan_refusal_fails(tmp_path: Path) -> None:
    runner, _ = _runner()
    plan = CorosyncPlan(refusals=["not quorate", "would remove link 2"])
    with _with([_corosync()]), patch.object(ProxmoxProvider, "corosync_plan", return_value=plan):
        result = runner.plan(_provider(tmp_path))
    assert not result["success"]
    assert "not quorate" in result["error"] and "would remove link 2" in result["error"]


def test_apply_success_and_failure(tmp_path: Path) -> None:
    runner, _ = _runner()
    ok = CorosyncApplyResult(
        counts={"create": 1, "update": 0, "delete": 0},
        completed=["write"],
        outcomes=[ResourceOutcome("proxmox_corosync.cluster", "update", "cluster")],
    )
    with _with([_corosync()]), patch.object(ProxmoxProvider, "corosync_apply", return_value=ok):
        result = runner.apply(_provider(tmp_path))
    assert result["success"] and result["resources_created"] == 1
    for bad in (CorosyncApplyResult(refusals=["no"]), CorosyncApplyResult(error="boom")):
        with (
            _with([_corosync()]),
            patch.object(ProxmoxProvider, "corosync_apply", return_value=bad),
        ):
            assert not runner.apply(_provider(tmp_path))["success"]


def test_destroy_never_removes(tmp_path: Path) -> None:
    runner, out = _runner()
    provider = _provider(tmp_path)
    with _with([_corosync()]), patch.object(ProxmoxProvider, "_corosync_manager") as manager:
        result = runner.destroy(provider)
    assert result["success"] and result["resources_destroyed"] == 0
    assert "never removed by destroy" in out.getvalue()
    manager.assert_not_called()


def test_parse_plan_for_drift() -> None:
    runner, _ = _runner()
    drift = runner.parse_plan_for_drift(
        {"success": True, "output": json.dumps(_changes().counts), "changes_summary": "x"}
    )
    assert drift["has_changes"] and drift["to_add"] == 1
    assert not runner.parse_plan_for_drift({"success": False, "error": "e"})["has_changes"]


def test_target_filter_excluding_corosync_is_a_no_op(tmp_path: Path) -> None:
    runner, _ = _runner()
    plan = Mock()
    with _with([_corosync()]), patch.object(ProxmoxProvider, "corosync_plan", plan):
        result = runner.plan(_provider(tmp_path), target_resources=["other"])
    assert not result["has_changes"]
    plan.assert_not_called()


def test_registry_key_matches_the_provider_dispatch_hook(tmp_path: Path) -> None:
    """The orchestrator calls ``generate_<registry key>``; the key must be ``proxmox_corosync``."""
    from infrafoundry.core.runners.runner_registry import RunnerRegistry

    registry = RunnerRegistry()
    registry.register(ProxmoxCorosyncRunner)
    assert registry.get("proxmox_corosync") is ProxmoxCorosyncRunner
    assert callable(getattr(_provider(tmp_path), "generate_proxmox_corosync", None))


def _move(address: str = "203.0.113.11") -> CorosyncPlan:
    return CorosyncPlan(readdress={0: {"pve1": ("192.0.2.11", address)}})


def test_readdress_and_removal_counts_and_drift(tmp_path: Path) -> None:
    runner, _ = _runner()
    for plan, key in ((_move(), "to_change"), (CorosyncPlan(remove=[2]), "to_destroy")):
        with (
            _with([_corosync()]),
            patch.object(ProxmoxProvider, "corosync_plan", return_value=plan),
        ):
            result = runner.plan(_provider(tmp_path))
        assert result["has_changes"]
        drift: dict[str, Any] = dict(runner.parse_plan_for_drift(result))
        assert drift["has_changes"] and drift[key] == 1


def test_apply_reports_deleted(tmp_path: Path) -> None:
    runner, _ = _runner()
    ok = CorosyncApplyResult(counts={"create": 0, "update": 0, "delete": 1})
    with _with([_corosync()]), patch.object(ProxmoxProvider, "corosync_apply", return_value=ok):
        result = runner.apply(_provider(tmp_path))
    assert result["resources_deleted"] == 1


def test_fingerprint_follows_new_addresses_and_removals(tmp_path: Path) -> None:
    runner, _ = _runner()
    seen = []
    for plan in (_move(), _move("203.0.113.99"), CorosyncPlan(remove=[2])):
        with (
            _with([_corosync()]),
            patch.object(ProxmoxProvider, "corosync_plan", return_value=plan),
        ):
            result = runner.plan(_provider(tmp_path), plan_key=b"key")
        seen.append(result["fingerprint"])
    assert len(set(seen)) == 3
