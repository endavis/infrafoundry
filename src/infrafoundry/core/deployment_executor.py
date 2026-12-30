import logging
import os
import traceback
import warnings
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, cast

from rich.console import Console
from rich.markup import escape
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.text import Text

from infrafoundry.core.approved_plan import ApprovedRun
from infrafoundry.core.config.models import IaCTool
from infrafoundry.core.events import EventAbortedError, EventManager, EventType
from infrafoundry.core.events.bus import handler_build_abort
from infrafoundry.core.exceptions import (
    ApplyDeclinedError,
    DeploymentError,
    InfraFoundryError,
    PlanChangedError,
    ResourceFilterError,
)
from infrafoundry.core.execution_planner import ExecutionPlanner
from infrafoundry.core.failed_resources import mark_resources_failed
from infrafoundry.core.guest_address_inputs import (
    guest_address_metadata,
    report_guest_address_input_changes,
)
from infrafoundry.core.managed_set import ReleasedResource, build_managed_resources
from infrafoundry.core.protocols import Applyable, Plannable, StateAware
from infrafoundry.core.provider import ProviderBase, ResourceConfig, group_by_package_variables
from infrafoundry.core.reload_ledger import read_owed_reloads, sync_reload_ledger
from infrafoundry.core.result_types import PlanResult
from infrafoundry.core.runner_results import raise_on_runner_failure
from infrafoundry.core.runners import RunnerRegistry
from infrafoundry.core.runners.base_runner import BaseRunner
from infrafoundry.core.runners.terraform_runner import TerraformRunner
from infrafoundry.core.state import ResourceState, StateManager
from infrafoundry.core.state.pending_on_create import PendingKind, PendingOnCreate
from infrafoundry.core.stored_config import stored_config
from infrafoundry.core.types import ResourceEventData, ResourceOutcome, RunnerEventData

logger = logging.getLogger(__name__)

# Registry keys for mutually exclusive IaC runners
_IAC_TOOL_KEYS = {tool.value for tool in IaCTool}


#: Called with a provider id and its resources just before that provider is applied (#2053).
BeforeProvider = Callable[[str, list[ResourceConfig]], None]


def default_max_workers() -> int:
    """Return the default parallel worker count: the CPU count, or 4 if unknown.

    Returns:
        Number of workers to use when none is configured explicitly.
    """
    return os.cpu_count() or 4


def is_helper_outcome(provider: ProviderBase, outcome: ResourceOutcome) -> bool:
    """Return True when *outcome* is of a helper terraform resource (#1854).

    A helper's terraform name starts with one of the provider's helper prefixes
    (``ova_vm_onboot_<vm>`` helps ``ova_vm_<vm>`` but is not the VM).

    Args:
        provider: Provider whose helper name prefixes decide.
        outcome: Terraform outcome to classify.

    Returns:
        True for an outcome of a helper resource.
    """
    # _name_for_address strips the index and swaps underscores for dashes.
    name = TerraformRunner._name_for_address(outcome.address, {})
    return any(
        name.startswith(prefix.replace("_", "-"))
        for prefix in provider.get_helper_terraform_name_prefixes()
    )


def is_primary_outcome(
    provider: ProviderBase, resource_type: str, outcome: ResourceOutcome
) -> bool:
    """Return True when *outcome* is of the primary terraform resource of a resource.

    The terraform type must map to *resource_type* and the outcome must not be a
    helper's (see :func:`is_helper_outcome`).

    Args:
        provider: Provider whose terraform type mapping and helper prefixes decide.
        resource_type: InfraFoundry type of the configured resource.
        outcome: Terraform outcome to classify.

    Returns:
        True for an outcome of the primary terraform resource.
    """
    tf_type = outcome.address.split(".")[0] if "." in outcome.address else ""
    mapped = {
        infra_type
        for infra_type, tf_types in provider.get_terraform_resource_types().items()
        if tf_type in tf_types
    }
    return resource_type in mapped and not is_helper_outcome(provider, outcome)


def primary_outcomes(
    provider: ProviderBase,
    resources: list[ResourceConfig],
    outcomes: list[ResourceOutcome],
    action: str | None = None,
) -> list[ResourceOutcome]:
    """Keep outcomes of the primary terraform resource of each configured resource.

    Helper resources (cloud-init files and the like) map to no InfraFoundry type
    of the resource they belong to and are dropped.

    Args:
        provider: Provider whose terraform type mapping decides what is primary.
        resources: Configured resources of the provider.
        outcomes: Terraform outcomes to filter.
        action: Keep only this action when given.

    Returns:
        The primary outcomes, in order.
    """
    type_by_name = {r.name: r.type for r in resources}
    primary: list[ResourceOutcome] = []
    for outcome in outcomes:
        if action is not None and outcome.action != action:
            continue
        resource_type = type_by_name.get(outcome.resource_name)
        if resource_type is None:
            continue
        if is_primary_outcome(provider, resource_type, outcome):
            primary.append(outcome)
    return primary


def planned_delete_names(
    provider: ProviderBase, resources: list[ResourceConfig], runner_result: Any
) -> set[str]:
    """Return the primary resources a plan result deletes or replaces (#1771).

    Args:
        provider: Provider whose terraform type mapping decides what is primary.
        resources: Resources the plan covers.
        runner_result: The runner's plan result, whose ``planned_deletes`` are outcome dicts.

    Returns:
        The resource names; empty when the plan deletes nothing.
    """
    raw = runner_result.get("planned_deletes") if isinstance(runner_result, dict) else None
    if not isinstance(raw, list) or not raw:
        return set()
    outcomes = [ResourceOutcome(**d) for d in raw if isinstance(d, dict)]
    return {o.resource_name for o in primary_outcomes(provider, resources, outcomes, "delete")}


def unfinished_deferred(results: Any) -> list[tuple[str, list[str]]]:
    """Return the deferred resources the retry pass left unfinished, per provider (#2099).

    Scans the per-provider results of an apply: a tool whose ``deferred_retry`` holds an
    ``error`` still owes every name it first reported in ``deferred_resources``; one whose
    retry result lists ``deferred_resources`` owes those. Anything else (no retry, a retry
    that finished, a result that is not a dict) owes nothing.

    Args:
        results: What ``Orchestrator.apply`` returned.

    Returns:
        ``(provider, names)`` pairs in result order, names unique, providers with none omitted.
    """
    unfinished: list[tuple[str, list[str]]] = []
    if not isinstance(results, dict):
        return unfinished
    for provider_name, provider_result in results.items():
        if not isinstance(provider_result, dict):
            continue
        names: list[str] = []
        for tool_result in provider_result.values():
            retry = tool_result.get("deferred_retry") if isinstance(tool_result, dict) else None
            if not isinstance(retry, dict):
                continue
            owed = tool_result.get("deferred_resources") if "error" in retry else None
            if owed is None:
                owed = retry.get("deferred_resources")
            if isinstance(owed, list):
                names.extend(str(n) for n in owed if str(n) not in names)
        if names:
            unfinished.append((str(provider_name), names))
    return unfinished


class DeploymentExecutor:
    """Executes infrastructure deployments across providers."""

    def __init__(
        self,
        runner_registry: RunnerRegistry,
        state_manager: StateManager,
        event_manager: EventManager,
        providers: dict[str, ProviderBase],
        console: Console | None = None,
        runner_priorities: dict[str, int] | None = None,
        provider_order: list[str] | None = None,
    ) -> None:
        """Initialize deployment executor.

        Args:
            runner_registry: Registry for creating tool runners
            state_manager: State manager for tracking resources
            event_manager: Event manager for notifications
            providers: Dict of registered provider instances
            console: Rich console for output (creates default if None)
            runner_priorities: Optional dict mapping runner names to priorities
            provider_order: Optional list defining provider execution order.
                           Providers earlier in the list are executed first.
        """
        self.runner_registry = runner_registry
        self.state_manager = state_manager
        self.event_manager = event_manager
        self.providers = providers
        self.console = console or Console()
        self.runner_priorities = runner_priorities or {}
        self.provider_order = provider_order
        self.iac_tool: IaCTool = IaCTool.TERRAFORM

        # Create execution planner with configured provider order
        self.execution_planner = ExecutionPlanner(provider_order=provider_order)

        # Dynamically create all registered runners
        self.runners: dict[str, BaseRunner] = {}
        for tool_name in self.runner_registry.list_runners():
            runner = self.runner_registry.create_runner(tool_name, console=self.console)
            if runner:
                self.runners[tool_name] = runner

    def _validate_resource_filter(
        self,
        resources_by_provider: dict[str, list[ResourceConfig]],
        filter_set: set[str],
    ) -> None:
        """Validate that resource filter matches at least one resource.

        Args:
            resources_by_provider: Dict mapping provider names to resources
            filter_set: Set of resource names to filter by

        Raises:
            ResourceFilterError: If no resources match the filter
        """
        all_resource_names: set[str] = set()
        matched_names: set[str] = set()
        for resources in resources_by_provider.values():
            for r in resources:
                all_resource_names.add(r.name)
                if r.name in filter_set:
                    matched_names.add(r.name)

        unmatched = filter_set - matched_names
        if not matched_names:
            raise ResourceFilterError(
                f"No resources matched filter: {', '.join(sorted(filter_set))}. "
                f"Available resources: {', '.join(sorted(all_resource_names))}"
            )
        elif unmatched:
            self.console.print(
                f"[yellow]Warning: Some resources not found: "
                f"{', '.join(sorted(unmatched))}[/yellow]"
            )

    def _get_sorted_runners(self) -> list[tuple[str, BaseRunner]]:
        """Get runners sorted by priority, filtering by configured IaC tool.

        Only the IaC runner matching ``self.iac_tool`` is included; the other
        IaC runner is skipped.  Non-IaC runners (Ansible, PyInfra, etc.) are
        always included.

        Priority is determined by:
        1. Environment config override (if present)
        2. Runner class default priority
        3. Registration order (implicit stability of sort)

        Returns:
            List of (tool_name, runner) tuples sorted by priority.
        """
        active_iac = self.iac_tool.value

        def get_priority(item: tuple[str, BaseRunner]) -> int:
            name, runner = item
            # Check for override first
            if name in self.runner_priorities:
                return self.runner_priorities[name]
            # Fallback to default
            return runner.priority

        filtered = {
            name: runner
            for name, runner in self.runners.items()
            if name not in _IAC_TOOL_KEYS or name == active_iac
        }
        return sorted(filtered.items(), key=get_priority)

    def apply_serial(
        self,
        env_name: str,
        deployment_id: int,
        resources_by_provider: dict[str, list[ResourceConfig]],
        resource_filter: list[str] | None,
        auto_approve: bool,
        package_filter: str | None = None,
        *,
        add_only: bool = False,
        skip_firmware_update: bool = False,
        before_provider: BeforeProvider | None = None,
        approval: ApprovedRun | None = None,
    ) -> dict[str, Any]:
        """Apply providers sequentially.

        Args:
            env_name: Environment name
            deployment_id: Deployment ID
            resources_by_provider: Dict mapping provider names to resources
            resource_filter: Optional list of resource names to target
            auto_approve: If True, skip confirmation prompts
            package_filter: Optional package name to restrict event handlers
            add_only: If True, suppress deletes (forwarded to runners that
                honor it; ignored by terraform/ansible/pyinfra).
            skip_firmware_update: If True, forwarded to the runners: a firmware update the
                YAML asks for is not started (drift remediation, #2029).
            before_provider: Called with the provider id and its resources just before that
                provider is applied (#2053). Not called for the deferred-resource retry.
            approval: The approval of a run in which the operator was asked (#2083). Before
                each provider is applied its direct runners are planned again and compared with
                what was approved, and a Terraform provider applies its saved plan. Without it
                nothing is checked and every command is as before.

        Returns:
            Dict with apply results per provider

        Raises:
            PlanChangedError: If *approval* is given and a provider's plan is no longer the
                approved one before anything was applied by this run.
            ApplyDeclinedError: If a renewed question after an earlier provider was applied
                is answered no.
        """
        results = {}

        # Convert to set for O(1) lookups
        filter_set = set(resource_filter) if resource_filter else None

        # Validate resource filter before proceeding
        if filter_set:
            self._validate_resource_filter(resources_by_provider, filter_set)

        # Sort providers using execution planner (forward order for apply)
        sorted_providers = self.execution_planner.sort_providers(
            list(resources_by_provider.keys()), reverse=False
        )

        # Providers this loop applies, in order, for the message of a declined renewed question.
        queue: list[str] = []
        for name in sorted_providers:
            if name not in self.providers:
                continue
            if filter_set and not any(r.name in filter_set for r in resources_by_provider[name]):
                continue
            queue.append(name)

        for provider_name in sorted_providers:
            if provider_name not in self.providers:
                continue

            provider = self.providers[provider_name]

            # Get resources for this provider
            resources = resources_by_provider[provider_name]

            # Check if any resources match filter for this provider
            if filter_set:
                resources = [r for r in resources if r.name in filter_set]
                if not resources:
                    continue  # Skip provider if no matching resources

            self.console.print(f"\n[bold]Applying {provider_name}...[/bold]")

            # Set environment for provider to ensure correct output directory
            provider.set_environment(env_name)

            approved_kwargs: dict[str, Any] = {}
            if approval is not None:
                plan_files = self._confirm_approved_plan(
                    approval,
                    env_name=env_name,
                    provider_name=provider_name,
                    provider=provider,
                    resources=resources,
                    all_resources=resources_by_provider[provider_name],
                    not_applied=[n for n in queue if n not in approval.applied],
                    resource_filter=resource_filter,
                    add_only=add_only,
                    skip_firmware_update=skip_firmware_update,
                )
                if plan_files:
                    approved_kwargs["plan_files"] = plan_files
                approval.run_changed = True

            result = self.apply_single_provider(
                env_name=env_name,
                deployment_id=deployment_id,
                provider_name=provider_name,
                provider=provider,
                resources=resources,
                auto_approve=auto_approve,
                resource_filter=resource_filter,
                package_filter=package_filter,
                add_only=add_only,
                record_package_pending=True,
                skip_firmware_update=skip_firmware_update,
                before_provider=before_provider,
                **approved_kwargs,
            )
            results[provider_name] = result
            if approval is not None:
                approval.applied.append(provider_name)

        self._emit_aggregate_created(
            env_name, deployment_id, results, resources_by_provider, filter_set, package_filter
        )
        self._retry_deferred(
            env_name,
            deployment_id,
            results,
            resources_by_provider,
            auto_approve=auto_approve,
            package_filter=package_filter,
            **({"skip_firmware_update": True} if skip_firmware_update else {}),
        )

        return results

    def _emit_aggregate_created(
        self,
        env_name: str,
        deployment_id: int,
        results: dict[str, Any],
        resources_by_provider: dict[str, list[ResourceConfig]],
        filter_set: set[str] | None,
        package_filter: str | None,
    ) -> None:
        """Emit the aggregate RESOURCE_CREATED event once all providers finished.

        Shared by ``apply_serial`` and ``apply_parallel``. Provider results that are
        not outcome dicts (e.g. ``{"error": ...}``) are skipped.

        Raises:
            EventAbortedError: If a handler fails with ``abort`` set.
        """
        # Emit aggregate RESOURCE_CREATED event AFTER all providers complete.
        # This ensures group handlers (requires: [...]) only fire once when
        # all required resources exist across all providers.
        seen_created: set[str] = set()
        all_created: list[str] = []
        for result_provider, result in results.items():
            if not isinstance(result, dict):
                continue
            result_provider_obj = self.providers.get(result_provider)
            for tool_result in result.values():
                if not isinstance(tool_result, dict):
                    continue
                for outcome in tool_result.get("resource_outcomes", []):
                    if not isinstance(outcome, dict) or outcome.get("action", "") != "create":
                        continue
                    name = outcome.get("resource_name", "")
                    if not name or name in seen_created:
                        continue
                    # A helper's create is not the resource being created (#1854).
                    if result_provider_obj is not None and is_helper_outcome(
                        result_provider_obj,
                        ResourceOutcome(
                            address=outcome.get("address", ""),
                            action="create",
                            resource_name=name,
                        ),
                    ):
                        continue
                    seen_created.add(name)
                    all_created.append(name)
        # Package-level on_create obligations left by a failed earlier apply, plus this
        # run's own (recorded before the runner outcome was checked, #1524).
        by_provider_name = {(pn, r.name): r for pn, rs in resources_by_provider.items() for r in rs}
        pending_by_name: dict[str, list[PendingOnCreate]] = {}
        for entry in self._pending_on_create(env_name, "package"):
            if (entry.provider, entry.name) not in by_provider_name:
                continue
            if filter_set and entry.name not in filter_set:
                continue
            pending_by_name.setdefault(entry.name, []).append(entry)
            if entry.name not in seen_created:
                seen_created.add(entry.name)
                all_created.append(entry.name)
        if all_created:
            # One event per package-variables group so each package's group
            # handlers see only their own variables.
            by_name = {r.name: r for rs in resources_by_provider.values() for r in rs}
            created = [
                (n, by_name[n].package_variables if n in by_name else None) for n in all_created
            ]
            for names, group_vars in group_by_package_variables(created):
                handler_results = self.event_manager.emit_event(
                    EventType.RESOURCE_CREATED,
                    env_name,
                    {"action": "create", "resources": names},
                    target_resources=names,
                    package_variables=group_vars,
                    package_filter=package_filter,
                )
                for hr in handler_results:
                    if not hr.success and hr.abort:
                        raise EventAbortedError(EventType.RESOURCE_CREATED, hr)
                for n in names:
                    for entry in pending_by_name.get(n, []):
                        self._ledger_done(
                            deployment_id, entry.provider, entry.name, "package", entry.address
                        )

    @staticmethod
    def _deferred_by_tool(provider_result: Any) -> dict[str, list[str]]:
        """Return ``{tool_name: deferred resource names}`` of one provider's result dict.

        Only per-tool result dicts carrying a non-empty ``deferred_resources`` list count;
        anything else (``{"error": ...}`` and the like) is skipped.
        """
        deferred: dict[str, list[str]] = {}
        if not isinstance(provider_result, dict):
            return deferred
        for tool_name, tool_result in provider_result.items():
            if not isinstance(tool_result, dict):
                continue
            names = tool_result.get("deferred_resources")
            if isinstance(names, list) and names:
                deferred[tool_name] = [str(n) for n in names]
        return deferred

    def _retry_deferred(
        self,
        env_name: str,
        deployment_id: int,
        results: dict[str, Any],
        resources_by_provider: dict[str, list[ResourceConfig]],
        *,
        auto_approve: bool,
        package_filter: str | None,
        skip_firmware_update: bool = False,
    ) -> None:
        """Give the runners that deferred resources one more pass (#1378).

        A direct-API runner may report ``deferred_resources`` in its apply result: names
        it skipped because a prerequisite was not ready (for example a cluster that
        package ``on_create`` builds only after every provider applied). Called after
        the aggregate ``RESOURCE_CREATED`` event, this makes one serial pass over those
        providers in forward order. The retry runs only the reporting runner, with
        ``add_only`` and ``retry_deferred=True``, never records a package-level
        ``on_create`` and never re-emits the aggregate event. Its result is stored as
        ``results[provider][tool]["deferred_retry"]``.

        A retry never fails the deployment: an error is recorded and printed as a warning,
        and resources still deferred afterwards are named in a warning (the next apply
        plans them again).

        Args:
            env_name: Environment name.
            deployment_id: Deployment ID.
            results: Per-provider first-pass results; updated in place.
            resources_by_provider: The resources each provider applied.
            auto_approve: Forwarded to the runner.
            package_filter: Optional package name to restrict event handlers.
            skip_firmware_update: If True, forwarded to the runners: a firmware update the
                YAML asks for is not started (drift remediation, #2029).
        """
        candidates = [p for p in results if self._deferred_by_tool(results[p])]
        if not candidates:
            return
        for provider_name in self.execution_planner.sort_providers(candidates, reverse=False):
            provider = self.providers.get(provider_name)
            if provider is None:
                continue
            by_tool = self._deferred_by_tool(results[provider_name])
            wanted = {n for names in by_tool.values() for n in names}
            resources = [
                r for r in resources_by_provider.get(provider_name, []) if r.name in wanted
            ]
            if not resources:
                continue
            names = [r.name for r in resources]
            self.console.print(
                f"\n[bold]Retrying deferred {provider_name} resources: {', '.join(names)}...[/bold]"
            )
            try:
                provider.set_environment(env_name)
                retry = self.apply_single_provider(
                    env_name=env_name,
                    deployment_id=deployment_id,
                    provider_name=provider_name,
                    provider=provider,
                    resources=resources,
                    auto_approve=auto_approve,
                    resource_filter=names,
                    package_filter=package_filter,
                    add_only=True,
                    record_package_pending=False,
                    runner_filter=set(by_tool),
                    retry_deferred=True,
                    skip_firmware_update=skip_firmware_update,
                )
            except Exception as exc:  # a retry never fails the deployment (InfraFoundryError too)
                logger.warning("deferred retry of %s failed: %s", provider_name, exc)
                self.console.print(
                    f"[yellow]Warning: retry of deferred {provider_name} resources "
                    f"{', '.join(names)} failed: {exc}[/yellow]"
                )
                for tool_name in by_tool:
                    results[provider_name][tool_name]["deferred_retry"] = {"error": str(exc)}
                continue
            for tool_name in by_tool:
                tool_retry = retry.get(tool_name, {})
                results[provider_name][tool_name]["deferred_retry"] = tool_retry
                still = (
                    tool_retry.get("deferred_resources") if isinstance(tool_retry, dict) else None
                )
                if still:
                    self.console.print(
                        f"[yellow]Warning: {provider_name} resources still deferred after "
                        f"on_create: {', '.join(str(n) for n in still)}; the next apply "
                        f"adds them[/yellow]"
                    )

    def apply_parallel(
        self,
        env_name: str,
        deployment_id: int,
        resources_by_provider: dict[str, list[ResourceConfig]],
        resource_filter: list[str] | None,
        auto_approve: bool,
        max_workers: int,
        package_filter: str | None = None,
        *,
        add_only: bool = False,
        skip_firmware_update: bool = False,
        before_provider: BeforeProvider | None = None,
        approval: ApprovedRun | None = None,
    ) -> dict[str, Any]:
        """Apply providers in parallel, respecting provider execution order.

        Providers are processed in batches based on their execution order.
        Providers within the same batch can run in parallel, but batches
        are processed sequentially to respect provider dependencies.

        Args:
            env_name: Environment name
            deployment_id: Deployment ID
            resources_by_provider: Dict mapping provider names to resources
            resource_filter: Optional list of resource names to target
            auto_approve: If True, skip confirmation prompts
            max_workers: Maximum number of parallel workers
            package_filter: Optional package name to restrict event handlers
            add_only: If True, suppress deletes (forwarded to runners that
                honor it).
            skip_firmware_update: If True, forwarded to the runners: a firmware update the
                YAML asks for is not started (drift remediation, #2029).
            before_provider: Called with the provider id and its resources just before that
                provider is applied (#2053). Not called for the deferred-resource retry.
            approval: The approval of a run in which the operator was asked (#2083). Before
                each provider is applied its direct runners are planned again and compared with
                what was approved, and a Terraform provider applies its saved plan. Without it
                nothing is checked and every command is as before.

        Returns:
            Dict with apply results per provider

        Raises:
            PlanChangedError: As :meth:`apply_serial`; each batch is checked in the calling
                thread before its providers start.
            ApplyDeclinedError: As :meth:`apply_serial`.
            DeploymentError: If any provider failed. The batch that was running
                finishes (its applied resources stay recorded), no later batch
                starts, and the message names every failed provider.
        """
        results: dict[str, Any] = {}
        failures: dict[str, str] = {}
        aborts: list[EventAbortedError] = []

        # Convert to set for O(1) lookups
        filter_set = set(resource_filter) if resource_filter else None

        # Validate resource filter before proceeding
        if filter_set:
            self._validate_resource_filter(resources_by_provider, filter_set)

        # Get execution batches from planner (forward order for apply)
        batches = self.execution_planner.plan_apply(resources_by_provider)

        total_providers = sum(len(batch.providers) for batch in batches)
        self.console.print(
            f"\n[bold cyan]Applying {total_providers} providers in {len(batches)} batch(es) "
            f"(max {max_workers} workers per batch)...[/bold cyan]"
        )

        # Process each batch sequentially
        for batch_idx, batch in enumerate(batches, 1):
            batch_providers = []

            # Filter to providers we have registered and have matching resources
            for provider_name in batch.providers:
                if provider_name not in self.providers:
                    continue

                resources = batch.resources_by_provider.get(provider_name, [])

                # Apply resource filter
                if filter_set:
                    resources = [r for r in resources if r.name in filter_set]
                    if not resources:
                        continue

                batch_providers.append((provider_name, resources))

            if not batch_providers:
                continue

            if len(batches) > 1:
                self.console.print(
                    f"\n[dim]Batch {batch_idx}/{len(batches)}: "
                    f"{', '.join(p[0] for p in batch_providers)}[/dim]"
                )

            # Check the whole batch in this thread before any of its providers starts, so a
            # difference stops the run, or asks again, before the progress display exists.
            batch_files: dict[str, dict[str, str]] = {}
            if approval is not None:
                for provider_name, resources in batch_providers:
                    provider = self.providers[provider_name]
                    provider.set_environment(env_name)
                    batch_files[provider_name] = self._confirm_approved_plan(
                        approval,
                        env_name=env_name,
                        provider_name=provider_name,
                        provider=provider,
                        resources=resources,
                        all_resources=batch.resources_by_provider.get(provider_name, resources),
                        not_applied=[
                            name
                            for later in batches[batch_idx - 1 :]
                            for name in later.providers
                            if name in self.providers and name not in approval.applied
                        ],
                        resource_filter=resource_filter,
                        add_only=add_only,
                        skip_firmware_update=skip_firmware_update,
                    )
                approval.run_changed = True

            # Run providers in this batch in parallel
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_to_provider: dict[Any, str] = {}

                for provider_name, resources in batch_providers:
                    provider = self.providers[provider_name]
                    provider.set_environment(env_name)
                    approved_kwargs: dict[str, Any] = (
                        {"plan_files": batch_files[provider_name]}
                        if batch_files.get(provider_name)
                        else {}
                    )

                    future = executor.submit(
                        self.apply_single_provider,
                        env_name=env_name,
                        deployment_id=deployment_id,
                        provider_name=provider_name,
                        provider=provider,
                        resources=resources,
                        auto_approve=auto_approve,
                        resource_filter=resource_filter,
                        package_filter=package_filter,
                        add_only=add_only,
                        record_package_pending=True,
                        skip_firmware_update=skip_firmware_update,
                        before_provider=before_provider,
                        **approved_kwargs,
                    )
                    future_to_provider[future] = provider_name

                # Collect results as they complete
                with Progress(
                    SpinnerColumn(), TextColumn("[progress.description]{task.description}")
                ) as progress:
                    task = progress.add_task(
                        "[cyan]Applying providers...", total=len(future_to_provider)
                    )

                    for future in as_completed(future_to_provider):
                        provider_name = future_to_provider[future]
                        try:
                            result = future.result()
                            results[provider_name] = result
                            if approval is not None:
                                approval.applied.append(provider_name)
                            self.console.print(f"[green]✓ {provider_name} completed[/green]")
                        except InfraFoundryError as e:
                            self.console.print(f"[red]✗ {provider_name} failed: {e.message}[/red]")
                            if e.context:
                                self.console.print(f"  Context: {e.context}", style="dim red")
                            failures[provider_name] = str(e)
                        except Exception as e:
                            self.console.print(
                                f"[red]✗ {provider_name} failed (unexpected): {e}[/red]"
                            )
                            self.console.print(traceback.format_exc(), style="dim red")
                            failures[provider_name] = str(e)
                            if isinstance(e, EventAbortedError):
                                aborts.append(e)
                        progress.update(task, advance=1)

            # Later batches depend on this one, so stop once it has finished.
            if failures:
                break

        if failures:
            # A handler abort stops the apply as it does in the serial path.
            if len(failures) == len(aborts) == 1:
                raise aborts[0]
            names = ", ".join(sorted(failures))
            raise DeploymentError(
                f"Parallel apply failed for provider(s): {names}",
                context={"failed_providers": sorted(failures), "errors": failures},
            )

        self._emit_aggregate_created(
            env_name, deployment_id, results, resources_by_provider, filter_set, package_filter
        )
        self._retry_deferred(
            env_name,
            deployment_id,
            results,
            resources_by_provider,
            auto_approve=auto_approve,
            package_filter=package_filter,
            **({"skip_firmware_update": True} if skip_firmware_update else {}),
        )

        return results

    def apply_single_provider(
        self,
        env_name: str,
        deployment_id: int,
        provider_name: str,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        auto_approve: bool,
        resource_filter: list[str] | None = None,
        package_filter: str | None = None,
        *,
        add_only: bool = False,
        record_package_pending: bool = False,
        runner_filter: set[str] | None = None,
        retry_deferred: bool = False,
        skip_firmware_update: bool = False,
        before_provider: BeforeProvider | None = None,
        plan_files: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """Apply a single provider's resources.

        Only IaC runners (Terraform, OpenTofu) auto-run.  Non-IaC runners
        (Ansible, PyInfra) are skipped here; they run as resource-level
        event handlers instead.

        After the IaC runner completes, resource lifecycle events
        (``on_create``, ``on_update``, ``on_destroy``) are fired based
        on the actual terraform outcomes so that event handlers declared
        on each resource can execute.

        Args:
            env_name: Environment name
            deployment_id: Deployment ID
            provider_name: Provider name
            provider: Provider instance
            resources: List of resources to apply
            auto_approve: If True, skip confirmation prompts
            resource_filter: Optional list of resource names to target with -target
            package_filter: Optional package name to restrict event handlers
            add_only: If True, suppress deletes (forwarded as ``add_only``
                kwarg to ``runner.apply``). Honored by direct-API runners
                only; other runners absorb the kwarg via ``**kwargs``.
            record_package_pending: If True, also record each primary create as a
                pending package-level ``on_create`` obligation. ``apply_serial`` and
                ``apply_parallel`` set it because both emit the aggregate event afterwards.
            runner_filter: If set, run only the runners with these tool names (the
                deferred-resource retry re-runs only the runner that deferred).
            retry_deferred: If True, forward ``retry_deferred=True`` to the runners, the
                second pass over resources a runner reported in ``deferred_resources``.
            skip_firmware_update: If True, forwarded to the runners: a firmware update the
                YAML asks for is not started (drift remediation, #2029).
            before_provider: Called with the provider name and ``resources`` before anything
                is tracked or applied (#2053).
            plan_files: Saved plan file per runner name (#2083). A runner with an entry applies
                that file as it is, through its ``plan_file`` keyword; the others run as before.

        Returns:
            Dict with apply results including terraform outcomes
        """
        if before_provider is not None:
            before_provider(provider_name, resources)
        resource_ids: dict[str, int] = {}
        for resource in resources:
            # Only a VM with marked or recorded inputs records metadata (#1928, #1954).
            metadata = guest_address_metadata(resource)
            if metadata:
                tracked_resource = self.state_manager.track_resource(
                    deployment_id=deployment_id,
                    environment=env_name,
                    provider=provider_name,
                    resource_type=resource.type,
                    name=resource.name,
                    state=ResourceState.CREATING,
                    config=stored_config(resource),
                    metadata=metadata,
                )
            else:
                tracked_resource = self.state_manager.track_resource(
                    deployment_id=deployment_id,
                    environment=env_name,
                    provider=provider_name,
                    resource_type=resource.type,
                    name=resource.name,
                    state=ResourceState.CREATING,
                    config=stored_config(resource),
                )
            resource_ids[resource.name] = tracked_resource.id
            creating_event: ResourceEventData = {
                "resource_id": tracked_resource.id,
                "provider": provider_name,
                "name": resource.name,
                "terraform_id": tracked_resource.terraform_id,
            }
            self.event_manager.emit_event(
                EventType.RESOURCE_CREATING,
                env_name,
                creating_event,
                target_resources=resource_filter,
                package_filter=package_filter,
            )

        runner_results: dict[str, Any] = {}
        terraform_ids: dict[str, str] = {}
        all_outcomes: list[ResourceOutcome] = []
        # Names a runner deferred: they stay CREATING and fire no RESOURCE_CREATED (#1378).
        deferred_names: set[str] = set()
        # Rows InfraFoundry already applied: direct-API runners delete only these
        # (ADR-0018). Read before this run's rows reach ACTIVE.
        managed_rows = self.state_manager.get_managed_resources(env_name, provider_name)
        managed = build_managed_resources(managed_rows, provider_name)
        if not retry_deferred:
            report_guest_address_input_changes(self.console, provider_name, resources, managed_rows)
        # Reloads an earlier failed apply left owed (#2033): the runner retries them even
        # though the plan shows no change.
        owed_reloads = self._pending_reloads(env_name, provider_name)
        applied_names: set[str] = set()

        for tool_name, runner in self._get_sorted_runners():
            # Only IaC runners auto-run; config tools run as event handlers
            if not runner.is_iac_runner:
                continue
            if runner_filter is not None and tool_name not in runner_filter:
                continue

            if not isinstance(runner, Applyable):
                self.console.print(f"  [dim]Skipping {tool_name}: does not support apply[/dim]")
                continue

            self.console.print(f"  [dim]Running {tool_name} apply...[/dim]")

            starting_event: RunnerEventData = {
                "provider": provider_name,
                "runner": tool_name,
                "phase": "apply",
            }
            warnings.warn(
                "RUNNER_STARTING event is deprecated. "
                "Use resource lifecycle events (on_create, on_update, on_destroy) instead.",
                DeprecationWarning,
                stacklevel=1,
            )
            self.event_manager.emit_event(
                EventType.RUNNER_STARTING,
                env_name,
                starting_event,
                provider=provider_name,
                runner=tool_name,
                target_resources=resource_filter,
                package_filter=package_filter,
            )

            extra_kwargs: dict[str, Any] = {"retry_deferred": True} if retry_deferred else {}
            if skip_firmware_update:
                extra_kwargs["skip_firmware_update"] = True
            if owed_reloads:
                extra_kwargs["pending_reloads"] = owed_reloads
            if plan_files and tool_name in plan_files:
                extra_kwargs["plan_file"] = plan_files[tool_name]
            try:
                run_result = runner.apply(
                    provider,
                    auto_approve=auto_approve,
                    target_resources=resource_filter if resource_filter else None,
                    parallelism=provider.terraform_parallelism,
                    add_only=add_only,
                    resource_names=[r.name for r in resources],
                    managed_resources=managed,
                    **extra_kwargs,
                )
                runner_results[tool_name] = run_result
                reported = run_result.get("deferred_resources")
                if isinstance(reported, list):
                    deferred_names.update(str(n) for n in reported)

                # Collect resource outcomes from IaC runner
                raw_outcomes = run_result.get("resource_outcomes", [])
                outcomes = cast(list[ResourceOutcome], raw_outcomes)
                all_outcomes.extend(outcomes)
                if "pending_reloads" in run_result:
                    # Only a direct runner applies a resource as a whole. A Terraform outcome is
                    # one object of a resource that may still be incomplete, so it stays ERROR.
                    applied_names.update(o.resource_name for o in outcomes)

                # Record the on_create obligation before checking the runner's
                # success: a failed apply can still have created resources (#1524).
                self._record_pending_creates(
                    deployment_id,
                    provider_name,
                    provider,
                    resources,
                    outcomes,
                    record_package=record_package_pending,
                )

                # Keep the reload ledger and the released rows true to what the runner did,
                # also when it failed after writing some components (#2033).
                self._sync_reload_ledger(
                    deployment_id, provider_name, owed_reloads, run_result.get("pending_reloads")
                )
                self._record_released_resources(
                    run_result.get("released_resources"),
                    managed,
                    deployment_id=deployment_id,
                    env_name=env_name,
                    provider_name=provider_name,
                )

                # Honor the runner's success flag: if terraform exited
                # non-zero, raise so the CLI reports failure rather than
                # printing a misleading success message. The surrounding
                # ``except Exception`` handler emits RUNNER_FAILED.
                raise_on_runner_failure(
                    run_result,
                    provider_name=provider_name,
                    phase="apply",
                    runner_name=tool_name,
                )

                completed_event: RunnerEventData = {
                    "provider": provider_name,
                    "runner": tool_name,
                    "phase": "apply",
                    "success": run_result.get("success", True),
                }
                warnings.warn(
                    "RUNNER_COMPLETED event is deprecated. "
                    "Use resource lifecycle events (on_create, on_update, on_destroy) instead.",
                    DeprecationWarning,
                    stacklevel=1,
                )
                self.event_manager.emit_event(
                    EventType.RUNNER_COMPLETED,
                    env_name,
                    completed_event,
                    provider=provider_name,
                    runner=tool_name,
                    target_resources=resource_filter,
                    package_filter=package_filter,
                )
            except Exception as exc:
                failed_event: RunnerEventData = {
                    "provider": provider_name,
                    "runner": tool_name,
                    "phase": "apply",
                    "error": str(exc),
                }
                self.event_manager.emit_event(
                    EventType.RUNNER_FAILED,
                    env_name,
                    failed_event,
                    provider=provider_name,
                    runner=tool_name,
                    target_resources=resource_filter,
                    package_filter=package_filter,
                )
                mark_resources_failed(
                    self.state_manager,
                    self.event_manager,
                    env_name,
                    provider_name,
                    resource_ids,
                    phase="apply",
                    package_filter=package_filter,
                    applied=applied_names,
                )
                raise

            # Update state with resource IDs if the runner supports state tracking
            if run_result["success"] and isinstance(runner, StateAware):
                state_runner = cast(StateAware, runner)
                terraform_ids = state_runner.get_resource_ids(provider)
                for resource_name, terraform_id in terraform_ids.items():
                    if resource_name in resource_ids:
                        db_resource_id = resource_ids[resource_name]
                        self.state_manager.update_resource(
                            resource_id=db_resource_id,
                            terraform_id=terraform_id,
                        )

        # Update resource states to ACTIVE after successful apply
        for resource in resources:
            if resource.name in resource_ids and resource.name not in deferred_names:
                self.state_manager.update_resource_state(
                    resource_id=resource_ids[resource.name],
                    state=ResourceState.ACTIVE,
                )
                created_event: ResourceEventData = {
                    "resource_id": resource_ids[resource.name],
                    "provider": provider_name,
                    "name": resource.name,
                    "terraform_id": terraform_ids.get(resource.name),
                }
                self.event_manager.emit_event(
                    EventType.RESOURCE_CREATED,
                    env_name,
                    created_event,
                    target_resources=[resource.name],
                    package_filter=package_filter,
                    resource_scoped=True,
                )

        # Fire resource lifecycle events based on IaC outcomes
        self._fire_resource_lifecycle_events(
            env_name,
            provider_name,
            provider,
            resources,
            all_outcomes,
            resource_filter,
            package_filter,
            deployment_id=deployment_id,
        )

        # Replace ResourceOutcome objects with JSON-safe dicts for audit logging
        for result in runner_results.values():
            if isinstance(result, dict) and "resource_outcomes" in result:
                result["resource_outcomes"] = [
                    o.to_dict() if hasattr(o, "to_dict") else o for o in result["resource_outcomes"]
                ]

        return runner_results

    def _confirm_approved_plan(
        self,
        approval: ApprovedRun,
        *,
        env_name: str,
        provider_name: str,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        all_resources: list[ResourceConfig],
        not_applied: list[str],
        resource_filter: list[str] | None,
        add_only: bool,
        skip_firmware_update: bool,
    ) -> dict[str, str]:
        """Check one provider's plan against what was approved, just before it is applied (#2083).

        Each runner that kept a fingerprint is planned again, read-only, and compared. A
        Terraform runner whose approved plan was saved applies that file as it is while nothing
        of this run has been applied yet: Terraform itself refuses it if its state moved.

        A difference stops the run before the provider's first write while nothing was applied
        by this run. Once an earlier provider was applied the difference may come from that
        apply, so the new plan is shown and the operator is asked again; providers already
        applied stay applied.

        Args:
            approval: The approval of this run.
            env_name: Environment name.
            provider_name: Provider about to be applied.
            provider: Its provider instance, with the environment set.
            resources: The resources the apply covers.
            all_resources: All the provider's resources, which a filtered plan generates with.
            not_applied: Providers of this run not applied yet, this one first.
            resource_filter: Resource names the run is limited to.
            add_only: Deletes are suppressed.
            skip_firmware_update: Forwarded to the runners.

        Returns:
            The saved plan file to apply, by runner name; empty for a runner that has none.

        Raises:
            PlanChangedError: The plan differs and nothing was applied by this run yet, or the
                configuration changed while a question waited.
            ApplyDeclinedError: The renewed question was answered no.
            DeploymentError: A runner's plan failed; nothing was written.
        """
        approved = approval.remembered(provider_name)
        if not approved:
            return {}
        generate_resources = all_resources if resource_filter else resources
        trusted: set[str] = set()
        installed: list[str] = []
        while True:
            managed = build_managed_resources(
                self.state_manager.get_managed_resources(env_name, provider_name), provider_name
            )
            fresh: dict[str, tuple[PlanResult, str]] = {}
            changed: list[str] = []
            for tool_name, runner in self._get_sorted_runners():
                before = approved.get(tool_name)
                if before is None or before.skipped or not isinstance(runner, Plannable):
                    continue
                saves = isinstance(runner, TerraformRunner)
                if (
                    saves
                    and before.plan_file
                    and (not approval.run_changed or tool_name in trusted)
                ):
                    continue  # applied as it is; Terraform refuses it when its state moved
                options = approval.plan_options(provider_name, tool_name, saves_plan=saves)
                if saves:
                    options["strict_outputs"] = True
                with self.console.capture() as capture:
                    result = runner.plan(
                        provider,
                        target_resources=resource_filter if resource_filter else None,
                        resource_names=[r.name for r in generate_resources],
                        add_only=add_only,
                        managed_resources=managed,
                        report_orphans=True,
                        env_name=env_name,
                        verbose=True,
                        **({"skip_firmware_update": True} if skip_firmware_update else {}),
                        **options,
                    )
                raise_on_runner_failure(
                    result, provider_name=provider_name, phase="plan", runner_name=tool_name
                )
                fresh[tool_name] = (result, capture.get())
                if result.get("fingerprint") != before.fingerprint:
                    changed.append(tool_name)

            if changed:
                self._show_changed_plan(provider_name, changed, fresh)
                if not approval.run_changed:
                    raise PlanChangedError(
                        f"The plan for '{provider_name}' ({', '.join(changed)}) is no longer the "
                        "one that was approved: a device or the configuration changed after "
                        f"it was shown. Nothing of '{provider_name}' was changed. The new plan "
                        "is shown above; run the command again to review and apply it."
                    )
                if installed:
                    self.console.print(
                        f"[bold yellow]Packages were installed on '{escape(provider_name)}' "
                        f"({escape(', '.join(installed))}); the plan with them in place is "
                        "shown above.[/bold yellow]"
                    )
                    for tool_name in changed:
                        summary = fresh[tool_name][0].get("changes_summary")
                        if summary:
                            self.console.print(f"  [dim]{escape(str(summary))}[/dim]")
                else:
                    self.console.print(
                        f"[bold yellow]The plan for '{escape(provider_name)}' changed after the "
                        "earlier providers were applied.[/bold yellow]"
                    )
                if not approval.ask():
                    applied = ", ".join(approval.applied) or "none"
                    kept = (
                        f" The installed packages ({', '.join(installed)}) stay on the device."
                        if installed
                        else ""
                    )
                    raise ApplyDeclinedError(
                        f"Stopped at '{provider_name}': the new plan was not approved. "
                        f"Applied: {applied}. Not applied: {', '.join(not_applied) or 'none'}. "
                        "Providers that were applied stay applied; run the command again "
                        f"to continue.{kept}"
                    ) from approval.declined_by
                approval.check_config()
            for tool_name, (result, _) in fresh.items():
                approval.remember(provider_name, tool_name, result)
                if isinstance(self.runners.get(tool_name), TerraformRunner) and result.get(
                    "plan_file"
                ):
                    trusted.add(tool_name)
            self._refresh_planned_deletes(
                approval, provider_name, provider, generate_resources, fresh
            )
            if not changed:
                needs = self._install_prerequisites(
                    approval, provider_name, provider, fresh, env_name
                )
                if not needs:
                    break
                installed.extend(p for p in needs if p not in installed)
                approved = approval.remembered(provider_name)
                continue
            # The operator approved the new plan; the other runners are checked once more,
            # because a device can change while the question waits.
            approved = approval.remembered(provider_name)
        return {
            tool: plan.plan_file
            for tool, plan in approval.remembered(provider_name).items()
            if plan.plan_file
        }

    def _install_prerequisites(
        self,
        approval: ApprovedRun,
        provider_name: str,
        provider: ProviderBase,
        fresh: dict[str, tuple[PlanResult, str]],
        env_name: str,
    ) -> list[str]:
        """Install what a verified plan lists as ``prerequisites`` and report it (#2143).

        The plan was just compared with the approved one, so exactly the approved packages
        are installed. The caller plans again and asks again, because the real changes can
        only be previewed once the packages are in place.

        Returns:
            The installed packages; empty when no fresh plan lists any.

        Raises:
            DeploymentError: If the install fails; nothing of the provider was written.
        """
        installed: list[str] = []
        for tool_name, (result, _) in fresh.items():
            packages = result.get("prerequisites")
            if not packages or not isinstance(packages, list):
                continue
            runner = self.runners.get(tool_name)
            install = getattr(runner, "install_prerequisites", None)
            if not callable(install):
                continue
            approval.run_changed = True
            outcome = install(provider, list(packages), env_name=env_name)
            raise_on_runner_failure(
                outcome, provider_name=provider_name, phase="apply", runner_name=tool_name
            )
            installed.extend(str(p) for p in packages)
        return installed

    def _show_changed_plan(
        self, provider_name: str, changed: list[str], fresh: dict[str, tuple[PlanResult, str]]
    ) -> None:
        """Print the new plan of the runners whose plan differs from the approved one."""
        self.console.print(f"\n[bold yellow]New plan for '{escape(provider_name)}'[/bold yellow]")
        for tool_name in changed:
            result, captured = fresh[tool_name]
            if captured.strip():
                self.console.print(Text.from_ansi(captured.rstrip("\n")))
            runner = self.runners.get(tool_name)
            extractor = getattr(runner, "extract_plan_summary", None)
            output = result.get("output", "") or ""
            if callable(extractor):
                self.console.print(f"  [dim]{tool_name}: {escape(str(extractor(output)))}[/dim]")
                # Counts alone can look the same, so the changes themselves are shown too.
                if output:
                    self.console.print(output, markup=False, highlight=False)
            elif not captured.strip():
                self.console.print(f"  [dim]{tool_name}: the plan differs[/dim]")

    def _refresh_planned_deletes(
        self,
        approval: ApprovedRun,
        provider_name: str,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        fresh: dict[str, tuple[PlanResult, str]],
    ) -> None:
        """Take the deletes of a new Terraform plan, so a new replacement gets its cleanup."""
        names: set[str] = set()
        planned = False
        for tool_name, (result, _) in fresh.items():
            if isinstance(self.runners.get(tool_name), TerraformRunner):
                planned = True
                names |= planned_delete_names(provider, resources, result)
        if planned:
            approval.planned_deletes[provider_name] = names

    def _primary_outcomes(
        self,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        outcomes: list[ResourceOutcome],
        action: str | None = None,
    ) -> list[ResourceOutcome]:
        """Delegate to :func:`primary_outcomes`."""
        return primary_outcomes(provider, resources, outcomes, action)

    def _pending_reloads(self, env_name: str, provider_name: str) -> list[str]:
        """Read the reload keys a failed apply left owed, returning none when the read fails."""
        return read_owed_reloads(self.state_manager, env_name, provider_name)

    def _sync_reload_ledger(
        self,
        deployment_id: int,
        provider_name: str,
        before: list[str],
        after: Any,
    ) -> None:
        """Make the reload ledger match the runner's ``pending_reloads`` report (#2033)."""
        sync_reload_ledger(self.state_manager, deployment_id, provider_name, before, after)

    def _record_pending_creates(
        self,
        deployment_id: int,
        provider_name: str,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        outcomes: list[ResourceOutcome],
        *,
        record_package: bool,
    ) -> None:
        """Record an ``on_create`` obligation per primary create outcome (#1524).

        A resource gets a ``resource`` entry when it declares ``on_create``
        handlers, and a ``package`` entry when ``record_package`` is set. Errors
        are logged and swallowed so they never mask the runner's own failure.

        Args:
            deployment_id: Deployment the ledger rows belong to.
            provider_name: Provider name.
            provider: Provider instance.
            resources: Configured resources of the provider.
            outcomes: Terraform outcomes of the apply.
            record_package: Also record the package-level obligation.
        """
        try:
            by_name = {r.name: r for r in resources}
            for outcome in self._primary_outcomes(provider, resources, outcomes, "create"):
                resource = by_name[outcome.resource_name]
                if resource.events and resource.events.get("on_create"):
                    self.state_manager.record_pending_on_create(
                        deployment_id,
                        provider_name,
                        outcome.resource_name,
                        "resource",
                        outcome.address,
                    )
                if record_package:
                    self.state_manager.record_pending_on_create(
                        deployment_id,
                        provider_name,
                        outcome.resource_name,
                        "package",
                        outcome.address,
                    )
        except Exception:
            logger.exception("Could not record pending on_create handlers for %s", provider_name)

    def _ledger_done(
        self,
        deployment_id: int,
        provider_name: str,
        name: str,
        kind: PendingKind,
        address: str,
    ) -> None:
        """Record an ``on_create`` obligation as done, logging and swallowing errors."""
        try:
            self.state_manager.record_on_create_done(
                deployment_id, provider_name, name, kind, address
            )
        except Exception:
            logger.exception("Could not record completed on_create handlers for '%s'", name)

    def _pending_on_create(
        self, env_name: str, kind: PendingKind, provider_name: str | None = None
    ) -> list[PendingOnCreate]:
        """Read pending ``on_create`` obligations, returning none when the read fails."""
        try:
            pending = self.state_manager.get_pending_on_create(
                env_name, kind=kind, provider=provider_name
            )
        except Exception:
            logger.exception("Could not read pending on_create handlers for '%s'", env_name)
            return []
        return pending if isinstance(pending, list) else []

    def _with_pending_creates(
        self,
        env_name: str,
        provider_name: str,
        resources: list[ResourceConfig],
        outcomes: list[ResourceOutcome],
        deployment_id: int | None,
    ) -> list[ResourceOutcome]:
        """Put synthetic ``create`` outcomes for pending resources before the real ones.

        A resource whose ``on_create`` handlers did not finish in an earlier apply
        gets a synthetic outcome unless this run reports a create for it too, or it
        is no longer configured (filtered out) or no longer has handlers.

        Args:
            env_name: Environment name.
            provider_name: Provider name.
            resources: Configured, filtered resources of the provider.
            outcomes: This run's outcomes.
            deployment_id: ``None`` disables the ledger.

        Returns:
            Synthetic outcomes followed by ``outcomes``.
        """
        if deployment_id is None:
            return outcomes
        by_name = {r.name: r for r in resources}
        created_now = {o.resource_name for o in outcomes if o.action == "create"}
        synthetic: list[ResourceOutcome] = []
        for entry in self._pending_on_create(env_name, "resource", provider_name):
            resource = by_name.get(entry.name)
            if resource is None or entry.name in created_now:
                continue
            if not (resource.events and resource.events.get("on_create")):
                continue
            synthetic.append(ResourceOutcome(entry.address, "create", entry.name))
        return [*synthetic, *outcomes]

    def _record_released_resources(
        self,
        released: Any,
        managed: Any,
        *,
        deployment_id: int,
        env_name: str,
        provider_name: str,
    ) -> None:
        """Mark resources a runner released as ``DELETED`` (ADR-0018).

        Inserts one ``DELETED`` row per released resource, the way destroy does,
        so the next run's managed set no longer contains it.

        Args:
            released: The runner's ``released_resources`` list, if any.
            managed: Managed resources by type, used to copy the row config.
            deployment_id: Deployment the new rows belong to.
            env_name: Environment name.
            provider_name: Provider name.
        """
        if not isinstance(released, list):
            return
        for item in cast(list[ReleasedResource], released):
            rows = managed.get(item["resource_type"], [])
            config = next((r.config for r in rows if r.name == item["name"]), None)
            self.state_manager.track_resource(
                deployment_id=deployment_id,
                environment=env_name,
                provider=provider_name,
                resource_type=item["resource_type"],
                name=item["name"],
                state=ResourceState.DELETED,
                config=config,
            )

    def _fire_resource_lifecycle_events(
        self,
        env_name: str,
        provider_name: str,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        outcomes: list[ResourceOutcome],
        resource_filter: list[str] | None,
        package_filter: str | None = None,
        *,
        deployment_id: int | None = None,
    ) -> None:
        """Fire resource lifecycle events based on terraform outcomes.

        Maps terraform actions to resource event keys and registers/executes
        any handlers declared in the resource's ``events`` configuration.
        Uses the provider's terraform resource type mapping to ensure that
        only primary terraform resources (not helper resources like
        cloud-init files) trigger event handlers.

        Args:
            env_name: Environment name
            provider_name: Provider name
            provider: Provider instance (used for terraform type mapping)
            resources: List of resource configurations
            outcomes: List of terraform resource outcomes
            resource_filter: Optional resource name filter
            package_filter: Optional package name to restrict event handlers
            deployment_id: Deployment the ``on_create`` ledger rows belong to. When
                ``None`` the ledger is neither read nor written.

        Raises:
            EventAbortedError: If a handler fails with ``abort`` set. The resource's
                ``on_create`` obligation then stays pending for the next apply.
        """
        outcomes = self._with_pending_creates(
            env_name, provider_name, resources, outcomes, deployment_id
        )
        if not outcomes:
            return

        # Map action -> event key
        action_to_event_key: dict[str, str] = {
            "create": "on_create",
            "update": "on_update",
            "delete": "on_destroy",
        }

        # Build resource lookup by name
        resource_by_name: dict[str, ResourceConfig] = {r.name: r for r in resources}

        for outcome in outcomes:
            event_key = action_to_event_key.get(outcome.action)
            if not event_key:
                continue

            resource = resource_by_name.get(outcome.resource_name)
            if not resource or not resource.events:
                continue

            # Only fire for the primary terraform resource of this resource: its type
            # maps to the InfraFoundry type and it is not a helper (#1854).
            if not is_primary_outcome(provider, resource.type, outcome):
                continue

            handlers = resource.events.get(event_key, [])
            if not handlers:
                continue

            logger.info(
                "Firing %s handlers for resource '%s' (action=%s)",
                event_key,
                outcome.resource_name,
                outcome.action,
            )

            # Register and fire handlers for this resource event.
            # Tag each handler with a provider-qualified _resource_owner so it
            # only fires for this specific resource, not for any resource with
            # the same name from a different provider.
            qualified_owner = f"{provider_name}:{outcome.resource_name}"
            for handler_config in handlers:
                tagged_config = {**handler_config, "_resource_owner": qualified_owner}
                try:
                    self.event_manager.register_handler(
                        EventType.RESOURCE_CREATED
                        if outcome.action == "create"
                        else EventType.RESOURCE_UPDATED
                        if outcome.action == "update"
                        else EventType.RESOURCE_DELETED,
                        tagged_config,
                    )
                except ValueError as e:
                    logger.error(
                        "Failed to register %s handler for resource '%s': %s",
                        event_key,
                        outcome.resource_name,
                        e,
                    )
                    # Skipping it would record the on_create obligation as done (#2035).
                    abort = handler_build_abort(
                        EventType.RESOURCE_CREATED
                        if outcome.action == "create"
                        else EventType.RESOURCE_UPDATED
                        if outcome.action == "update"
                        else EventType.RESOURCE_DELETED,
                        tagged_config,
                        e,
                    )
                    if abort is not None:
                        raise abort from e
                    continue

            # Emit per-resource event for resource-level handlers.
            # Include both qualified (provider:name) and unqualified name in
            # target_resources so _resource_owner matching uses the qualified
            # form while requires/resources filters still work with plain names.
            event_type = (
                EventType.RESOURCE_CREATED
                if outcome.action == "create"
                else EventType.RESOURCE_UPDATED
                if outcome.action == "update"
                else EventType.RESOURCE_DELETED
            )
            handler_results = self.event_manager.emit_event(
                event_type,
                env_name,
                {
                    "provider": provider_name,
                    "name": outcome.resource_name,
                    "address": outcome.address,
                    "action": outcome.action,
                },
                resource_scoped=True,
                provider=provider_name,
                resource=outcome.resource_name,
                target_resources=[qualified_owner, outcome.resource_name],
                package_variables=resource.package_variables or {},
                package_filter=package_filter,
            )
            for hr in handler_results:
                if not hr.success and hr.abort:
                    raise EventAbortedError(event_type, hr)
            if outcome.action == "create" and deployment_id is not None:
                self._ledger_done(
                    deployment_id, provider_name, outcome.resource_name, "resource", outcome.address
                )

        # NOTE: Aggregate events for group handlers (requires: [...]) are NOT
        # emitted here. They must be emitted after ALL providers complete to
        # avoid firing before all required resources exist. See apply_serial().
