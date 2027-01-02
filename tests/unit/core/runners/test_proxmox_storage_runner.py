"""The two storage runners around Terraform (#2189)."""

import io
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from rich.console import Console

from infrafoundry.core.protocols import DriftDetectable
from infrafoundry.core.runners.proxmox_storage_runner import (
    ProxmoxStorageRunner,
    ProxmoxStorageVerifyRunner,
)
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.storage_move.manager import StorageMoveResult
from infrafoundry.providers.proxmox.storage_move.plan import StorageMove, StorageMovePlan

pytestmark = pytest.mark.unit

RUNNERS = (ProxmoxStorageRunner, ProxmoxStorageVerifyRunner)


@pytest.fixture
def provider(tmp_path: Path) -> ProxmoxProvider:
    proxmox = ProxmoxProvider(tmp_path, tmp_path / "generated")
    proxmox.set_environment("test")
    return proxmox


def _console() -> Console:
    return Console(file=io.StringIO(), width=200, no_color=True)


def _loaded() -> Any:
    return patch.object(ProxmoxStorageRunner, "_load_resources", return_value=[])


def test_priorities_and_neither_is_drift_detectable() -> None:
    assert ProxmoxStorageRunner().priority == -10
    assert ProxmoxStorageVerifyRunner().priority == 20
    assert not any(isinstance(cls(), DriftDetectable) for cls in RUNNERS)


@pytest.mark.parametrize("cls", RUNNERS)
def test_other_providers_are_ignored(cls: Any) -> None:
    other: Any = type("Other", (), {"name": "qnap"})()
    runner = cls()
    assert runner.plan(other)["success"]
    assert runner.apply(other)["success"]
    assert runner.destroy(other)["success"]


def test_plan_reports_moves_and_refusals(provider: ProxmoxProvider) -> None:
    move = StorageMove("data-share", "nfs", "a", "b", ("pve1",), "/p", False)
    console = _console()
    with (
        _loaded(),
        patch.object(
            ProxmoxProvider, "storage_move_plan", return_value=StorageMovePlan(moves=[move])
        ),
    ):
        result = ProxmoxStorageRunner(console).plan(provider)
    assert result["success"]
    assert result["has_changes"]
    refused = StorageMovePlan(refusals=["used by vm 101"])
    with _loaded(), patch.object(ProxmoxProvider, "storage_move_plan", return_value=refused):
        result = ProxmoxStorageRunner(_console()).plan(provider)
    assert not result["success"]
    assert "used by vm 101" in str(result["error"])


@pytest.mark.parametrize(
    ("cls", "action", "method"),
    [
        (ProxmoxStorageRunner, "apply", "storage_move_apply"),
        (ProxmoxStorageRunner, "destroy", "storage_move_check_destroy"),
        (ProxmoxStorageVerifyRunner, "apply", "storage_move_verify"),
        (ProxmoxStorageVerifyRunner, "destroy", "storage_move_unmount_destroyed"),
    ],
)
def test_steps_call_the_provider_and_carry_errors(
    provider: ProxmoxProvider, cls: Any, action: str, method: str
) -> None:
    with _loaded(), patch.object(ProxmoxStorageVerifyRunner, "_load_resources", return_value=[]):
        with patch.object(ProxmoxProvider, method, return_value=StorageMoveResult()) as called:
            assert getattr(cls(_console()), action)(provider)["success"]
        called.assert_called_once()
        failed = StorageMoveResult(error="node pve1 busy")
        with patch.object(ProxmoxProvider, method, return_value=failed):
            result = getattr(cls(_console()), action)(provider)
        assert not result["success"]
        assert "node pve1 busy" in result["error"]


def test_an_environment_that_does_not_load_fails(provider: ProxmoxProvider) -> None:
    with patch("infrafoundry.core.config.ConfigManager.load_environment", return_value=None):
        result = ProxmoxStorageRunner(_console()).apply(provider)
    assert not result["success"]
    assert "could not be loaded" in str(result["error"])
