"""Unit tests for orchestrator workflow helpers."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.events import (
    EventAbortedError,
    EventContext,
    EventResult,
    EventType,
    UnifiedEventBus,
)
from infrafoundry.core.events.handlers.python import PythonHandler
from infrafoundry.core.events.run_handler import RunHandler
from infrafoundry.core.exceptions import (
    FilteredDestroyRefusedError,
    PolicyError,
    ProviderFilterError,
)
from infrafoundry.core.orchestrator_workflows import (
    ApplyOrchestrator,
    DestroyOrchestrator,
    DriftOrchestrator,
    PlanOrchestrator,
    ProviderResourceBatch,
    StatusOrchestrator,
    ValidationOrchestrator,
)
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.runners.base_runner import SKIPPED_PLAN_SUMMARY, BaseRunner
from infrafoundry.core.runners.terraform_runner import TerraformRunner
from infrafoundry.core.state import DeploymentStatus, ResourceState
from infrafoundry.core.types import ResourceOutcome


@pytest.fixture
def console() -> Console:
    """Stub console to avoid actual output."""
    return Console(file=open(Path("/dev/null"), "w", encoding="utf-8"))


def _resource(name: str, provider: str = "proxmox", type_: str = "vm") -> ResourceConfig:
    return ResourceConfig(name=name, provider=provider, type=type_, config={"id": name})


def test_plan_orchestrator_dry_run_skips_generation(console: Console) -> None:
    """Dry run should skip generate/run and mark dry_run in results."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 1
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    def load_resources(env: str) -> Any:
        res = [_resource("vm1")]
        return res, {"proxmox": res}

    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )

    result = orchestrator.plan(
        env_name="dev",
        dry_run=True,
        resource_filter=None,
        enforce_policies=False,
    )

    assert result["proxmox"]["dry_run"] is True
    cast(MagicMock, providers["proxmox"]).ensure_directories.assert_not_called()
    state_manager.update_deployment_status.assert_called_with(1, DeploymentStatus.COMPLETED)
    event_manager.emit_event.assert_any_call(
        EventType.BEFORE_PLAN,
        "dev",
        {"deployment_id": 1, "dry_run": True},
        target_resources=None,
        package_filter=None,
        provider_filter=None,
    )
    event_manager.emit_event.assert_any_call(
        EventType.AFTER_PLAN,
        "dev",
        {"deployment_id": 1, "results": result},
        target_resources=None,
        package_filter=None,
        provider_filter=None,
    )


def test_plan_orchestrator_runs_runners_in_priority_order(console: Console) -> None:
    """IaC runners are sorted by provided priorities; non-IaC runners are skipped (#1367)."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 2
    event_manager = MagicMock()

    calls: list[str] = []

    def _record(name: str) -> Any:
        def _plan(*args: Any, **kwargs: Any) -> Any:
            calls.append(name)
            return MagicMock()

        return _plan

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.plan = MagicMock(side_effect=_record("terraform"))

    direct_runner = MagicMock()
    direct_runner.priority = 50
    direct_runner.is_iac_runner = True
    direct_runner.plan = MagicMock(side_effect=_record("opnsense"))

    # Ansible-like runner: not an IaC runner, so plan/apply never run it.
    ansible_runner = MagicMock()
    ansible_runner.priority = 100
    ansible_runner.is_iac_runner = False
    ansible_runner.plan = MagicMock()

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform", "opnsense", "ansible"]
    runner_registry.create_runner.side_effect = lambda name, console=None: {
        "terraform": tf_runner,
        "opnsense": direct_runner,
        "ansible": ansible_runner,
    }[name]

    provider = MagicMock()
    provider.generate_terraform = MagicMock()
    provider.generate_opnsense = MagicMock()
    provider.generate_ansible = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    def load_resources(env: str) -> Any:
        res = [_resource("vm1")]
        return res, {"proxmox": res}

    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    provider.generate_terraform.assert_called_once()
    provider.generate_opnsense.assert_called_once()
    # Ansible is not an IaC runner: it neither generates nor plans.
    provider.generate_ansible.assert_not_called()
    ansible_runner.plan.assert_not_called()
    # IaC runners plan in priority order.
    assert calls == ["terraform", "opnsense"]
    assert tf_runner.plan.call_args_list[0][0][0] == provider


def _plan_with_runner(
    console: Console, *, dry_run: bool, plan_error: Exception | None = None
) -> tuple[MagicMock, MagicMock]:
    """Run a one-provider plan and return ``(runner, state_manager)``."""
    from types import SimpleNamespace

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 2
    state_manager.get_managed_resources.return_value = [
        SimpleNamespace(resource_type="unbound.forwards", name="f1", config={"server": "x"})
    ]
    runner = MagicMock()
    runner.priority = 0
    runner.plan = MagicMock(return_value={"success": True}, side_effect=plan_error)
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = runner
    provider = MagicMock()
    provider.generate_terraform = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    def load_resources(env: str) -> Any:
        res = [_resource("vm1")]
        return res, {"proxmox": res}

    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        MagicMock(),
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )
    orchestrator.plan(env_name="dev", dry_run=dry_run, resource_filter=None, enforce_policies=False)
    return runner, state_manager


def test_plan_orchestrator_passes_managed_resources_to_runner(console: Console) -> None:
    """``runner.plan`` receives the managed rows from the state database (#1256)."""
    runner, state_manager = _plan_with_runner(console, dry_run=False)

    state_manager.get_managed_resources.assert_called_once_with("dev", "proxmox")
    managed = runner.plan.call_args.kwargs["managed_resources"]
    assert [r.name for r in managed["unbound.forwards"]] == ["f1"]


def test_plan_orchestrator_requests_orphan_report(console: Console) -> None:
    """``runner.plan`` is asked to report orphaned state, with the env name (#1459)."""
    runner, _ = _plan_with_runner(console, dry_run=False)

    kwargs = runner.plan.call_args.kwargs
    assert kwargs["report_orphans"] is True
    assert kwargs["env_name"] == "dev"


def test_plan_orchestrator_orphan_conflict_prints_no_traceback() -> None:
    """An orphan conflict is re-raised without a traceback dump (#1459)."""
    import io

    from infrafoundry.core.exceptions import OrphanedResourceConflictError

    buffer = io.StringIO()
    with pytest.raises(OrphanedResourceConflictError):
        _plan_with_runner(
            Console(file=buffer),
            dry_run=False,
            plan_error=OrphanedResourceConflictError("vm id 105 held by an orphan"),
        )
    assert "Traceback" not in buffer.getvalue()


def test_plan_orchestrator_empty_terraform_state_prints_no_traceback() -> None:
    """An empty Terraform state is re-raised without a traceback dump (#2028)."""
    import io

    from infrafoundry.core.exceptions import EmptyTerraformStateError

    buffer = io.StringIO()
    with pytest.raises(EmptyTerraformStateError):
        _plan_with_runner(
            Console(file=buffer),
            dry_run=False,
            plan_error=EmptyTerraformStateError("terraform state is empty"),
        )
    assert "Traceback" not in buffer.getvalue()


def test_plan_orchestrator_dry_run_queries_managed_set_once(console: Console) -> None:
    """A dry run never reaches the runner but queries the managed set once.

    The query decides which resources are recorded as planned; already-managed
    ones are skipped (#1417, #1256).
    """
    runner, state_manager = _plan_with_runner(console, dry_run=True)

    runner.plan.assert_not_called()
    state_manager.get_managed_resources.assert_called_once_with("dev", "proxmox")


def test_apply_orchestrator_uses_parallel_when_multiple_providers(console: Console) -> None:
    """Apply chooses parallel path when requested and multiple providers exist."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 3
    event_manager = MagicMock()

    def load_resources(env: str) -> Any:
        res_a = [_resource("vm1", provider="proxmox")]
        res_b = [_resource("fw1", provider="opnsense", type_="firewall_rule")]
        return res_a + res_b, {"proxmox": res_a, "opnsense": res_b}

    apply_serial = MagicMock()
    apply_parallel = MagicMock(return_value={"parallel": True})

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        load_resources,
        apply_serial=apply_serial,
        apply_parallel=apply_parallel,
        get_current_user=lambda: "tester",
    )

    result = orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=True,
        max_workers=4,
    )

    apply_parallel.assert_called_once()
    apply_serial.assert_not_called()
    state_manager.update_deployment_status.assert_called_with(3, DeploymentStatus.COMPLETED)
    assert result == {"parallel": True}


def test_destroy_orchestrator_requires_confirmation(console: Console) -> None:
    """Destroy requires confirmation when auto_approve is False."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 4
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: ([], {"proxmox": []}),
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", [], 0)
        ],
        get_current_user=lambda: "tester",
    )

    result = orchestrator.destroy(
        env_name="dev",
        resource_filter=None,
        auto_approve=False,
        confirm_callback=lambda: False,
    )

    assert result["success"] is False
    state_manager.update_deployment_status.assert_called_with(
        4, DeploymentStatus.FAILED, "User aborted"
    )


def _enforcing_destroy(
    console: Console, check: MagicMock, *, has_policies: bool = True
) -> tuple[DestroyOrchestrator, MagicMock, MagicMock]:
    """A destroy of ``vm1`` (proxmox) and ``vm2`` (aws) with a policy check wired in."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 4
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    by_provider = {
        "proxmox": [_resource("vm1", provider="proxmox")],
        "aws": [_resource("vm2", provider="aws")],
    }
    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: {"proxmox": MagicMock(), "aws": MagicMock()},
        load_resources=lambda env: ([r for rs in by_provider.values() for r in rs], by_provider),
        iter_provider_batches=lambda *args: [],
        get_current_user=lambda: "tester",
        has_policies=lambda: has_policies,
        check_policies=check,
    )
    return orchestrator, state_manager, event_manager


def test_destroy_enforce_policies_blocks_before_anything_changes(console: Console) -> None:
    """An error-level violation stops the destroy before events, prompt and deletion (#2041)."""
    check = MagicMock(side_effect=Exception("Policy check failed with 1 error(s)."))
    orchestrator, state_manager, event_manager = _enforcing_destroy(console, check)
    confirm = MagicMock(return_value=True)

    with pytest.raises(Exception, match="Policy check failed"):
        orchestrator.destroy(
            "dev", None, auto_approve=False, confirm_callback=confirm, enforce_policies=True
        )

    check.assert_called_once()
    assert check.call_args.args[0] == "dev"
    assert check.call_args.args[2] is True
    emitted = [c.args[0] for c in event_manager.emit_event.call_args_list]
    assert EventType.BEFORE_DESTROY not in emitted
    assert EventType.DESTROY_FAILED in emitted
    confirm.assert_not_called()
    assert state_manager.update_deployment_status.call_args.args[1] == DeploymentStatus.FAILED


def test_destroy_enforce_policies_checks_only_the_resources_in_scope(console: Console) -> None:
    check = MagicMock()
    orchestrator, _, _ = _enforcing_destroy(console, check)

    orchestrator.destroy("dev", ["vm1"], auto_approve=True, enforce_policies=True)

    assert [r.name for r in check.call_args.args[1]] == ["vm1"]

    check.reset_mock()
    orchestrator.destroy(
        "dev", None, auto_approve=True, provider_filter=["aws"], enforce_policies=True
    )

    assert [r.name for r in check.call_args.args[1]] == ["vm2"]


def test_destroy_without_enforce_policies_does_not_check(console: Console) -> None:
    check = MagicMock()
    orchestrator, _, _ = _enforcing_destroy(console, check)

    orchestrator.destroy("dev", None, auto_approve=True)

    check.assert_not_called()


def test_destroy_enforce_policies_checks_even_when_no_policy_is_loaded(console: Console) -> None:
    """The checker decides: it must see load errors and warn about an empty directory (#2041)."""
    check = MagicMock()
    orchestrator, _, _ = _enforcing_destroy(console, check, has_policies=False)

    orchestrator.destroy("dev", None, auto_approve=True, enforce_policies=True)

    check.assert_called_once()


def test_destroy_enforce_policies_without_a_wired_check_raises(console: Console) -> None:
    orchestrator, _, event_manager = _enforcing_destroy(console, MagicMock())
    orchestrator._check_policies = None
    orchestrator._has_policies = None

    with pytest.raises(PolicyError, match="no policy check"):
        orchestrator.destroy("dev", None, auto_approve=True, enforce_policies=True)

    emitted = [c.args[0] for c in event_manager.emit_event.call_args_list]
    assert EventType.BEFORE_DESTROY not in emitted


def _planning(console: Console, check: MagicMock, has: bool) -> PlanOrchestrator:
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    res = [_resource("vm1")]
    return PlanOrchestrator(
        console,
        MagicMock(**{"create_deployment.return_value": 1}),
        MagicMock(),
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: (res, {"proxmox": res}),
        iter_provider_batches=lambda by, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", by["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: has,
        check_policies=check,
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )


def test_plan_enforce_policies_runs_the_check_even_when_no_policy_is_loaded(
    console: Console,
) -> None:
    check = MagicMock()

    _planning(console, check, has=False).plan("dev", True, None, True)

    check.assert_called_once()
    assert check.call_args.args[2] is True


def test_plan_without_enforce_skips_the_check_when_no_policy_is_loaded(console: Console) -> None:
    check = MagicMock()

    _planning(console, check, has=False).plan("dev", True, None, False)

    check.assert_not_called()


def test_plan_enforce_policies_stops_on_a_policy_load_failure(console: Console) -> None:
    check = MagicMock(side_effect=PolicyError("Cannot enforce policies: 1 policy file(s)"))

    with pytest.raises(PolicyError, match="Cannot enforce"):
        _planning(console, check, has=False).plan("dev", True, None, True)


def test_validation_orchestrator_warns_on_missing_provider(console: Console) -> None:
    """Validation skips missing providers without crashing."""
    config_manager = MagicMock()
    config_manager.load_environment.return_value = SimpleNamespace(
        model_dump=lambda: {"name": "dev"}
    )
    env_resources = [_resource("vm1", provider="proxmox")]
    validation = ValidationOrchestrator(
        config_manager,
        console,
        get_providers=lambda: {},  # Missing provider
        load_resources=lambda env: (env_resources, {"proxmox": env_resources}),
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", env_resources, 1)
        ],
    )

    results = validation.validate("dev", resource_filter=None, verbose=False)
    assert results == {}


def _validate_with(
    provider: Any, console: Console, resource_filter: list[str] | None
) -> list[ResourceConfig]:
    """Run ValidationOrchestrator.validate for one opnsense provider; return its resources."""
    config_manager = MagicMock()
    config_manager.load_environment.return_value = SimpleNamespace(
        model_dump=lambda: {"name": "dev"}
    )
    env_resources = [
        _resource("res-dhcp", provider="opnsense"),
        _resource("lan", provider="opnsense"),
    ]
    by_provider = {"opnsense": env_resources}

    def batches(rbp: Any, filt: list[str] | None, reverse: bool, env: Any) -> Any:
        selected = [r for r in rbp["opnsense"] if not filt or r.name in filt]
        return [ProviderResourceBatch("opnsense", selected, 1)]

    validation = ValidationOrchestrator(
        config_manager,
        console,
        get_providers=lambda: {"opnsense": provider},
        load_resources=lambda env: (env_resources, by_provider),
        iter_provider_batches=batches,
    )
    validation.validate("dev", resource_filter=resource_filter, verbose=False)
    return env_resources


class _InContextProvider:
    """Defines the protocol method on the class, as ``isinstance`` requires."""

    def __init__(self) -> None:
        self.validate_connectivity = MagicMock()
        self.validate_references = MagicMock()
        self.in_context = MagicMock()

    def validate_references_in_context(self, *args: Any) -> None:
        self.in_context(*args)


def test_filtered_validation_resolves_references_against_all_resources(console: Console) -> None:
    """A provider that supports it checks the filter but resolves against everything (#1133)."""
    provider = _InContextProvider()

    env_resources = _validate_with(provider, console, ["res-dhcp"])

    provider.validate_references.assert_not_called()
    args = provider.in_context.call_args.args
    assert [r.name for r in args[0]] == ["res-dhcp"]
    assert args[1] == env_resources


def test_filtered_validation_falls_back_for_other_providers(console: Console) -> None:
    """Providers without validate_references_in_context get the filtered list, as before."""
    provider = MagicMock(spec=["validate_connectivity", "validate_references"])

    _validate_with(provider, console, ["res-dhcp"])

    assert [r.name for r in provider.validate_references.call_args.args[0]] == ["res-dhcp"]


def test_unfiltered_validation_uses_validate_references(console: Console) -> None:
    """Without a filter every resource is in scope, so the plain hook is enough."""
    provider = _InContextProvider()

    env_resources = _validate_with(provider, console, None)

    provider.in_context.assert_not_called()
    assert provider.validate_references.call_args.args[0] == env_resources


class _ScopedConnectivityProvider:
    """Defines the protocol method on the class, as ``isinstance`` requires."""

    def __init__(self, fail: bool = False) -> None:
        self.validate_connectivity = MagicMock()
        self.validate_references = MagicMock()
        self.scoped = MagicMock(side_effect=RuntimeError("boom") if fail else None)

    def validate_connectivity_for_resources(self, *args: Any) -> None:
        self.scoped(*args)


def test_connectivity_is_scoped_to_the_resources_when_the_provider_supports_it(
    console: Console,
) -> None:
    provider = _ScopedConnectivityProvider()

    env_resources = _validate_with(provider, console, None)

    provider.validate_connectivity.assert_not_called()
    assert provider.scoped.call_args.args[0] == env_resources


def test_filtered_connectivity_is_scoped_to_all_the_provider_resources(console: Console) -> None:
    provider = _ScopedConnectivityProvider()

    env_resources = _validate_with(provider, console, ["res-dhcp"])

    assert provider.scoped.call_args.args[0] == env_resources


def test_connectivity_falls_back_for_providers_without_the_scoped_hook(console: Console) -> None:
    provider = MagicMock(spec=["validate_connectivity", "validate_references"])

    _validate_with(provider, console, None)

    provider.validate_connectivity.assert_called_once()


def test_a_scoped_connectivity_failure_is_caught_and_references_still_run(
    console: Console,
) -> None:
    provider = _ScopedConnectivityProvider(fail=True)

    _validate_with(provider, console, None)

    provider.validate_references.assert_called_once()


def _validate_two_providers(
    console: Console, provider_filter: list[str] | None
) -> tuple[MagicMock, MagicMock, dict[str, Any]]:
    """Run validate over opnsense + proxmox; return both providers and the results."""
    config_manager = MagicMock()
    config_manager.load_environment.return_value = SimpleNamespace(
        model_dump=lambda: {"name": "dev"}
    )
    opn = [_resource("lan", provider="opnsense")]
    pve = [_resource("vm1", provider="proxmox")]
    by_provider = {"opnsense": opn, "proxmox": pve}
    providers = {
        "opnsense": MagicMock(spec=["validate_connectivity", "validate_references"]),
        "proxmox": MagicMock(spec=["validate_connectivity", "validate_references"]),
    }

    def batches(rbp: Any, filt: list[str] | None, reverse: bool, env: Any) -> Any:
        return [ProviderResourceBatch(name, res, len(res)) for name, res in rbp.items()]

    validation = ValidationOrchestrator(
        config_manager,
        console,
        get_providers=lambda: cast(Any, providers),
        load_resources=lambda env: (opn + pve, by_provider),
        iter_provider_batches=batches,
    )
    results = validation.validate(
        "dev", resource_filter=None, verbose=False, provider_filter=provider_filter
    )
    return providers["opnsense"], providers["proxmox"], results


def test_provider_filter_validates_only_selected_providers(console: Console) -> None:
    """Only the selected provider is connectivity-checked (#1176)."""
    opn, pve, results = _validate_two_providers(console, ["opnsense"])

    opn.validate_connectivity.assert_called_once()
    pve.validate_connectivity.assert_not_called()
    assert list(results) == ["opnsense"]


def test_provider_filter_unknown_raises_before_any_check(console: Console) -> None:
    """An unknown provider name fails before any connectivity call (#1176)."""
    with pytest.raises(ProviderFilterError) as excinfo:
        _validate_two_providers(console, ["nosuch"])

    assert excinfo.value.requested == ["nosuch"]
    assert excinfo.value.available == ["opnsense", "proxmox"]


def test_no_provider_filter_validates_every_provider(console: Console) -> None:
    """Without a provider filter every provider is checked, as before."""
    opn, pve, results = _validate_two_providers(console, None)

    opn.validate_connectivity.assert_called_once()
    pve.validate_connectivity.assert_called_once()
    assert set(results) == {"opnsense", "proxmox"}


def test_status_orchestrator_marks_unregistered_provider(console: Console) -> None:
    """Status shows not registered when provider missing."""
    rows: list[tuple[str, str, str]] = []

    class FakeTable:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def add_column(self, *args: Any, **kwargs: Any) -> None:
            pass

        def add_row(self, provider: str, resources: str, status: str) -> None:
            rows.append((provider, resources, status))

    console_stub = MagicMock()
    config_manager = MagicMock()
    config_manager.get_all_resources_all_providers.return_value = [
        _resource("vm1", provider="proxmox")
    ]

    with patch("infrafoundry.core.orchestrator_workflows.Table", FakeTable):
        status = StatusOrchestrator(console_stub, config_manager, get_providers=lambda: {})
        status.show("dev")

    assert rows
    assert "Not registered" in rows[0][2]


def test_plan_emits_runner_starting_and_completed(console: Console) -> None:
    """Runner events are emitted around each runner.plan() call."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 10
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.plan = MagicMock(return_value={"success": True})

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = tf_runner

    provider = MagicMock()
    provider.generate_terraform = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    def load_resources(env: str) -> Any:
        res = [_resource("vm1")]
        return res, {"proxmox": res}

    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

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
    assert starting_calls[0][0][2] == {
        "provider": "proxmox",
        "runner": "terraform",
        "phase": "plan",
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
        "phase": "plan",
        "success": True,
    }


# ---------------------------------------------------------------------------
# Plan output surfacing — issue #771
# ---------------------------------------------------------------------------


def _build_plan_orchestrator_with_runner(
    *,
    runner: MagicMock,
    runner_output: str,
    expose_extractor: bool = True,
    extractor_return: str = "21 to add, 0 to change, 0 to destroy",
) -> Any:
    """Build a PlanOrchestrator wired to *runner* and a captured-output dict.

    The runner is registered under the name ``terraform`` and the provider
    exposes ``generate_terraform`` so the IaC iteration enters the plan
    branch. ``runner.plan`` returns ``{"success": True, "output": ...}``
    matching the real terraform runner's plan return shape.
    """
    runner.priority = 0
    runner.is_iac_runner = True
    runner.plan = MagicMock(return_value={"success": True, "output": runner_output})

    if expose_extractor:
        runner.extract_plan_summary = MagicMock(return_value=extractor_return)
    else:
        # spec the mock so getattr(runner, "extract_plan_summary", None) is None
        del runner.extract_plan_summary

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = runner

    provider = MagicMock()
    provider.generate_terraform = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 1234
    event_manager = MagicMock()
    console_mock = MagicMock(spec=Console)

    def load_resources(env: str) -> Any:
        res = [_resource("vm1")]
        return res, {"proxmox": res}

    orchestrator = PlanOrchestrator(
        console_mock,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )
    return orchestrator, console_mock, runner


def _print_strings(console_mock: MagicMock) -> list[str]:
    """Collect the leading positional argument of each console.print call as a string."""
    out: list[str] = []
    for call in console_mock.print.call_args_list:
        if call.args:
            out.append(str(call.args[0]))
    return out


def test_plan_prints_per_provider_summary_line_by_default(console: Console) -> None:
    """Default-on summary: one ``terraform: <summary>`` line per provider."""
    runner = MagicMock()
    output = (
        "Terraform will perform the following actions:\n"
        "Plan: 21 to add, 0 to change, 0 to destroy.\n"
    )
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=runner, runner_output=output
    )

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    prints = _print_strings(console_mock)
    summary_lines = [p for p in prints if "terraform: 21 to add" in p]
    assert len(summary_lines) == 1
    assert "[dim]" in summary_lines[0]


def test_plan_does_not_print_full_output_by_default(console: Console) -> None:
    """Default-off verbose: the full captured output is NOT printed when verbose=False."""
    runner = MagicMock()
    diff_body = (
        "Terraform will perform the following actions:\n"
        "  # proxmox_virtual_environment_vm.web will be created\n"
        "Plan: 1 to add, 0 to change, 0 to destroy.\n"
    )
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=runner, runner_output=diff_body, extractor_return="1 to add"
    )

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    prints = _print_strings(console_mock)
    # The diff body line is unique enough that we can grep for it directly.
    assert not any("# proxmox_virtual_environment_vm.web will be created" in p for p in prints)


def test_plan_prints_full_output_when_verbose(console: Console) -> None:
    """When ``verbose=True``, the full captured runner output is printed verbatim."""
    runner = MagicMock()
    diff_body = (
        "Terraform will perform the following actions:\n"
        "  # proxmox_virtual_environment_vm.web will be created\n"
        "Plan: 1 to add, 0 to change, 0 to destroy.\n"
    )
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=runner, runner_output=diff_body, extractor_return="1 to add"
    )

    orchestrator.plan(
        env_name="dev",
        dry_run=False,
        resource_filter=None,
        enforce_policies=False,
        verbose=True,
    )

    # When verbose=True we still get the summary line, AND the full output.
    full_output_calls = [
        call
        for call in console_mock.print.call_args_list
        if call.args and call.args[0] == diff_body
    ]
    assert len(full_output_calls) == 1
    # The verbose body is printed with markup/highlight off so terraform's own
    # bracketed diff text survives without being reinterpreted by Rich.
    kwargs = full_output_calls[0].kwargs
    assert kwargs.get("markup") is False
    assert kwargs.get("highlight") is False


def test_plan_summary_handles_no_changes_output(console: Console) -> None:
    """Output containing ``No changes`` produces a ``terraform: No changes`` line."""
    runner = MagicMock()
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=runner,
        runner_output="No changes. Your infrastructure matches the configuration.\n",
        extractor_return="No changes",
    )

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    prints = _print_strings(console_mock)
    assert any("terraform: No changes" in p for p in prints)


def test_plan_summary_reports_skipped_plan(console: Console) -> None:
    """A plan the filter skipped prints a skip line, not "Unable to parse" (#1125)."""
    runner = MagicMock()
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=runner, runner_output="", extractor_return="Unable to parse plan output"
    )
    runner.plan.return_value = {"success": True, "skipped": True, "output": ""}

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    prints = _print_strings(console_mock)
    assert any(f"terraform: {SKIPPED_PLAN_SUMMARY}" in p for p in prints)
    assert not any("Unable to parse" in p for p in prints)
    runner.extract_plan_summary.assert_not_called()


def test_plan_skips_summary_for_runner_without_extract_plan_summary(console: Console) -> None:
    """A runner without ``extract_plan_summary`` (e.g. ansible) prints no summary line."""
    # spec the mock so ``getattr(runner, "extract_plan_summary", None)`` is None
    runner = MagicMock(spec=["priority", "is_iac_runner", "plan"])
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=runner, runner_output="output", expose_extractor=False
    )
    # The provider must expose ``generate_terraform`` regardless of the runner
    # name. Re-point the runner registry so the iteration finds this runner.
    # _build_plan_orchestrator_with_runner already registers it under "terraform".

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    prints = _print_strings(console_mock)
    # No call should mention a "<tool_name>: <summary>" pattern that the helper would emit.
    # The orchestrator emits other "Running terraform plan..." lines; only the
    # summary is suppressed.
    assert not any("terraform: " in p and "Running" not in p for p in prints)


def test_destroy_emits_runner_starting_and_completed(console: Console) -> None:
    """Runner events are emitted around each runner.destroy() call."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 20
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.destroy = MagicMock(return_value={"success": True})
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    runners: dict[str, BaseRunner] = {"terraform": tf_runner}

    provider = MagicMock()
    providers: dict[str, ProviderBase] = {"proxmox": provider}

    def load_resources(env: str) -> Any:
        res = [_resource("vm1")]
        return res, {"proxmox": res}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    # Inject runners directly for the destroy loop
    orchestrator.runners = runners

    orchestrator.destroy(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        confirm_callback=lambda: True,
    )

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
    assert starting_calls[0][0][2] == {
        "provider": "proxmox",
        "runner": "terraform",
        "phase": "destroy",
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
        "phase": "destroy",
        "success": True,
    }


def test_destroy_orchestrator_regenerates_configs_before_destroy(console: Console) -> None:
    """Destroy regenerates provider IaC configs before invoking runner.destroy."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 30
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True})
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    # Shared parent mock so we can assert call ordering across generate + destroy
    parent = MagicMock()
    provider = MagicMock()
    provider.generate_terraform = parent.generate_terraform
    parent.attach_mock(tf_runner.destroy, "tf_destroy")
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})

    resources = [_resource("vm1"), _resource("vm2"), _resource("vm3")]

    def load_resources(env: str) -> Any:
        return resources, {"proxmox": resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 3)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})

    orchestrator.destroy(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        confirm_callback=lambda: True,
    )

    provider.generate_terraform.assert_called_once_with(resources)
    tf_runner.destroy.assert_called_once()

    # Verify ordering: generate_terraform happened before tf_destroy
    call_names = [c[0] for c in parent.mock_calls]
    gen_idx = call_names.index("generate_terraform")
    destroy_idx = call_names.index("tf_destroy")
    assert gen_idx < destroy_idx


def test_destroy_orchestrator_regenerates_with_all_resources_when_filtered(
    console: Console,
) -> None:
    """Filtered destroy still regenerates all provider resources (not just the filtered subset)."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 31
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True})
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    provider = MagicMock()
    provider.generate_terraform = MagicMock()
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})

    all_resources = [_resource("vm1"), _resource("vm2"), _resource("vm3")]
    filtered_resources = [_resource("vm1")]

    def load_resources(env: str) -> Any:
        return all_resources, {"proxmox": all_resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        # iter_provider_batches returns the FILTERED subset, mirroring production
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", filtered_resources, 3)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})

    orchestrator.destroy(
        env_name="dev",
        resource_filter=["vm1"],
        auto_approve=True,
        confirm_callback=lambda: True,
    )

    # Generate was called with ALL 3 resources, not just the filtered subset
    provider.generate_terraform.assert_called_once_with(all_resources)


def test_destroy_orchestrator_skips_generate_when_provider_lacks_method(console: Console) -> None:
    """Destroy proceeds without error when provider has no generate_terraform method."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 32
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True})
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    # Provider deliberately lacks generate_terraform
    provider = MagicMock(spec=["set_environment", "ensure_directories", "terraform_parallelism"])
    provider.terraform_parallelism = None
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})

    resources = [_resource("vm1")]

    def load_resources(env: str) -> Any:
        return resources, {"proxmox": resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})

    # Should not raise AttributeError
    orchestrator.destroy(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        confirm_callback=lambda: True,
    )

    tf_runner.destroy.assert_called_once()
    assert not hasattr(provider, "generate_terraform")


def test_destroy_orchestrator_raises_on_runner_failure(console: Console) -> None:
    """When runner returns success=False, destroy raises TerraformError and fires RUNNER_FAILED."""
    from infrafoundry.core.exceptions import TerraformError

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 40
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(
        return_value={
            "success": False,
            "exit_code": 1,
            "stderr": "Error: Instance cannot be destroyed",
            "error": "Instance cannot be destroyed",
        }
    )
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    provider = MagicMock()
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})

    resources = [_resource("vm1")]

    def load_resources(env: str) -> Any:
        return resources, {"proxmox": resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})

    with pytest.raises(TerraformError) as excinfo:
        orchestrator.destroy(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            confirm_callback=lambda: True,
        )

    assert "Instance cannot be destroyed" in str(excinfo.value)
    assert excinfo.value.exit_code == 1

    failed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_FAILED
    ]
    completed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_COMPLETED
    ]
    assert len(failed_calls) == 1
    assert len(completed_calls) == 0

    # Deployment marked FAILED
    status_calls = state_manager.update_deployment_status.call_args_list
    assert any(call[0][1] == DeploymentStatus.FAILED for call in status_calls)


def test_destroy_non_terraform_runner_failure_is_deployment_error(console: Console) -> None:
    """A failing non-Terraform runner raises DeploymentError (not TerraformError)."""
    from infrafoundry.core.exceptions import DeploymentError, TerraformError

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 40
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(
        return_value={
            "success": False,
            "exit_code": 1,
            "stderr": "Error: Instance cannot be destroyed",
            "error": "Instance cannot be destroyed",
        }
    )
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["opnsense_direct"]

    provider = MagicMock()
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})

    resources = [_resource("vm1")]

    def load_resources(env: str) -> Any:
        return resources, {"proxmox": resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"opnsense_direct": tf_runner})

    with pytest.raises(DeploymentError) as excinfo:
        orchestrator.destroy(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            confirm_callback=lambda: True,
        )

    assert "Instance cannot be destroyed" in str(excinfo.value)
    assert not isinstance(excinfo.value, TerraformError)
    assert "opnsense_direct destroy failed" in str(excinfo.value)
    assert excinfo.value.context["exit_code"] == 1

    failed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_FAILED
    ]
    completed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_COMPLETED
    ]
    assert len(failed_calls) == 1
    assert len(completed_calls) == 0

    # Deployment marked FAILED
    status_calls = state_manager.update_deployment_status.call_args_list
    assert any(call[0][1] == DeploymentStatus.FAILED for call in status_calls)


def test_destroy_orchestrator_raises_when_resource_remains_in_state(console: Console) -> None:
    """Defense-in-depth: success=True but state still has the resource -> TerraformError."""
    from infrafoundry.core.exceptions import TerraformError

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 41
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True, "exit_code": 0})
    tf_runner.verify_destroyed = MagicMock(return_value=["vm1"])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    provider = MagicMock()
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})

    resources = [_resource("vm1")]

    def load_resources(env: str) -> Any:
        return resources, {"proxmox": resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})

    with pytest.raises(TerraformError) as excinfo:
        orchestrator.destroy(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            confirm_callback=lambda: True,
        )

    assert "vm1" in str(excinfo.value)
    tf_runner.verify_destroyed.assert_called_once_with(provider, ["vm1"])


def test_destroy_orchestrator_skips_verify_when_runner_lacks_method(console: Console) -> None:
    """A runner without verify_destroyed (e.g. Ansible) proceeds without AttributeError."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 42
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    # spec the mock so hasattr(runner, "verify_destroyed") is False
    tf_runner = MagicMock(
        spec=[
            "priority",
            "is_iac_runner",
            "destroy",
        ]
    )
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True, "exit_code": 0})

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    provider = MagicMock()
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})

    resources = [_resource("vm1")]

    def load_resources(env: str) -> Any:
        return resources, {"proxmox": resources}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})

    # Should not raise
    orchestrator.destroy(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        confirm_callback=lambda: True,
    )

    tf_runner.destroy.assert_called_once()
    assert not hasattr(tf_runner, "verify_destroyed")


def test_destroy_orchestrator_aggregates_failures_across_providers(console: Console) -> None:
    """With two providers, the second's failure surfaces while the first completes."""
    from infrafoundry.core.exceptions import TerraformError

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 43
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()

    # Single runner instance; returns success for provider-a then failure for provider-b.
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(
        side_effect=[
            {"success": True, "exit_code": 0},
            {
                "success": False,
                "exit_code": 1,
                "stderr": "nope",
                "error": "prevent_destroy",
            },
        ]
    )
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    provider_a = MagicMock()
    provider_b = MagicMock()
    providers = cast("dict[str, ProviderBase]", {"prov_a": provider_a, "prov_b": provider_b})

    res_a = [_resource("vm_a", provider="prov_a")]
    res_b = [_resource("vm_b", provider="prov_b")]

    def load_resources(env: str) -> Any:
        return res_a + res_b, {"prov_a": res_a, "prov_b": res_b}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("prov_a", rbp["prov_a"], 1),
            ProviderResourceBatch("prov_b", rbp["prov_b"], 1),
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})

    with pytest.raises(TerraformError):
        orchestrator.destroy(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            confirm_callback=lambda: True,
        )

    completed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_COMPLETED
    ]
    failed_calls = [
        call
        for call in event_manager.emit_event.call_args_list
        if call[0][0] == EventType.RUNNER_FAILED
    ]
    assert len(completed_calls) == 1
    assert len(failed_calls) == 1
    assert completed_calls[0][1]["provider"] == "prov_a"
    assert failed_calls[0][1]["provider"] == "prov_b"

    status_calls = state_manager.update_deployment_status.call_args_list
    assert any(call[0][1] == DeploymentStatus.FAILED for call in status_calls)


def test_drift_orchestrator_sets_providers() -> None:
    """DriftOrchestrator injects providers before detection."""
    drift_detector = MagicMock()
    drift_detector.detect.return_value = {"drift": False}
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    orchestrator = DriftOrchestrator(drift_detector, get_providers=lambda: providers)
    result = orchestrator.detect("dev")

    assert result == {"drift": False}
    assert drift_detector.providers == providers
    drift_detector.detect.assert_called_once_with("dev")


def test_drift_orchestrator_forwards_provider_filter() -> None:
    """DriftOrchestrator passes ``provider_filter`` through to the detector."""
    drift_detector = MagicMock()
    drift_detector.detect.return_value = {}

    orchestrator = DriftOrchestrator(drift_detector, get_providers=lambda: {})
    orchestrator.detect("dev", provider_filter=["openwrt@office"])

    drift_detector.detect.assert_called_once_with("dev", provider_filter=["openwrt@office"])


def _make_env_config_with_events(events: dict[str, Any] | None = None) -> EnvironmentConfig:
    """Create an EnvironmentConfig with optional events dict."""
    return EnvironmentConfig(
        name="dev",
        events=events or {},
    )


def test_plan_loads_event_config(console: Console) -> None:
    """PlanOrchestrator calls load_config when events are present."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 100
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    events_cfg = {"RUNNER_COMPLETED": [{"type": "script", "name": "post", "script": "s.sh"}]}
    env_config = _make_env_config_with_events(events_cfg)

    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: ([_resource("vm1")], {"proxmox": [_resource("vm1")]}),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
        load_environment=lambda _: env_config,
    )

    orchestrator.plan(env_name="dev", dry_run=True, resource_filter=None, enforce_policies=False)

    event_manager.clear_handlers.assert_called_once()
    event_manager.load_config.assert_called_once_with(events_cfg)


def test_plan_skips_event_config_when_empty(console: Console) -> None:
    """PlanOrchestrator clears handlers but does not call load_config when events is empty."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 101
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    env_config = _make_env_config_with_events({})

    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: ([_resource("vm1")], {"proxmox": [_resource("vm1")]}),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
        load_environment=lambda _: env_config,
    )

    orchestrator.plan(env_name="dev", dry_run=True, resource_filter=None, enforce_policies=False)

    event_manager.clear_handlers.assert_called_once()
    event_manager.load_config.assert_not_called()


def test_apply_loads_event_config(console: Console) -> None:
    """ApplyOrchestrator calls load_config when events are present."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 102
    event_manager = MagicMock()

    events_cfg = {"RUNNER_COMPLETED": [{"type": "script", "name": "post", "script": "s.sh"}]}
    env_config = _make_env_config_with_events(events_cfg)

    apply_serial = MagicMock(return_value={"proxmox": {"success": True}})

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: ([_resource("vm1")], {"proxmox": [_resource("vm1")]}),
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
        load_environment=lambda _: env_config,
    )

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
    )

    event_manager.clear_handlers.assert_called_once()
    event_manager.load_config.assert_called_once_with(events_cfg)


def test_destroy_loads_event_config(console: Console) -> None:
    """DestroyOrchestrator calls load_config when events are present."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 103
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    events_cfg = {"RUNNER_COMPLETED": [{"type": "script", "name": "post", "script": "s.sh"}]}
    env_config = _make_env_config_with_events(events_cfg)

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: ([], {"proxmox": []}),
        iter_provider_batches=lambda rbp, filt, rev, env: [ProviderResourceBatch("proxmox", [], 0)],
        get_current_user=lambda: "tester",
        load_environment=lambda _: env_config,
    )

    orchestrator.destroy(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        confirm_callback=lambda: True,
    )

    event_manager.clear_handlers.assert_called_once()
    event_manager.load_config.assert_called_once_with(events_cfg)


def test_environment_config_parses_events() -> None:
    """EnvironmentConfig accepts events dict from settings data."""
    config = EnvironmentConfig(
        name="test",
        events={
            "RUNNER_COMPLETED": [
                {"type": "script", "name": "ontap-setup", "script": "scripts/post.sh"}
            ]
        },
    )
    assert "RUNNER_COMPLETED" in config.events
    assert config.events["RUNNER_COMPLETED"][0]["type"] == "script"


def test_environment_config_default_empty_events() -> None:
    """EnvironmentConfig defaults to empty dict for events."""
    config = EnvironmentConfig(name="test")
    assert config.events == {}


# ---------------------------------------------------------------------------
# Warnings collector integration (#661)
# ---------------------------------------------------------------------------


def _apply_orchestrator_with_hooks(
    load_resources_hook: Any,
    apply_serial_hook: Any = None,
) -> Any:
    """Build an ApplyOrchestrator whose load_resources callback runs a hook.

    This lets individual tests inject assertions / side-effects at the
    point where INFRAFOUNDRY_WARNINGS_FILE is already set but apply has
    not yet returned.
    """
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 42
    event_manager = MagicMock()
    console = MagicMock()

    default_resources = ([_resource("vm1")], {"proxmox": [_resource("vm1")]})

    def load_resources(env: str) -> Any:
        load_resources_hook(env)
        return default_resources

    apply_serial = apply_serial_hook or MagicMock(return_value={"proxmox": {"success": True}})

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        load_resources,
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
    )
    return orchestrator, console, state_manager


def test_apply_renders_warnings_panel_when_warnings_present() -> None:
    """A warning written mid-apply causes a Panel to be printed at the end."""
    from rich.panel import Panel

    from infrafoundry.core.warnings import ENV_VAR

    def hook(_env: str) -> None:
        # Simulate a handler emitting a warning into the file the
        # orchestrator just set up.
        path = Path(os.environ[ENV_VAR])
        with path.open("a", encoding="utf-8") as fh:
            fh.write('{"source": "event:test", "message": "kubeconfig oddity"}\n')

    orchestrator, console, _ = _apply_orchestrator_with_hooks(hook)

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
    )

    # At least one console.print call must be a Panel whose title marks it
    # as the warnings summary.
    panel_calls = [
        c for c in console.print.call_args_list if c.args and isinstance(c.args[0], Panel)
    ]
    assert len(panel_calls) == 1
    panel = panel_calls[0].args[0]
    assert "Warnings" in str(panel.title)
    assert "1" in str(panel.title)
    assert "kubeconfig oddity" in panel.renderable.plain
    assert "event:test" in panel.renderable.plain


def test_apply_no_panel_when_no_warnings() -> None:
    """No warnings → no Panel is printed."""
    from rich.panel import Panel

    orchestrator, console, _ = _apply_orchestrator_with_hooks(lambda _env: None)

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
    )

    panel_calls = [
        c for c in console.print.call_args_list if c.args and isinstance(c.args[0], Panel)
    ]
    assert panel_calls == []


def test_apply_renders_warnings_panel_on_failure_path() -> None:
    """Warnings emitted before a failure still get summarized."""
    from rich.panel import Panel

    from infrafoundry.core.warnings import ENV_VAR

    class _BoomError(RuntimeError):
        pass

    def hook(_env: str) -> None:
        path = Path(os.environ[ENV_VAR])
        with path.open("a", encoding="utf-8") as fh:
            fh.write('{"source": "event:pre-fail", "message": "half-applied"}\n')
        raise _BoomError("synthetic failure")

    orchestrator, console, state_manager = _apply_orchestrator_with_hooks(hook)

    with pytest.raises(_BoomError):
        orchestrator.apply(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            parallel=False,
            max_workers=1,
        )

    panel_calls = [
        c for c in console.print.call_args_list if c.args and isinstance(c.args[0], Panel)
    ]
    assert len(panel_calls) == 1
    panel = panel_calls[0].args[0]
    assert "half-applied" in panel.renderable.plain
    # And the deployment was marked failed before the re-raise.
    state_manager.update_deployment_status.assert_any_call(
        42, DeploymentStatus.FAILED, "synthetic failure"
    )


def test_apply_sets_and_restores_warnings_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    """INFRAFOUNDRY_WARNINGS_FILE is set during apply and restored after."""
    from infrafoundry.core.warnings import ENV_VAR

    monkeypatch.delenv(ENV_VAR, raising=False)

    captured: dict[str, str | None] = {}

    def hook(_env: str) -> None:
        captured["mid_apply"] = os.environ.get(ENV_VAR)

    orchestrator, _, _ = _apply_orchestrator_with_hooks(hook)

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
    )

    # Mid-apply, the env var must be set and point at an existing path.
    assert captured["mid_apply"] is not None
    assert "infrafoundry-warnings-42-" in captured["mid_apply"]
    # After apply returns, the env var was restored (not previously set).
    assert ENV_VAR not in os.environ


def test_apply_restores_prior_warnings_env_var(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A prior value of INFRAFOUNDRY_WARNINGS_FILE is restored after apply."""
    from infrafoundry.core.warnings import ENV_VAR

    prior = tmp_path / "outer.jsonl"
    monkeypatch.setenv(ENV_VAR, str(prior))

    captured: dict[str, str | None] = {}

    def hook(_env: str) -> None:
        captured["mid"] = os.environ.get(ENV_VAR)

    orchestrator, _, _ = _apply_orchestrator_with_hooks(hook)

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
    )

    assert captured["mid"] != str(prior)
    assert os.environ.get(ENV_VAR) == str(prior)


# ---------------------------------------------------------------------------
# Provider scoping (--provider / -P) — issue #769
# ---------------------------------------------------------------------------


def test_apply_provider_filter_isolates_to_requested_provider(console: Console) -> None:
    """``provider_filter=["opnsense"]`` keeps Proxmox resources out of the apply path."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 200
    event_manager = MagicMock()

    res_proxmox = [_resource("vm1", provider="proxmox")]
    res_opnsense = [_resource("fw1", provider="opnsense", type_="firewall_rule")]

    captured: dict[str, dict[str, list[ResourceConfig]]] = {}

    def apply_serial(
        env_name: Any,
        deployment_id: Any,
        resources_by_provider: Any,
        resource_filter: Any,
        auto_approve: Any,
        package_filter: Any = None,
        *,
        add_only: Any = False,
    ) -> dict[str, Any]:
        captured["resources_by_provider"] = resources_by_provider
        return {"opnsense": {"success": True}}

    apply_parallel = MagicMock()

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: (
            res_proxmox + res_opnsense,
            {"proxmox": res_proxmox, "opnsense": res_opnsense},
        ),
        apply_serial=apply_serial,
        apply_parallel=apply_parallel,
        get_current_user=lambda: "tester",
    )

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
        provider_filter=["opnsense"],
    )

    apply_parallel.assert_not_called()
    # Filter dropped proxmox; only opnsense reached the serial executor.
    assert list(captured["resources_by_provider"].keys()) == ["opnsense"]
    assert captured["resources_by_provider"]["opnsense"] == res_opnsense


def test_apply_provider_filter_none_preserves_full_iteration(console: Console) -> None:
    """Passing ``provider_filter=None`` is equivalent to no filter (regression check)."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 201
    event_manager = MagicMock()

    res_proxmox = [_resource("vm1", provider="proxmox")]
    res_opnsense = [_resource("fw1", provider="opnsense", type_="firewall_rule")]

    captured: dict[str, dict[str, list[ResourceConfig]]] = {}

    def apply_serial(
        env_name: Any,
        deployment_id: Any,
        resources_by_provider: Any,
        resource_filter: Any,
        auto_approve: Any,
        package_filter: Any = None,
        *,
        add_only: Any = False,
    ) -> dict[str, Any]:
        captured["resources_by_provider"] = resources_by_provider
        return {}

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: (
            res_proxmox + res_opnsense,
            {"proxmox": res_proxmox, "opnsense": res_opnsense},
        ),
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
    )

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
        provider_filter=None,
    )

    assert set(captured["resources_by_provider"].keys()) == {"proxmox", "opnsense"}


def test_apply_provider_filter_unknown_name_raises(console: Console) -> None:
    """An unknown name in ``provider_filter`` raises ``ProviderFilterError``."""
    from infrafoundry.core.exceptions import ProviderFilterError

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 202
    event_manager = MagicMock()

    res_proxmox = [_resource("vm1", provider="proxmox")]
    res_opnsense = [_resource("fw1", provider="opnsense", type_="firewall_rule")]

    apply_serial = MagicMock()

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: (
            res_proxmox + res_opnsense,
            {"proxmox": res_proxmox, "opnsense": res_opnsense},
        ),
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
    )

    with pytest.raises(ProviderFilterError) as excinfo:
        orchestrator.apply(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            parallel=False,
            max_workers=1,
            provider_filter=["nope"],
        )

    assert excinfo.value.requested == ["nope"]
    assert sorted(excinfo.value.available) == ["opnsense", "proxmox"]
    apply_serial.assert_not_called()
    state_manager.update_deployment_status.assert_called_with(
        202, DeploymentStatus.FAILED, str(excinfo.value)
    )


def test_apply_provider_filter_multi_provider_scoping(console: Console) -> None:
    """``provider_filter=["opnsense", "proxmox"]`` keeps both, drops the third."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 203
    event_manager = MagicMock()

    res_proxmox = [_resource("vm1", provider="proxmox")]
    res_opnsense = [_resource("fw1", provider="opnsense", type_="firewall_rule")]
    res_oci = [_resource("box1", provider="oci", type_="instance")]

    captured: dict[str, dict[str, list[ResourceConfig]]] = {}

    def apply_serial(
        env_name: Any,
        deployment_id: Any,
        resources_by_provider: Any,
        resource_filter: Any,
        auto_approve: Any,
        package_filter: Any = None,
        *,
        add_only: Any = False,
    ) -> dict[str, Any]:
        captured["resources_by_provider"] = resources_by_provider
        return {}

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: (
            res_proxmox + res_opnsense + res_oci,
            {"proxmox": res_proxmox, "opnsense": res_opnsense, "oci": res_oci},
        ),
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
    )

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
        provider_filter=["opnsense", "proxmox"],
    )

    assert set(captured["resources_by_provider"].keys()) == {"opnsense", "proxmox"}
    assert "oci" not in captured["resources_by_provider"]


def test_apply_provider_filter_drops_cross_provider_dependency_silently(console: Console) -> None:
    """When a filtered-in provider has a dep on a filtered-out provider, the run still completes.

    The orchestrator-level provider filter narrows ``resources_by_provider`` to the
    requested keys before iteration; any cross-provider dependency edges pointing at
    the dropped providers are silently skipped for this run.
    """
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 204
    event_manager = MagicMock()

    # Proxmox resource conceptually depends on the OPNsense firewall rule, but
    # we filter to ["proxmox"]; the dependency target is excluded for this run.
    res_proxmox = [_resource("vm1", provider="proxmox")]
    res_opnsense = [_resource("fw1", provider="opnsense", type_="firewall_rule")]

    captured: dict[str, dict[str, list[ResourceConfig]]] = {}
    serial_called = MagicMock()

    def apply_serial(
        env_name: Any,
        deployment_id: Any,
        resources_by_provider: Any,
        resource_filter: Any,
        auto_approve: Any,
        package_filter: Any = None,
        *,
        add_only: Any = False,
    ) -> dict[str, Any]:
        captured["resources_by_provider"] = resources_by_provider
        serial_called(env_name)
        return {"proxmox": {"success": True}}

    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: (
            res_proxmox + res_opnsense,
            {"proxmox": res_proxmox, "opnsense": res_opnsense},
        ),
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
    )

    # Should NOT raise even though the dropped opnsense provider was a
    # cross-provider dependency target.
    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
        provider_filter=["proxmox"],
    )

    serial_called.assert_called_once_with("dev")
    assert list(captured["resources_by_provider"].keys()) == ["proxmox"]
    assert "opnsense" not in captured["resources_by_provider"]
    state_manager.update_deployment_status.assert_called_with(204, DeploymentStatus.COMPLETED)


def test_plan_provider_filter_unknown_name_raises(console: Console) -> None:
    """Plan also raises ``ProviderFilterError`` for unknown names."""
    from infrafoundry.core.exceptions import ProviderFilterError

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 205
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    def load_resources(env: str) -> Any:
        res = [_resource("vm1")]
        return res, {"proxmox": res}

    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )

    with pytest.raises(ProviderFilterError):
        orchestrator.plan(
            env_name="dev",
            dry_run=True,
            resource_filter=None,
            enforce_policies=False,
            provider_filter=["nope"],
        )


def _jumphost_destroy(
    console: Console, outcomes: list[ResourceOutcome]
) -> tuple[DestroyOrchestrator, list[ResourceConfig]]:
    """A destroy of one proxmox VM in a jumphost package, plus its opnsense reservation."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 30
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.destroy = MagicMock(return_value={"success": True, "resource_outcomes": outcomes})
    tf_runner.verify_destroyed = MagicMock(return_value=[])
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]

    pkg_vars = {"jumphost": "ansible@jump.example"}
    vm = ResourceConfig(
        name="k3s-server", provider="proxmox", type="vm", config={}, package_variables=pkg_vars
    )
    reservation = ResourceConfig(
        name="k3s-server-dhcp",
        provider="opnsense",
        type="kea.dhcp4.reservations",
        config={"hostname": "k3s-server", "ip_address": "192.0.2.10"},
        package_variables=pkg_vars,
    )
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        MagicMock(),
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: (
            [vm, reservation],
            {"proxmox": [vm], "opnsense": [reservation]},
        ),
        # Only proxmox is destroyed, as with `-P proxmox`.
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = {"terraform": tf_runner}
    return orchestrator, [vm, reservation]


def _destroy(orchestrator: DestroyOrchestrator) -> dict[str, Any]:
    return orchestrator.destroy(
        env_name="dev", resource_filter=None, auto_approve=True, confirm_callback=lambda: True
    )


def test_destroy_forgets_destroyed_vm_on_the_jumphost(console: Console) -> None:
    """The VM's name and its reservation's IP are removed from the jumphost (#656)."""
    deleted = ResourceOutcome(address="vm.k3s_server", action="delete", resource_name="k3s-server")
    orchestrator, _ = _jumphost_destroy(console, [deleted])

    with patch(
        "infrafoundry.core.orchestrator_workflows.forget_on_jumphost", return_value=None
    ) as forget:
        _destroy(orchestrator)

    forget.assert_called_once_with("ansible@jump.example", ["k3s-server", "192.0.2.10"])


def test_destroy_without_deletions_leaves_known_hosts_alone(console: Console) -> None:
    orchestrator, _ = _jumphost_destroy(console, [])

    with patch("infrafoundry.core.orchestrator_workflows.forget_on_jumphost") as forget:
        _destroy(orchestrator)

    forget.assert_not_called()


def test_known_hosts_failure_does_not_fail_the_destroy(console: Console) -> None:
    deleted = ResourceOutcome(address="vm.k3s_server", action="delete", resource_name="k3s-server")
    orchestrator, _ = _jumphost_destroy(console, [deleted])

    with patch(
        "infrafoundry.core.orchestrator_workflows.forget_on_jumphost",
        return_value="ssh to ansible@jump.example exited 255",
    ):
        _destroy(orchestrator)

    status = cast(MagicMock, orchestrator.state_manager).update_deployment_status
    status.assert_called_with(30, DeploymentStatus.COMPLETED)


def _tailnet_destroy(
    console: Console,
    outcomes: list[ResourceOutcome],
    names: tuple[str, ...] = ("node-a",),
    cleanup_devices: list[dict[str, Any]] | None = None,
) -> DestroyOrchestrator:
    """A destroy of AWS instances that carry a ``tailscale:`` OAuth block."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 31
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.destroy = MagicMock(return_value={"success": True, "resource_outcomes": outcomes})
    tf_runner.verify_destroyed = MagicMock(return_value=[])
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    tailscale: dict[str, Any] = {
        "auth": {
            "oauth": {
                "client_id_secret": "tailscale.oauth_client_id",
                "client_secret_secret": "tailscale.oauth_client_secret",
            }
        },
        "advertise_tags": ["tag:example"],
    }
    if cleanup_devices is not None:
        tailscale["cleanup_devices"] = cleanup_devices
    instances = [
        ResourceConfig(name=n, provider="aws", type="instance", config={"tailscale": tailscale})
        for n in names
    ]
    providers: dict[str, ProviderBase] = {"aws": MagicMock()}
    env_config = EnvironmentConfig(
        name="dev", secrets={"tailscale": {"oauth_client_id": "x", "oauth_client_secret": "y"}}
    )
    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        MagicMock(),
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: (instances, {"aws": instances}),
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("aws", resources_by_provider["aws"], 1)
        ],
        get_current_user=lambda: "tester",
        load_environment=lambda env: env_config,
    )
    orchestrator.runners = {"terraform": tf_runner}
    return orchestrator


def test_destroy_removes_tailnet_device_of_deleted_instance(console: Console) -> None:
    deleted = ResourceOutcome(
        address="aws_instance.node_a", action="delete", resource_name="node-a"
    )
    orchestrator = _tailnet_destroy(console, [deleted], names=("node-a", "node-b"))

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        remove.return_value = MagicMock(removed=[], skipped=[], warnings=[])
        _destroy(orchestrator)

    remove.assert_called_once()
    targets, secrets = remove.call_args.args
    assert [t.resource_name for t in targets] == ["node-a"]
    assert secrets == {"tailscale": {"oauth_client_id": "x", "oauth_client_secret": "y"}}


_K8S_DEVICE = [{"hostname": "app", "tags": ["tag:k8s"]}]


def test_destroy_passes_cleanup_devices_of_deleted_instances(console: Console) -> None:
    deleted = ResourceOutcome(
        address="aws_instance.node_a", action="delete", resource_name="node-a"
    )
    orchestrator = _tailnet_destroy(
        console, [deleted], names=("node-a", "node-b"), cleanup_devices=_K8S_DEVICE
    )

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        remove.return_value = MagicMock(removed=[], skipped=[], warnings=[])
        _destroy(orchestrator)

    targets, _secrets = remove.call_args.args
    assert [(t.resource_name, t.hostname, t.skip_online) for t in targets] == [
        ("node-a", "node-a", False),
        ("node-a", "app", True),
    ]


def test_destroy_passes_no_cleanup_devices_for_a_surviving_instance(console: Console) -> None:
    orchestrator = _tailnet_destroy(console, [], names=("node-a",), cleanup_devices=_K8S_DEVICE)

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        _destroy(orchestrator)

    remove.assert_not_called()


def test_apply_replace_passes_no_cleanup_devices(console: Console) -> None:
    block = {**_TAILSCALE_OAUTH, "cleanup_devices": _K8S_DEVICE}
    orchestrator = _tailnet_apply(console, [], tailscale=block)

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        remove.return_value = MagicMock(removed=[], skipped=[], warnings=[])
        _apply(orchestrator, {"aws": ["node-a"]})

    targets, _secrets = remove.call_args.args
    assert [t.hostname for t in targets] == ["node-a"]
    assert not any(t.skip_online for t in targets)


def test_destroy_passes_a_lookup_that_resolves_uris_and_dotted_refs(console: Console) -> None:
    deleted = ResourceOutcome(
        address="aws_instance.node_a", action="delete", resource_name="node-a"
    )
    orchestrator = _tailnet_destroy(console, [deleted], names=("node-a",))
    seen: dict[str, str | None] = {}

    def fake_remove(*args: Any, **kwargs: Any) -> MagicMock:
        lookup = kwargs["lookup"]
        seen["dotted"] = lookup("tailscale.oauth_client_id")
        seen["uri"] = lookup("secret://env_secrets/tailscale/oauth_client_secret")
        seen["missing"] = lookup("secret://env_secrets/tailscale/nope")
        return MagicMock(removed=[], skipped=[], warnings=[])

    with patch(
        "infrafoundry.core.orchestrator_workflows.remove_tailnet_devices", side_effect=fake_remove
    ):
        _destroy(orchestrator)

    assert seen == {"dotted": "x", "uri": "y", "missing": None}


def test_destroy_of_a_host_reaches_tailnet_cleanup(console: Console) -> None:
    deleted = ResourceOutcome(address="host.vps-01", action="delete", resource_name="vps-01")
    orchestrator = _tailnet_destroy(console, [deleted], names=("vps-01",))

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        remove.return_value = MagicMock(removed=[], skipped=[], warnings=[])
        _destroy(orchestrator)

    remove.assert_called_once()
    targets, _ = remove.call_args.args
    assert [t.resource_name for t in targets] == ["vps-01"]


def test_destroy_without_deletions_skips_tailnet_cleanup(console: Console) -> None:
    orchestrator = _tailnet_destroy(console, [])

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        _destroy(orchestrator)

    remove.assert_not_called()


def test_tailnet_cleanup_failure_does_not_fail_the_destroy(console: Console) -> None:
    deleted = ResourceOutcome(
        address="aws_instance.node_a", action="delete", resource_name="node-a"
    )
    orchestrator = _tailnet_destroy(console, [deleted])

    with patch(
        "infrafoundry.core.orchestrator_workflows.remove_tailnet_devices",
        side_effect=RuntimeError("boom"),
    ):
        _destroy(orchestrator)

    status = cast(MagicMock, orchestrator.state_manager).update_deployment_status
    status.assert_called_with(31, DeploymentStatus.COMPLETED)


def test_tailnet_cleanup_warnings_are_printed() -> None:
    from io import StringIO

    buf = StringIO()
    orchestrator = _tailnet_destroy(Console(file=buf, width=200), [])
    deleted = [
        ResourceConfig(
            name="node-a",
            provider="aws",
            type="instance",
            config={
                "tailscale": {
                    "auth": {
                        "oauth": {
                            "client_id_secret": "a.b",
                            "client_secret_secret": "a.c",
                        }
                    },
                    "advertise_tags": ["tag:example"],
                }
            },
        )
    ]
    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        remove.return_value = MagicMock(removed=[], skipped=[], warnings=["HTTP 401 for node-a"])
        orchestrator._remove_tailnet_devices(deleted, EnvironmentConfig(name="dev", secrets={}))

    assert "HTTP 401 for node-a" in buf.getvalue()


def _sdn_destroy_setup(
    console: Console, provider_names: list[str] | None = None
) -> tuple[DestroyOrchestrator, MagicMock, MagicMock, MagicMock]:
    """Build a DestroyOrchestrator over a real TerraformRunner and a proxmox provider."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 9
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = TerraformRunner(console)
    provider = MagicMock()
    provider.terraform_parallelism = None
    provider.get_terraform_resource_types.return_value = {
        "vm": ["proxmox_virtual_environment_vm"],
        "sdn_vnet": ["proxmox_sdn_vnet"],
    }
    resources = [
        _resource("web-01", type_="vm"),
        _resource("demolan", type_="sdn_vnet"),
    ]
    by_provider = {"proxmox": resources}

    def iter_batches(
        rbp: dict[str, list[ResourceConfig]],
        filt: list[str] | None,
        reverse: bool,
        env_name: str | None,
    ) -> list[ProviderResourceBatch]:
        return [
            ProviderResourceBatch(name, [r for r in rs if not filt or r.name in filt], len(rs))
            for name, rs in rbp.items()
        ]

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: {"proxmox": provider},
        load_resources=lambda env: (resources, by_provider),
        iter_provider_batches=iter_batches,
        get_current_user=lambda: "tester",
    )
    return orchestrator, state_manager, event_manager, provider


def test_filtered_destroy_of_sdn_vnet_is_refused_before_any_side_effect(
    console: Console,
) -> None:
    """The refusal precedes the deployment record, events, generation and destroy."""
    orchestrator, state_manager, event_manager, provider = _sdn_destroy_setup(console)
    with (
        patch.object(TerraformRunner, "destroy") as runner_destroy,
        pytest.raises(FilteredDestroyRefusedError, match="demolan"),
    ):
        orchestrator.destroy("dev", resource_filter=["demolan"], auto_approve=True)

    state_manager.create_deployment.assert_not_called()
    event_manager.emit_event.assert_not_called()
    provider.generate_terraform.assert_not_called()
    runner_destroy.assert_not_called()


@pytest.mark.parametrize("resource_filter", [["web-01"], None])
def test_destroy_of_vm_or_unfiltered_goes_ahead(
    console: Console, resource_filter: list[str] | None
) -> None:
    orchestrator, state_manager, _events, _provider = _sdn_destroy_setup(console)
    with (
        patch.object(TerraformRunner, "destroy", return_value={"success": True}) as runner_destroy,
        patch.object(TerraformRunner, "verify_destroyed", return_value=[]),
    ):
        orchestrator.destroy("dev", resource_filter=resource_filter, auto_approve=True)

    state_manager.create_deployment.assert_called_once()
    runner_destroy.assert_called_once()


def test_provider_filter_excluding_proxmox_is_not_refused(console: Console) -> None:
    orchestrator, state_manager, _events, _provider = _sdn_destroy_setup(console)
    sdn = [_resource("demolan", type_="sdn_vnet")]
    other = [_resource("fw", provider="opnsense", type_="rule")]
    orchestrator._load_resources = lambda env: (
        sdn + other,
        {"proxmox": sdn, "opnsense": other},
    )
    with patch.object(TerraformRunner, "destroy", return_value={"success": True}) as runner_destroy:
        orchestrator.destroy(
            "dev", resource_filter=["demolan"], auto_approve=True, provider_filter=["opnsense"]
        )

    runner_destroy.assert_not_called()
    state_manager.create_deployment.assert_called_once()


# --- Destroy lifecycle events (#1228) ---


def _pkg_resource(name: str, variables: dict[str, Any] | None) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        provider="proxmox",
        type="vm",
        config={"id": name},
        package_variables=variables,
    )


def _run_destroy(
    console: Console,
    event_manager: Any,
    resources: list[ResourceConfig],
    deleted: list[str],
    resource_filter: list[str] | None = None,
    tf_calls: list[str] | None = None,
    managed_rows: Any = None,
    managed_rows_error: Exception | None = None,
) -> None:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 40
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    if managed_rows_error is not None:
        state_manager.get_managed_resources.side_effect = managed_rows_error
    elif managed_rows is not None:
        state_manager.get_managed_resources.return_value = managed_rows

    outcomes = [
        ResourceOutcome(address=f"proxmox_vm.{n}", action="delete", resource_name=n)
        for n in deleted
    ]
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True, "resource_outcomes": outcomes})
    tf_runner.verify_destroyed = MagicMock(return_value=[])
    if tf_calls is not None:
        recorded = tf_calls

        def _record_destroy(*_a: Any, **_kw: Any) -> dict[str, Any]:
            recorded.append("terraform_destroy")
            return {"success": True, "resource_outcomes": outcomes}

        tf_runner.destroy = MagicMock(side_effect=_record_destroy)

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    providers = cast("dict[str, ProviderBase]", {"proxmox": MagicMock()})

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: (resources, {"proxmox": resources}),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch(
                "proxmox",
                [r for r in rbp["proxmox"] if not filt or r.name in filt],
                len(rbp["proxmox"]),
            )
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})
    orchestrator.destroy(
        env_name="dev",
        resource_filter=resource_filter,
        auto_approve=True,
        confirm_callback=lambda: True,
    )


def _deleted_calls(event_manager: MagicMock) -> list[Any]:
    return [
        c
        for c in event_manager.emit_event.call_args_list
        if c.args[0] == EventType.RESOURCE_DELETED
    ]


def test_destroy_emits_one_aggregate_with_package_variables(console: Console) -> None:
    """An unfiltered destroy emits one non-scoped RESOURCE_DELETED per package."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []
    resources = [_pkg_resource("a", {"x": 1}), _pkg_resource("b", {"x": 1})]

    _run_destroy(console, event_manager, resources, ["a", "b"])

    aggregates = [c for c in _deleted_calls(event_manager) if not c.kwargs.get("resource_scoped")]
    assert len(aggregates) == 1
    assert aggregates[0].kwargs["target_resources"] == ["a", "b"]
    assert aggregates[0].kwargs["package_variables"] == {"x": 1}


def _recorded_row(name: str) -> Any:
    return SimpleNamespace(
        resource_type="vm",
        name=name,
        extra_data={
            "guest_addresses": {"mgmt_ip": "192.0.2.10"},
            "recorded_inputs": {"ip_address": "192.0.2.5"},
        },
    )


def test_destroy_hands_deployed_inputs_to_every_resource_of_the_package(
    console: Console,
) -> None:
    """Both aggregate emits carry the recorded deploy-time values, in one group (#1954)."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []
    resources = [
        _pkg_resource(name, {"x": 1}).model_copy(update={"package_path": "proxmox/pkg-a"})
        for name in ("a", "b")
    ]

    _run_destroy(console, event_manager, resources, ["a", "b"], managed_rows=[_recorded_row("a")])

    expected = {"x": 1, "deployed_inputs": {"mgmt_ip": "192.0.2.10", "ip_address": "192.0.2.5"}}
    for event in (EventType.RESOURCE_DELETING, EventType.RESOURCE_DELETED):
        aggregates = [
            c
            for c in event_manager.emit_event.call_args_list
            if c.args[0] == event and not c.kwargs.get("resource_scoped")
        ]
        assert len(aggregates) == 1
        assert aggregates[0].kwargs["target_resources"] == ["a", "b"]
        assert aggregates[0].kwargs["package_variables"] == expected


def test_destroy_survives_a_state_read_error(console: Console) -> None:
    """A failed lookup of the recorded values leaves the package variables unchanged."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []
    resources = [_pkg_resource("a", {"x": 1})]

    _run_destroy(
        console, event_manager, resources, ["a"], managed_rows_error=RuntimeError("db down")
    )

    aggregates = [c for c in _deleted_calls(event_manager) if not c.kwargs.get("resource_scoped")]
    assert len(aggregates) == 1
    assert aggregates[0].kwargs["package_variables"] == {"x": 1}


def test_destroy_emits_one_aggregate_per_distinct_package_variables(console: Console) -> None:
    """Packages with different variables never share an aggregate emit."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []
    resources = [_pkg_resource("a", {"x": 1}), _pkg_resource("b", {"x": 2})]

    _run_destroy(console, event_manager, resources, ["a", "b"])

    aggregates = [c for c in _deleted_calls(event_manager) if not c.kwargs.get("resource_scoped")]
    assert len(aggregates) == 2
    seen = {
        (tuple(c.kwargs["target_resources"]), c.kwargs["package_variables"]["x"])
        for c in aggregates
    }
    assert seen == {(("a",), 1), (("b",), 2)}


def test_destroy_finalize_emits_are_resource_scoped(console: Console) -> None:
    """Per-resource RESOURCE_DELETED emits after destroy are resource-scoped."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []
    resources = [_pkg_resource("a", None)]

    _run_destroy(console, event_manager, resources, ["a"])

    finalize = [c for c in _deleted_calls(event_manager) if "resource_id" in c.args[2]]
    assert len(finalize) == 1
    assert finalize[0].kwargs["resource_scoped"] is True
    assert finalize[0].kwargs["target_resources"] == ["a"]


def test_destroy_without_delete_outcomes_emits_no_aggregate(console: Console) -> None:
    """No delete outcomes means no aggregate RESOURCE_DELETED."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []

    _run_destroy(console, event_manager, [_pkg_resource("a", {"x": 1})], [])

    aggregates = [c for c in _deleted_calls(event_manager) if not c.kwargs.get("resource_scoped")]
    assert aggregates == []


def test_destroy_aggregate_abort_raises(console: Console) -> None:
    """An aborting handler result on the aggregate raises EventAbortedError."""
    event_manager = MagicMock()

    def emit(event_type: EventType, *args: Any, **kwargs: Any) -> list[EventResult]:
        is_aggregate = not kwargs.get("resource_scoped") and "package_variables" in kwargs
        if event_type == EventType.RESOURCE_DELETED and is_aggregate:
            return [EventResult(success=False, abort=True, reason="boom", handler_name="h")]
        return []

    event_manager.emit_event.side_effect = emit

    with pytest.raises(EventAbortedError):
        _run_destroy(console, event_manager, [_pkg_resource("a", {"x": 1})], ["a"])


def test_destroy_aggregate_continue_on_error_does_not_raise(console: Console) -> None:
    """A failed, non-aborting handler result does not raise."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = [
        EventResult(success=False, abort=False, reason="meh", handler_name="h")
    ]

    _run_destroy(console, event_manager, [_pkg_resource("a", {"x": 1})], ["a"])


def _deleting_calls(event_manager: MagicMock) -> list[Any]:
    return [
        c
        for c in event_manager.emit_event.call_args_list
        if c.args[0] == EventType.RESOURCE_DELETING
    ]


def _deleting_aggregates(event_manager: MagicMock) -> list[Any]:
    return [c for c in _deleting_calls(event_manager) if not c.kwargs.get("resource_scoped")]


def test_destroy_emits_one_deleting_aggregate_with_package_variables(console: Console) -> None:
    """An unfiltered destroy emits one non-scoped RESOURCE_DELETING per package (#1646)."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []
    resources = [_pkg_resource("a", {"x": 1}), _pkg_resource("b", {"x": 1})]

    _run_destroy(console, event_manager, resources, ["a", "b"])

    aggregates = _deleting_aggregates(event_manager)
    assert len(aggregates) == 1
    assert aggregates[0].kwargs["target_resources"] == ["a", "b"]
    assert aggregates[0].kwargs["package_variables"] == {"x": 1}


def test_destroy_emits_one_deleting_aggregate_per_distinct_package_variables(
    console: Console,
) -> None:
    """Packages with different variables never share a RESOURCE_DELETING aggregate."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []
    resources = [_pkg_resource("a", {"x": 1}), _pkg_resource("b", {"x": 2})]

    _run_destroy(console, event_manager, resources, ["a", "b"])

    aggregates = _deleting_aggregates(event_manager)
    assert len(aggregates) == 2
    seen = {
        (tuple(c.kwargs["target_resources"]), c.kwargs["package_variables"]["x"])
        for c in aggregates
    }
    assert seen == {(("a",), 1), (("b",), 2)}


def test_destroy_deleting_aggregate_precedes_terraform_destroy(console: Console) -> None:
    """The aggregate RESOURCE_DELETING fires before any terraform destroy runs."""
    calls: list[str] = []
    event_manager = MagicMock()

    def emit(event_type: EventType, *args: Any, **kwargs: Any) -> list[EventResult]:
        if event_type == EventType.RESOURCE_DELETING and not kwargs.get("resource_scoped"):
            calls.append("deleting_aggregate")
        return []

    event_manager.emit_event.side_effect = emit

    _run_destroy(console, event_manager, [_pkg_resource("a", {"x": 1})], ["a"], tf_calls=calls)

    assert calls == ["deleting_aggregate", "terraform_destroy"]


def test_destroy_per_resource_deleting_emits_are_resource_scoped(console: Console) -> None:
    """Per-resource RESOURCE_DELETING emits are resource-scoped to their resource."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []

    _run_destroy(console, event_manager, [_pkg_resource("a", None)], ["a"])

    per_resource = [c for c in _deleting_calls(event_manager) if "resource_id" in c.args[2]]
    assert len(per_resource) == 1
    assert per_resource[0].kwargs["resource_scoped"] is True
    assert per_resource[0].kwargs["target_resources"] == ["a"]


def test_destroy_deleting_aggregate_abort_raises_before_terraform_destroy(
    console: Console,
) -> None:
    """An aborting RESOURCE_DELETING aggregate stops the destroy before terraform runs."""
    calls: list[str] = []
    event_manager = MagicMock()

    def emit(event_type: EventType, *args: Any, **kwargs: Any) -> list[EventResult]:
        if event_type == EventType.RESOURCE_DELETING and not kwargs.get("resource_scoped"):
            return [EventResult(success=False, abort=True, reason="boom", handler_name="h")]
        return []

    event_manager.emit_event.side_effect = emit

    with pytest.raises(EventAbortedError):
        _run_destroy(console, event_manager, [_pkg_resource("a", {"x": 1})], ["a"], tf_calls=calls)

    assert calls == []


def test_destroy_deleting_aggregate_continue_on_error_proceeds(console: Console) -> None:
    """A failed, non-aborting RESOURCE_DELETING result does not stop the destroy."""
    calls: list[str] = []
    event_manager = MagicMock()

    def emit(event_type: EventType, *args: Any, **kwargs: Any) -> list[EventResult]:
        if event_type == EventType.RESOURCE_DELETING and not kwargs.get("resource_scoped"):
            return [EventResult(success=False, abort=False, reason="meh", handler_name="h")]
        return []

    event_manager.emit_event.side_effect = emit

    _run_destroy(console, event_manager, [_pkg_resource("a", {"x": 1})], ["a"], tf_calls=calls)

    assert calls == ["terraform_destroy"]


@pytest.mark.parametrize(
    ("resource_filter", "deleted", "expected_runs"),
    [(None, ["a", "b"], 1), (["a"], ["a"], 0)],
)
def test_package_on_destroying_requires_runs_once_on_real_bus(
    console: Console,
    monkeypatch: pytest.MonkeyPatch,
    resource_filter: list[str] | None,
    deleted: list[str],
    expected_runs: int,
) -> None:
    """A package-level on_destroying handler with requires runs once, with its variables."""
    bus = UnifiedEventBus()
    monkeypatch.setattr(bus, "clear_handlers", lambda: None)
    seen: list[dict[str, Any]] = []

    def fake_execute(self: PythonHandler, context: EventContext) -> EventResult:
        seen.append(dict(context.package_variables or {}))
        return EventResult()

    monkeypatch.setattr(PythonHandler, "execute", fake_execute)
    bus.register_handler(
        EventType.RESOURCE_DELETING,
        {
            "type": "python",
            "module": "dummy",
            "function": "handler",
            "requires": ["a", "b"],
            "_package": "pkg",
        },
    )
    resources = [_pkg_resource("a", {"x": 1}), _pkg_resource("b", {"x": 1})]

    _run_destroy(console, bus, resources, deleted, resource_filter)

    assert seen == [{"x": 1}] * expected_runs


@pytest.mark.parametrize(
    ("resource_filter", "deleted", "expected_runs"),
    [(None, ["a", "b"], 1), (["a"], ["a"], 0)],
)
def test_package_on_destroy_requires_runs_once_on_real_bus(
    console: Console,
    monkeypatch: pytest.MonkeyPatch,
    resource_filter: list[str] | None,
    deleted: list[str],
    expected_runs: int,
) -> None:
    """A package-level on_destroy handler with requires runs once, with its variables."""
    bus = UnifiedEventBus()
    # The orchestrator clears config handlers before BEFORE_DESTROY; real runs
    # re-register package handlers from config, so keep the one registered here.
    monkeypatch.setattr(bus, "clear_handlers", lambda: None)
    seen: list[dict[str, Any]] = []

    def fake_execute(self: PythonHandler, context: EventContext) -> EventResult:
        seen.append(dict(context.package_variables or {}))
        return EventResult()

    monkeypatch.setattr(PythonHandler, "execute", fake_execute)
    bus.register_handler(
        EventType.RESOURCE_DELETED,
        {
            "type": "python",
            "module": "dummy",
            "function": "handler",
            "requires": ["a", "b"],
            "_package": "pkg",
        },
    )
    resources = [_pkg_resource("a", {"x": 1}), _pkg_resource("b", {"x": 1})]

    _run_destroy(console, bus, resources, deleted, resource_filter)

    assert seen == [{"x": 1}] * expected_runs


# --- Apply lifecycle events (#1231) ---


def test_package_on_create_requires_gets_only_own_package_vars(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two packages' on_create handlers with requires each see only their variables."""
    from infrafoundry.core.deployment_executor import DeploymentExecutor

    bus = UnifiedEventBus()
    seen: list[tuple[str, dict[str, Any]]] = []

    def fake_execute(self: PythonHandler, context: EventContext) -> EventResult:
        seen.append((str(self.config["_package"]), dict(context.package_variables or {})))
        return EventResult()

    monkeypatch.setattr(PythonHandler, "execute", fake_execute)
    for pkg, names in (("pa", ["a1", "a2"]), ("pb", ["b1"])):
        bus.register_handler(
            EventType.RESOURCE_CREATED,
            {
                "type": "python",
                "module": "dummy",
                "function": "handler",
                "requires": names,
                "_package": pkg,
            },
        )
    resources = [
        _pkg_resource("a1", {"x": 1}),
        _pkg_resource("a2", {"x": 1}),
        _pkg_resource("b1", {"y": 2}),
    ]
    outcomes = [
        ResourceOutcome(address=f"proxmox_vm.{r.name}", action="create", resource_name=r.name)
        for r in resources
    ]
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = MagicMock(return_value={"success": True, "resource_outcomes": outcomes})
    tf_runner.get_resource_ids = MagicMock(return_value={})
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = tf_runner
    state_manager = MagicMock()
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    provider = MagicMock()
    provider.get_terraform_resource_types.return_value = {}

    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=bus,
        providers={"proxmox": provider},
    )
    executor.apply_serial(
        env_name="dev",
        deployment_id=1,
        resources_by_provider={"proxmox": resources},
        resource_filter=None,
        auto_approve=True,
    )

    assert sorted(seen, key=lambda s: s[0]) == [("pa", {"x": 1}), ("pb", {"y": 2})]


class _UnsupportedProvider:
    """Provider that lists an unsupported type through the optional hook."""

    def __init__(self) -> None:
        self.validate_connectivity = MagicMock()
        self.validate_references = MagicMock()

    def get_unsupported_resource_types(self) -> dict[str, str]:
        return {"bad.type": "not supported on this box"}


def _doctor_results(provider: Any, console: Console, rtype: str) -> dict[str, Any]:
    config_manager = MagicMock()
    config_manager.load_environment.return_value = SimpleNamespace(
        model_dump=lambda: {"name": "dev"}
    )
    resource = _resource("thing", provider="opnsense")
    resource.type = rtype
    by_provider = {"opnsense": [resource]}
    validation = ValidationOrchestrator(
        config_manager,
        console,
        get_providers=lambda: {"opnsense": provider},
        load_resources=lambda env: ([resource], by_provider),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("opnsense", [resource], 1)
        ],
    )
    return validation.validate("dev", resource_filter=None, verbose=False)


def test_doctor_reports_unsupported_type_with_reason(console: Console) -> None:
    """An unsupported type fails doctor with the provider's reason (#1149)."""
    results = _doctor_results(_UnsupportedProvider(), console, "bad.type")

    assert results["opnsense"]["passed"] is False
    failed = [r for r in results["opnsense"]["report"].results if not r.passed]
    assert [r.check_name for r in failed] == ["unsupported_resource_type_thing"]
    assert "not supported on this box" in failed[0].message


@pytest.mark.parametrize(
    "rtype",
    ["system.hostname", "system.dns", "system.ssh", "system.webgui", "system.remotebackup"],
)
def test_doctor_rejects_each_retired_opnsense_type(console: Console, rtype: str) -> None:
    """Each retired system type fails doctor with the exact #1149 message, no network."""
    from infrafoundry.core.provider import unsupported_resource_message
    from infrafoundry.providers.opnsense import OPNsenseProvider

    real = OPNsenseProvider(Path("."), Path("."))
    provider = MagicMock(wraps=real)
    provider.validate_connectivity = MagicMock()
    provider.validate_references = MagicMock()

    results = _doctor_results(provider, console, rtype)

    failed = [r for r in results["opnsense"]["report"].results if not r.passed]
    assert [r.check_name for r in failed] == ["unsupported_resource_type_thing"]
    assert failed[0].message == unsupported_resource_message(
        "opnsense", "thing", rtype, real.get_unsupported_resource_types()[rtype]
    )


def test_doctor_adds_no_unsupported_check_without_hook(console: Console) -> None:
    """A provider without the hook gets no such check."""
    provider = MagicMock(spec=["validate_connectivity", "validate_references"])

    results = _doctor_results(provider, console, "bad.type")

    names = [r.check_name for r in results["opnsense"]["report"].results]
    assert not any(n.startswith("unsupported_resource_type_") for n in names)


# ---------------------------------------------------------------------------
# Managed-only provider dispatch (#1260)
# ---------------------------------------------------------------------------


def _managed_rows() -> list[Any]:
    return [SimpleNamespace(resource_type="unbound.forwards", name="f1", config={"server": "x"})]


class _StubDispatcher:
    """Minimal runner satisfying ``DispatchesManagedSet``."""

    is_iac_runner = True

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.needs_managed_dispatch = MagicMock(return_value=answer)


def _dispatcher(answer: Any) -> _StubDispatcher:
    return _StubDispatcher(answer)


def _find(
    runners: list[Any], rows: Any, in_yaml: dict[str, list[ResourceConfig]] | None = None
) -> tuple[list[str], MagicMock]:
    from infrafoundry.core.orchestrator_workflows import find_managed_only_providers

    get_managed = MagicMock(return_value=rows)
    found = find_managed_only_providers(
        "dev",
        in_yaml or {"proxmox": [_resource("vm1")]},
        providers={"proxmox": MagicMock(), "opnsense": MagicMock()},
        runners=runners,
        get_managed_resources=get_managed,
    )
    return found, get_managed


def test_find_managed_only_includes_provider_with_managed_rows() -> None:
    found, get_managed = _find([_dispatcher(True)], _managed_rows())

    assert found == ["opnsense"]
    get_managed.assert_called_once_with("dev", "opnsense")


@pytest.mark.parametrize("rows", [[], MagicMock()])
def test_find_managed_only_skips_without_managed_rows(rows: Any) -> None:
    dispatcher = _dispatcher(True)

    found, _ = _find([dispatcher], rows)

    assert found == []
    dispatcher.needs_managed_dispatch.assert_not_called()


@pytest.mark.parametrize("answer", [False, MagicMock()])
def test_find_managed_only_requires_true_answer(answer: Any) -> None:
    found, _ = _find([_dispatcher(answer)], _managed_rows())

    assert found == []


def test_find_managed_only_ignores_non_dispatchers() -> None:
    non_iac = _dispatcher(True)
    non_iac.is_iac_runner = False
    plain = SimpleNamespace(is_iac_runner=True)

    found, get_managed = _find([non_iac, plain], _managed_rows())

    assert found == []
    get_managed.assert_not_called()


def test_find_managed_only_never_queries_providers_in_yaml() -> None:
    found, get_managed = _find(
        [_dispatcher(True)],
        _managed_rows(),
        {"proxmox": [_resource("vm1")], "opnsense": [_resource("x", "opnsense")]},
    )

    assert found == []
    get_managed.assert_not_called()


def _find_with(
    runners: list[Any], rows: Any, providers: list[str], **kwargs: Any
) -> tuple[list[str], MagicMock]:
    from infrafoundry.core.orchestrator_workflows import find_managed_only_providers

    get_managed = MagicMock(return_value=rows)
    found = find_managed_only_providers(
        "dev",
        {},
        providers={name: MagicMock() for name in providers},
        runners=runners,
        get_managed_resources=get_managed,
        **kwargs,
    )
    return found, get_managed


def test_find_managed_only_skips_unconfigured_provider_and_reports_it() -> None:
    dispatcher = _dispatcher(True)
    on_unconfigured = MagicMock()

    found, _ = _find_with(
        [dispatcher],
        _managed_rows(),
        ["opnsense"],
        configured={"proxmox"},
        on_unconfigured=on_unconfigured,
    )

    assert found == []
    on_unconfigured.assert_called_once_with("opnsense", 1)
    dispatcher.needs_managed_dispatch.assert_not_called()


def test_find_managed_only_unconfigured_without_callback_is_skipped() -> None:
    found, _ = _find_with([_dispatcher(True)], _managed_rows(), ["opnsense"], configured=set())

    assert found == []


def test_find_managed_only_configured_by_instance_base_name() -> None:
    on_unconfigured = MagicMock()

    found, _ = _find_with(
        [_dispatcher(True)],
        _managed_rows(),
        ["opnsense@fw"],
        configured={"opnsense"},
        on_unconfigured=on_unconfigured,
    )

    assert found == ["opnsense@fw"]
    on_unconfigured.assert_not_called()


def test_find_managed_only_configured_none_is_unchanged() -> None:
    on_unconfigured = MagicMock()

    found, _ = _find_with(
        [_dispatcher(True)],
        _managed_rows(),
        ["opnsense"],
        configured=None,
        on_unconfigured=on_unconfigured,
    )

    assert found == ["opnsense"]
    on_unconfigured.assert_not_called()


def test_find_managed_only_provider_filter_skips_query_and_warning() -> None:
    on_unconfigured = MagicMock()

    found, get_managed = _find_with(
        [_dispatcher(True)],
        _managed_rows(),
        ["opnsense"],
        configured=set(),
        provider_filter=["proxmox"],
        on_unconfigured=on_unconfigured,
    )

    assert found == []
    get_managed.assert_not_called()
    on_unconfigured.assert_not_called()


def test_find_managed_only_provider_filter_keeps_selected_provider() -> None:
    found, get_managed = _find_with(
        [_dispatcher(True)],
        _managed_rows(),
        ["opnsense", "proxmox"],
        provider_filter=["opnsense"],
    )

    assert found == ["opnsense"]
    get_managed.assert_called_once_with("dev", "opnsense")


def test_managed_only_provider_filtered_out_is_not_announced(console: Console) -> None:
    from infrafoundry.core.orchestrator_workflows import _add_managed_only_providers

    finder = MagicMock(return_value=["opnsense", "proxmox"])
    with console.capture() as capture:
        result = _add_managed_only_providers({}, "dev", finder, console, ["proxmox"])

    assert list(result) == ["proxmox"]
    finder.assert_called_once_with("dev", {}, provider_filter=["proxmox"])
    assert "opnsense" not in capture.get()


def test_managed_only_provider_filtered_in_is_announced(console: Console) -> None:
    from infrafoundry.core.orchestrator_workflows import _add_managed_only_providers

    finder = MagicMock(return_value=["opnsense"])
    with console.capture() as capture:
        result = _add_managed_only_providers({}, "dev", finder, console, ["opnsense"])

    assert result == {"opnsense": []}
    assert "dispatching to remove" in capture.get()


def test_managed_only_without_filter_is_announced(console: Console) -> None:
    from infrafoundry.core.orchestrator_workflows import _add_managed_only_providers

    finder = MagicMock(return_value=["opnsense"])

    result = _add_managed_only_providers({}, "dev", finder, console)

    assert result == {"opnsense": []}


def _plan_managed_only(
    console: Console,
    *,
    dry_run: bool = False,
    resource_filter: list[str] | None = None,
    add_only: bool = False,
    provider_filter: list[str] | None = None,
    finder: Any = "default",
) -> tuple[MagicMock, MagicMock, list[str]]:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 2
    state_manager.get_managed_resources.return_value = []
    runner = MagicMock()
    runner.priority = 0
    runner.plan = MagicMock(return_value={"success": True})
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = runner
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock(), "opnsense": MagicMock()}
    seen: list[str] = []

    def iter_batches(
        by_provider: dict[str, list[ResourceConfig]], filt: Any, reverse: bool, env: Any
    ) -> list[ProviderResourceBatch]:
        seen.extend(by_provider)
        return [ProviderResourceBatch(n, r, len(r)) for n, r in by_provider.items()]

    if finder == "default":
        finder = MagicMock(return_value=["opnsense"])
    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        MagicMock(),
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: ([_resource("vm1")], {"proxmox": [_resource("vm1")]}),
        iter_provider_batches=iter_batches,
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
        find_managed_only_providers=finder,
    )
    orchestrator.plan(
        env_name="dev",
        dry_run=dry_run,
        resource_filter=resource_filter,
        enforce_policies=False,
        add_only=add_only,
        provider_filter=provider_filter,
    )
    return runner, finder, seen


def test_plan_adds_managed_only_provider_with_empty_list(console: Console) -> None:
    _, finder, seen = _plan_managed_only(console)

    assert seen == ["proxmox", "opnsense"]
    finder.assert_called_once()


@pytest.mark.parametrize(
    "kwargs",
    [{"dry_run": True}, {"add_only": True}, {"resource_filter": ["vm1"]}],
)
def test_plan_skips_finder_for_unsafe_runs(console: Console, kwargs: dict[str, Any]) -> None:
    _, finder, seen = _plan_managed_only(console, **kwargs)

    finder.assert_not_called()
    assert seen == ["proxmox"]


def test_plan_provider_filter_selects_managed_only_provider(console: Console) -> None:
    _, _, seen = _plan_managed_only(console, provider_filter=["opnsense"])
    assert seen == ["opnsense"]

    _, _, seen = _plan_managed_only(console, provider_filter=["proxmox"])
    assert seen == ["proxmox"]


def test_plan_without_finder_is_unchanged(console: Console) -> None:
    _, _, seen = _plan_managed_only(console, finder=None)

    assert seen == ["proxmox"]


def _apply_managed_only(console: Console, **kwargs: Any) -> tuple[MagicMock, MagicMock, MagicMock]:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 3
    apply_serial = MagicMock(return_value={})
    apply_parallel = MagicMock(return_value={})
    finder = MagicMock(return_value=["opnsense"])
    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        MagicMock(),
        lambda env: ([_resource("vm1")], {"proxmox": [_resource("vm1")]}),
        apply_serial=apply_serial,
        apply_parallel=apply_parallel,
        get_current_user=lambda: "tester",
        find_managed_only_providers=finder,
    )
    orchestrator.apply(
        env_name="dev",
        resource_filter=kwargs.pop("resource_filter", None),
        auto_approve=True,
        parallel=kwargs.pop("parallel", False),
        max_workers=4,
        **kwargs,
    )
    return apply_serial, apply_parallel, finder


def test_apply_dispatches_managed_only_provider(console: Console) -> None:
    apply_serial, _, finder = _apply_managed_only(console)

    finder.assert_called_once()
    by_provider = apply_serial.call_args.args[2]
    assert by_provider["opnsense"] == []
    assert list(by_provider) == ["proxmox", "opnsense"]


def test_apply_managed_only_provider_selects_parallel_path(console: Console) -> None:
    apply_serial, apply_parallel, _ = _apply_managed_only(console, parallel=True)

    apply_parallel.assert_called_once()
    apply_serial.assert_not_called()


@pytest.mark.parametrize("kwargs", [{"add_only": True}, {"resource_filter": ["vm1"]}])
def test_apply_skips_finder_for_unsafe_runs(console: Console, kwargs: dict[str, Any]) -> None:
    apply_serial, _, finder = _apply_managed_only(console, **kwargs)

    finder.assert_not_called()
    assert "opnsense" not in apply_serial.call_args.args[2]


def _forget_orchestrator(
    console: Console, tf_runner: MagicMock, resources: list[ResourceConfig], provider: MagicMock
) -> tuple[DestroyOrchestrator, MagicMock]:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 50
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    providers = cast("dict[str, ProviderBase]", {"proxmox": provider})
    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: (resources, {"proxmox": resources}),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"][:1], len(resources))
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})
    return orchestrator, event_manager


def _forget_runner() -> MagicMock:
    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True})
    tf_runner.verify_destroyed = MagicMock(return_value=[])
    # Set explicitly: runtime protocols use static lookup, which misses MagicMock's
    # auto-created attributes.
    tf_runner.forget_kept_on_destroy = MagicMock(return_value=[])
    return tf_runner


def test_destroy_forgets_kept_resources_before_destroy(console: Console) -> None:
    """forget_kept_on_destroy gets the batch resources and runs before runner.destroy (#1349)."""
    tf_runner = _forget_runner()
    parent = MagicMock()
    parent.attach_mock(tf_runner.forget_kept_on_destroy, "forget")
    parent.attach_mock(tf_runner.destroy, "tf_destroy")
    provider = MagicMock()
    resources = [_resource("vm1"), _resource("vm2")]
    orchestrator, _ = _forget_orchestrator(console, tf_runner, resources, provider)

    orchestrator.destroy(
        env_name="dev", resource_filter=None, auto_approve=True, confirm_callback=lambda: True
    )

    # The batch is narrowed to the first resource, as a filter would do.
    tf_runner.forget_kept_on_destroy.assert_called_once_with(provider, resources[:1])
    names = [c[0] for c in parent.mock_calls]
    assert names.index("forget") < names.index("tf_destroy")


def test_destroy_forget_failure_skips_destroy(console: Console) -> None:
    """A TerraformError from the forget step stops the destroy and emits RUNNER_FAILED."""
    from infrafoundry.core.exceptions import TerraformError

    tf_runner = _forget_runner()
    tf_runner.forget_kept_on_destroy.side_effect = TerraformError("cannot remove from state")
    orchestrator, event_manager = _forget_orchestrator(
        console, tf_runner, [_resource("vm1")], MagicMock()
    )

    with pytest.raises(TerraformError):
        orchestrator.destroy(
            env_name="dev", resource_filter=None, auto_approve=True, confirm_callback=lambda: True
        )

    tf_runner.destroy.assert_not_called()
    emitted = [c[0][0] for c in event_manager.emit_event.call_args_list]
    assert EventType.RUNNER_FAILED in emitted


def test_destroy_skips_forget_when_runner_lacks_method(console: Console) -> None:
    """A runner without forget_kept_on_destroy still destroys."""
    tf_runner = MagicMock(spec=["priority", "is_iac_runner", "destroy"])
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = MagicMock(return_value={"success": True, "exit_code": 0})
    orchestrator, _ = _forget_orchestrator(console, tf_runner, [_resource("vm1")], MagicMock())

    orchestrator.destroy(
        env_name="dev", resource_filter=None, auto_approve=True, confirm_callback=lambda: True
    )

    tf_runner.destroy.assert_called_once()


# ---------------------------------------------------------------------------
# Provider plan notes — issue #1374
# ---------------------------------------------------------------------------


def test_plan_prints_provider_plan_notes_after_runner_summary() -> None:
    """Hook lines are printed verbatim, without markup, after the runner summary."""
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=MagicMock(), runner_output="x"
    )
    provider = orchestrator._get_providers()["proxmox"]
    provider.get_plan_notes = MagicMock(return_value=["note [a]", "second"])

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    prints = _print_strings(console_mock)
    assert prints.index("note [a]") > prints.index(
        "  [dim]terraform: 21 to add, 0 to change, 0 to destroy[/dim]"
    )
    call = next(c for c in console_mock.print.call_args_list if c.args and c.args[0] == "note [a]")
    assert call.kwargs == {"markup": False, "highlight": False}
    assert "second" in prints


def test_plan_mock_provider_prints_no_plan_notes() -> None:
    """A MagicMock provider's auto-attribute hook adds no output."""
    orchestrator, console_mock, _ = _build_plan_orchestrator_with_runner(
        runner=MagicMock(), runner_output="x"
    )

    orchestrator.plan(env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False)

    assert not any("MagicMock" in p for p in _print_strings(console_mock))


def test_plan_dry_run_skips_plan_notes() -> None:
    """A dry run makes no provider calls, so the hook is not invoked."""
    orchestrator, _, _ = _build_plan_orchestrator_with_runner(runner=MagicMock(), runner_output="x")
    provider = orchestrator._get_providers()["proxmox"]
    provider.get_plan_notes = MagicMock(return_value=["note"])

    orchestrator.plan(env_name="dev", dry_run=True, resource_filter=None, enforce_policies=False)

    provider.get_plan_notes.assert_not_called()


def test_plan_notes_receive_full_resource_list_with_filter() -> None:
    """With a resource filter the hook still gets the full provider resource list."""
    orchestrator, _, _ = _build_plan_orchestrator_with_runner(runner=MagicMock(), runner_output="x")
    provider = orchestrator._get_providers()["proxmox"]
    provider.get_plan_notes = MagicMock(return_value=[])

    orchestrator.plan(
        env_name="dev", dry_run=False, resource_filter=["vm1"], enforce_policies=False
    )

    provider.get_plan_notes.assert_called_once()
    assert [r.name for r in provider.get_plan_notes.call_args.args[0]] == ["vm1"]


def _emitted(event_manager: MagicMock, event_type: EventType) -> dict[str, Any]:
    """Return the kwargs of the single emit_event call for event_type."""
    calls = [c for c in event_manager.emit_event.call_args_list if c.args[0] == event_type]
    assert len(calls) == 1
    return dict(calls[0].kwargs)


def test_apply_emits_workflow_events_with_full_scope(console: Console) -> None:
    """Apply passes -r and -P scope into BEFORE_APPLY and AFTER_APPLY."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 104
    event_manager = MagicMock()
    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: ([_resource("vm1")], {"proxmox": [_resource("vm1")]}),
        apply_serial=MagicMock(return_value={"proxmox": {"success": True}}),
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
        load_environment=lambda _: _make_env_config_with_events({}),
    )

    orchestrator.apply(
        env_name="dev",
        resource_filter=["vm1"],
        auto_approve=True,
        parallel=False,
        max_workers=1,
        provider_filter=["proxmox"],
    )

    for event_type in (EventType.BEFORE_APPLY, EventType.AFTER_APPLY):
        kwargs = _emitted(event_manager, event_type)
        assert kwargs["target_resources"] == ["vm1"]
        assert kwargs["provider_filter"] == ["proxmox"]


def test_destroy_emits_workflow_events_with_full_scope(console: Console) -> None:
    """Destroy passes -r and -P scope into BEFORE_DESTROY and AFTER_DESTROY."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 105
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}
    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: ([], {"proxmox": []}),
        iter_provider_batches=lambda rbp, filt, rev, env: [ProviderResourceBatch("proxmox", [], 0)],
        get_current_user=lambda: "tester",
        load_environment=lambda _: _make_env_config_with_events({}),
    )

    orchestrator.destroy(
        env_name="dev",
        resource_filter=["node-a"],
        auto_approve=True,
        confirm_callback=lambda: True,
        provider_filter=["proxmox"],
    )

    for event_type in (EventType.BEFORE_DESTROY, EventType.AFTER_DESTROY):
        kwargs = _emitted(event_manager, event_type)
        assert kwargs["target_resources"] == ["node-a"]
        assert kwargs["provider_filter"] == ["proxmox"]


def test_plan_emits_workflow_events_with_full_scope(console: Console) -> None:
    """Plan passes -r and -P scope into BEFORE_PLAN and AFTER_PLAN."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 106
    event_manager = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}
    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: ([_resource("vm1")], {"proxmox": [_resource("vm1")]}),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
        load_environment=lambda _: _make_env_config_with_events({}),
    )

    orchestrator.plan(
        env_name="dev",
        dry_run=True,
        resource_filter=["vm1"],
        enforce_policies=False,
        provider_filter=["proxmox"],
    )

    for event_type in (EventType.BEFORE_PLAN, EventType.AFTER_PLAN):
        kwargs = _emitted(event_manager, event_type)
        assert kwargs["target_resources"] == ["vm1"]
        assert kwargs["provider_filter"] == ["proxmox"]


# --- BEFORE_* events fire after package handlers are registered (#1405) ---


def _before_handler_config(
    event: str, package_resources: list[str] | None = None
) -> dict[str, list[dict[str, Any]]]:
    handler: dict[str, Any] = {
        "type": "python",
        "module": "dummy",
        "function": "handler",
        "_package": "pkg",
    }
    if package_resources is not None:
        handler["_package_resources"] = package_resources
    return {event: [handler]}


def _count_python_handler_runs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Patch PythonHandler.execute and return the list of event names it ran for."""
    runs: list[str] = []

    def fake_execute(self: PythonHandler, context: EventContext) -> EventResult:
        runs.append(str(context.event_type.value))
        return EventResult()

    monkeypatch.setattr(PythonHandler, "execute", fake_execute)
    return runs


def _make_plan_orchestrator(
    console: Console,
    bus: UnifiedEventBus,
    load_resources: Any,
    env_config: EnvironmentConfig | None = None,
) -> PlanOrchestrator:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 107
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}
    config = env_config or _make_env_config_with_events({})
    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        bus,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
        load_environment=lambda _: config,
    )
    return orchestrator


def _make_apply_orchestrator(
    console: Console,
    bus: UnifiedEventBus,
    load_resources: Any,
    env_config: EnvironmentConfig | None = None,
) -> ApplyOrchestrator:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 108
    config = env_config or _make_env_config_with_events({})
    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        bus,
        load_resources,
        apply_serial=MagicMock(return_value={"proxmox": {"success": True}}),
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
        load_environment=lambda _: config,
    )
    return orchestrator


def _make_destroy_orchestrator(
    console: Console,
    bus: UnifiedEventBus,
    load_resources: Any,
    env_config: EnvironmentConfig | None = None,
) -> DestroyOrchestrator:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 109
    state_manager.track_resource.return_value = MagicMock(id=1, terraform_id=None)
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = []
    providers: dict[str, ProviderBase] = {"proxmox": MagicMock()}
    config = env_config or _make_env_config_with_events({})
    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        bus,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=load_resources,
        iter_provider_batches=lambda rbp, filt, rev, env: [ProviderResourceBatch("proxmox", [], 0)],
        get_current_user=lambda: "tester",
        load_environment=lambda _: config,
    )
    return orchestrator


def _registering_loader(
    bus: UnifiedEventBus, package_events: dict[str, Any], calls: list[str] | None = None
) -> Any:
    """Return a load_resources callback that registers package events like the real one."""

    def load(env: str) -> Any:
        if calls is not None:
            calls.append(env)
        bus.load_config(package_events)
        return ([_resource("vm1")], {"proxmox": [_resource("vm1")]})

    return load


def _run_plan(orchestrator: PlanOrchestrator) -> None:
    orchestrator.plan(env_name="dev", dry_run=True, resource_filter=None, enforce_policies=False)


def _run_apply(orchestrator: ApplyOrchestrator) -> None:
    orchestrator.apply(
        env_name="dev", resource_filter=None, auto_approve=True, parallel=False, max_workers=1
    )


def _run_whole_destroy(orchestrator: DestroyOrchestrator, resource_filter: Any = None) -> None:
    orchestrator.destroy(
        env_name="dev",
        resource_filter=resource_filter,
        auto_approve=True,
        confirm_callback=lambda: True,
    )


def test_whole_env_plan_runs_package_before_plan_once(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A whole-environment plan runs a package before_plan handler exactly once."""
    runs = _count_python_handler_runs(monkeypatch)
    bus = UnifiedEventBus()
    loader = _registering_loader(bus, _before_handler_config("before_plan"))

    _run_plan(_make_plan_orchestrator(console, bus, loader))

    assert runs == ["before_plan"]


def test_whole_env_apply_runs_package_before_apply_once(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A whole-environment apply runs a package before_apply handler exactly once."""
    runs = _count_python_handler_runs(monkeypatch)
    bus = UnifiedEventBus()
    loader = _registering_loader(bus, _before_handler_config("before_apply"))

    _run_apply(_make_apply_orchestrator(console, bus, loader))

    assert runs == ["before_apply"]


def test_whole_env_destroy_runs_package_before_destroy_once(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A whole-environment destroy runs a package before_destroy handler exactly once."""
    runs = _count_python_handler_runs(monkeypatch)
    bus = UnifiedEventBus()
    loader = _registering_loader(bus, _before_handler_config("before_destroy"))

    _run_whole_destroy(_make_destroy_orchestrator(console, bus, loader))

    assert runs == ["before_destroy"]


def test_filtered_destroy_loads_twice_but_runs_package_handler_once(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """destroy -r of a package resource loads twice yet registers the handler once."""
    runs = _count_python_handler_runs(monkeypatch)
    bus = UnifiedEventBus()
    calls: list[str] = []
    loader = _registering_loader(
        bus, _before_handler_config("before_destroy", ["vm1"]), calls=calls
    )

    _run_whole_destroy(_make_destroy_orchestrator(console, bus, loader), ["vm1"])

    assert len(calls) == 2
    assert runs == ["before_destroy"]


def test_filtered_destroy_of_other_resource_skips_package_handler(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """destroy -r of a resource outside the package keeps the #1403 scoping."""
    runs = _count_python_handler_runs(monkeypatch)
    bus = UnifiedEventBus()
    other = _resource("other")

    def load(env: str) -> Any:
        bus.load_config(_before_handler_config("before_destroy", ["vm1"]))
        return ([other], {"proxmox": [other]})

    _run_whole_destroy(_make_destroy_orchestrator(console, bus, load), ["other"])

    assert runs == []


def test_plan_then_apply_on_same_bus_does_not_accumulate_handlers(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan then apply (as Orchestrator.apply does) runs each before_* handler once."""
    runs = _count_python_handler_runs(monkeypatch)
    bus = UnifiedEventBus()
    events = {
        **_before_handler_config("before_plan"),
        **_before_handler_config("before_apply"),
    }
    loader = _registering_loader(bus, events)

    _run_plan(_make_plan_orchestrator(console, bus, loader))
    _run_apply(_make_apply_orchestrator(console, bus, loader))

    assert sorted(runs) == ["before_apply", "before_plan"]


def test_env_level_before_destroy_handler_runs_on_fresh_bus(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An env-config before_destroy handler runs on the first call of a fresh process."""
    runs = _count_python_handler_runs(monkeypatch)
    bus = UnifiedEventBus()
    env_config = _make_env_config_with_events(
        {
            "before_destroy": [
                {"type": "python", "module": "dummy", "function": "handler"},
            ]
        }
    )

    def loader(env: str) -> tuple[list[ResourceConfig], dict[str, list[ResourceConfig]]]:
        return [_resource("vm1")], {"proxmox": [_resource("vm1")]}

    _run_whole_destroy(_make_destroy_orchestrator(console, bus, loader, env_config))

    assert runs == ["before_destroy"]


@pytest.mark.parametrize(
    ("builder", "runner", "before", "failed"),
    [
        (_make_plan_orchestrator, _run_plan, EventType.BEFORE_PLAN, EventType.PLAN_FAILED),
        (_make_apply_orchestrator, _run_apply, EventType.BEFORE_APPLY, EventType.APPLY_FAILED),
        (
            _make_destroy_orchestrator,
            _run_whole_destroy,
            EventType.BEFORE_DESTROY,
            EventType.DESTROY_FAILED,
        ),
    ],
)
def test_resource_load_failure_skips_before_event_and_marks_failed(
    console: Console,
    builder: Any,
    runner: Any,
    before: EventType,
    failed: EventType,
) -> None:
    """A load failure marks the deployment FAILED and emits *_FAILED without BEFORE_*."""
    event_manager = MagicMock()
    event_manager.emit_event.return_value = []

    def load(env: str) -> Any:
        raise ValueError("bad yaml")

    orchestrator = builder(console, event_manager, load)

    with pytest.raises(ValueError, match="bad yaml"):
        runner(orchestrator)

    emitted = [c.args[0] for c in event_manager.emit_event.call_args_list]
    assert before not in emitted
    assert failed in emitted
    update = cast("MagicMock", orchestrator.state_manager.update_deployment_status)
    assert DeploymentStatus.FAILED in [c.args[1] for c in update.call_args_list]


def test_aborting_before_plan_handler_raises_and_marks_failed(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An aborting BEFORE_PLAN handler raises EventAbortedError and fails the deployment."""

    def fake_execute(self: PythonHandler, context: EventContext) -> EventResult:
        return EventResult(success=False, abort=True, reason="no", handler_name="h")

    monkeypatch.setattr(PythonHandler, "execute", fake_execute)
    bus = UnifiedEventBus()
    loader = _registering_loader(bus, _before_handler_config("before_plan"))
    orchestrator = _make_plan_orchestrator(console, bus, loader)

    with pytest.raises(EventAbortedError):
        _run_plan(orchestrator)

    update = cast("MagicMock", orchestrator.state_manager.update_deployment_status)
    assert DeploymentStatus.FAILED in [c.args[1] for c in update.call_args_list]


# --- plan must not demote already-deployed resources to PLANNED (#1417) ---


def _track_plan(
    console: Console, tmp_path: Path, seed: list[str], resource: ResourceConfig
) -> tuple[Any, MagicMock, int]:
    """Seed rows (``active``/``deleted``), run ``_track_planned_resources``.

    Returns ``(state_manager, event_manager, deployment_id)``.
    """
    from infrafoundry.core.state import ResourceState, StateManager

    state_manager = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    state_manager.initialize()
    deployment_id = state_manager.create_deployment("dev", "apply")
    for state in seed:
        state_manager.track_resource(
            deployment_id=deployment_id,
            environment="dev",
            provider="proxmox",
            resource_type=resource.type,
            name=resource.name,
            state=ResourceState(state),
        )
    event_manager = MagicMock()
    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        event_manager,
        MagicMock(),
        get_providers=dict,
        load_resources=MagicMock(),
        iter_provider_batches=MagicMock(),
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )
    plan_id = state_manager.create_deployment("dev", "plan")
    managed_rows = state_manager.get_managed_resources("dev", "proxmox")
    orchestrator._track_planned_resources(plan_id, "dev", "proxmox", [resource], managed_rows)
    return state_manager, event_manager, plan_id


def _states(state_manager: Any) -> list[str]:
    rows = sorted(state_manager.get_resources("dev", "proxmox"), key=lambda r: r.id)
    return [row.state.value for row in rows]


def test_plan_after_apply_keeps_resource_active(console: Console, tmp_path: Path) -> None:
    state_manager, event_manager, _ = _track_plan(console, tmp_path, ["active"], _resource("vm1"))

    assert _states(state_manager) == ["active"]
    assert [r.name for r in state_manager.get_managed_resources("dev", "proxmox")] == ["vm1"]
    event_manager.emit_event.assert_not_called()


def test_plan_of_new_resource_records_planned(console: Console, tmp_path: Path) -> None:
    state_manager, event_manager, _ = _track_plan(console, tmp_path, [], _resource("vm1"))

    assert _states(state_manager) == ["planned"]
    assert event_manager.emit_event.call_args[0][0] == EventType.RESOURCE_PLANNED


def test_plan_of_destroyed_resource_records_planned(console: Console, tmp_path: Path) -> None:
    state_manager, _, _ = _track_plan(console, tmp_path, ["active", "deleted"], _resource("vm1"))

    assert _states(state_manager) == ["active", "deleted", "planned"]


def _failed_destroy_orchestrator(
    console: Console, destroy: Any
) -> tuple[DestroyOrchestrator, MagicMock, MagicMock]:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 50
    ids = iter([11, 12])
    state_manager.track_resource.side_effect = lambda **kw: MagicMock(
        id=next(ids), terraform_id=None
    )
    event_manager = MagicMock()

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.is_iac_runner = True
    tf_runner.destroy = destroy
    tf_runner.verify_destroyed = MagicMock(return_value=[])

    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    providers = cast("dict[str, ProviderBase]", {"proxmox": MagicMock()})
    resources = [_resource("vm1"), _resource("vm2")]

    orchestrator = DestroyOrchestrator(
        console,
        state_manager,
        event_manager,
        runner_registry,
        get_providers=lambda: providers,
        load_resources=lambda env: (resources, {"proxmox": resources}),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch("proxmox", rbp["proxmox"], 1)
        ],
        get_current_user=lambda: "tester",
    )
    orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": tf_runner})
    return orchestrator, state_manager, event_manager


def _run_failed_destroy(orchestrator: DestroyOrchestrator) -> None:
    orchestrator.destroy(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        confirm_callback=lambda: True,
    )


def _assert_rows_marked_error(state_manager: MagicMock, event_manager: MagicMock) -> None:
    calls = state_manager.update_resource_state.call_args_list
    error_ids = [c.kwargs["resource_id"] for c in calls if c.kwargs["state"] == ResourceState.ERROR]
    assert sorted(error_ids) == [11, 12]
    assert not any(c.kwargs["state"] == ResourceState.DELETED for c in calls)
    failed = [
        c for c in event_manager.emit_event.call_args_list if c[0][0] == EventType.RESOURCE_FAILED
    ]
    assert sorted(c[0][2]["name"] for c in failed) == ["vm1", "vm2"]
    assert all(c.kwargs["resource_scoped"] is True for c in failed)
    assert all(c.kwargs["target_resources"] == [c[0][2]["name"]] for c in failed)


def test_destroy_marks_deleting_rows_error_when_runner_raises(console: Console) -> None:
    """A runner that raises leaves no DELETING rows: they become ERROR (#1420)."""
    orchestrator, state_manager, event_manager = _failed_destroy_orchestrator(
        console, MagicMock(side_effect=RuntimeError("boom"))
    )

    with pytest.raises(RuntimeError, match="boom"):
        _run_failed_destroy(orchestrator)

    _assert_rows_marked_error(state_manager, event_manager)


def test_destroy_marks_deleting_rows_error_when_runner_reports_failure(
    console: Console,
) -> None:
    """A runner returning success=False leaves no DELETING rows (#1420)."""
    from infrafoundry.core.exceptions import TerraformError

    orchestrator, state_manager, event_manager = _failed_destroy_orchestrator(
        console,
        MagicMock(return_value={"success": False, "exit_code": 1, "error": "nope"}),
    )

    with pytest.raises(TerraformError):
        _run_failed_destroy(orchestrator)

    _assert_rows_marked_error(state_manager, event_manager)


def test_destroy_state_failure_while_marking_does_not_mask_runner_error(
    console: Console,
) -> None:
    """A state error while marking ERROR is swallowed; the runner's error propagates."""
    orchestrator, state_manager, _ = _failed_destroy_orchestrator(
        console, MagicMock(side_effect=RuntimeError("boom"))
    )
    state_manager.update_resource_state.side_effect = OSError("db locked")

    with pytest.raises(RuntimeError, match="boom"):
        _run_failed_destroy(orchestrator)


# ---------------------------------------------------------------------------
# Tailnet cleanup when an apply deletes or replaces an instance (#1771)
# ---------------------------------------------------------------------------

_TAILSCALE_OAUTH = {
    "auth": {
        "oauth": {
            "client_id_secret": "tailscale.oauth_client_id",
            "client_secret_secret": "tailscale.oauth_client_secret",
        }
    },
    "advertise_tags": ["tag:example"],
}


def _planned_delete_plan(address: str, resource_name: str) -> tuple[Any, MagicMock, MagicMock]:
    """A PlanOrchestrator whose runner plan reports one planned delete for a VM."""
    orchestrator, console_mock, runner = _build_plan_orchestrator_with_runner(
        runner=MagicMock(), runner_output="Plan: 1 to add, 0 to change, 1 to destroy."
    )
    runner.plan.return_value = {
        "success": True,
        "output": "x",
        "planned_deletes": [
            {"address": address, "action": "delete", "resource_name": resource_name}
        ],
    }
    vm = ResourceConfig(
        name="vm1", provider="proxmox", type="vm", config={"tailscale": _TAILSCALE_OAUTH}
    )
    orchestrator._load_resources = lambda env: ([vm], {"proxmox": [vm]})
    provider = orchestrator._get_providers()["proxmox"]
    provider.get_terraform_resource_types.return_value = {"vm": ["proxmox_virtual_environment_vm"]}
    return orchestrator, console_mock, runner


def test_plan_records_planned_deletes_and_previews_without_removing() -> None:
    orchestrator, console_mock, _ = _planned_delete_plan(
        "proxmox_virtual_environment_vm.vm1", "vm1"
    )

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        results = orchestrator.plan(
            env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False
        )

    assert results["proxmox"]["planned_deletes"] == ["vm1"]
    assert any("is removed before apply replaces it" in p for p in _print_strings(console_mock))
    remove.assert_not_called()


def test_plan_ignores_planned_delete_of_a_helper_resource() -> None:
    orchestrator, _, _ = _planned_delete_plan(
        "proxmox_virtual_environment_file.cloud_init_vm1", "vm1"
    )

    results = orchestrator.plan(
        env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False
    )

    assert "planned_deletes" not in results["proxmox"]


def test_plan_dry_run_has_no_planned_deletes() -> None:
    orchestrator, _, runner = _planned_delete_plan("proxmox_virtual_environment_vm.vm1", "vm1")

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        results = orchestrator.plan(
            env_name="dev", dry_run=True, resource_filter=None, enforce_policies=False
        )

    assert "planned_deletes" not in results["proxmox"]
    runner.plan.assert_not_called()
    remove.assert_not_called()


def _tailnet_apply(
    console: Console,
    order: list[str],
    *,
    tailscale: dict[str, Any] | None = None,
    providers: tuple[str, ...] = ("aws",),
    fail_provider: str | None = None,
) -> ApplyOrchestrator:
    """An apply of AWS instances ``node-a`` and ``node-b`` carrying a ``tailscale:`` block."""
    block = _TAILSCALE_OAUTH if tailscale is None else tailscale
    by_provider = {
        pid: [
            ResourceConfig(name=n, provider=pid, type="instance", config={"tailscale": block})
            for n in ("node-a", "node-b")
        ]
        for pid in providers
    }
    everything = [r for rs in by_provider.values() for r in rs]
    env_config = EnvironmentConfig(
        name="dev", secrets={"tailscale": {"oauth_client_id": "x", "oauth_client_secret": "y"}}
    )

    def _applied(label: str) -> Any:
        def _run(*args: Any, **kwargs: Any) -> dict[str, Any]:
            # Like the executor: the hook runs per provider just before it is applied.
            hook = kwargs.get("before_provider")
            wanted = args[3]  # the resource filter
            for pid, all_of_them in by_provider.items():
                resources = [r for r in all_of_them if not wanted or r.name in wanted]
                if hook is not None and resources:
                    hook(pid, resources)
                order.append(f"{label}:{pid}")
                if pid == fail_provider:
                    raise RuntimeError("boom")
            return {pid: {"success": True} for pid in by_provider}

        return _run

    return ApplyOrchestrator(
        console,
        MagicMock(**{"create_deployment.return_value": 40}),
        MagicMock(),
        lambda env: (everything, by_provider),
        apply_serial=MagicMock(side_effect=_applied("apply_serial")),
        apply_parallel=MagicMock(side_effect=_applied("apply_parallel")),
        get_current_user=lambda: "tester",
        load_environment=lambda _: env_config,
    )


def _apply(
    orchestrator: ApplyOrchestrator,
    planned: dict[str, list[str]] | None,
    *,
    parallel: bool = False,
    resource_filter: list[str] | None = None,
) -> None:
    orchestrator.apply(
        env_name="dev",
        resource_filter=resource_filter,
        auto_approve=True,
        parallel=parallel,
        max_workers=2,
        planned_deletes=planned,
    )


def _recording_remove(order: list[str]) -> Any:
    def _remove(*args: Any, **kwargs: Any) -> MagicMock:
        order.append("remove")
        return MagicMock(removed=[], skipped=[], warnings=[])

    return patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices", _remove)


def test_apply_removes_tailnet_device_of_replaced_instance_before_applying(
    console: Console,
) -> None:
    order: list[str] = []
    orchestrator = _tailnet_apply(console, order)

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:

        def _remove(*args: Any, **kwargs: Any) -> MagicMock:
            order.append("remove")
            return MagicMock(removed=[], skipped=[], warnings=[])

        remove.side_effect = _remove
        _apply(orchestrator, {"aws": ["node-a"]})

    remove.assert_called_once()
    targets, secrets = remove.call_args.args
    assert [t.resource_name for t in targets] == ["node-a"]
    assert secrets == {"tailscale": {"oauth_client_id": "x", "oauth_client_secret": "y"}}
    assert order == ["remove", "apply_serial:aws"]


def test_apply_removes_tailnet_device_before_a_parallel_apply(console: Console) -> None:
    order: list[str] = []
    orchestrator = _tailnet_apply(console, order, providers=("aws", "oci"))

    with _recording_remove(order):
        _apply(orchestrator, {"aws": ["node-a"]}, parallel=True)

    assert order == ["remove", "apply_parallel:aws", "apply_parallel:oci"]


def test_apply_removes_the_device_only_before_its_own_provider(console: Console) -> None:
    order: list[str] = []
    orchestrator = _tailnet_apply(console, order, providers=("aws", "oci"))

    with _recording_remove(order):
        _apply(orchestrator, {"oci": ["node-a"]})

    assert order == ["apply_serial:aws", "remove", "apply_serial:oci"]


def test_apply_keeps_the_device_when_an_earlier_provider_fails(console: Console) -> None:
    order: list[str] = []
    orchestrator = _tailnet_apply(console, order, providers=("aws", "oci"), fail_provider="aws")

    with _recording_remove(order), pytest.raises(RuntimeError, match="boom"):
        _apply(orchestrator, {"oci": ["node-a"]})

    assert order == ["apply_serial:aws"]


def test_apply_without_planned_deletes_removes_nothing(console: Console) -> None:
    order: list[str] = []
    orchestrator = _tailnet_apply(console, order)

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        _apply(orchestrator, None)

    remove.assert_not_called()
    assert order == ["apply_serial:aws"]


def test_apply_skips_cleanup_when_remove_on_destroy_is_false() -> None:
    from io import StringIO

    buf = StringIO()
    order: list[str] = []
    orchestrator = _tailnet_apply(
        Console(file=buf, width=200),
        order,
        tailscale={**_TAILSCALE_OAUTH, "remove_on_destroy": False},
    )

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        _apply(orchestrator, {"aws": ["node-a"]})

    remove.assert_not_called()
    assert "remove_on_destroy is false" in buf.getvalue()


def test_apply_skips_cleanup_in_auth_key_mode() -> None:
    from io import StringIO

    buf = StringIO()
    order: list[str] = []
    orchestrator = _tailnet_apply(
        Console(file=buf, width=200),
        order,
        tailscale={"auth": {"auth_key_secret": "tailscale.auth_key"}},
    )

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        _apply(orchestrator, {"aws": ["node-a"]})

    remove.assert_not_called()
    assert "auth key cannot call the Tailscale API" in buf.getvalue()


def test_apply_tailnet_removal_failure_is_only_a_warning() -> None:
    from io import StringIO

    buf = StringIO()
    order: list[str] = []
    orchestrator = _tailnet_apply(Console(file=buf, width=200), order)

    with patch(
        "infrafoundry.core.orchestrator_workflows.remove_tailnet_devices",
        side_effect=RuntimeError("boom"),
    ):
        _apply(orchestrator, {"aws": ["node-a"]})

    assert order == ["apply_serial:aws"]
    status = cast(MagicMock, orchestrator.state_manager).update_deployment_status
    status.assert_called_with(40, DeploymentStatus.COMPLETED)
    assert "tailnet cleanup failed" in buf.getvalue()


def test_apply_does_not_clean_up_a_resource_the_filter_excludes(console: Console) -> None:
    order: list[str] = []
    orchestrator = _tailnet_apply(console, order)

    with patch("infrafoundry.core.orchestrator_workflows.remove_tailnet_devices") as remove:
        _apply(orchestrator, {"aws": ["node-a"]}, resource_filter=["node-b"])

    remove.assert_not_called()


def test_plan_orchestrator_warns_about_a_changed_first_boot_address() -> None:
    """A dry-run plan reports a marked input that differs from the recorded value (#1928)."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 2
    state_manager.get_managed_resources.return_value = [
        SimpleNamespace(
            resource_type="vm",
            name="vm-a",
            config={},
            extra_data={"guest_addresses": {"mgmt_ip": "192.0.2.10"}},
        )
    ]
    vm = ResourceConfig(
        name="vm-a",
        type="vm",
        provider="proxmox",
        config={},
        package_variables={"mgmt_ip": "192.0.2.20"},
        guest_address_inputs={"mgmt_ip": None},
        package_path="proxmox/pkg-a",
    )
    console = Console(record=True, width=200)
    orchestrator = PlanOrchestrator(
        console,
        state_manager,
        MagicMock(),
        MagicMock(),
        get_providers=lambda: {"proxmox": MagicMock()},
        load_resources=lambda env: ([vm], {"proxmox": [vm]}),
        iter_provider_batches=lambda resources_by_provider, filt, reverse, env_name: [
            ProviderResourceBatch("proxmox", resources_by_provider["proxmox"], 1)
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
    )

    orchestrator.plan(env_name="dev", dry_run=True, resource_filter=None, enforce_policies=False)

    assert "mgmt_ip configured 192.0.2.20 differs from the deployed 192.0.2.10" in (
        console.export_text()
    )
    state_manager.get_managed_resources.assert_called_once_with("dev", "proxmox")


def _run_handler_orchestrator(
    console: Console,
    *,
    run_result: EventResult | None = None,
    parallel_calls: MagicMock | None = None,
) -> tuple[ApplyOrchestrator, MagicMock, MagicMock]:
    """ApplyOrchestrator over two providers where ``pkg`` owns vm1 (proxmox) only."""
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 77
    event_manager = MagicMock()
    vm1 = _resource("vm1", provider="proxmox")
    vm1.package_variables = {"v": 1}
    vm2 = _resource("vm2", provider="proxmox")
    vm2.package_variables = {"v": 2}
    other = _resource("fw1", provider="opnsense", type_="firewall_rule")
    by_provider = {"proxmox": [vm1, vm2], "opnsense": [other]}
    order: list[str] = []

    def run_handler(*args: Any, **kwargs: Any) -> EventResult:
        order.append("handler")
        return run_result or EventResult(success=True)

    event_manager.run_handler.side_effect = run_handler

    def apply_serial(*args: Any, **kwargs: Any) -> dict[str, Any]:
        order.append("apply")
        return {}

    state_manager.update_deployment_status.side_effect = lambda *a, **k: order.append("status")
    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        event_manager,
        lambda env: ([vm1, vm2, other], by_provider),
        apply_serial=apply_serial,
        apply_parallel=parallel_calls or MagicMock(side_effect=apply_serial),
        get_current_user=lambda: "tester",
    )
    state_manager.order = order
    return orchestrator, state_manager, event_manager


def _forced() -> RunHandler:
    return RunHandler(
        "on_create",
        EventType.RESOURCE_CREATED,
        {
            "name": "setup",
            "type": "script",
            "script": "s.sh",
            "_package": "pkg",
            "_package_resources": ["vm1", "vm2"],
            "_package_providers": ["proxmox"],
        },
    )


def test_apply_run_handlers_run_after_apply_before_completed(console: Console) -> None:
    orchestrator, state_manager, event_manager = _run_handler_orchestrator(console)

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
        package_filter="pkg",
        run_handlers=[_forced()],
    )

    # One run per package-variables group, with the group's resources and variables.
    contexts = [c.args[2] for c in event_manager.run_handler.call_args_list]
    assert [(c.target_resources, c.package_variables) for c in contexts] == [
        (["vm1"], {"v": 1}),
        (["vm2"], {"v": 2}),
    ]
    assert all(c.deployment_id == 77 and c.package_filter == "pkg" for c in contexts)
    assert event_manager.run_handler.call_args_list[0].args[0] is EventType.RESOURCE_CREATED
    order = state_manager.order
    assert order.index("apply") < order.index("handler") < order.index("status")
    state_manager.update_deployment_status.assert_called_with(77, DeploymentStatus.COMPLETED)


def test_apply_run_handlers_abort_marks_failed(console: Console) -> None:
    orchestrator, state_manager, _em = _run_handler_orchestrator(
        console, run_result=EventResult(success=False, reason="boom", abort=True)
    )

    with pytest.raises(EventAbortedError):
        orchestrator.apply(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            parallel=False,
            max_workers=1,
            run_handlers=[_forced()],
        )

    status_args = state_manager.update_deployment_status.call_args.args
    assert status_args[1] is DeploymentStatus.FAILED


def test_apply_run_handlers_non_aborting_failure_completes(console: Console) -> None:
    orchestrator, state_manager, _em = _run_handler_orchestrator(
        console, run_result=EventResult(success=False, reason="soft", abort=False)
    )

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
        run_handlers=[_forced()],
    )

    state_manager.update_deployment_status.assert_called_with(77, DeploymentStatus.COMPLETED)


def test_apply_without_run_handlers_runs_none(console: Console) -> None:
    orchestrator, _sm, event_manager = _run_handler_orchestrator(console)

    orchestrator.apply(
        env_name="dev", resource_filter=None, auto_approve=True, parallel=False, max_workers=1
    )

    event_manager.run_handler.assert_not_called()


def test_apply_run_handlers_also_run_on_parallel_path(console: Console) -> None:
    orchestrator, _sm, event_manager = _run_handler_orchestrator(console)

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=True,
        max_workers=2,
        run_handlers=[_forced()],
    )

    assert event_manager.run_handler.call_count == 2


def test_apply_run_handlers_skipped_when_package_not_in_apply(console: Console) -> None:
    orchestrator, _sm, event_manager = _run_handler_orchestrator(console)
    handler = RunHandler(
        "on_create",
        EventType.RESOURCE_CREATED,
        {"name": "setup", "_package_resources": ["gone"], "_package_providers": ["proxmox"]},
    )

    orchestrator.apply(
        env_name="dev",
        resource_filter=None,
        auto_approve=True,
        parallel=False,
        max_workers=1,
        run_handlers=[handler],
    )

    event_manager.run_handler.assert_not_called()


# ---------------------------------------------------------------------------
# Handlers that cannot be built fail an apply before it starts (#2035)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("declared_on", ["resource", "config"])
@pytest.mark.parametrize("continue_on_error", [False, True])
def test_apply_with_an_unbuildable_handler_stops_before_anything_changes(
    declared_on: str, continue_on_error: bool
) -> None:
    broken = {"type": "no-such-type", "continue_on_error": continue_on_error}
    resource = _resource("vm1")
    if declared_on == "resource":
        resource.events = {"on_create": [broken]}
    events = UnifiedEventBus()
    seen: list[EventType] = []
    events.subscribe_all(lambda event: seen.append(event.event_type))
    apply_serial = MagicMock(return_value={"proxmox": {"success": True}})
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 42

    def load_resources(_env: str) -> Any:
        if declared_on == "config":
            events.load_config({"on_create": [broken]})
        return [resource], {"proxmox": [resource]}

    orchestrator = ApplyOrchestrator(
        MagicMock(),
        state_manager,
        events,
        load_resources,
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
    )

    def run() -> None:
        orchestrator.apply(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            parallel=False,
            max_workers=1,
        )

    if continue_on_error:
        run()
        apply_serial.assert_called_once()
        assert EventType.BEFORE_APPLY in seen
        return
    with pytest.raises(EventAbortedError, match="Cannot build handler"):
        run()
    apply_serial.assert_not_called()
    assert EventType.BEFORE_APPLY not in seen


# --- stored config holds a marker for package secret values (#2088) ---

_PKG_SECRET = "correct-horse-battery"


def _secret_resource(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        provider="proxmox",
        type="vm",
        config={"name": name, "script": f"export X={_PKG_SECRET}", "memory": 2048},
        package_secrets={"token": _PKG_SECRET},
    )


def test_plan_row_holds_marker_and_live_config_is_unchanged(
    console: Console, tmp_path: Path
) -> None:
    from infrafoundry.core.stored_config import PACKAGE_SECRET_MARKER

    resource = _secret_resource("vm1")
    state_manager, _, _ = _track_plan(console, tmp_path, [], resource)

    (row,) = state_manager.get_resources("dev", "proxmox")
    assert row.config == {"name": "vm1", "script": PACKAGE_SECRET_MARKER, "memory": 2048}
    assert resource.config["script"] == f"export X={_PKG_SECRET}"


def test_destroy_rows_hold_marker(tmp_path: Path) -> None:
    from infrafoundry.core.orchestrator_workflows import DestroyOrchestrator
    from infrafoundry.core.state import StateManager
    from infrafoundry.core.stored_config import PACKAGE_SECRET_MARKER

    state_manager = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    state_manager.initialize()
    deployment_id = state_manager.create_deployment("dev", "destroy")
    fake_self = MagicMock(state_manager=state_manager)
    resource = _secret_resource("vm1")

    DestroyOrchestrator._track_destroying_resources(
        fake_self, deployment_id, "dev", "proxmox", [resource]
    )

    (row,) = state_manager.get_resources("dev", "proxmox")
    assert (row.config or {})["script"] == PACKAGE_SECRET_MARKER
    assert resource.config["script"] == f"export X={_PKG_SECRET}"


def test_rollback_snapshot_has_no_config(tmp_path: Path) -> None:
    from infrafoundry.core.orchestrator_workflows import ApplyOrchestrator
    from infrafoundry.core.state import StateManager

    state_manager = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    state_manager.initialize()
    deployment_id = state_manager.create_deployment("dev", "apply")
    fake_self = MagicMock(state_manager=state_manager)

    ApplyOrchestrator._store_rollback_snapshot(
        fake_self, deployment_id, "dev", [_secret_resource("vm1")]
    )

    (deployment,) = state_manager.get_deployment_history(environment="dev")
    assert (deployment.rollback_data or {})["resources"] == [
        {"provider": "proxmox", "type": "vm", "name": "vm1"}
    ]
    assert _PKG_SECRET not in str(deployment.rollback_data)


def test_managed_row_with_marker_still_derives_its_key(tmp_path: Path) -> None:
    """A stored row with a marker must still be found, and released, by its key."""
    from infrafoundry.core.managed_set import build_managed_resources
    from infrafoundry.core.state import ResourceState, StateManager
    from infrafoundry.core.stored_config import stored_config
    from infrafoundry.providers.opnsense.components._managed import managed_keys
    from infrafoundry.providers.opnsense.services.vlan import vlan_configs_from_resources

    config = {
        "device": "vlan0.10",
        "tag": 10,
        "priority": 0,
        "description": "sample vlan",
        "parent": _PKG_SECRET,
    }
    resource = ResourceConfig(
        name="vlan-one",
        provider="opnsense",
        type="interfaces.vlans",
        config=config,
        package_secrets={"desc": _PKG_SECRET},
    )
    state_manager = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    state_manager.initialize()
    deployment_id = state_manager.create_deployment("dev", "apply")
    state_manager.track_resource(
        deployment_id=deployment_id,
        environment="dev",
        provider="opnsense",
        resource_type=resource.type,
        name=resource.name,
        state=ResourceState.ACTIVE,
        config=stored_config(resource),
    )

    rows = state_manager.get_managed_resources("dev", "opnsense")
    assert (rows[0].config or {})["parent"] == "<package-secret>"
    managed = build_managed_resources(rows, "opnsense")["interfaces.vlans"]
    assert managed_keys(managed, vlan_configs_from_resources, type_name="t") == managed_keys(
        [resource], vlan_configs_from_resources, type_name="t"
    )
