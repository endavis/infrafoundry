"""DestroyOrchestrator calls the provider's prepare_destroy hook before the runners (#1992)."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from infrafoundry.core.orchestrator_workflows import DestroyOrchestrator, ProviderResourceBatch
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.runners.base_runner import BaseRunner

pytestmark = pytest.mark.unit


def _run(prepare: MagicMock) -> tuple[MagicMock, Console]:
    console = Console(record=True, width=200)
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 30
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True})
    tf_runner.verify_destroyed = MagicMock(return_value=[])
    parent = MagicMock()
    parent.attach_mock(prepare, "prepare")
    parent.attach_mock(tf_runner.destroy, "tf_destroy")
    provider = MagicMock()
    provider.prepare_destroy = prepare
    providers = cast("dict[str, ProviderBase]", {"kubernetes": provider})
    resources = [
        ResourceConfig(name="data", type="persistentvolumeclaims", provider="kubernetes", config={})
    ]

    def load_resources(env: str) -> Any:
        return resources, {"kubernetes": resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        MagicMock(),
        MagicMock(),
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("kubernetes", rbp["kubernetes"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})
    orchestrator.destroy(
        env_name="dev", resource_filter=None, auto_approve=True, confirm_callback=lambda: True
    )
    return parent, console


def test_hook_runs_before_the_runner_and_its_lines_are_printed() -> None:
    prepare = MagicMock(return_value=["deleted the kept restore Job app/app-backup-restore-1"])
    parent, console = _run(prepare)
    names = [c[0] for c in parent.mock_calls]
    assert names.index("prepare") < names.index("tf_destroy")
    assert "app/app-backup-restore-1" in console.export_text()


def test_hook_failure_warns_and_destroy_goes_on() -> None:
    prepare = MagicMock(side_effect=RuntimeError("cluster unreachable"))
    parent, console = _run(prepare)
    assert "tf_destroy" in [c[0] for c in parent.mock_calls]
    assert "cluster unreachable" in console.export_text()
