"""ProxmoxBackupRunner plan, apply and destroy (#2103)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from rich.console import Console

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.proxmox_backup_runner import ProxmoxBackupRunner
from infrafoundry.core.runners.terraform_runner import TerraformRunner
from infrafoundry.providers.mikrotik import MikroTikProvider
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.backup.manager import BackupApplyResult
from infrafoundry.providers.proxmox.backup.plan import BackupPlan, ExcludeChange, JobCreate
from infrafoundry.providers.proxmox.backup.spec import BackupSpec

pytestmark = pytest.mark.unit

SPEC = BackupSpec("backup-store", "02:00")


def _vm(**config: Any) -> ResourceConfig:
    return ResourceConfig(name="app-server", type="vm", provider="proxmox", config=config)


def _storage() -> ResourceConfig:
    return ResourceConfig(name="s", type="storage", provider="proxmox", config={})


def _network() -> ResourceConfig:
    return ResourceConfig(name="n", type="network", provider="proxmox", config={})


def _provider(tmp_path: Path) -> ProxmoxProvider:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def _runner() -> tuple[ProxmoxBackupRunner, io.StringIO]:
    out = io.StringIO()
    return ProxmoxBackupRunner(Console(file=out, width=200, no_color=True)), out


def _with(resources: list[ResourceConfig]) -> Any:
    return patch.object(ProxmoxBackupRunner, "_load_resources", return_value=resources)


def _changes(variant: int = 0) -> BackupPlan:
    return BackupPlan(
        creates=[JobCreate("infrafoundry-101", "vm/app-server", 101 + variant, SPEC, "c")],
        excludes=[ExcludeChange("hand-made", add=(102,))],
        warnings=["vm/web is covered by job 'listed'"],
    )


def test_runner_identity() -> None:
    runner = ProxmoxBackupRunner()
    assert runner.tool_name == "proxmox_backup"
    assert runner.is_iac_runner
    assert runner.is_available()
    assert runner.initialize(Path("."))["success"]


def test_priority_is_above_terraforms() -> None:
    assert ProxmoxBackupRunner().priority > TerraformRunner().priority


def test_non_proxmox_provider_is_a_no_op(tmp_path: Path) -> None:
    runner, _ = _runner()
    provider = MikroTikProvider(tmp_path, tmp_path / "generated")

    assert runner.plan(provider)["success"]
    assert runner.apply(provider)["success"]
    assert runner.destroy(provider)["success"]


def test_provider_without_config_dir_is_a_no_op() -> None:
    runner, _ = _runner()
    provider = Mock(spec=["name", "generate_proxmox_backup"])
    provider.name = "proxmox"

    assert runner.plan(provider)["success"]
    assert runner.apply(provider)["success"]
    assert runner.destroy(provider)["success"]


def test_environment_without_guests_calls_nothing(tmp_path: Path) -> None:
    runner, out = _runner()
    with _with([_network()]), patch.object(ProxmoxProvider, "backup_plan") as plan:
        result = runner.plan(_provider(tmp_path))

    assert result["success"] and not result["has_changes"]
    plan.assert_not_called()
    assert out.getvalue() == ""


@pytest.mark.parametrize("operation", ["plan", "apply", "destroy"])
def test_no_guest_with_backup_makes_no_api_call(tmp_path: Path, operation: str) -> None:
    """The gate is the provider's: without a ``backup`` key there is no client and no call."""
    runner, _ = _runner()
    provider = _provider(tmp_path)
    resources = [_vm(vmid=101), _vm(vmid=102, backup=None), _storage()]
    with (
        _with(resources),
        patch.object(ProxmoxProvider, "_api_client", side_effect=AssertionError("API used")),
    ):
        result = getattr(runner, operation)(provider)

    assert result["success"]
    assert not result.get("has_changes")


def test_missing_credentials_is_an_error_when_a_guest_declares_backup(tmp_path: Path) -> None:
    runner, _ = _runner()
    guest = _vm(vmid=101, backup=False)
    with _with([guest]), patch.object(ProxmoxProvider, "_api_client", return_value=None):
        plan = runner.plan(_provider(tmp_path))
        apply = runner.apply(_provider(tmp_path))
        destroy = runner.destroy(_provider(tmp_path))

    for result in (plan, apply, destroy):
        assert result["success"] is False
        assert "credentials" in result["error"]


def test_a_failed_cluster_read_fails_the_plan(tmp_path: Path) -> None:
    runner, _ = _runner()
    with (
        _with([_vm(vmid=101, backup=False)]),
        patch.object(ProxmoxProvider, "_api_client", return_value=MagicMock()),
        patch(
            "infrafoundry.providers.proxmox.backup.manager.BackupManager.plan",
            side_effect=APIError("read failed", status_code=500),
        ),
    ):
        result = runner.plan(_provider(tmp_path))

    assert result["success"] is False
    assert "read failed" in result["error"]


def test_plan_reports_the_changes_and_warnings(tmp_path: Path) -> None:
    runner, out = _runner()
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_plan", return_value=_changes()),
    ):
        result = runner.plan(_provider(tmp_path))

    assert result["success"] and result["has_changes"]
    assert json.loads(result["output"]) == {"create": 1, "update": 1, "delete": 0}
    assert "exclude 102 from job hand-made" in result["changes_summary"]
    assert "covered by job 'listed'" in out.getvalue()


def test_plan_without_changes(tmp_path: Path) -> None:
    runner, _ = _runner()
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_plan", return_value=BackupPlan()),
    ):
        result = runner.plan(_provider(tmp_path))

    assert result["success"] and not result["has_changes"]
    assert result["changes_summary"] == "No changes"


def test_plan_refusal_fails(tmp_path: Path) -> None:
    runner, _ = _runner()
    refused = BackupPlan(refusals=["vm/app-server: backup storage 'x' does not exist"])
    with _with([_vm(vmid=101)]), patch.object(ProxmoxProvider, "backup_plan", return_value=refused):
        result = runner.plan(_provider(tmp_path))

    assert result["success"] is False
    assert "does not exist" in result["error"]


def test_arguments_reach_the_provider(tmp_path: Path) -> None:
    runner, _ = _runner()
    managed = {"vm": [_vm(vmid=101, backup=False)]}
    with (
        _with([_vm(vmid=101), _vm(vmid=102), _network()]),
        patch.object(ProxmoxProvider, "backup_plan", return_value=BackupPlan()) as plan,
    ):
        runner.plan(
            _provider(tmp_path),
            target_resources=["app-server"],
            managed_resources=managed,
            add_only=True,
            env_name="lab",
        )

    args, kwargs = plan.call_args
    assert args[0] == "lab"
    assert [r.type for r in args[1]] == ["vm", "vm"]
    assert kwargs == {
        "target_resources": ["app-server"],
        "managed_resources": managed,
        "add_only": True,
    }


def test_fingerprint_is_stable_and_changes_with_the_plan(tmp_path: Path) -> None:
    runner, _ = _runner()
    key = b"k" * 32

    def fingerprint(variant: int) -> str:
        with (
            _with([_vm(vmid=101)]),
            patch.object(ProxmoxProvider, "backup_plan", return_value=_changes(variant)),
        ):
            return str(runner.plan(_provider(tmp_path), plan_key=key)["fingerprint"])

    assert fingerprint(0) == fingerprint(0)
    assert fingerprint(0) != fingerprint(1)


def test_no_fingerprint_without_a_key(tmp_path: Path) -> None:
    runner, _ = _runner()
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_plan", return_value=_changes()),
    ):
        assert "fingerprint" not in runner.plan(_provider(tmp_path))


def test_drift_counts_come_from_the_plan_output(tmp_path: Path) -> None:
    runner, _ = _runner()
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_plan", return_value=_changes()),
    ):
        drift = runner.parse_plan_for_drift(runner.plan(_provider(tmp_path)))

    assert drift["has_changes"]
    assert (drift["to_add"], drift["to_change"], drift["to_destroy"]) == (1, 1, 0)


def test_drift_of_a_failed_plan_is_a_failed_check() -> None:
    runner, _ = _runner()

    drift = runner.parse_plan_for_drift({"success": False, "error": "x"})

    assert drift.get("parsed") is False


def test_apply_returns_counts_and_no_resource_outcomes(tmp_path: Path) -> None:
    runner, out = _runner()
    outcome = BackupApplyResult(
        counts={"create": 1, "update": 2, "delete": 0},
        completed=["create job infrafoundry-101"],
        warnings=["careful"],
    )
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_apply", return_value=outcome),
    ):
        result = runner.apply(_provider(tmp_path), managed_resources={}, add_only=False)

    assert result["success"]
    assert (result["resources_created"], result["resources_updated"]) == (1, 2)
    assert "resource_outcomes" not in result
    assert "careful" in out.getvalue()


def test_apply_failure_and_refusal(tmp_path: Path) -> None:
    runner, _ = _runner()
    failed = BackupApplyResult(error="a Proxmox backup job request failed")
    refused = BackupApplyResult(refusals=["storage missing"])
    with _with([_vm(vmid=101)]):
        with patch.object(ProxmoxProvider, "backup_apply", return_value=failed):
            assert (
                runner.apply(_provider(tmp_path))["error"] == "a Proxmox backup job request failed"
            )
        with patch.object(ProxmoxProvider, "backup_apply", return_value=refused):
            result = runner.apply(_provider(tmp_path))

    assert result["success"] is False
    assert "storage missing" in result["error"]


def test_apply_exception_becomes_a_failed_result(tmp_path: Path) -> None:
    runner, _ = _runner()
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_apply", side_effect=RuntimeError("boom")),
    ):
        result = runner.apply(_provider(tmp_path))

    assert result["success"] is False
    assert result["error"] == "boom"


def test_destroy_succeeds_and_reports_nothing_destroyed(tmp_path: Path) -> None:
    runner, _ = _runner()
    outcome = BackupApplyResult(counts={"create": 0, "update": 0, "delete": 1})
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_destroy", return_value=outcome) as destroy,
    ):
        result = runner.destroy(_provider(tmp_path), target_resources=["app-server"])

    assert result["success"]
    assert result["resources_destroyed"] == 0
    assert destroy.call_args.kwargs == {"target_resources": ["app-server"]}


def test_destroy_failure_is_reported(tmp_path: Path) -> None:
    runner, _ = _runner()
    with (
        _with([_vm(vmid=101)]),
        patch.object(ProxmoxProvider, "backup_destroy", return_value=BackupApplyResult(error="x")),
    ):
        assert runner.destroy(_provider(tmp_path))["success"] is False


def test_environment_name_is_required_when_the_provider_has_none(tmp_path: Path) -> None:
    runner, _ = _runner()
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")  # no environment set
    with _with([_vm(vmid=101)]):
        result = runner.plan(provider)

    assert result["success"] is False
    assert "set_environment" in result["error"]
