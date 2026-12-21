"""Unit tests for DeploymentExecutor apply flows."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.config.models import IaCTool
from infrafoundry.core.deployment_executor import DeploymentExecutor, default_max_workers
from infrafoundry.core.events import EventAbortedError, EventType
from infrafoundry.core.events.context import EventResult
from infrafoundry.core.exceptions import DeploymentError, ResourceFilterError, TerraformError
from infrafoundry.core.execution_planner import ProviderBatch
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.state import ResourceState
from infrafoundry.core.types import ResourceOutcome


def _resource(name: str, provider: str = "proxmox", type_: str = "vm") -> MagicMock:
    res = MagicMock()
    res.name = name
    res.provider = provider
    res.type = type_
    res.config = {"id": name}
    return res


def test_apply_serial_orders_providers_and_tracks_states() -> None:
    """Serial apply honors provider order and updates resource state transitions."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    tf_runner = MagicMock()
    tf_runner.priority = 0

    # Set protocol methods with return values
    tf_runner.apply = MagicMock(return_value={"success": True})
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={"vm1": "proxmox_vm.vm1"})

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.side_effect = [
        MagicMock(id=1, terraform_id=None),
        MagicMock(id=2, terraform_id=None),
    ]
    event_manager = MagicMock()

    providers: dict[str, ProviderBase] = {
        "opnsense": MagicMock(),
        "proxmox": MagicMock(),
    }

    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "opnsense": [_resource("fw")],
        "proxmox": [_resource("vm1")],
    }

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
        runner_priorities={"terraform": 0},
    )

    results = executor.apply_serial(
        env_name="dev",
        deployment_id=10,
        resources_by_provider=resources_by_provider,
        resource_filter=None,
        auto_approve=True,
    )

    # Provider order: opnsense first, then proxmox
    assert list(results.keys()) == ["opnsense", "proxmox"]
    # Resource states updated to ACTIVE
    state_manager.update_resource_state.assert_any_call(resource_id=1, state=ResourceState.ACTIVE)
    state_manager.update_resource_state.assert_any_call(resource_id=2, state=ResourceState.ACTIVE)
    # Terraform IDs applied
    state_manager.update_resource.assert_called_with(resource_id=2, terraform_id="proxmox_vm.vm1")
    # Resource creating/created events emitted
    event_manager.emit_event.assert_any_call(
        EventType.RESOURCE_CREATING,
        "dev",
        {
            "resource_id": 1,
            "provider": "opnsense",
            "name": "fw",
            "terraform_id": None,
        },
        target_resources=None,
        package_filter=None,
    )
    assert any(
        call_args[0][0] == EventType.RESOURCE_CREATED
        for call_args in event_manager.emit_event.call_args_list
    )


def _plan_single_batch(
    executor: DeploymentExecutor, resources_by_provider: dict[str, list[ResourceConfig]]
) -> None:
    """Make the planner put every provider in one batch (as a dependency graph can)."""
    batch = ProviderBatch(
        providers=sorted(resources_by_provider), resources_by_provider=resources_by_provider
    )
    executor.execution_planner.plan_apply = MagicMock(return_value=[batch])  # type: ignore[method-assign]


def test_apply_parallel_uses_executor_and_handles_runner_errors() -> None:
    """Parallel apply finishes the running batch, then raises naming the failed provider."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    tf_runner = MagicMock()
    tf_runner.priority = 0
    # Ensure protocol checks pass
    tf_runner.apply = MagicMock()
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock()

    def create_runner(name: Any, console: Any = None) -> Any:
        return tf_runner

    runner_registry.create_runner.side_effect = create_runner

    state_manager = MagicMock()
    event_manager = MagicMock()

    provider_ok = MagicMock()
    provider_err = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider_ok, "opnsense": provider_err}

    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1", provider="proxmox")],
        "opnsense": [_resource("fw1", provider="opnsense")],
    }

    def runner_apply(provider: Any, auto_approve: Any = True, **kwargs: Any) -> dict[str, Any]:
        if provider is provider_err:
            raise RuntimeError("boom")
        return {"success": True}

    tf_runner.apply.side_effect = runner_apply

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    # Both providers share one batch, so the failing one cannot stop the other.
    _plan_single_batch(executor, resources_by_provider)

    with pytest.raises(DeploymentError, match="opnsense") as exc_info:
        executor.apply_parallel(
            env_name="dev",
            deployment_id=20,
            resources_by_provider=resources_by_provider,
            resource_filter=None,
            auto_approve=True,
            max_workers=2,
        )

    # The error names the failed provider only and carries the runner error.
    assert exc_info.value.context["failed_providers"] == ["opnsense"]
    assert exc_info.value.context["errors"]["opnsense"] == "boom"
    # The successful provider of the same batch was still applied and recorded.
    assert state_manager.track_resource.called


def test_apply_single_provider_tracks_resources_and_emits_events() -> None:
    """Single provider apply tracks each resource through state transitions."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform", "ansible"]

    tf_runner = MagicMock()
    tf_runner.priority = 0

    # Set protocol methods with return values
    tf_runner.apply = MagicMock(return_value={"success": True})
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(
        return_value={"vm1": "proxmox_vm.vm1", "vm2": "proxmox_vm.vm2"}
    )

    ansible_runner = MagicMock()
    ansible_runner.priority = 50
    # Ansible supports apply/plan but not destroy/state
    ansible_runner.apply = MagicMock(return_value={"success": True})
    ansible_runner.plan = MagicMock()
    # Not setting get_resource_ids/destroy for ansible_runner

    def create_runner(name: Any, console: Any = None) -> Any:
        return tf_runner if name == "terraform" else ansible_runner

    runner_registry.create_runner.side_effect = create_runner

    state_manager = MagicMock()
    # Mock track_resource to return tracked resources with IDs
    state_manager.track_resource.side_effect = [
        MagicMock(id=101, terraform_id=None),
        MagicMock(id=102, terraform_id=None),
    ]
    event_manager = MagicMock()

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    resources: list[ResourceConfig] = [
        _resource("vm1", provider="proxmox"),
        _resource("vm2", provider="proxmox"),
    ]

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    results = executor.apply_single_provider(
        env_name="dev",
        deployment_id=5,
        provider_name="proxmox",
        provider=provider,
        resources=resources,
        auto_approve=True,
    )

    # Both runners executed
    assert "terraform" in results
    assert "ansible" in results
    assert results["terraform"]["success"] is True
    assert results["ansible"]["success"] is True

    # Resources tracked with CREATING state
    assert state_manager.track_resource.call_count == 2
    state_manager.track_resource.assert_any_call(
        deployment_id=5,
        environment="dev",
        provider="proxmox",
        resource_type="vm",
        name="vm1",
        state=ResourceState.CREATING,
        config={"id": "vm1"},
    )

    # Terraform IDs updated
    state_manager.update_resource.assert_any_call(resource_id=101, terraform_id="proxmox_vm.vm1")
    state_manager.update_resource.assert_any_call(resource_id=102, terraform_id="proxmox_vm.vm2")

    # Resources marked ACTIVE
    state_manager.update_resource_state.assert_any_call(resource_id=101, state=ResourceState.ACTIVE)
    state_manager.update_resource_state.assert_any_call(resource_id=102, state=ResourceState.ACTIVE)

    # Events emitted for each resource
    creating_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RESOURCE_CREATING
    ]
    created_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RESOURCE_CREATED
    ]
    assert len(creating_calls) == 2
    assert len(created_calls) == 2


def test_apply_single_provider_runs_runners_in_priority_order() -> None:
    """Single provider apply respects runner priority ordering."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["ansible", "terraform"]

    execution_order = []

    tf_runner = MagicMock()
    tf_runner.priority = 0

    # Set protocol methods with side effects for execution tracking
    def tf_apply(provider: Any, auto_approve: Any = True, **kwargs: Any) -> dict[str, Any]:
        execution_order.append("terraform")
        return {"success": True}

    tf_runner.apply = MagicMock(side_effect=tf_apply)
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})

    ansible_runner = MagicMock()
    ansible_runner.priority = 50

    def ansible_apply(provider: Any, auto_approve: Any = True, **kwargs: Any) -> dict[str, Any]:
        execution_order.append("ansible")
        return {"success": True}

    # Ansible supports apply/plan
    ansible_runner.apply = MagicMock(side_effect=ansible_apply)
    ansible_runner.plan = MagicMock()

    def create_runner(name: Any, console: Any = None) -> Any:
        return tf_runner if name == "terraform" else ansible_runner

    runner_registry.create_runner.side_effect = create_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}
    resources: list[ResourceConfig] = [_resource("vm1")]

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    executor.apply_single_provider(
        env_name="dev",
        deployment_id=1,
        provider_name="proxmox",
        provider=provider,
        resources=resources,
        auto_approve=True,
    )

    # Terraform (priority 0) should run before ansible (priority 50)
    assert execution_order == ["terraform", "ansible"]


def test_get_sorted_runners_respects_priority_overrides() -> None:
    """Runner sorting uses priority overrides from environment config."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform", "ansible", "pyinfra"]

    tf_runner = MagicMock()
    tf_runner.priority = 0

    ansible_runner = MagicMock()
    ansible_runner.priority = 50

    pyinfra_runner = MagicMock()
    pyinfra_runner.priority = 50

    def create_runner(name: Any, console: Any = None) -> Any:
        if name == "terraform":
            return tf_runner
        elif name == "ansible":
            return ansible_runner
        else:
            return pyinfra_runner

    runner_registry.create_runner.side_effect = create_runner

    state_manager = MagicMock()
    event_manager = MagicMock()
    providers: dict[str, ProviderBase] = {}

    # Override terraform to run last
    runner_priorities = {"terraform": 100}

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
        runner_priorities=runner_priorities,
    )

    sorted_runners = executor._get_sorted_runners()
    names = [name for name, _ in sorted_runners]

    # Ansible and pyinfra (priority 50) should come before terraform (overridden to 100)
    assert names.index("terraform") > names.index("ansible")
    assert names.index("terraform") > names.index("pyinfra")


def test_apply_serial_with_empty_resources() -> None:
    """Serial apply handles empty resource list gracefully."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    state_manager = MagicMock()
    event_manager = MagicMock()
    providers: dict[str, ProviderBase] = {}

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    results = executor.apply_serial(
        env_name="dev",
        deployment_id=1,
        resources_by_provider={},
        resource_filter=None,
        auto_approve=True,
    )

    # Should return empty results without errors
    assert results == {}
    assert state_manager.track_resource.call_count == 0


def test_apply_parallel_with_all_providers_failing() -> None:
    """Parallel apply raises one error naming all failed providers."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    tf_runner = MagicMock()
    tf_runner.priority = 0
    # Set protocol methods - apply raises error
    tf_runner.apply = MagicMock(side_effect=RuntimeError("Connection timeout"))
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock()

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    event_manager = MagicMock()

    providers: dict[str, ProviderBase] = {
        "proxmox": MagicMock(),
        "opnsense": MagicMock(),
    }

    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1")],
        "opnsense": [_resource("fw1")],
    }

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    _plan_single_batch(executor, resources_by_provider)

    with pytest.raises(DeploymentError) as exc_info:
        executor.apply_parallel(
            env_name="dev",
            deployment_id=1,
            resources_by_provider=resources_by_provider,
            resource_filter=None,
            auto_approve=True,
            max_workers=2,
        )

    # The raised error names every failed provider and keeps each cause.
    assert exc_info.value.context["failed_providers"] == ["opnsense", "proxmox"]
    assert "opnsense, proxmox" in exc_info.value.message
    for name in ("proxmox", "opnsense"):
        assert "Connection timeout" in exc_info.value.context["errors"][name]


def test_apply_single_provider_handles_multiple_resources() -> None:
    """Single provider apply processes multiple resources correctly."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    tf_runner = MagicMock()
    tf_runner.priority = 0
    # Set protocol methods with return values
    tf_runner.apply = MagicMock(return_value={"success": True})
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.side_effect = [
        MagicMock(id=1, terraform_id=None),
        MagicMock(id=2, terraform_id=None),
        MagicMock(id=3, terraform_id=None),
    ]
    event_manager = MagicMock()

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    # Multiple resources
    resources: list[ResourceConfig] = [
        _resource("vm1"),
        _resource("vm2"),
        _resource("net1", type_="network"),
    ]

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    results = executor.apply_single_provider(
        env_name="dev",
        deployment_id=1,
        provider_name="proxmox",
        provider=provider,
        resources=resources,
        auto_approve=True,
    )

    # Should process all 3 resources
    assert state_manager.track_resource.call_count == 3
    assert state_manager.update_resource_state.call_count == 3
    assert results["terraform"]["success"] is True
    # Every resource name reaches the runner, even with no filter, so prefixed
    # terraform addresses map back to their names (#1099).
    assert tf_runner.apply.call_args.kwargs["resource_names"] == ["vm1", "vm2", "net1"]
    assert tf_runner.apply.call_args.kwargs["target_resources"] is None


def test_apply_single_provider_tracks_state_for_opentofu_runner() -> None:
    """StateAware check works for opentofu runner (not just terraform)."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["opentofu"]

    tofu_runner = MagicMock()
    tofu_runner.priority = 0

    # Set protocol methods with return values
    tofu_runner.apply = MagicMock(return_value={"success": True})
    tofu_runner.plan = MagicMock()
    tofu_runner.destroy = MagicMock()
    tofu_runner.get_resource_ids = MagicMock(return_value={"vm1": "proxmox_vm.vm1"})

    runner_registry.create_runner.return_value = tofu_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    resources: list[ResourceConfig] = [_resource("vm1")]

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )
    executor.iac_tool = IaCTool.OPENTOFU

    results = executor.apply_single_provider(
        env_name="dev",
        deployment_id=1,
        provider_name="proxmox",
        provider=provider,
        resources=resources,
        auto_approve=True,
    )

    # OpenTofu runner should also trigger state tracking via StateAware
    assert "opentofu" in results
    assert results["opentofu"]["success"] is True
    state_manager.update_resource.assert_called_with(resource_id=1, terraform_id="proxmox_vm.vm1")


def test_get_sorted_runners_filters_inactive_iac_tool() -> None:
    """Only the configured IaC runner is included; the other is skipped."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform", "opentofu", "ansible"]

    tf_runner = MagicMock()
    tf_runner.priority = 0

    tofu_runner = MagicMock()
    tofu_runner.priority = 0

    ansible_runner = MagicMock()
    ansible_runner.priority = 50

    def create_runner(name: Any, console: Any = None) -> Any:
        if name == "terraform":
            return tf_runner
        elif name == "opentofu":
            return tofu_runner
        else:
            return ansible_runner

    runner_registry.create_runner.side_effect = create_runner

    state_manager = MagicMock()
    event_manager = MagicMock()
    providers: dict[str, ProviderBase] = {}

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    # Default: terraform
    executor.iac_tool = IaCTool.TERRAFORM
    names = [name for name, _ in executor._get_sorted_runners()]
    assert "terraform" in names
    assert "opentofu" not in names
    assert "ansible" in names

    # Switch to opentofu
    executor.iac_tool = IaCTool.OPENTOFU
    names = [name for name, _ in executor._get_sorted_runners()]
    assert "opentofu" in names
    assert "terraform" not in names
    assert "ansible" in names


def test_apply_emits_runner_starting_and_completed() -> None:
    """Runner events are emitted around each runner.apply() call."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = MagicMock(return_value={"success": True})
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}
    resources: list[ResourceConfig] = [_resource("vm1")]

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    executor.apply_single_provider(
        env_name="dev",
        deployment_id=1,
        provider_name="proxmox",
        provider=provider,
        resources=resources,
        auto_approve=True,
    )

    # Extract runner event calls
    starting_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_STARTING
    ]
    completed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_COMPLETED
    ]

    assert len(starting_calls) == 1
    assert len(completed_calls) == 1

    # Verify data and kwargs
    assert starting_calls[0][0][2] == {
        "provider": "proxmox",
        "runner": "terraform",
        "phase": "apply",
    }
    assert starting_calls[0][1] == {
        "provider": "proxmox",
        "runner": "terraform",
        "target_resources": None,
        "package_filter": None,
    }

    assert completed_calls[0][0][2] == {
        "provider": "proxmox",
        "runner": "terraform",
        "phase": "apply",
        "success": True,
    }
    assert completed_calls[0][1] == {
        "provider": "proxmox",
        "runner": "terraform",
        "target_resources": None,
        "package_filter": None,
    }

    # Verify ordering: STARTING before apply, COMPLETED after
    all_call_types = [call[0][0] for call in event_manager.emit_event.call_args_list]
    starting_idx = all_call_types.index(EventType.RUNNER_STARTING)
    completed_idx = all_call_types.index(EventType.RUNNER_COMPLETED)
    assert starting_idx < completed_idx


def test_apply_emits_runner_failed_on_exception() -> None:
    """RUNNER_FAILED is emitted when runner.apply() raises, and exception propagates."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = MagicMock(side_effect=RuntimeError("terraform crashed"))
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}
    resources: list[ResourceConfig] = [_resource("vm1")]

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    with pytest.raises(RuntimeError, match="terraform crashed"):
        executor.apply_single_provider(
            env_name="dev",
            deployment_id=1,
            provider_name="proxmox",
            provider=provider,
            resources=resources,
            auto_approve=True,
        )

    # RUNNER_STARTING should have been emitted
    starting_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_STARTING
    ]
    assert len(starting_calls) == 1

    # RUNNER_FAILED should have been emitted with error details
    failed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_FAILED
    ]
    assert len(failed_calls) == 1
    assert failed_calls[0][0][2] == {
        "provider": "proxmox",
        "runner": "terraform",
        "phase": "apply",
        "error": "terraform crashed",
    }
    assert failed_calls[0][1] == {
        "provider": "proxmox",
        "runner": "terraform",
        "target_resources": None,
        "package_filter": None,
    }

    # RUNNER_COMPLETED should NOT have been emitted
    completed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_COMPLETED
    ]
    assert len(completed_calls) == 0


def test_apply_single_provider_raises_on_runner_failure() -> None:
    """When runner.apply returns success=False the executor raises TerraformError.

    The RUNNER_FAILED event must be emitted (via the existing except handler)
    and RUNNER_COMPLETED must NOT be emitted.
    """
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = MagicMock(
        return_value={
            "success": False,
            "exit_code": 1,
            "error": "boom",
            "stderr": "boom stderr",
            "resource_outcomes": [],
        }
    )
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}
    resources: list[ResourceConfig] = [_resource("vm1")]

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    with pytest.raises(TerraformError, match="boom"):
        executor.apply_single_provider(
            env_name="dev",
            deployment_id=1,
            provider_name="proxmox",
            provider=provider,
            resources=resources,
            auto_approve=True,
        )

    # RUNNER_FAILED should have been emitted exactly once
    failed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_FAILED
    ]
    assert len(failed_calls) == 1
    assert failed_calls[0][0][2]["phase"] == "apply"
    assert failed_calls[0][0][2]["provider"] == "proxmox"

    # RUNNER_COMPLETED must NOT have been emitted
    completed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_COMPLETED
    ]
    assert len(completed_calls) == 0


def _make_executor(providers: Any = None) -> DeploymentExecutor:
    """Create a minimal DeploymentExecutor for resource filter tests."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    state_manager = MagicMock()
    event_manager = MagicMock()

    return DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers or {},
    )


def test_validate_resource_filter_zero_matches_raises() -> None:
    """Zero resource filter matches raises ResourceFilterError."""
    executor = _make_executor()
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1"), _resource("vm2")],
    }

    with pytest.raises(ResourceFilterError, match="No resources matched filter"):
        executor._validate_resource_filter(resources_by_provider, {"nonexistent"})


def test_validate_resource_filter_error_includes_names() -> None:
    """Error message includes unmatched filter names and available resource names."""
    executor = _make_executor()
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1"), _resource("vm2")],
    }

    with pytest.raises(ResourceFilterError) as exc_info:
        executor._validate_resource_filter(resources_by_provider, {"nonexistent"})

    error_msg = str(exc_info.value)
    assert "nonexistent" in error_msg
    assert "vm1" in error_msg
    assert "vm2" in error_msg


def test_validate_resource_filter_legacy_settings_name_lists_new_names() -> None:
    """``-r settings`` no longer matches OPNsense singletons; the error lists dotted names."""
    executor = _make_executor()
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "opnsense": [
            _resource("system.tuning", "opnsense", "system.tuning"),
            _resource("system.firmware", "opnsense", "system.firmware"),
        ],
    }

    with pytest.raises(ResourceFilterError) as exc_info:
        executor._validate_resource_filter(resources_by_provider, {"settings"})

    assert "system.tuning" in str(exc_info.value)
    assert "system.firmware" in str(exc_info.value)


def test_validate_resource_filter_partial_match_warns() -> None:
    """Partial match warns but does not raise."""
    executor = _make_executor()
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1"), _resource("vm2")],
    }

    # Should not raise
    executor._validate_resource_filter(resources_by_provider, {"vm1", "nonexistent"})


def test_validate_resource_filter_full_match_succeeds() -> None:
    """Full match does not raise or warn."""
    executor = _make_executor()
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1"), _resource("vm2")],
    }

    # Should not raise
    executor._validate_resource_filter(resources_by_provider, {"vm1", "vm2"})


def test_apply_serial_raises_on_zero_filter_matches() -> None:
    """apply_serial raises ResourceFilterError when filter matches nothing."""
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}
    executor = _make_executor(providers=providers)
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1")],
    }

    with pytest.raises(ResourceFilterError, match="No resources matched filter"):
        executor.apply_serial(
            env_name="dev",
            deployment_id=1,
            resources_by_provider=resources_by_provider,
            resource_filter=["nonexistent"],
            auto_approve=True,
        )


def test_apply_parallel_raises_on_zero_filter_matches() -> None:
    """apply_parallel raises ResourceFilterError when filter matches nothing."""
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}
    executor = _make_executor(providers=providers)
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "proxmox": [_resource("vm1")],
    }

    with pytest.raises(ResourceFilterError, match="No resources matched filter"):
        executor.apply_parallel(
            env_name="dev",
            deployment_id=1,
            resources_by_provider=resources_by_provider,
            resource_filter=["nonexistent"],
            auto_approve=True,
            max_workers=2,
        )


# ---------------------------------------------------------------------------
# Event handler failure propagation tests
# ---------------------------------------------------------------------------


def _resource_with_events(
    name: str,
    provider: str = "proxmox",
    type_: str = "vm",
    events: dict[str, Any] | None = None,
) -> MagicMock:
    """Create a mock resource with event handlers configured."""
    res = MagicMock()
    res.name = name
    res.provider = provider
    res.type = type_
    res.config = {"id": name}
    res.events = events
    res.package_variables = {}
    return res


def _make_executor_with_outcomes(
    outcomes: list[ResourceOutcome],
    emit_results: list[EventResult] | None = None,
) -> Any:
    """Build an executor whose IaC runner returns *outcomes* and whose
    event_manager.emit_event returns *emit_results* for lifecycle events.

    Returns (executor, event_manager) so callers can inspect calls.
    """
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = MagicMock(return_value={"success": True, "resource_outcomes": outcomes})
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)

    event_manager = MagicMock()
    # By default, emit_event returns an empty list (no handler results).
    # Callers override this via side_effect for specific event types.
    event_manager.emit_event.return_value = []
    if emit_results is not None:
        # Return handler results only for RESOURCE_CREATED/UPDATED/DELETED calls
        lifecycle_types = {
            EventType.RESOURCE_CREATED,
            EventType.RESOURCE_UPDATED,
            EventType.RESOURCE_DELETED,
        }

        def emit_side_effect(event_type: Any, *args: Any, **kwargs: Any) -> list[Any]:
            if event_type in lifecycle_types:
                return emit_results
            return []

        event_manager.emit_event.side_effect = emit_side_effect

    provider = MagicMock()
    # Map vm type -> proxmox_virtual_environment_vm terraform type
    provider.get_terraform_resource_types.return_value = {
        "vm": ["proxmox_virtual_environment_vm"],
    }

    providers: dict[str, ProviderBase] = {"proxmox": provider}

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    return executor, event_manager, provider


def test_event_handler_failure_abort_raises_from_lifecycle_events() -> None:
    """Handler failure with abort=True raises EventAbortedError."""
    outcomes = [
        ResourceOutcome(
            address="proxmox_virtual_environment_vm.web",
            action="create",
            resource_name="web",
        ),
    ]
    abort_result = EventResult(
        success=False,
        abort=True,
        reason="script timed out",
        handler_name="on_create_script",
    )

    resource = _resource_with_events(
        "web",
        events={"on_create": [{"type": "script", "script": "setup.sh"}]},
    )

    executor, _event_manager, provider = _make_executor_with_outcomes(
        outcomes, emit_results=[abort_result]
    )

    with pytest.raises(EventAbortedError, match="script timed out"):
        executor.apply_single_provider(
            env_name="dev",
            deployment_id=1,
            provider_name="proxmox",
            provider=provider,
            resources=[resource],
            auto_approve=True,
        )


def test_event_handler_failure_continue_on_error_does_not_raise() -> None:
    """Handler failure with abort=False (continue_on_error) does not raise."""
    outcomes = [
        ResourceOutcome(
            address="proxmox_virtual_environment_vm.web",
            action="create",
            resource_name="web",
        ),
    ]
    non_abort_result = EventResult(
        success=False,
        abort=False,
        reason="script failed but continue_on_error is true",
        handler_name="on_create_script",
    )

    resource = _resource_with_events(
        "web",
        events={"on_create": [{"type": "script", "script": "setup.sh"}]},
    )

    executor, _event_manager, provider = _make_executor_with_outcomes(
        outcomes, emit_results=[non_abort_result]
    )

    # Should NOT raise
    result = executor.apply_single_provider(
        env_name="dev",
        deployment_id=1,
        provider_name="proxmox",
        provider=provider,
        resources=[resource],
        auto_approve=True,
    )

    assert "terraform" in result


def test_event_handler_success_does_not_raise() -> None:
    """Successful handler results do not raise."""
    outcomes = [
        ResourceOutcome(
            address="proxmox_virtual_environment_vm.web",
            action="create",
            resource_name="web",
        ),
    ]
    success_result = EventResult(
        success=True,
        abort=False,
        reason="",
        handler_name="on_create_script",
    )

    resource = _resource_with_events(
        "web",
        events={"on_create": [{"type": "script", "script": "setup.sh"}]},
    )

    executor, _event_manager, provider = _make_executor_with_outcomes(
        outcomes, emit_results=[success_result]
    )

    result = executor.apply_single_provider(
        env_name="dev",
        deployment_id=1,
        provider_name="proxmox",
        provider=provider,
        resources=[resource],
        auto_approve=True,
    )

    assert "terraform" in result


def test_aggregate_group_handler_failure_raises_from_apply_serial() -> None:
    """Aggregate RESOURCE_CREATED handler abort raises EventAbortedError."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    tf_runner = MagicMock()
    tf_runner.priority = 0
    outcome = ResourceOutcome(
        address="proxmox_vm.web",
        action="create",
        resource_name="web",
    )
    tf_runner.apply = MagicMock(
        return_value={
            "success": True,
            "resource_outcomes": [outcome],
        }
    )
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})

    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)

    abort_result = EventResult(
        success=False,
        abort=True,
        reason="group handler failed",
        handler_name="group_setup",
    )

    event_manager = MagicMock()
    call_count = 0

    def emit_side_effect(event_type: Any, *args: Any, **kwargs: Any) -> list[Any]:
        nonlocal call_count
        call_count += 1
        # The aggregate RESOURCE_CREATED call in apply_serial is the one
        # that includes "resources" in data and target_resources as a list
        # of all created resource names. Return abort result for it.
        data = args[1] if len(args) > 1 else kwargs.get("data")
        if (
            event_type == EventType.RESOURCE_CREATED
            and isinstance(data, dict)
            and "resources" in data
        ):
            return [abort_result]
        return []

    event_manager.emit_event.side_effect = emit_side_effect

    provider = MagicMock()
    provider.get_terraform_resource_types.return_value = {}
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    resource = _resource_with_events("web")

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers=providers,
    )

    with pytest.raises(EventAbortedError, match="group handler failed"):
        executor.apply_serial(
            env_name="dev",
            deployment_id=1,
            resources_by_provider={"proxmox": [resource]},
            resource_filter=None,
            auto_approve=True,
        )


# ---------------------------------------------------------------------------
# Aggregate RESOURCE_CREATED grouped by package variables (#1231)
# ---------------------------------------------------------------------------


def _pkg_res(name: str, variables: dict[str, Any] | None) -> MagicMock:
    res = _resource_with_events(name)
    res.package_variables = variables
    return res


def _apply_created(
    names: list[str],
    resources: list[MagicMock],
    emit_results: list[EventResult] | None = None,
) -> tuple[Any, list[Any]]:
    outcomes = [
        ResourceOutcome(address=f"proxmox_vm.{n}", action="create", resource_name=n) for n in names
    ]
    executor, event_manager, _ = _make_executor_with_outcomes(outcomes, emit_results)
    executor.apply_serial(
        env_name="dev",
        deployment_id=1,
        resources_by_provider={"proxmox": resources},
        resource_filter=None,
        auto_approve=True,
        package_filter="pkg",
    )
    aggregates = [
        c
        for c in event_manager.emit_event.call_args_list
        if c.args[0] == EventType.RESOURCE_CREATED and "resources" in c.args[2]
    ]
    return event_manager, aggregates


def test_apply_emits_one_aggregate_per_package_variables_group() -> None:
    resources = [
        _pkg_res("a1", {"x": 1}),
        _pkg_res("b1", {"x": 2}),
        _pkg_res("a2", {"x": 1}),
    ]
    _, aggregates = _apply_created(["a1", "b1", "a2"], resources)

    assert [(c.kwargs["target_resources"], c.kwargs["package_variables"]) for c in aggregates] == [
        (["a1", "a2"], {"x": 1}),
        (["b1"], {"x": 2}),
    ]
    assert all(c.kwargs["package_filter"] == "pkg" for c in aggregates)


def test_apply_single_package_emits_one_aggregate_with_variables() -> None:
    resources = [_pkg_res("a", {"x": 1}), _pkg_res("b", {"x": 1})]
    _, aggregates = _apply_created(["a", "b"], resources)

    assert len(aggregates) == 1
    assert aggregates[0].kwargs["target_resources"] == ["a", "b"]
    assert aggregates[0].kwargs["package_variables"] == {"x": 1}


def test_apply_without_package_variables_still_emits() -> None:
    _, aggregates = _apply_created(["a"], [_pkg_res("a", None)])

    assert len(aggregates) == 1
    assert aggregates[0].kwargs["package_variables"] == {}


def test_apply_aggregate_abort_raises() -> None:
    abort = EventResult(success=False, abort=True, reason="stop", handler_name="h")
    with pytest.raises(EventAbortedError):
        _apply_created(["a"], [_pkg_res("a", {"x": 1})], [abort])


def _opnsense_executor(
    apply_result: dict[str, Any], managed_rows: Any = None
) -> tuple[DeploymentExecutor, MagicMock, MagicMock]:
    """Build an executor with one runner returning ``apply_result``."""
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = MagicMock(return_value=apply_result)
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    state_manager.get_managed_resources.return_value = (
        managed_rows if managed_rows is not None else []
    )
    provider = MagicMock()
    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=MagicMock(),
        providers={"opnsense": provider},
    )
    return executor, tf_runner, state_manager


def _apply_opnsense(executor: DeploymentExecutor, resources: list[Any]) -> dict[str, Any]:
    return executor.apply_single_provider(
        env_name="dev",
        deployment_id=7,
        provider_name="opnsense",
        provider=MagicMock(),
        resources=resources,
        auto_approve=True,
    )


def test_apply_passes_managed_resources_to_runner() -> None:
    """The runner receives the managed rows rebuilt as ResourceConfigs (#1256)."""
    from types import SimpleNamespace

    rows = [SimpleNamespace(resource_type="unbound.forwards", name="f1", config={"server": "x"})]
    executor, runner, state = _opnsense_executor({"success": True}, rows)

    _apply_opnsense(executor, [])

    state.get_managed_resources.assert_called_once_with("dev", "opnsense")
    managed = runner.apply.call_args.kwargs["managed_resources"]
    assert [r.name for r in managed["unbound.forwards"]] == ["f1"]


def test_apply_records_released_resources_as_deleted() -> None:
    """Each released resource becomes a DELETED row carrying the managed config (#1256)."""
    from types import SimpleNamespace

    rows = [SimpleNamespace(resource_type="unbound.forwards", name="f1", config={"server": "x"})]
    result = {
        "success": True,
        "released_resources": [{"resource_type": "unbound.forwards", "name": "f1"}],
    }
    executor, _, state = _opnsense_executor(result, rows)

    _apply_opnsense(executor, [])

    state.track_resource.assert_called_once_with(
        deployment_id=7,
        environment="dev",
        provider="opnsense",
        resource_type="unbound.forwards",
        name="f1",
        state=ResourceState.DELETED,
        config={"server": "x"},
    )


def test_apply_records_released_resources_when_the_runner_fails_later() -> None:
    """A runner that failed after releasing objects still reports them, and they are recorded.

    Before #2033 a failed runner returned no ``released_resources``, so the executor
    recorded nothing. The runner now returns what it did before the failure, and the
    objects it deleted from the box must stop counting as managed.
    """
    from types import SimpleNamespace

    rows = [SimpleNamespace(resource_type="unbound.forwards", name="f1", config={"server": "x"})]
    result = {
        "success": False,
        "error": "boom",
        "released_resources": [{"resource_type": "unbound.forwards", "name": "f1"}],
    }
    executor, _, state = _opnsense_executor(result, rows)

    with pytest.raises(Exception, match="boom"):
        _apply_opnsense(executor, [])

    state.track_resource.assert_called_once_with(
        deployment_id=7,
        environment="dev",
        provider="opnsense",
        resource_type="unbound.forwards",
        name="f1",
        state=ResourceState.DELETED,
        config={"server": "x"},
    )


def test_apply_with_unreadable_managed_set_passes_empty_mapping() -> None:
    """A MagicMock state manager (non-list rows) yields an empty managed mapping (#1256)."""
    executor, runner, state = _opnsense_executor({"success": True})
    state.get_managed_resources.return_value = MagicMock()

    _apply_opnsense(executor, [])

    assert runner.apply.call_args.kwargs["managed_resources"] == {}


@pytest.mark.parametrize("mode", ["serial", "parallel"])
def test_apply_dispatches_provider_with_empty_resource_list(mode: str) -> None:
    """A managed-only provider (empty list) still reaches its runner (#1260)."""
    executor, runner, _ = _opnsense_executor({"success": True})
    by_provider: dict[str, list[ResourceConfig]] = {"opnsense": []}

    if mode == "serial":
        executor.apply_serial(
            env_name="dev",
            deployment_id=1,
            resources_by_provider=by_provider,
            resource_filter=None,
            auto_approve=True,
        )
    else:
        executor.apply_parallel(
            env_name="dev",
            deployment_id=1,
            resources_by_provider=by_provider,
            resource_filter=None,
            auto_approve=True,
            max_workers=2,
        )

    runner.apply.assert_called_once()


class TestDefaultMaxWorkers:
    """default_max_workers resolves the CPU count with a fallback of 4."""

    def test_uses_cpu_count(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("infrafoundry.core.deployment_executor.os.cpu_count", lambda: 12)
        assert default_max_workers() == 12

    def test_falls_back_to_four_when_unknown(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("infrafoundry.core.deployment_executor.os.cpu_count", lambda: None)
        assert default_max_workers() == 4


def _failed_apply_executor(
    apply_mock: MagicMock, ids: dict[str, int]
) -> tuple[DeploymentExecutor, MagicMock, MagicMock, MagicMock]:
    """Build an executor whose runner uses ``apply_mock`` and tracks ``ids``."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = apply_mock
    tf_runner.get_resource_ids = MagicMock(return_value={})
    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.track_resource.side_effect = [
        MagicMock(id=rid, terraform_id=None) for rid in ids.values()
    ]
    event_manager = MagicMock()
    provider = MagicMock()
    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=event_manager,
        providers={"proxmox": provider},
    )
    return executor, state_manager, event_manager, provider


def _run_failed_apply(executor: DeploymentExecutor, provider: MagicMock, names: list[str]) -> None:
    executor.apply_single_provider(
        env_name="dev",
        deployment_id=1,
        provider_name="proxmox",
        provider=provider,
        resources=[_resource(n) for n in names],
        auto_approve=True,
    )


def _emitted(event_manager: MagicMock, event_type: EventType) -> list[Any]:
    return [c for c in event_manager.emit_event.call_args_list if c[0][0] == event_type]


def test_failed_apply_raise_marks_rows_error() -> None:
    """A raising runner leaves this run's rows ERROR, never ACTIVE (#1414)."""
    executor, state_manager, event_manager, provider = _failed_apply_executor(
        MagicMock(side_effect=RuntimeError("terraform crashed")), {"vm1": 11, "vm2": 12}
    )

    with pytest.raises(RuntimeError, match="terraform crashed"):
        _run_failed_apply(executor, provider, ["vm1", "vm2"])

    calls = state_manager.update_resource_state.call_args_list
    assert sorted((c.kwargs["resource_id"], c.kwargs["state"]) for c in calls) == [
        (11, ResourceState.ERROR),
        (12, ResourceState.ERROR),
    ]
    failed = _emitted(event_manager, EventType.RESOURCE_FAILED)
    assert sorted(c[0][2]["name"] for c in failed) == ["vm1", "vm2"]
    assert _emitted(event_manager, EventType.RESOURCE_CREATED) == []
    # RUNNER_FAILED is emitted before the rows are marked failed.
    types = [c[0][0] for c in event_manager.emit_event.call_args_list]
    assert types.index(EventType.RUNNER_FAILED) < types.index(EventType.RESOURCE_FAILED)


def test_failed_apply_success_false_marks_rows_error() -> None:
    """A success=False result raises TerraformError and never reaches the ACTIVE loop."""
    executor, state_manager, event_manager, provider = _failed_apply_executor(
        MagicMock(return_value={"success": False, "error": "boom", "resource_outcomes": []}),
        {"vm1": 11},
    )

    with pytest.raises(TerraformError):
        _run_failed_apply(executor, provider, ["vm1"])

    states = [c.kwargs["state"] for c in state_manager.update_resource_state.call_args_list]
    assert states == [ResourceState.ERROR]
    assert len(_emitted(event_manager, EventType.RESOURCE_FAILED)) == 1
    assert _emitted(event_manager, EventType.RESOURCE_CREATED) == []


def test_failed_apply_marking_error_does_not_mask_runner_error() -> None:
    """A state-DB failure while marking ERROR leaves the runner's exception intact."""
    executor, state_manager, _event_manager, provider = _failed_apply_executor(
        MagicMock(side_effect=RuntimeError("terraform crashed")), {"vm1": 11}
    )
    state_manager.update_resource_state.side_effect = RuntimeError("db down")

    with pytest.raises(RuntimeError, match="terraform crashed"):
        _run_failed_apply(executor, provider, ["vm1"])


def test_successful_apply_never_marks_error() -> None:
    """The success path sets ACTIVE only and emits no RESOURCE_FAILED."""
    executor, state_manager, event_manager, provider = _failed_apply_executor(
        MagicMock(return_value={"success": True, "resource_outcomes": []}), {"vm1": 11}
    )

    _run_failed_apply(executor, provider, ["vm1"])

    states = [c.kwargs["state"] for c in state_manager.update_resource_state.call_args_list]
    assert ResourceState.ERROR not in states
    assert _emitted(event_manager, EventType.RESOURCE_FAILED) == []


# ---------------------------------------------------------------------------
# on_create ledger: handlers survive a failed apply (#1524)
# ---------------------------------------------------------------------------

_ON_CREATE = {"on_create": [{"type": "script", "script": "setup.sh"}]}
_ON_UPDATE = {"on_update": [{"type": "script", "script": "update.sh"}]}


def _create(name: str, prefix: str = "proxmox_virtual_environment_vm") -> ResourceOutcome:
    return ResourceOutcome(address=f"{prefix}.{name}", action="create", resource_name=name)


class _LedgerRig:
    """An executor on a real SQLite ledger with scripted runner and handler results."""

    def __init__(
        self,
        tmp_path: Path,
        apply_results: list[dict[str, Any]],
        providers: dict[str, str] | None = None,
    ) -> None:
        from infrafoundry.core.state import StateManager

        self.state = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
        self.state.initialize()
        self.apply_results = apply_results
        self.abort_for: set[str] = set()
        self.continue_for: set[str] = set()
        runner = MagicMock()
        runner.priority = 0
        runner.apply = MagicMock(side_effect=self._apply)
        runner.plan = MagicMock()
        runner.destroy = MagicMock()
        runner.get_resource_ids = MagicMock(return_value={})
        registry = MagicMock()
        registry.list_runners.return_value = ["terraform"]
        registry.create_runner.return_value = runner
        self.events = MagicMock()
        self.events.emit_event.side_effect = self._emit
        tf_types = providers or {"proxmox": "proxmox_virtual_environment_vm"}
        self.providers: dict[str, Any] = {}
        for name, tf_type in tf_types.items():
            provider = MagicMock()
            provider.get_terraform_resource_types.return_value = {"vm": [tf_type]}
            self.providers[name] = provider
        self.executor = DeploymentExecutor(
            runner_registry=registry,
            state_manager=self.state,
            event_manager=self.events,
            providers=self.providers,
        )

    def _apply(self, *_a: Any, **_k: Any) -> dict[str, Any]:
        return self.apply_results.pop(0)

    def _emit(self, event_type: Any, _env: str, payload: Any, **kwargs: Any) -> list[EventResult]:
        name = kwargs.get("resource")
        if name in self.abort_for:
            return [EventResult(success=False, abort=True, reason="boom", handler_name="h")]
        if name in self.continue_for:
            return [EventResult(success=False, abort=False, reason="soft", handler_name="h")]
        return []

    def deployment(self) -> int:
        return self.state.create_deployment("dev", "apply")

    def apply(self, resources: list[MagicMock], provider: str = "proxmox") -> Any:
        return self.executor.apply_single_provider(
            env_name="dev",
            deployment_id=self.deployment(),
            provider_name=provider,
            provider=self.providers[provider],
            resources=resources,  # type: ignore[arg-type]
            auto_approve=True,
        )

    def apply_serial(self, by_provider: dict[str, list[MagicMock]], **kwargs: Any) -> Any:
        return self.executor.apply_serial(
            env_name="dev",
            deployment_id=self.deployment(),
            resources_by_provider=by_provider,  # type: ignore[arg-type]
            resource_filter=kwargs.get("resource_filter"),
            auto_approve=True,
        )

    def fired(self, event_type: EventType = EventType.RESOURCE_CREATED) -> list[str]:
        """Names of per-resource lifecycle emits of ``event_type``, in order."""
        return [
            c.kwargs["resource"]
            for c in self.events.emit_event.call_args_list
            if c.args[0] == event_type and "resource" in c.kwargs
        ]

    def aggregates(self) -> list[Any]:
        return [
            c
            for c in self.events.emit_event.call_args_list
            if c.args[0] == EventType.RESOURCE_CREATED and "resources" in c.args[2]
        ]

    def pending(self, kind: Any = None) -> list[str]:
        return [p.name for p in self.state.get_pending_on_create("dev", kind=kind)]


@pytest.fixture
def rig_factory(tmp_path: Path) -> Any:
    rigs: list[_LedgerRig] = []

    def make(apply_results: list[dict[str, Any]], **kwargs: Any) -> _LedgerRig:
        rig = _LedgerRig(tmp_path, apply_results, **kwargs)
        rigs.append(rig)
        return rig

    yield make
    for rig in rigs:
        rig.state.cleanup()


def _ok(*outcomes: ResourceOutcome) -> dict[str, Any]:
    return {"success": True, "resource_outcomes": list(outcomes)}


def _failed(*outcomes: ResourceOutcome) -> dict[str, Any]:
    return {"success": False, "resource_outcomes": list(outcomes)}


def test_failed_apply_records_pending_and_no_done(rig_factory: Any) -> None:
    rig = rig_factory([_failed(_create("web"))])
    with pytest.raises(TerraformError):
        rig.apply([_resource_with_events("web", events=_ON_CREATE)])

    assert rig.pending("resource") == ["web"]
    assert rig.fired() == []


def test_aborting_handler_leaves_pending(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web"))])
    rig.abort_for = {"web"}
    with pytest.raises(EventAbortedError):
        rig.apply([_resource_with_events("web", events=_ON_CREATE)])

    assert rig.pending("resource") == ["web"]


def test_success_records_pending_then_done(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web"))])
    rig.apply([_resource_with_events("web", events=_ON_CREATE)])

    assert rig.fired() == ["web"]
    assert rig.pending() == []
    with rig.state.SessionLocal() as session:
        from infrafoundry.core.state.models import DeploymentEvent

        types = [e.event_type for e in session.query(DeploymentEvent).order_by(DeploymentEvent.id)]
    assert types == ["on_create_pending", "on_create_done"]


def test_continue_on_error_failure_counts_as_done(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web"))])
    rig.continue_for = {"web"}
    rig.apply([_resource_with_events("web", events=_ON_CREATE)])

    assert rig.pending() == []


def test_resource_without_on_create_handlers_records_nothing(rig_factory: Any) -> None:
    rig = rig_factory([_failed(_create("web"))])
    with pytest.raises(TerraformError):
        rig.apply([_resource_with_events("web", events=None)])

    assert rig.pending("resource") == []


def test_helper_resource_outcome_is_not_recorded(rig_factory: Any) -> None:
    helper = _create("web", prefix="proxmox_virtual_environment_file")
    rig = rig_factory([_failed(helper)])
    with pytest.raises(TerraformError):
        rig.apply([_resource_with_events("web", events=_ON_CREATE)])

    assert rig.pending() == []


def test_retry_fires_pending_on_create_once(rig_factory: Any) -> None:
    rig = rig_factory([_failed(_create("web")), _ok(), _ok()])
    resources = [_resource_with_events("web", events=_ON_CREATE)]
    with pytest.raises(TerraformError):
        rig.apply(resources)

    rig.apply(resources)
    assert rig.fired() == ["web"]
    assert rig.pending() == []

    rig.apply(resources)
    assert rig.fired() == ["web"]


def test_retry_skipped_when_resource_filtered_out(rig_factory: Any) -> None:
    rig = rig_factory([_failed(_create("web")), _ok()])
    with pytest.raises(TerraformError):
        rig.apply([_resource_with_events("web", events=_ON_CREATE)])

    rig.apply([_resource_with_events("other", events=_ON_CREATE)])
    assert rig.fired() == []
    assert rig.pending("resource") == ["web"]


def test_retry_fires_before_update(rig_factory: Any) -> None:
    update = ResourceOutcome(
        address="proxmox_virtual_environment_vm.db", action="update", resource_name="db"
    )
    rig = rig_factory([_failed(_create("web")), _ok(update)])
    resources = [
        _resource_with_events("web", events=_ON_CREATE),
        _resource_with_events("db", events=_ON_UPDATE),
    ]
    with pytest.raises(TerraformError):
        rig.apply(resources)

    rig.apply(resources)
    order = [
        (c.args[0], c.kwargs["resource"])
        for c in rig.events.emit_event.call_args_list
        if "resource" in c.kwargs
    ]
    assert order == [
        (EventType.RESOURCE_CREATED, "web"),
        (EventType.RESOURCE_UPDATED, "db"),
    ]


def test_retry_abort_stays_pending(rig_factory: Any) -> None:
    rig = rig_factory([_failed(_create("web")), _ok()])
    resources = [_resource_with_events("web", events=_ON_CREATE)]
    with pytest.raises(TerraformError):
        rig.apply(resources)

    rig.abort_for = {"web"}
    with pytest.raises(EventAbortedError):
        rig.apply(resources)
    assert rig.pending("resource") == ["web"]


def test_ledger_errors_do_not_break_the_apply(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web"))])
    for attr in ("record_pending_on_create", "record_on_create_done", "get_pending_on_create"):
        setattr(rig.state, attr, MagicMock(side_effect=RuntimeError("db down")))

    rig.apply([_resource_with_events("web", events=_ON_CREATE)])
    assert rig.fired() == ["web"]


def test_ledger_write_error_does_not_mask_the_runner_error(rig_factory: Any) -> None:
    rig = rig_factory([_failed(_create("web"))])
    rig.state.record_pending_on_create = MagicMock(side_effect=RuntimeError("db down"))
    with pytest.raises(TerraformError):
        rig.apply([_resource_with_events("web", events=_ON_CREATE)])


# Package kind --------------------------------------------------------------


def test_package_pending_recorded_and_done_after_aggregate(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web"))])
    rig.apply_serial({"proxmox": [_resource_with_events("web")]})

    assert len(rig.aggregates()) == 1
    assert rig.pending() == []
    assert rig.pending("package") == []


def test_cross_provider_failure_keeps_package_pending(rig_factory: Any) -> None:
    rig = rig_factory(
        [_ok(_create("a")), _failed(_create("b", "proxmox_virtual_environment_vm"))],
        providers={
            "opnsense": "proxmox_virtual_environment_vm",
            "proxmox": "proxmox_virtual_environment_vm",
        },
    )
    by_provider = {
        "opnsense": [_resource_with_events("a", provider="opnsense")],
        "proxmox": [_resource_with_events("b")],
    }
    with pytest.raises(TerraformError):
        rig.apply_serial(by_provider)

    assert rig.aggregates() == []
    assert sorted(rig.pending("package")) == ["a", "b"]


def test_retry_merges_old_and_new_names_into_one_aggregate(rig_factory: Any) -> None:
    rig = rig_factory([_failed(_create("a")), _ok(_create("b"))])
    first = {"proxmox": [_resource_with_events("a")]}
    with pytest.raises(TerraformError):
        rig.apply_serial(first)

    rig.apply_serial({"proxmox": [_resource_with_events("a"), _resource_with_events("b")]})
    aggregates = rig.aggregates()
    assert len(aggregates) == 1
    assert aggregates[0].kwargs["target_resources"] == ["b", "a"]
    assert rig.pending("package") == []


def test_package_abort_stays_pending(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web"))])
    rig.events.emit_event.side_effect = lambda et, env, payload, **kw: (
        [EventResult(success=False, abort=True, reason="stop", handler_name="h")]
        if "resources" in payload
        else []
    )
    with pytest.raises(EventAbortedError):
        rig.apply_serial({"proxmox": [_resource_with_events("web")]})

    assert rig.pending("package") == ["web"]


def _parallel(rig: _LedgerRig, by_provider: dict[str, list[Any]]) -> Any:
    return rig.executor.apply_parallel(
        env_name="dev",
        deployment_id=rig.deployment(),
        resources_by_provider=by_provider,
        resource_filter=None,
        auto_approve=True,
        max_workers=1,
    )


def test_apply_parallel_aborting_package_handler_leaves_package_pending(
    rig_factory: Any,
) -> None:
    rig = rig_factory([_ok(_create("web"))])
    rig.abort_for = {"web"}
    per_resource = rig.events.emit_event.side_effect

    def emit(et: Any, env: str, payload: Any, **kw: Any) -> list[EventResult]:
        if "resources" in payload:  # the aggregate event: a package handler aborts too
            return [EventResult(success=False, abort=True, reason="stop", handler_name="h")]
        return per_resource(et, env, payload, **kw)  # type: ignore[no-any-return]

    rig.events.emit_event.side_effect = emit
    with pytest.raises(EventAbortedError):
        _parallel(rig, {"proxmox": [_resource_with_events("web", events=_ON_CREATE)]})

    assert rig.pending("package") == ["web"]
    assert rig.pending("resource") == ["web"]


def test_apply_parallel_emits_one_aggregate_created_event(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web"))])
    _parallel(rig, {"proxmox": [_resource_with_events("web")]})

    aggregates = rig.aggregates()
    assert len(aggregates) == 1
    assert aggregates[0].kwargs["target_resources"] == ["web"]


def test_apply_parallel_package_pending_recorded_and_done_after_aggregate(
    rig_factory: Any,
) -> None:
    rig = rig_factory([_ok(_create("web"))])
    _parallel(rig, {"proxmox": [_resource_with_events("web")]})

    assert len(rig.aggregates()) == 1
    assert rig.pending() == []
    assert rig.pending("package") == []


def test_apply_parallel_package_handler_fires_once_for_two_providers(rig_factory: Any) -> None:
    rig = rig_factory(
        [_ok(_create("a")), _ok(_create("b"))],
        providers={
            "opnsense": "proxmox_virtual_environment_vm",
            "proxmox": "proxmox_virtual_environment_vm",
        },
    )
    _parallel(
        rig,
        {
            "opnsense": [_resource_with_events("a", provider="opnsense")],
            "proxmox": [_resource_with_events("b")],
        },
    )

    aggregates = rig.aggregates()
    assert len(aggregates) == 1
    assert sorted(aggregates[0].kwargs["target_resources"]) == ["a", "b"]
    assert rig.pending("package") == []


def test_apply_parallel_aborted_package_event_is_retried_next_apply(rig_factory: Any) -> None:
    rig = rig_factory([_ok(_create("web")), _ok()])
    aborting = [True]

    def emit(et: Any, env: str, payload: Any, **kw: Any) -> list[EventResult]:
        if "resources" in payload and aborting[0]:
            return [EventResult(success=False, abort=True, reason="stop", handler_name="h")]
        return []

    rig.events.emit_event.side_effect = emit
    with pytest.raises(EventAbortedError):
        _parallel(rig, {"proxmox": [_resource_with_events("web")]})
    assert rig.pending("package") == ["web"]

    aborting[0] = False
    _parallel(rig, {"proxmox": [_resource_with_events("web")]})
    assert rig.pending("package") == []


def _guest_vm(ip: str) -> ResourceConfig:
    return ResourceConfig(
        name="vm-a",
        type="vm",
        provider="opnsense",
        config={},
        package_variables={"mgmt_ip": ip},
        guest_address_inputs={"mgmt_ip": None},
        package_path="opnsense/pkg-a",
    )


def test_apply_records_guest_addresses_on_the_creating_row() -> None:
    """The CREATING row carries the configured first-boot address inputs (#1928)."""
    executor, _, state = _opnsense_executor({"success": True})

    _apply_opnsense(executor, [_guest_vm("192.0.2.20")])

    creating = state.track_resource.call_args_list[0].kwargs
    assert creating["state"] == ResourceState.CREATING
    assert creating["metadata"] == {"guest_addresses": {"mgmt_ip": "192.0.2.20"}}


def test_apply_records_recorded_inputs_on_the_creating_row() -> None:
    """A VM with ``recorded`` inputs records them on the CREATING row (#1954)."""
    executor, _, state = _opnsense_executor({"success": True})
    vm = _guest_vm("192.0.2.20").model_copy(
        update={"guest_address_inputs": None, "recorded_inputs": ["mgmt_ip"]}
    )

    _apply_opnsense(executor, [vm])

    creating = state.track_resource.call_args_list[0].kwargs
    assert creating["metadata"] == {"recorded_inputs": {"mgmt_ip": "192.0.2.20"}}


def test_apply_warns_when_a_first_boot_address_changed() -> None:
    """A changed marked input is reported before the runner runs (#1928)."""
    from types import SimpleNamespace

    from rich.console import Console

    rows = [
        SimpleNamespace(
            resource_type="vm",
            name="vm-a",
            config={},
            extra_data={"guest_addresses": {"mgmt_ip": "192.0.2.10"}},
        )
    ]
    executor, runner, state = _opnsense_executor({"success": True}, rows)
    console = Console(record=True, width=200)
    executor.console = console

    _apply_opnsense(executor, [_guest_vm("192.0.2.20")])

    text = console.export_text()
    assert "set only at first boot" in text
    assert "mgmt_ip configured 192.0.2.20 differs from the deployed 192.0.2.10" in text
    state.get_managed_resources.assert_called_once_with("dev", "opnsense")
    runner.apply.assert_called_once()


def test_apply_is_silent_when_a_first_boot_address_is_unchanged() -> None:
    from types import SimpleNamespace

    from rich.console import Console

    rows = [
        SimpleNamespace(
            resource_type="vm",
            name="vm-a",
            config={},
            extra_data={"guest_addresses": {"mgmt_ip": "192.0.2.10"}},
        )
    ]
    executor, _, _ = _opnsense_executor({"success": True}, rows)
    console = Console(record=True, width=200)
    executor.console = console

    _apply_opnsense(executor, [_guest_vm("192.0.2.10")])

    assert "first boot" not in console.export_text()


def test_apply_parallel_failure_starts_no_later_batch() -> None:
    """A failed provider stops the run: the dependent provider's batch never starts."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    applied: list[Any] = []
    tf_runner = MagicMock()
    tf_runner.priority = 0

    def runner_apply(provider: Any, auto_approve: Any = True, **kwargs: Any) -> dict[str, Any]:
        applied.append(provider)
        if provider is providers["opnsense"]:
            raise RuntimeError("boom")
        return {"success": True, "resource_outcomes": []}

    tf_runner.apply = MagicMock(side_effect=runner_apply)
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock()
    runner_registry.create_runner.return_value = tf_runner

    providers: dict[str, ProviderBase] = {"opnsense": MagicMock(), "proxmox": MagicMock()}
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "opnsense": [_resource("fw1", provider="opnsense")],
        "proxmox": [_resource("vm1", provider="proxmox")],
    }
    # Default order puts opnsense in batch 1 and proxmox in batch 2.
    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=MagicMock(),
        event_manager=MagicMock(),
        providers=providers,
    )

    with pytest.raises(DeploymentError, match="opnsense"):
        executor.apply_parallel(
            env_name="dev",
            deployment_id=1,
            resources_by_provider=resources_by_provider,
            resource_filter=None,
            auto_approve=True,
            max_workers=2,
        )

    assert applied == [providers["opnsense"]]


def test_apply_parallel_failure_keeps_applied_results_recorded() -> None:
    """The successful provider of the failed batch is recorded before the error is raised."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    tf_runner = MagicMock()
    tf_runner.priority = 0
    providers: dict[str, ProviderBase] = {"opnsense": MagicMock(), "proxmox": MagicMock()}

    def runner_apply(provider: Any, auto_approve: Any = True, **kwargs: Any) -> dict[str, Any]:
        if provider is providers["opnsense"]:
            raise RuntimeError("boom")
        return {"success": True, "resource_outcomes": []}

    tf_runner.apply = MagicMock(side_effect=runner_apply)
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock()
    runner_registry.create_runner.return_value = tf_runner
    state_manager = MagicMock()
    resources_by_provider: dict[str, list[ResourceConfig]] = {
        "opnsense": [_resource("fw1", provider="opnsense")],
        "proxmox": [_resource("vm1", provider="proxmox")],
    }
    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=MagicMock(),
        providers=providers,
    )
    _plan_single_batch(executor, resources_by_provider)

    with pytest.raises(DeploymentError):
        executor.apply_parallel(
            env_name="dev",
            deployment_id=1,
            resources_by_provider=resources_by_provider,
            resource_filter=None,
            auto_approve=True,
            max_workers=2,
        )

    # vm1 was tracked and then moved to ACTIVE, even though the batch failed.
    assert any(c.kwargs.get("name") == "vm1" for c in state_manager.track_resource.call_args_list)
    assert any(
        c.kwargs.get("state") == ResourceState.ACTIVE
        for c in state_manager.update_resource_state.call_args_list
    )


# ---------------------------------------------------------------------------
# A failing configured handler keeps the on_create obligation pending (#2035)
# ---------------------------------------------------------------------------


class _RealBusRig:
    """The ledger rig with a real event bus and real script handlers."""

    def __init__(self, rig: _LedgerRig, tmp_path: Path) -> None:
        from infrafoundry.core.events.bus import UnifiedEventBus

        self.rig = rig
        self.bus = UnifiedEventBus(config_base_dir=tmp_path)
        rig.executor.event_manager = self.bus
        (tmp_path / "envs" / "dev").mkdir(parents=True)
        self.script = tmp_path / "setup.sh"
        self.marker = tmp_path / "ran.txt"

    def create_script(self) -> None:
        self.script.write_text(f"#!/bin/sh\necho run >> '{self.marker}'\n")
        self.script.chmod(0o755)

    def runs(self) -> int:
        return len(self.marker.read_text().split()) if self.marker.exists() else 0

    def handler(self, **extra: Any) -> dict[str, Any]:
        return {"type": "script", "script": str(self.script), **extra}

    def next_apply(self) -> None:
        # A workflow clears config handlers before each run
        self.bus.clear_handlers()


@pytest.fixture
def real_bus_rig(rig_factory: Any, tmp_path: Path) -> Any:
    def make(apply_results: list[dict[str, Any]]) -> _RealBusRig:
        return _RealBusRig(rig_factory(apply_results), tmp_path)

    return make


_POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script")


@_POSIX_ONLY
def test_missing_resource_script_aborts_keeps_pending_and_runs_once_after_fix(
    real_bus_rig: Any,
) -> None:
    rb = real_bus_rig([_ok(_create("web")), _ok(), _ok()])
    resources = [_resource_with_events("web", events={"on_create": [rb.handler()]})]

    with pytest.raises(EventAbortedError, match="Script not found"):
        rb.rig.apply(resources)
    assert rb.rig.pending("resource") == ["web"]

    rb.create_script()
    rb.next_apply()
    rb.rig.apply(resources)
    assert rb.runs() == 1
    assert rb.rig.pending() == []

    rb.next_apply()
    rb.rig.apply(resources)
    assert rb.runs() == 1


def test_missing_resource_script_with_continue_on_error_counts_as_done(
    real_bus_rig: Any,
) -> None:
    rb = real_bus_rig([_ok(_create("web"))])
    resources = [
        _resource_with_events("web", events={"on_create": [rb.handler(continue_on_error=True)]})
    ]

    rb.rig.apply(resources)

    assert rb.rig.pending() == []


@pytest.mark.parametrize("bad", [{"type": "bogus"}, {"type": "script"}])
def test_unbuildable_resource_handler_aborts_and_keeps_pending(
    real_bus_rig: Any, bad: dict[str, Any]
) -> None:
    rb = real_bus_rig([_ok(_create("web"))])

    with pytest.raises(EventAbortedError, match="Cannot build handler"):
        rb.rig.apply([_resource_with_events("web", events={"on_create": [bad]})])

    assert rb.rig.pending("resource") == ["web"]


def test_unbuildable_resource_handler_with_continue_on_error_counts_as_done(
    real_bus_rig: Any,
) -> None:
    rb = real_bus_rig([_ok(_create("web"))])
    bad = {"type": "bogus", "continue_on_error": True}

    rb.rig.apply([_resource_with_events("web", events={"on_create": [bad]})])

    assert rb.rig.pending() == []


def _package_handler(rb: _RealBusRig, **extra: Any) -> None:
    rb.bus.register_handler(
        EventType.RESOURCE_CREATED, rb.handler(requires=["web"], _package="pkg", **extra)
    )


@_POSIX_ONLY
@pytest.mark.parametrize("mode", ["serial", "parallel"])
def test_missing_package_script_aborts_keeps_pending_and_runs_once_after_fix(
    real_bus_rig: Any, mode: str
) -> None:
    rb = real_bus_rig([_ok(_create("web")), _ok(), _ok()])
    by_provider = {"proxmox": [_resource_with_events("web")]}
    run = rb.rig.apply_serial if mode == "serial" else lambda p: _parallel(rb.rig, p)
    _package_handler(rb)

    with pytest.raises(EventAbortedError, match="Script not found"):
        run(by_provider)
    assert rb.rig.pending("package") == ["web"]

    rb.create_script()
    rb.next_apply()
    _package_handler(rb)
    run(by_provider)
    assert rb.runs() == 1
    assert rb.rig.pending("package") == []

    rb.next_apply()
    _package_handler(rb)
    run(by_provider)
    assert rb.runs() == 1


@pytest.mark.parametrize("mode", ["serial", "parallel"])
def test_missing_package_script_with_continue_on_error_counts_as_done(
    real_bus_rig: Any, mode: str
) -> None:
    rb = real_bus_rig([_ok(_create("web"))])
    by_provider = {"proxmox": [_resource_with_events("web")]}
    _package_handler(rb, continue_on_error=True)

    if mode == "serial":
        rb.rig.apply_serial(by_provider)
    else:
        _parallel(rb.rig, by_provider)

    assert rb.rig.pending("package") == []


# Reload ledger and partial failures (#2033) -------------------------------


def _reload_failure(*outcomes: ResourceOutcome, owed: list[str]) -> dict[str, Any]:
    return {
        "success": False,
        "error": "rejected",
        "resource_outcomes": list(outcomes),
        "pending_reloads": owed,
    }


def test_owed_reloads_are_recorded_and_handed_to_the_next_apply(rig_factory: Any) -> None:
    rig = rig_factory(
        [
            _reload_failure(owed=["kea_reconfigure"]),
            {"success": True, "pending_reloads": []},
        ]
    )
    resources = [_resource_with_events("web")]
    with pytest.raises(DeploymentError, match="rejected"):
        rig.apply(resources)
    assert rig.state.get_pending_reloads("dev", "proxmox") == ["kea_reconfigure"]

    rig.apply(resources)
    kwargs = rig.executor._get_sorted_runners()[0][1].apply.call_args.kwargs
    assert kwargs["pending_reloads"] == ["kea_reconfigure"]
    assert rig.state.get_pending_reloads("dev", "proxmox") == []


def test_no_pending_reloads_kwarg_without_owed_reloads(rig_factory: Any) -> None:
    rig = rig_factory([{"success": True, "pending_reloads": []}])
    rig.apply([_resource_with_events("web")])
    kwargs = rig.executor._get_sorted_runners()[0][1].apply.call_args.kwargs
    assert "pending_reloads" not in kwargs


def test_runner_without_the_report_leaves_the_ledger_alone(rig_factory: Any) -> None:
    rig = rig_factory([_ok()])
    dep = rig.deployment()
    rig.state.record_reload_pending(dep, "proxmox", "kea_reconfigure")
    rig.apply([_resource_with_events("web")])
    assert rig.state.get_pending_reloads("dev", "proxmox") == ["kea_reconfigure"]


def test_ledger_errors_do_not_mask_the_runner_error(rig_factory: Any) -> None:
    rig = rig_factory([_reload_failure(owed=["kea_reconfigure"])])
    rig.state.record_reload_pending = MagicMock(side_effect=RuntimeError("db down"))
    with pytest.raises(DeploymentError, match="rejected"):
        rig.apply([_resource_with_events("web")])


def test_partial_failure_records_applied_resources_active_and_the_rest_error(
    rig_factory: Any,
) -> None:
    from infrafoundry.core.state import ResourceState

    rig = rig_factory([_reload_failure(_create("web"), owed=[])])
    with pytest.raises(DeploymentError, match="rejected"):
        rig.apply([_resource_with_events("web"), _resource_with_events("db")])
    states = {r.name: r.state for r in rig.state.get_resources("dev")}
    assert states["web"] == ResourceState.ACTIVE
    assert states["db"] == ResourceState.ERROR


def test_failed_run_without_a_reload_report_leaves_its_resources_in_error(
    rig_factory: Any,
) -> None:
    """A Terraform outcome is one object, not proof that the whole resource was applied."""
    from infrafoundry.core.state import ResourceState

    failed = _reload_failure(_create("web"), owed=[])
    del failed["pending_reloads"]
    rig = rig_factory([failed])
    with pytest.raises(DeploymentError, match="rejected"):
        rig.apply([_resource_with_events("web")])
    states = {r.name: r.state for r in rig.state.get_resources("dev")}
    assert states["web"] == ResourceState.ERROR


def test_released_resources_are_recorded_although_the_apply_failed(rig_factory: Any) -> None:
    failed = _reload_failure(owed=[])
    failed["released_resources"] = []
    rig = rig_factory([failed])
    rig.executor._record_released_resources = MagicMock()
    with pytest.raises(DeploymentError):
        rig.apply([_resource_with_events("web")])
    rig.executor._record_released_resources.assert_called_once()


def _hook_executor(order: list[str], failing: str | None = None) -> DeploymentExecutor:
    """An executor whose terraform runner records ``apply:<provider>`` into ``order``."""
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock(return_value={})
    providers: dict[str, Any] = {"opnsense": MagicMock(name="opnsense"), "proxmox": MagicMock()}
    names = {id(p): n for n, p in providers.items()}

    def runner_apply(provider: Any, auto_approve: Any = True, **kwargs: Any) -> dict[str, Any]:
        name = names[id(provider)]
        order.append(f"apply:{name}")
        if name == failing:
            raise RuntimeError("boom")
        return {"success": True}

    tf_runner.apply = MagicMock(side_effect=runner_apply)
    runner_registry.create_runner.return_value = tf_runner
    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    return DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=MagicMock(),
        providers=providers,
    )


def test_apply_serial_calls_before_provider_just_before_each_provider() -> None:
    """The hook runs per provider, before that provider's apply (#2053)."""
    order: list[str] = []
    executor = _hook_executor(order)
    by_provider: dict[str, list[ResourceConfig]] = {
        "opnsense": [_resource("fw")],
        "proxmox": [_resource("vm1")],
    }

    executor.apply_serial(
        "dev",
        1,
        by_provider,
        None,
        True,
        before_provider=lambda pid, rs: order.append(f"before:{pid}:{[r.name for r in rs]}"),
    )

    assert order == [
        "before:opnsense:['fw']",
        "apply:opnsense",
        "before:proxmox:['vm1']",
        "apply:proxmox",
    ]


def test_apply_serial_failure_of_earlier_provider_skips_later_hook() -> None:
    """A provider that fails first leaves the later provider's hook uncalled (#2053)."""
    order: list[str] = []
    executor = _hook_executor(order, failing="opnsense")
    by_provider: dict[str, list[ResourceConfig]] = {
        "opnsense": [_resource("fw")],
        "proxmox": [_resource("vm1")],
    }

    with pytest.raises(RuntimeError, match="boom"):
        executor.apply_serial(
            "dev",
            1,
            by_provider,
            None,
            True,
            before_provider=lambda pid, rs: order.append(f"before:{pid}"),
        )

    assert order == ["before:opnsense", "apply:opnsense"]


def test_apply_parallel_calls_before_provider_before_each_provider() -> None:
    """A parallel apply runs the hook for each provider before that provider applies (#2053)."""
    order: list[str] = []
    executor = _hook_executor(order)
    by_provider: dict[str, list[ResourceConfig]] = {
        "opnsense": [_resource("fw")],
        "proxmox": [_resource("vm1")],
    }
    _plan_single_batch(executor, by_provider)

    executor.apply_parallel(
        "dev",
        1,
        by_provider,
        None,
        True,
        2,
        before_provider=lambda pid, rs: order.append(f"before:{pid}"),
    )

    for pid in by_provider:
        assert order.index(f"before:{pid}") < order.index(f"apply:{pid}")
    assert len(order) == 4


def test_apply_tracks_stored_config_with_marker() -> None:
    """The CREATING row holds the marker, while the provider gets the real config (#2088)."""
    runner_registry = MagicMock()
    runner = MagicMock()
    runner.priority = 10
    runner.apply = MagicMock(return_value={"success": True})
    runner_registry.create_runner.return_value = runner
    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=7, terraform_id=None)
    provider = MagicMock()
    resource = ResourceConfig(
        name="vm1",
        provider="proxmox",
        type="vm",
        config={"id": "vm1", "script": "export X=correct-horse-battery"},
        package_secrets={"token": "correct-horse-battery"},
    )

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=MagicMock(),
        providers={"proxmox": provider},
    )
    executor.apply_single_provider(
        env_name="dev",
        deployment_id=5,
        provider_name="proxmox",
        provider=provider,
        resources=[resource],
        auto_approve=True,
    )

    tracked = state_manager.track_resource.call_args.kwargs["config"]
    assert tracked == {"id": "vm1", "script": "<package-secret>"}
    assert resource.config["script"] == "export X=correct-horse-battery"
