"""DeploymentExecutor: the single retry of resources a runner deferred (#1378).

A direct-API runner may report ``deferred_resources`` (names it skipped because a prerequisite
was not ready). After the aggregate ``RESOURCE_CREATED`` event the executor re-runs only that
runner, once, for only those resources. Runs on a real SQLite ledger with scripted runners.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from infrafoundry.core.deployment_executor import DeploymentExecutor, unfinished_deferred
from infrafoundry.core.events import EventAbortedError, EventType
from infrafoundry.core.events.context import EventResult
from infrafoundry.core.exceptions import TerraformError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.state import ResourceState, StateManager
from infrafoundry.core.types import ResourceOutcome

pytestmark = pytest.mark.unit

TYPE = "admin.datasources.cluster"
VM_OUTCOME = ResourceOutcome("proxmox_virtual_environment_vm.vm1", "create", "vm1")
AIQUM_OUTCOME = ResourceOutcome("aiqum_admin_datasources_cluster.ds1", "create", "ds1")


def _deferred() -> dict[str, Any]:
    return {"success": True, "resource_outcomes": [], "deferred_resources": ["ds1"]}


def _created() -> dict[str, Any]:
    return {"success": True, "resource_outcomes": [AIQUM_OUTCOME]}


class _Rig:
    """An executor with scripted runners, a real state ledger and a recording event bus."""

    def __init__(self, tmp_path: Path, scripts: dict[str, dict[str, list[Any]]]) -> None:
        self.state = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
        self.state.initialize()
        self.out = io.StringIO()
        self.scripts = {t: {p: list(i) for p, i in by.items()} for t, by in scripts.items()}
        self.runners: dict[str, MagicMock] = {}
        for name in scripts:
            runner = MagicMock()
            runner.priority = -10 if name.startswith("aiqum") else 0
            runner.is_iac_runner = True
            runner.apply = MagicMock(side_effect=self._script(name))
            runner.plan = MagicMock()
            runner.destroy = MagicMock()
            runner.get_resource_ids = MagicMock(return_value={})
            self.runners[name] = runner
        registry = MagicMock()
        registry.list_runners.return_value = list(scripts)
        registry.create_runner.side_effect = lambda name, console=None: self.runners[name]
        self.events = MagicMock()
        self.aggregate_result: list[EventResult] = []
        self.events.emit_event.side_effect = self._emit
        self.providers: dict[str, Any] = {}
        for name, mapping in {
            "proxmox": {"vm": ["proxmox_virtual_environment_vm"]},
            "aiqum": {TYPE: ["aiqum_admin_datasources_cluster"]},
        }.items():
            provider = MagicMock()
            provider.get_terraform_resource_types.return_value = mapping
            self.providers[name] = provider
        self.executor = DeploymentExecutor(
            runner_registry=registry,
            state_manager=self.state,
            event_manager=self.events,
            providers=self.providers,
            console=Console(file=self.out, width=200, no_color=True),
        )

    def _script(self, name: str) -> Callable[..., dict[str, Any]]:
        def run(provider: Any, *_a: Any, **_k: Any) -> dict[str, Any]:
            provider_name = next(n for n, p in self.providers.items() if p is provider)
            item = self.scripts[name][provider_name].pop(0)
            if isinstance(item, Exception):
                raise item
            return dict(item)

        return run

    def _emit(self, event_type: Any, _env: str, payload: Any, **_kwargs: Any) -> list[EventResult]:
        if event_type == EventType.RESOURCE_CREATED and "resources" in payload:
            return self.aggregate_result
        return []

    def resources(self) -> dict[str, list[ResourceConfig]]:
        return {
            "proxmox": [ResourceConfig(name="vm1", type="vm", provider="proxmox", config={"a": 1})],
            "aiqum": [
                ResourceConfig(
                    name="ds1", type=TYPE, provider="aiqum", config={"address": "192.0.2.80"}
                )
            ],
        }

    def run(self, mode: str = "serial") -> dict[str, Any]:
        deployment = self.state.create_deployment("dev", "apply")
        common: dict[str, Any] = {
            "env_name": "dev",
            "deployment_id": deployment,
            "resources_by_provider": self.resources(),
            "resource_filter": None,
            "auto_approve": True,
        }
        if mode == "serial":
            return self.executor.apply_serial(**common)
        return self.executor.apply_parallel(**common, max_workers=2)

    def states(self, name: str) -> list[ResourceState]:
        return [r.state for r in self.state.get_resources("dev", "aiqum") if r.name == name]

    def scoped_created(self) -> list[str]:
        return [
            c.kwargs["target_resources"][0]
            for c in self.events.emit_event.call_args_list
            if c.args[0] == EventType.RESOURCE_CREATED and c.kwargs.get("resource_scoped")
        ]

    def aggregates(self) -> list[Any]:
        return [
            c
            for c in self.events.emit_event.call_args_list
            if c.args[0] == EventType.RESOURCE_CREATED and "resources" in c.args[2]
        ]


@pytest.fixture
def rig_factory(tmp_path: Path) -> Any:
    rigs: list[_Rig] = []

    def make(scripts: dict[str, dict[str, list[Any]]]) -> _Rig:
        rig = _Rig(tmp_path, scripts)
        rigs.append(rig)
        return rig

    yield make
    for rig in rigs:
        rig.state.cleanup()


def _vm_ok() -> dict[str, Any]:
    return {"success": True, "resource_outcomes": [VM_OUTCOME]}


@pytest.mark.parametrize("mode", ["serial", "parallel"])
def test_a_deferred_resource_is_retried_once_after_the_aggregate_event(
    rig_factory: Any, mode: str
) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _created()]}})

    results = rig.run(mode)

    runner = rig.runners["aiqum_rest"]
    assert runner.apply.call_count == 3  # proxmox, aiqum first pass, aiqum retry
    retry = runner.apply.call_args_list[-1].kwargs
    assert retry["target_resources"] == ["ds1"]
    assert retry["resource_names"] == ["ds1"]
    assert retry["add_only"] is True
    assert retry["retry_deferred"] is True
    first = runner.apply.call_args_list[1].kwargs
    assert "retry_deferred" not in first and first["add_only"] is False
    assert len(rig.aggregates()) == 1  # package on_create must not run twice
    assert rig.aggregates()[0].args[2]["resources"] == ["vm1"]
    tool_result = results["aiqum"]["aiqum_rest"]
    assert tool_result["deferred_resources"] == ["ds1"]
    assert tool_result["deferred_retry"]["success"] is True
    assert tool_result["deferred_retry"]["resource_outcomes"][0]["action"] == "create"


def test_state_and_events_for_a_deferred_name_follow_the_retry(rig_factory: Any) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _created()]}})

    rig.run()

    # One ACTIVE row, written by the retry; the first pass left its row at CREATING.
    assert rig.states("ds1").count(ResourceState.ACTIVE) == 1
    assert ResourceState.CREATING in rig.states("ds1")
    # The resource-scoped RESOURCE_CREATED fired once for ds1 (by the retry) and once for vm1.
    assert rig.scoped_created().count("ds1") == 1


def test_a_resource_still_deferred_after_the_retry_warns_and_is_never_active(
    rig_factory: Any,
) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _deferred()]}})

    results = rig.run()

    assert ResourceState.ACTIVE not in rig.states("ds1")
    assert "ds1" not in rig.scoped_created()
    assert "still deferred" in rig.out.getvalue() and "ds1" in rig.out.getvalue()
    assert results["aiqum"]["aiqum_rest"]["deferred_retry"]["deferred_resources"] == ["ds1"]


def test_unfinished_deferred_names_what_the_retry_left_open(rig_factory: Any) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _deferred()]}})
    assert unfinished_deferred(rig.run()) == [("aiqum", ["ds1"])]


def test_unfinished_deferred_names_what_a_failed_retry_owes(rig_factory: Any) -> None:
    rig = rig_factory(
        {"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), RuntimeError("boom")]}}
    )
    assert unfinished_deferred(rig.run()) == [("aiqum", ["ds1"])]


def test_unfinished_deferred_is_empty_when_the_retry_finished(rig_factory: Any) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _created()]}})
    assert unfinished_deferred(rig.run()) == []


@pytest.mark.parametrize("results", [None, {}, [], {"p": "x"}, {"p": {"t": {"success": True}}}])
def test_unfinished_deferred_ignores_results_without_a_retry(results: Any) -> None:
    assert unfinished_deferred(results) == []


def test_unfinished_deferred_lists_each_name_once_per_provider() -> None:
    results = {
        "aiqum": {
            "aiqum_rest": {
                "deferred_resources": ["a", "b"],
                "deferred_retry": {"error": "boom"},
            },
            "other": {"deferred_resources": ["b"], "deferred_retry": {"deferred_resources": ["b"]}},
        },
        "ontap": {"t": {"deferred_resources": ["c"], "deferred_retry": {"success": True}}},
    }
    assert unfinished_deferred(results) == [("aiqum", ["a", "b"])]


def test_without_deferred_resources_nothing_is_retried(rig_factory: Any) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_created()]}})

    results = rig.run()

    assert rig.runners["aiqum_rest"].apply.call_count == 2
    assert "deferred_retry" not in results["aiqum"]["aiqum_rest"]
    assert rig.states("ds1").count(ResourceState.ACTIVE) == 1
    assert "Retrying deferred" not in rig.out.getvalue()


def test_an_aborted_aggregate_event_means_no_retry(rig_factory: Any) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _created()]}})
    rig.aggregate_result = [EventResult(success=False, abort=True, reason="stop", handler_name="h")]

    with pytest.raises(EventAbortedError):
        rig.run()

    assert rig.runners["aiqum_rest"].apply.call_count == 2


@pytest.mark.parametrize("mode", ["serial", "parallel"])
@pytest.mark.parametrize("error", [TerraformError("retry boom"), RuntimeError("retry boom")])
def test_a_retry_error_never_fails_the_deployment(
    rig_factory: Any, mode: str, error: Exception
) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), error]}})

    results = rig.run(mode)

    assert "retry boom" in results["aiqum"]["aiqum_rest"]["deferred_retry"]["error"]
    text = rig.out.getvalue()
    assert "aiqum" in text and "ds1" in text and "retry boom" in text
    assert ResourceState.ACTIVE not in rig.states("ds1")


def test_only_the_runner_that_deferred_is_re_run(rig_factory: Any) -> None:
    rig = rig_factory(
        {
            "aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _created()]},
            "other_rest": {"proxmox": [{"success": True}], "aiqum": [{"success": True}]},
        }
    )

    rig.run()

    assert rig.runners["aiqum_rest"].apply.call_count == 3
    assert rig.runners["other_rest"].apply.call_count == 2  # first pass only, for each provider
    for call in rig.runners["other_rest"].apply.call_args_list:
        assert "retry_deferred" not in call.kwargs


def test_a_retry_passes_the_package_pending_off_so_on_create_stays_single(
    rig_factory: Any,
) -> None:
    rig = rig_factory({"aiqum_rest": {"proxmox": [_vm_ok()], "aiqum": [_deferred(), _created()]}})

    rig.run()

    # The retry's create must not leave a package-level on_create obligation behind.
    pending = rig.state.get_pending_on_create("dev", kind="package", provider="aiqum")
    assert [p.name for p in pending] == []
