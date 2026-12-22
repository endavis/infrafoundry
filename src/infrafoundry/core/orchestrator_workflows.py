"""Supporting workflows for orchestrator operations."""

from __future__ import annotations

import logging
import os
import tempfile
import traceback
import warnings
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import yaml
from pydantic import ValidationError as PydanticValidationError
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from infrafoundry.core import warnings as infra_warnings
from infrafoundry.core.approved_plan import ApprovedRun
from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.models import EnvironmentConfig, IaCTool
from infrafoundry.core.config_checkout import ConfigCheckout, require_checkout
from infrafoundry.core.deployment_executor import (
    is_helper_outcome,
    planned_delete_names,
)
from infrafoundry.core.dhcp_clients import settle_dhcp_clients
from infrafoundry.core.drift_detector import DriftDetector
from infrafoundry.core.events import EventAbortedError, EventManager, EventType
from infrafoundry.core.events.bus import handler_build_abort
from infrafoundry.core.events.context import EventContext
from infrafoundry.core.events.run_handler import RunHandler
from infrafoundry.core.exceptions import (
    ApplyDeclinedError,
    ConfigValidationError,
    EmptyTerraformStateError,
    InfraFoundryError,
    OrphanedResourceConflictError,
    PlanChangedError,
    PolicyError,
    ProviderFilterError,
    RollbackError,
    TerraformError,
)
from infrafoundry.core.failed_resources import mark_resources_failed
from infrafoundry.core.guest_address_inputs import (
    report_guest_address_input_changes,
    with_deployed_inputs,
)
from infrafoundry.core.health.types import scrub_message
from infrafoundry.core.hooks import HookExecutionMixin, HookManager
from infrafoundry.core.jumphost_preflight import deployment_state
from infrafoundry.core.known_hosts import forget_on_jumphost, hosts_to_forget
from infrafoundry.core.managed_set import build_managed_resources
from infrafoundry.core.protocols import (
    ChecksFilteredDestroy,
    Destroyable,
    DispatchesManagedSet,
    ForgetsKeptOnDestroy,
    Plannable,
    ValidatesConnectivityForResources,
    ValidatesOffline,
    ValidatesReferencesInContext,
    VerifiesDestroy,
)
from infrafoundry.core.provider import (
    ProviderBase,
    ResourceConfig,
    group_by_package_variables,
    provider_plan_notes,
    unsupported_resource_message,
    unsupported_resource_reason,
)
from infrafoundry.core.provider_instances import split_provider_id
from infrafoundry.core.reload_ledger import read_owed_reloads, sync_reload_ledger
from infrafoundry.core.result_types import PlanResult, collect_leftovers
from infrafoundry.core.runner_results import raise_on_runner_failure
from infrafoundry.core.runners import RunnerRegistry
from infrafoundry.core.runners.base_runner import SKIPPED_PLAN_SUMMARY, BaseRunner
from infrafoundry.core.runners.terraform_runner import TerraformRunner
from infrafoundry.core.secrets.secret_manager import SecretManager
from infrafoundry.core.ssh_host_keys import has_public_only_pin, rebuild_problems
from infrafoundry.core.state import DeploymentStatus, ResourceState, StateManager
from infrafoundry.core.stored_config import stored_config
from infrafoundry.core.tailscale import plan_tailnet_cleanup, remove_tailnet_devices
from infrafoundry.core.transient import (
    SKIPPED_OFFLINE,
    TransientOfflineError,
    provider_offline_reason,
    skipped_line,
    skipped_offline,
    transient_problems,
)
from infrafoundry.core.types import (
    DestroyDeploymentMetadata,
    PlanDeploymentMetadata,
    ResourceOutcome,
    RollbackData,
    RollbackDeploymentMetadata,
    RunnerEventData,
)
from infrafoundry.core.validation import ValidationLevel, ValidationReport

logger = logging.getLogger(__name__)

# Registry keys for mutually exclusive IaC runners
_IAC_TOOL_KEYS = {tool.value for tool in IaCTool}


def _remove_tailnet_devices(
    console: Console,
    resources: list[ResourceConfig],
    env_config: EnvironmentConfig | None,
    *,
    include_cleanup_devices: bool = False,
) -> None:
    """Remove the tailnet devices of deleted or replaced instances (#1401, #1771).

    A failure is reported as a warning and never aborts the calling workflow.

    Args:
        console: Console that receives the report.
        resources: Resources a destroy removed, or an apply is about to delete or replace.
        env_config: The environment config, whose decrypted secrets hold the
            Tailscale OAuth credentials.
        include_cleanup_devices: Also remove the offline devices each instance lists under
            ``tailscale.cleanup_devices`` (#1776). Only a destroy sets it.
    """
    try:
        targets, messages = plan_tailnet_cleanup(
            resources, include_cleanup_devices=include_cleanup_devices
        )
        if not targets and not messages:
            return
        for message in messages:
            console.print(f"[dim]{message}[/dim]")
        if not targets:
            return
        if env_config is None:
            logger.warning("Tailnet cleanup skipped: no environment config loaded")
            console.print(
                "[yellow]Warning: tailnet cleanup skipped: no environment config loaded[/yellow]"
            )
            return
        from infrafoundry.secrets.environment import SecretRefLookup

        with SecretRefLookup(env_config) as refs:

            def _lookup(ref: str) -> str | None:
                try:
                    return refs.lookup(ref)
                except KeyError:
                    return None

            report = remove_tailnet_devices(targets, env_config.secrets, lookup=_lookup)
        for line in report.removed:
            console.print(line)
        for line in report.skipped:
            console.print(f"[dim]{line}[/dim]")
        for line in report.warnings:
            logger.warning("%s", line)
            console.print(f"[yellow]Warning: {line}[/yellow]")
    except Exception as exc:
        logger.warning("Tailnet cleanup failed: %s", type(exc).__name__)
        console.print(f"[yellow]Warning: tailnet cleanup failed: {type(exc).__name__}[/yellow]")


def planned_deletes(results: Any) -> dict[str, list[str]]:
    """Return ``{provider id: resource names}`` the plan result says it deletes or replaces."""
    if not isinstance(results, Mapping):
        return {}
    found: dict[str, list[str]] = {}
    for pid, value in results.items():
        if not isinstance(value, Mapping):
            continue
        names = value.get("planned_deletes")
        if isinstance(names, list) and names:
            found[str(pid)] = [str(n) for n in names]
    return found


def _regenerate_iac_configs(
    provider: ProviderBase,
    provider_name: str,
    resources_to_generate: list[ResourceConfig],
    runners: list[tuple[str, BaseRunner]],
    console: Console,
) -> None:
    """Regenerate IaC config files (e.g. ``.tf``) for a provider.

    Iterates the provided runners; for each IaC runner that has a matching
    ``provider.generate_<tool_name>()`` method, invokes it with the supplied
    resource list. The caller is responsible for runner ordering and for
    choosing the correct resource set (filtered vs all-when-filter-active).

    Args:
        provider: The provider whose configs should be regenerated.
        provider_name: Name of the provider, used for diagnostic output.
        resources_to_generate: Resources to pass to the generate method.
        runners: Iterable of ``(tool_name, runner)`` pairs to consider.
            Only IaC runners with a matching ``generate_<tool_name>`` method
            on the provider will be invoked.
        console: Rich console used for progress output.
    """
    for tool_name, runner in runners:
        # Only IaC runners auto-run; config tools run as event handlers
        if not runner.is_iac_runner:
            continue

        generate_method = getattr(provider, f"generate_{tool_name}", None)
        if generate_method and callable(generate_method):
            console.print(f"  [dim]Generating {tool_name} configuration...[/dim]")
            logger.debug(
                "Regenerating %s configs for provider %s (%d resources)",
                tool_name,
                provider_name,
                len(resources_to_generate),
            )
            generate_method(resources_to_generate)


@dataclass(slots=True)
class ProviderResourceBatch:
    """Represents the resources for a single provider after optional filtering."""

    name: str
    resources: list[ResourceConfig]
    original_count: int


def _apply_provider_filter(
    resources_by_provider: dict[str, list[ResourceConfig]],
    provider_filter: list[str] | None,
) -> dict[str, list[ResourceConfig]]:
    """Apply a provider-name filter to ``resources_by_provider``.

    When ``provider_filter`` is ``None`` or empty, returns the input dict
    unchanged. Otherwise returns a new dict containing only the requested
    provider keys, in the same order they appeared in the input. Raises
    :class:`ProviderFilterError` if any requested name is not present in
    ``resources_by_provider``.

    Cross-provider dependency edges that point at filtered-out providers
    are silently dropped for the run; callers operate only on the filtered
    set returned here.

    Args:
        resources_by_provider: Mapping of provider name to its resources.
        provider_filter: Optional list of provider names to retain.

    Returns:
        A possibly-narrowed dict of the same shape.

    Raises:
        ProviderFilterError: If any requested provider name does not match
            an entry in ``resources_by_provider``.
    """
    if not provider_filter:
        return resources_by_provider

    available = list(resources_by_provider.keys())
    requested = list(dict.fromkeys(provider_filter))  # de-dupe, preserve order
    available_set = set(available)
    unknown = [name for name in requested if name not in available_set]
    if unknown:
        raise ProviderFilterError(requested=unknown, available=available)

    requested_set = set(requested)
    return {name: resources_by_provider[name] for name in available if name in requested_set}


def find_managed_only_providers(
    env_name: str,
    resources_by_provider: dict[str, list[ResourceConfig]],
    *,
    providers: dict[str, ProviderBase],
    runners: Iterable[BaseRunner],
    get_managed_resources: Callable[[str, str], Any],
    configured: Collection[str] | None = None,
    provider_filter: Collection[str] | None = None,
    on_unconfigured: Callable[[str, int], None] | None = None,
) -> list[str]:
    """Find providers absent from the YAML whose managed objects need deleting (#1260).

    Args:
        env_name: Environment name.
        resources_by_provider: Providers that have YAML resources.
        providers: All registered providers by name.
        runners: Runners to ask.
        get_managed_resources: ``StateManager.get_managed_resources``.
        configured: Provider names the environment configures (``providers`` list or a
            ``provider_settings`` block). ``None`` skips the check. A provider with managed
            rows that is not configured is never dispatched (#1601).
        provider_filter: When set, providers outside it are not considered at all.
        on_unconfigured: Called with the provider name and its managed row count for each
            unconfigured provider that still has managed rows.

    Returns:
        Names of providers to dispatch with an empty resource list.
    """
    dispatchers = [r for r in runners if r.is_iac_runner and isinstance(r, DispatchesManagedSet)]
    if not dispatchers:
        return []
    found: list[str] = []
    for name, provider in providers.items():
        if name in resources_by_provider:
            continue
        if provider_filter and name not in provider_filter:
            continue
        managed = build_managed_resources(get_managed_resources(env_name, name), name)
        if not managed:
            continue
        if configured is not None and not _is_configured(name, configured):
            if on_unconfigured is not None:
                on_unconfigured(name, len(managed))
            continue
        if any(d.needs_managed_dispatch(provider, managed) is True for d in dispatchers):
            found.append(name)
    return found


def _is_configured(provider_id: str, configured: Collection[str]) -> bool:
    """Return whether ``provider_id`` or its base provider is in ``configured``."""
    return provider_id in configured or split_provider_id(provider_id)[0] in configured


def _add_managed_only_providers(
    resources_by_provider: dict[str, list[ResourceConfig]],
    env_name: str,
    finder: Callable[..., list[str]] | None,
    console: Console,
    provider_filter: list[str] | None = None,
) -> dict[str, list[ResourceConfig]]:
    """Return ``resources_by_provider`` plus an empty entry per managed-only provider.

    Only providers that survive ``provider_filter`` are announced (#1601).
    """
    if finder is None:
        return resources_by_provider
    extra = finder(env_name, resources_by_provider, provider_filter=provider_filter)
    if provider_filter:
        extra = [name for name in extra if name in provider_filter]
    if not extra:
        return resources_by_provider
    result = dict(resources_by_provider)
    for name in extra:
        result[name] = []
        console.print(
            f"[dim]{name}: no resources in YAML; dispatching to remove the objects "
            "InfraFoundry manages[/dim]"
        )
    return result


class DriftOrchestrator:
    """Wrap drift detection to keep orchestrator slim."""

    def __init__(
        self,
        drift_detector: DriftDetector,
        get_providers: Callable[[], dict[str, ProviderBase]],
    ) -> None:
        self.drift_detector = drift_detector
        self._get_providers = get_providers

    def detect(
        self, env_name: str, *, strict: bool = False, provider_filter: list[str] | None = None
    ) -> dict[str, Any]:
        """Detect drift for the provided environment.

        Args:
            env_name: Environment to check.
            strict: Fail instead of skipping an unreachable transient instance.
            provider_filter: Exact provider ids to check; ``None`` checks every provider.
        """
        self.drift_detector.providers = self._get_providers()
        kwargs: dict[str, Any] = {}
        if strict:
            kwargs["strict"] = True
        if provider_filter:
            kwargs["provider_filter"] = provider_filter
        return self.drift_detector.detect(env_name, **kwargs)


class StatusOrchestrator:
    """Render provider/resource status tables."""

    def __init__(
        self,
        console: Console,
        config_manager: ConfigManager,
        get_providers: Callable[[], dict[str, ProviderBase]],
    ) -> None:
        self.console = console
        self.config_manager = config_manager
        self._get_providers = get_providers

    def show(self, env_name: str) -> None:
        """Print infrastructure status table."""
        table = Table(title=f"Infrastructure Status: {env_name}")
        table.add_column("Provider", style="cyan")
        table.add_column("Resources", style="magenta")
        table.add_column("Status", style="green")

        all_resources = self.config_manager.get_all_resources_all_providers(env_name)
        resources_by_provider: dict[str, list[ResourceConfig]] = {}
        for resource in all_resources:
            resources_by_provider.setdefault(resource.provider, []).append(resource)

        providers = self._get_providers()
        for provider_name in sorted(resources_by_provider.keys()):
            resources = resources_by_provider[provider_name]
            provider = providers.get(provider_name)
            if not provider:
                table.add_row(provider_name, "N/A", "[yellow]Not registered[/yellow]")
                continue

            state_file = provider.terraform_dir / "terraform.tfstate"
            status_message = (
                "[green]Deployed[/green]" if state_file.exists() else "[dim]Not deployed[/dim]"
            )
            table.add_row(provider_name, str(len(resources)), status_message)

        self.console.print(table)


class ValidationOrchestrator:
    """Handle per-provider validation, keeping Orchestrator lean."""

    def __init__(
        self,
        config_manager: ConfigManager,
        console: Console,
        get_providers: Callable[[], dict[str, ProviderBase]],
        load_resources: Callable[
            [str], tuple[list[ResourceConfig], dict[str, list[ResourceConfig]]]
        ],
        iter_provider_batches: Callable[
            [dict[str, list[ResourceConfig]], list[str] | None, bool, str | None],
            list[ProviderResourceBatch],
        ],
    ) -> None:
        self.config_manager = config_manager
        self.console = console
        self._get_providers = get_providers
        self._load_resources = load_resources
        self._iter_provider_batches = iter_provider_batches

    def validate(
        self,
        env_name: str,
        resource_filter: list[str] | None,
        verbose: bool,
        provider_filter: list[str] | None = None,
    ) -> dict[str, Any]:
        """Perform validation for all providers in the environment.

        Raises:
            ProviderFilterError: If ``provider_filter`` names an unknown provider.
        """
        self.console.print(f"\n[bold cyan]Validating configuration for: {env_name}[/bold cyan]\n")

        env_config = self.config_manager.load_environment(env_name)
        if not env_config:
            self.console.print(f"[red]✗ Environment '{env_name}' not found[/red]")
            return {}

        all_resources, resources_by_provider = self._load_resources(env_name)
        resources_by_provider = _apply_provider_filter(resources_by_provider, provider_filter)

        # Convert to set for O(1) lookups
        filter_set = set(resource_filter) if resource_filter else None

        filtered_resources = all_resources
        if filter_set:
            filtered_resources = [r for r in all_resources if r.name in filter_set]
            self.console.print(
                f"[yellow]Validating {len(filtered_resources)} resources: "
                f"{', '.join(filter_set)}[/yellow]\n"
            )

        results: dict[str, Any] = {}

        providers = self._get_providers()
        # Use forward order for validation (same as apply)
        batches = self._iter_provider_batches(
            resources_by_provider, resource_filter, False, env_name
        )
        for batch in batches:
            provider_name = batch.name
            resources = batch.resources
            provider = providers.get(provider_name)
            if not provider:
                self.console.print(f"[yellow]⚠ Provider '{provider_name}' not loaded[/yellow]")
                continue

            report = ValidationReport()
            self.console.print(f"[bold]Validating {provider_name}...[/bold]")

            # Types the provider deliberately rejects fail doctor with the
            # provider's reason, before any credential-dependent check (#1149).
            for resource in resources:
                reason = unsupported_resource_reason(provider, resource.type)
                if reason is not None:
                    report.add_check(
                        f"unsupported_resource_type_{resource.name}",
                        False,
                        unsupported_resource_message(
                            provider_name, resource.name, resource.type, reason
                        ),
                        ValidationLevel.ERROR,
                    )

            # A filter limits what is checked, not what references resolve to.
            reference_resources = (
                resources_by_provider.get(provider_name, resources) if filter_set else None
            )
            self._run_validation_checks(
                provider, env_config, resources, report, reference_resources
            )

            summary = report.get_summary()
            passed = not report.has_errors()
            results[provider_name] = {
                "passed": passed,
                "report": report,
                "errors": summary["errors"],
                "warnings": summary["warnings"],
                "checks": summary["total"],
            }

            self._print_summary(provider_name, summary, passed)
            if verbose or not passed:
                self._print_detailed_report(report, verbose)
            self.console.print()

        self._add_short_secret_warnings(batches, results, verbose)
        self._print_overall_summary(results)
        return results

    def check_environment_offline(self, env_name: str) -> list[str]:
        """Run the network-free validation of a whole environment and return its errors.

        The config cache is cleared first, so a file edited since the last load is read
        again. A load or parse failure is returned as one error.

        Args:
            env_name: Environment name.

        Returns:
            The error messages, each prefixed with the provider name; empty when valid.
        """
        self.config_manager.clear_cache()
        try:
            env_config = self.config_manager.load_environment(env_name)
            if not env_config:
                return [f"environment '{env_name}' not found"]
            _all, resources_by_provider = self._load_resources(env_name)
            batches = self._iter_provider_batches(resources_by_provider, None, False, env_name)
            reports = self.validate_offline(env_config, batches, resources_by_provider)
        except (InfraFoundryError, yaml.YAMLError, PydanticValidationError) as exc:
            return [f"could not load environment '{env_name}': {exc}"]
        return [
            f"{name}: {result.message}"
            for name, report in reports.items()
            for result in report.results
            if not result.passed and result.level == ValidationLevel.ERROR
        ]

    def validate_offline(
        self,
        env_config: EnvironmentConfig,
        batches: list[ProviderResourceBatch],
        resources_by_provider: dict[str, list[ResourceConfig]],
    ) -> dict[str, ValidationReport]:
        """Run each provider's network-free validation for ``infra plan`` (#1433).

        Providers without ``validate_offline`` and batches without resources are
        skipped. A provider that raises adds an error and the pass continues.
        Findings are printed; a clean provider prints nothing.

        Args:
            env_config: Environment configuration.
            batches: Provider batches in scope.
            resources_by_provider: All resources per provider, for reference lookups.

        Returns:
            Report per validated provider name.
        """
        providers = self._get_providers()
        reports: dict[str, ValidationReport] = {}
        for batch in batches:
            provider = providers.get(batch.name)
            if not batch.resources or provider is None:
                continue
            if isinstance(provider, ValidatesOffline):
                report = self._run_offline_validation(
                    provider, batch, resources_by_provider, env_config
                )
                reports[batch.name] = report
                self._print_offline_findings(batch.name, report)
        packages_report = self._validate_package_variable_secrets(env_config, batches)
        if packages_report.results:
            reports["packages"] = packages_report
            self._print_offline_findings("packages", packages_report)
        return reports

    def _validate_package_variable_secrets(
        self, env_config: EnvironmentConfig, batches: list[ProviderResourceBatch]
    ) -> ValidationReport:
        """Check the package variables of the in-scope resources (#1852, #2090).

        ``secret://`` variables are checked, and a short ``secrets.yaml`` value used in a plain
        field gets a warning.

        A crash becomes an error, like a provider's offline validation: a check that did
        not run has not shown the configuration valid.
        """
        from infrafoundry.core.validation_helpers import (
            report_package_variable_secret_problems,
            report_short_package_secret_uses,
        )

        report = ValidationReport()
        resources = [r for b in batches for r in b.resources if r.package_variables]
        secret_resources = [r for b in batches for r in b.resources if r.package_secrets]
        if not resources and not secret_resources:
            return report
        try:
            if resources:
                report_package_variable_secret_problems(env_config, resources, report)
            report_short_package_secret_uses(secret_resources, report)
        except Exception as exc:
            report.add_check(
                "packages_offline_validation",
                False,
                scrub_message(
                    f"Offline validation of package variables crashed: {type(exc).__name__}: {exc}"
                ),
                ValidationLevel.ERROR,
            )
        return report

    def _run_offline_validation(
        self,
        provider: ValidatesOffline,
        batch: ProviderResourceBatch,
        resources_by_provider: dict[str, list[ResourceConfig]],
        env_config: EnvironmentConfig,
    ) -> ValidationReport:
        """Run one provider's offline validation; a crash becomes an error."""
        report = ValidationReport()
        try:
            provider.validate_offline(
                batch.resources,
                resources_by_provider.get(batch.name, batch.resources),
                env_config,
                report,
            )
        except Exception as exc:
            report.add_check(
                f"{batch.name}_offline_validation",
                False,
                scrub_message(
                    f"Offline validation of {batch.name} crashed: {type(exc).__name__}: {exc}"
                ),
                ValidationLevel.ERROR,
            )
        return report

    def _print_offline_findings(self, name: str, report: ValidationReport) -> None:
        """Print a provider's findings; a clean report prints nothing."""
        summary = report.get_summary()
        if summary["errors"] or summary["warnings"]:
            self.console.print(f"[bold]Config validation: {name}[/bold]")
            self._print_detailed_report(report, verbose=False)

    def _run_validation_checks(
        self,
        provider: ProviderBase,
        env_config: EnvironmentConfig,
        resources: list[ResourceConfig],
        report: ValidationReport,
        reference_resources: list[ResourceConfig] | None = None,
    ) -> None:
        """Invoke provider validation hooks with error protection.

        Args:
            provider: Provider to validate.
            env_config: Environment configuration including credentials.
            resources: Resources to validate.
            report: Report to add results to.
            reference_resources: On a filtered run, all of the provider's
                resources, for providers that resolve references against them.
        """
        try:
            if isinstance(provider, ValidatesConnectivityForResources):
                provider.validate_connectivity_for_resources(
                    reference_resources if reference_resources is not None else resources,
                    env_config,
                    report,
                )
            else:
                provider.validate_connectivity(env_config, report)
        except Exception as exc:
            self._report_validation_crash(report, "connectivity_validation", "Connectivity", exc)

        try:
            if reference_resources is not None and isinstance(
                provider, ValidatesReferencesInContext
            ):
                provider.validate_references_in_context(
                    resources, reference_resources, env_config, report
                )
            else:
                provider.validate_references(resources, env_config, report)
        except Exception as exc:
            self._report_validation_crash(report, "reference_validation", "Reference", exc)

    def _report_validation_crash(
        self, report: ValidationReport, check_name: str, label: str, exc: Exception
    ) -> None:
        """Print a crashed validation and record it as an error in ``report``.

        A validation that did not run has not shown the configuration valid, so the
        provider must fail. Exception text and traceback can carry a credential, such as
        URL userinfo, so both are scrubbed before they are stored or printed.
        """
        message = scrub_message(f"{label} validation crashed: {type(exc).__name__}: {exc}")
        report.add_check(check_name, False, message, ValidationLevel.ERROR)
        self.console.print(f"[red]✗ {escape(message)}[/red]")
        # Per line: scrub_message caps its length, which would cut the traceback's last line.
        trace = "\n".join(scrub_message(line) for line in traceback.format_exc().splitlines())
        self.console.print(escape(trace), style="dim red")

    def _print_summary(self, provider_name: str, summary: dict[str, Any], passed: bool) -> None:
        """Render summary results to the console."""
        if passed:
            self.console.print(
                f"[green]✓ {provider_name}: {summary['passed']}/{summary['total']} "
                f"checks passed[/green]"
            )
            if summary["warnings"] > 0:
                self.console.print(f"  [yellow]⚠ {summary['warnings']} warnings[/yellow]")
        else:
            self.console.print(
                f"[red]✗ {provider_name}: {summary['errors']} errors, "
                f"{summary['warnings']} warnings[/red]"
            )

    def _add_short_secret_warnings(
        self,
        batches: list[ProviderResourceBatch],
        results: dict[str, Any],
        verbose: bool,
    ) -> None:
        """Add a ``packages`` entry with the short-secret warnings of the in-scope resources."""
        from infrafoundry.core.validation_helpers import report_short_package_secret_uses

        report = ValidationReport()
        report_short_package_secret_uses(
            [r for b in batches for r in b.resources if r.package_secrets], report
        )
        if not report.results:
            return
        summary = report.get_summary()
        results["packages"] = {
            "passed": True,
            "report": report,
            "errors": 0,
            "warnings": summary["warnings"],
            "checks": summary["total"],
        }
        self.console.print("[bold]Validating packages...[/bold]")
        self._print_summary("packages", summary, True)
        self._print_detailed_report(report, verbose)
        self.console.print()

    def _print_detailed_report(self, report: ValidationReport, verbose: bool) -> None:
        """Print detailed report entries when helpful."""
        self.console.print("\nDetailed Results:")
        for result in report.results:
            if result.passed:
                if verbose:
                    self.console.print(f"  [green]✓[/green] {escape(result.message)}")
                continue

            symbol = "⚠" if result.level.value == "warning" else "✗"
            color = "yellow" if result.level.value == "warning" else "red"
            self.console.print(f"  [{color}]{symbol}[/{color}] {escape(result.message)}")
            if verbose and result.details:
                for key, value in result.details.items():
                    self.console.print(f"      {key}: {value}")

    def _print_overall_summary(self, results: dict[str, Any]) -> None:
        """Summarize validation results across all providers."""
        if not results:
            return

        total_errors = sum(r["errors"] for r in results.values())
        total_warnings = sum(r["warnings"] for r in results.values())
        all_passed = all(r["passed"] for r in results.values())

        self.console.print("[bold]Validation Summary:[/bold]")
        if all_passed:
            self.console.print("[green]✓ All validation checks passed[/green]")
            if total_warnings:
                self.console.print(
                    f"[yellow]  {total_warnings} warnings (review recommended)[/yellow]"
                )
        else:
            self.console.print(
                f"[red]✗ Validation failed: {total_errors} errors, {total_warnings} warnings[/red]"
            )
            self.console.print("[yellow]  Fix errors before deploying[/yellow]")


class PlanOrchestrator(HookExecutionMixin):
    """Handle plan execution for each provider."""

    def __init__(
        self,
        console: Console,
        state_manager: StateManager,
        event_manager: EventManager,
        runner_registry: RunnerRegistry,
        get_providers: Callable[[], dict[str, ProviderBase]],
        load_resources: Callable[
            [str], tuple[list[ResourceConfig], dict[str, list[ResourceConfig]]]
        ],
        iter_provider_batches: Callable[
            [dict[str, list[ResourceConfig]], list[str] | None, bool, str | None],
            list[ProviderResourceBatch],
        ],
        validate_resources: Callable[[list[ResourceConfig]], None],
        has_policies: Callable[[], bool],
        check_policies: Callable[[str, list[ResourceConfig], bool], None],
        secret_manager_factory: Callable[[str], SecretManager],
        get_current_user: Callable[[], str],
        fail_on_missing_secrets: bool,
        get_runner_priorities: Callable[[str], dict[str, int]],
        hook_manager: HookManager | None = None,
        load_environment: Callable[[str], EnvironmentConfig | None] | None = None,
        find_managed_only_providers: (
            Callable[[str, dict[str, list[ResourceConfig]]], list[str]] | None
        ) = None,
        validate_offline: (
            Callable[
                [
                    EnvironmentConfig,
                    list[ProviderResourceBatch],
                    dict[str, list[ResourceConfig]],
                ],
                dict[str, ValidationReport],
            ]
            | None
        ) = None,
    ) -> None:
        self.console = console
        self.state_manager = state_manager
        self.event_manager = event_manager
        self.runner_registry = runner_registry
        self._get_providers = get_providers
        self._load_resources = load_resources
        self._iter_provider_batches = iter_provider_batches
        self._validate_offline = validate_offline
        self._validate_resources = validate_resources
        self._has_policies = has_policies
        self._check_policies = check_policies
        self._secret_manager_factory = secret_manager_factory
        self._get_current_user = get_current_user
        self._fail_on_missing_secrets = fail_on_missing_secrets
        self._get_runner_priorities = get_runner_priorities
        self._hook_manager = hook_manager
        self._load_environment = load_environment
        self._find_managed_only_providers = find_managed_only_providers

        # Dynamically create all registered runners
        self.runners: dict[str, BaseRunner] = {}
        for tool_name in self.runner_registry.list_runners():
            runner = self.runner_registry.create_runner(tool_name, console=self.console)
            if runner:
                self.runners[tool_name] = runner

    def _get_sorted_runners(
        self,
        priorities: dict[str, int],
        iac_tool: IaCTool = IaCTool.TERRAFORM,
    ) -> list[tuple[str, BaseRunner]]:
        """Get runners sorted by priority, filtering by configured IaC tool.

        Only the IaC runner matching *iac_tool* is included; the other
        IaC runner is skipped.  Non-IaC runners are always included.
        """

        def get_priority(item: tuple[str, BaseRunner]) -> int:
            name, runner = item
            return priorities.get(name, runner.priority)

        active_iac = iac_tool.value
        filtered = {
            name: runner
            for name, runner in self.runners.items()
            if name not in _IAC_TOOL_KEYS or name == active_iac
        }
        return sorted(filtered.items(), key=get_priority)

    def _check_host_key_rebuilds(self, env_name: str, batches: list[ProviderResourceBatch]) -> None:
        """Stop a plan that would create a VM whose pinned host key cannot be installed.

        A VM pinned while deployed has only a public key, so cloud-init installs no key on a
        rebuilt VM (#1630). The state DB is read only when such a pin is in scope.

        Raises:
            ConfigValidationError: If an in-scope, undeployed VM has a public-only pin.
        """
        resources = [r for batch in batches for r in batch.resources]
        pinned = [r for r in resources if has_public_only_pin(r)]
        if not pinned:
            return
        deployed = deployment_state(self.state_manager, env_name)
        problems = rebuild_problems(pinned, deployed, env_name)
        if not problems:
            return
        for problem in problems:
            self.console.print(f"[red]✗ {escape(problem)}[/red]")
        raise ConfigValidationError(
            f"SSH host key pins block a rebuild: {len(problems)} resource(s) need --regenerate"
        )

    def plan(
        self,
        env_name: str,
        dry_run: bool,
        resource_filter: list[str] | None,
        enforce_policies: bool,
        package_filter: str | None = None,
        *,
        add_only: bool = False,
        provider_filter: list[str] | None = None,
        verbose: bool = False,
        strict: bool = False,
        skip_firmware_update: bool = False,
        approval: ApprovedRun | None = None,
    ) -> dict[str, Any]:
        """Execute the plan workflow for the requested environment.

        Args:
            env_name: Environment to plan against.
            dry_run: If True, skip generation and runner execution.
            resource_filter: Optional list of resource names to target.
            enforce_policies: If True, block on policy violations.
            package_filter: Optional package name to restrict event handlers.
            add_only: Suppress deletes for live resources missing from YAML
                (direct-API runners only).
            provider_filter: Optional list of provider names to target.
            verbose: If True, after each per-provider summary line, also
                print the full captured runner output (e.g. terraform's
                native diff body) so the operator can review the proposed
                changes inline. The summary line itself is always printed.
            strict: Fail instead of skipping a transient instance that is offline.
            skip_firmware_update: Forwarded to the runners; a firmware update the YAML asks
                for is not planned (drift remediation, #2029).
            approval: The approval of an apply that asks (#2083). Each runner plans with the
                per-run key (and a file for Terraform), and what its plan returned is kept for
                the check just before its provider is applied. Without it nothing changes.
        """
        plan_metadata: PlanDeploymentMetadata = {
            "resource_filter": resource_filter,
            "provider_filter": provider_filter,
        }
        deployment_id = self.state_manager.create_deployment(
            environment=env_name,
            command="plan",
            user=self._get_current_user(),
            dry_run=dry_run,
            metadata=plan_metadata,
        )

        results: dict[str, Any] = {}
        runner_priorities = self._get_runner_priorities(env_name)

        # Load environment config for hooks and event handlers
        env_config = self._load_environment(env_name) if self._load_environment else None
        self._load_event_config(env_config)

        try:
            self._print_header("Planning", env_name, resource_filter, style="bold cyan")
            all_resources, resources_by_provider = self._load_resources(env_name)
            # after `_load_resources` so package handlers are registered (#1405)
            self._emit_workflow_event(
                EventType.BEFORE_PLAN,
                env_name,
                {"deployment_id": deployment_id, "dry_run": dry_run},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
            if not dry_run and not add_only and not resource_filter:
                resources_by_provider = _add_managed_only_providers(
                    resources_by_provider,
                    env_name,
                    self._find_managed_only_providers,
                    self.console,
                    provider_filter,
                )
            resources_by_provider = _apply_provider_filter(resources_by_provider, provider_filter)

            # Enforcing always runs the check: it must also catch policy files that failed to
            # load and warn when there are none (#2041).
            if enforce_policies or self._has_policies():
                self._check_policies(env_name, all_resources, enforce_policies)

            # Computed once: a second call would repeat the "not found" warning.
            batches = self._iter_provider_batches(
                resources_by_provider, resource_filter, False, env_name
            )
            if self._validate_offline and env_config:
                offline_reports = self._validate_offline(env_config, batches, resources_by_provider)
                offline_errors = sum(r.get_summary()["errors"] for r in offline_reports.values())
                if offline_errors:
                    self.console.print(
                        f"[red]✗ Configuration validation failed: {offline_errors} errors[/red]"
                    )
                    raise ConfigValidationError(
                        f"Configuration validation failed with {offline_errors} errors"
                    )

            self._check_host_key_rebuilds(env_name, batches)

            if env_config:
                transient_errors = transient_problems(env_config.provider_settings)
                if transient_errors:
                    raise ConfigValidationError(
                        "Invalid transient setting: " + "; ".join(transient_errors)
                    )

            # Execute environment-level before_plan hooks
            self._execute_env_hooks(env_name, "before_plan", env_config)

            providers = self._get_providers()
            # Use forward order for plan (same as apply)
            for batch in batches:
                provider_name = batch.name
                provider_resources = batch.resources
                provider = providers.get(provider_name)
                if not provider:
                    self.console.print(
                        f"[yellow]Warning: Provider '{provider_name}' not registered[/yellow]"
                    )
                    continue

                self._validate_resources(provider_resources)
                self._print_provider_header(
                    provider_name, provider_resources, batch, resource_filter
                )
                if not dry_run and env_config:
                    offline = provider_offline_reason(
                        provider, provider_name, env_config, env_name, strict=strict
                    )
                    if offline is not None:
                        self.console.print(
                            f"[yellow]  {provider_name}: offline, skipped "
                            f"({escape(offline)})[/yellow]"
                        )
                        results[provider_name] = {"skipped": SKIPPED_OFFLINE, "reason": offline}
                        continue
                # Rows InfraFoundry already applied: not re-recorded as planned (#1417),
                # and direct-API runners delete only these (ADR-0018).
                managed_rows = self.state_manager.get_managed_resources(env_name, provider_name)
                self._track_planned_resources(
                    deployment_id, env_name, provider_name, provider_resources, managed_rows
                )
                report_guest_address_input_changes(
                    self.console, provider_name, provider_resources, managed_rows
                )

                provider_results: dict[str, Any] = {"resources": len(provider_resources)}

                # Execute resource-level before_plan hooks
                for resource in provider_resources:
                    self._execute_resource_hooks(env_name, "before_plan", resource, provider_name)

                if dry_run:
                    self.console.print("  [dim]Would generate configurations and run plans[/dim]")
                    provider_results["dry_run"] = True
                else:
                    provider.set_environment(env_name)
                    provider.ensure_directories()

                    # Always generate with ALL resources to avoid terraform
                    # seeing filtered-out resources as deleted. The resource
                    # filter is applied via terraform -target instead.
                    all_provider_resources = resources_by_provider.get(provider_name, [])
                    generate_resources = (
                        all_provider_resources if resource_filter else provider_resources
                    )

                    iac_tool = env_config.iac_tool if env_config else IaCTool.TERRAFORM
                    sorted_runners = self._get_sorted_runners(runner_priorities, iac_tool)

                    # Regenerate IaC configs from current resources before planning
                    _regenerate_iac_configs(
                        provider,
                        provider_name,
                        generate_resources,
                        sorted_runners,
                        self.console,
                    )

                    managed = build_managed_resources(managed_rows, provider_name)

                    for tool_name, runner in sorted_runners:
                        # Only IaC runners auto-run; config tools run as event handlers
                        if not runner.is_iac_runner:
                            continue

                        generate_method = getattr(provider, f"generate_{tool_name}", None)
                        if generate_method and callable(generate_method):
                            if not isinstance(runner, Plannable):
                                self.console.print(
                                    f"  [dim]Skipping {tool_name}: does not support plan[/dim]"
                                )
                                continue

                            self.console.print(f"  [dim]Running {tool_name} plan...[/dim]")

                            starting_event: RunnerEventData = {
                                "provider": provider_name,
                                "runner": tool_name,
                                "phase": "plan",
                            }
                            warnings.warn(
                                "RUNNER_STARTING event is deprecated. "
                                "Use resource lifecycle events instead.",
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

                            try:
                                # Pass resource filter as target names for terraform
                                runner_result = runner.plan(
                                    provider,
                                    target_resources=resource_filter if resource_filter else None,
                                    resource_names=[r.name for r in generate_resources],
                                    add_only=add_only,
                                    managed_resources=managed,
                                    report_orphans=True,
                                    env_name=env_name,
                                    **(
                                        {"skip_firmware_update": True}
                                        if skip_firmware_update
                                        else {}
                                    ),
                                    **({"verbose": True} if verbose else {}),
                                    **(
                                        approval.plan_options(
                                            provider_name,
                                            tool_name,
                                            saves_plan=isinstance(runner, TerraformRunner),
                                        )
                                        if approval is not None
                                        else {}
                                    ),
                                )
                                provider_results[f"{tool_name}_plan"] = runner_result

                                # Honor the runner's success flag: if the runner
                                # returned ``success=False`` (e.g. OPNsenseDirectRunner
                                # caught a per-component-manager exception), raise so
                                # the CLI reports failure rather than printing a
                                # misleading success message. The surrounding
                                # ``except Exception`` handler emits RUNNER_FAILED.
                                raise_on_runner_failure(
                                    runner_result,
                                    provider_name=provider_name,
                                    phase="plan",
                                    runner_name=tool_name,
                                )
                                if approval is not None:
                                    approval.remember(provider_name, tool_name, runner_result)

                                # Surface the runner's plan to the operator. The
                                # opnsense_direct runner already prints its own
                                # per-component summary; for terraform-style runners
                                # we parse the captured stdout and render a single
                                # summary line by default, plus the full diff body
                                # when -v/--verbose was set. See #771.
                                self._print_plan_summary(tool_name, runner, runner_result, verbose)
                                self._collect_planned_deletes(
                                    provider,
                                    generate_resources,
                                    runner_result,
                                    provider_results,
                                )

                                completed_event: RunnerEventData = {
                                    "provider": provider_name,
                                    "runner": tool_name,
                                    "phase": "plan",
                                    "success": True,
                                }
                                warnings.warn(
                                    "RUNNER_COMPLETED event is deprecated. "
                                    "Use resource lifecycle events instead.",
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
                                    "phase": "plan",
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
                                raise
                        else:
                            self.console.print(
                                f"  [dim]Skipping {tool_name} for {provider_name}: "
                                f"no generate_{tool_name} method[/dim]"
                            )

                    doomed_names = set(provider_results.get("planned_deletes", ()))
                    self._print_tailnet_preview(
                        [r for r in generate_resources if r.name in doomed_names]
                    )
                    self._print_plan_notes(provider, generate_resources)

                # Execute resource-level after_plan hooks
                for resource in provider_resources:
                    self._execute_resource_hooks(env_name, "after_plan", resource, provider_name)

                results[provider_name] = provider_results

            plan_skipped = skipped_offline(results)
            if plan_skipped:
                self.console.print(f"[yellow]{escape(skipped_line(plan_skipped))}[/yellow]")

            # Execute environment-level after_plan hooks
            self._execute_env_hooks(env_name, "after_plan", env_config)

            self.state_manager.update_deployment_status(deployment_id, DeploymentStatus.COMPLETED)
            self._emit_workflow_event(
                EventType.AFTER_PLAN,
                env_name,
                {"deployment_id": deployment_id, "results": results},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
        except Exception as exc:
            self.state_manager.update_deployment_status(
                deployment_id, DeploymentStatus.FAILED, str(exc)
            )
            self._emit_workflow_event(
                EventType.PLAN_FAILED,
                env_name,
                {"deployment_id": deployment_id, "error": str(exc)},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
            if not isinstance(
                exc,
                (
                    ProviderFilterError,
                    ConfigValidationError,
                    OrphanedResourceConflictError,
                    EmptyTerraformStateError,
                    TransientOfflineError,
                ),
            ):  # the CLI renders these cleanly
                self.console.print(traceback.format_exc(), style="dim red")
            raise

        return results

    def _print_header(
        self, label: str, env_name: str, resource_filter: list[str] | None, style: str
    ) -> None:
        if resource_filter:
            self.console.print(
                f"\n[{style}]{label} infrastructure for: {env_name} "
                f"(resources: {', '.join(resource_filter)})[/{style}]"
            )
        else:
            self.console.print(f"\n[{style}]{label} infrastructure for: {env_name}[/{style}]")

    def _print_provider_header(
        self,
        provider_name: str,
        provider_resources: list[ResourceConfig],
        batch: ProviderResourceBatch,
        resource_filter: list[str] | None,
    ) -> None:
        if resource_filter:
            self.console.print(
                f"\n[bold]{provider_name}[/bold]: {len(provider_resources)} of "
                f"{batch.original_count} resources (filtered)"
            )
        else:
            self.console.print(
                f"\n[bold]{provider_name}[/bold]: {len(provider_resources)} resources"
            )

    @staticmethod
    def _collect_planned_deletes(
        provider: ProviderBase,
        resources: list[ResourceConfig],
        runner_result: Any,
        provider_results: dict[str, Any],
    ) -> None:
        """Record the primary resources the plan deletes or replaces (#1771).

        Args:
            provider: Provider whose terraform type mapping decides what is primary.
            resources: Resources the plan covers.
            runner_result: The runner's plan result.
            provider_results: The provider's result dict, which receives
                ``planned_deletes`` (sorted, unique names) when any exist.
        """
        names = planned_delete_names(provider, resources, runner_result)
        names.update(provider_results.get("planned_deletes", ()))
        if names:
            provider_results["planned_deletes"] = sorted(names)

    def _print_tailnet_preview(self, resources: list[ResourceConfig]) -> None:
        """Preview the tailnet devices an apply would remove; makes no API call (#1771)."""
        if not resources:
            return
        try:
            targets, messages = plan_tailnet_cleanup(resources)
            for target in targets:
                self.console.print(
                    f"  [dim]Tailnet device '{escape(target.hostname)}' of "
                    f"'{escape(target.resource_name)}' is removed before apply "
                    f"replaces it[/dim]"
                )
            for message in messages:
                self.console.print(f"  [dim]{escape(message)}[/dim]")
        except Exception:
            logger.debug("Tailnet preview failed", exc_info=True)

    def _print_plan_notes(self, provider: object, resources: list[ResourceConfig]) -> None:
        """Print a provider's optional plan notes (#1374)."""
        for line in provider_plan_notes(provider, resources):
            self.console.print(line, markup=False, highlight=False)

    def _print_plan_summary(
        self,
        tool_name: str,
        runner: BaseRunner,
        runner_result: PlanResult,
        verbose: bool,
    ) -> None:
        """Render a per-runner plan summary (and optional full diff) to the console.

        The terraform/opentofu runners capture their plan stdout but the
        orchestrator historically discarded it, leaving the operator without
        any visible indication of what the plan contained (#771). This
        helper restores visibility:

        * If *runner* exposes ``extract_plan_summary``, the captured output
          is parsed into a one-line summary like
          ``"21 to add, 0 to change, 0 to destroy"`` or ``"No changes"``
          and printed in the same dim style as the existing
          ``opnsense_direct`` per-component lines.
        * When *verbose* is True, the full captured output is printed
          verbatim after the summary so the operator can review the
          terraform diff body inline.

        Runners without ``extract_plan_summary`` (e.g. ansible) are
        skipped silently — they emit their own progress to the console
        as part of ``runner.plan(...)``.

        Args:
            tool_name: Registered runner name (``"terraform"``, ``"opentofu"``).
            runner: The runner instance whose plan just completed.
            runner_result: The dict returned by ``runner.plan(...)``.
            verbose: When True, also print the captured runner output as-is.
        """
        extractor = getattr(runner, "extract_plan_summary", None)
        if not callable(extractor):
            return

        output = runner_result.get("output", "") or ""
        # A skipped plan has no output by design; don't report it as unparsable (#1125).
        summary = SKIPPED_PLAN_SUMMARY if runner_result.get("skipped") else extractor(output)
        self.console.print(f"  [dim]{tool_name}: {summary}[/dim]")

        if verbose and output:
            # Preserve terraform's own coloring/format: stream as-is via
            # markup=False/highlight=False so Rich does not reinterpret
            # bracketed text in the diff body.
            self.console.print(output, markup=False, highlight=False)

    def _track_planned_resources(
        self,
        deployment_id: int,
        env_name: str,
        provider_name: str,
        resources: list[ResourceConfig],
        managed_rows: list[Any],
    ) -> None:
        """Record a PLANNED row for each resource that is not yet deployed.

        The resource table is append-only and ``infra deployed`` shows the newest row per
        resource, so a PLANNED row on an already-managed resource would hide its ACTIVE
        state after a no-change plan (#1417). Managed resources are skipped.

        Args:
            deployment_id: Plan deployment the rows belong to.
            env_name: Environment name.
            provider_name: Provider name.
            resources: Resources in scope for this provider.
            managed_rows: Rows from ``StateManager.get_managed_resources``.
        """
        managed = {(row.resource_type, row.name) for row in managed_rows}
        for resource in resources:
            if (resource.type, resource.name) in managed:
                continue
            tracked_resource = self.state_manager.track_resource(
                deployment_id=deployment_id,
                environment=env_name,
                provider=provider_name,
                resource_type=resource.type,
                name=resource.name,
                state=ResourceState.PLANNED,
                config=stored_config(resource),
            )
            self.event_manager.emit_event(
                EventType.RESOURCE_PLANNED,
                env_name,
                {
                    "resource_id": tracked_resource.id,
                    "provider": provider_name,
                    "name": resource.name,
                    "terraform_id": tracked_resource.terraform_id,
                },
            )


class RollbackOrchestrator:
    """Handle rollbacks: check the configuration commit, then plan, confirm and apply."""

    def __init__(
        self,
        console: Console,
        state_manager: StateManager,
        run_locked: Callable[..., dict[str, Any] | None],
        read_checkout: Callable[[str], ConfigCheckout],
    ) -> None:
        """Initialize the rollback workflow.

        Args:
            console: Console for output.
            state_manager: State manager holding the deployments.
            run_locked: Takes the environment lock, plans, calls the approval callback and
                applies; returns None when the approval was refused. It gets
                ``check_plan=False`` when the rollback asks nobody, so the plan is not held
                to what was approved (#2083).
            read_checkout: Reads the configuration repository checkout for an environment.
        """
        self.console = console
        self.state_manager = state_manager
        self._run_locked = run_locked
        self._read_checkout = read_checkout

    def rollback(
        self,
        deployment_id: int,
        auto_approve: bool,
        confirm_callback: Callable[[], bool] | None = None,
        lock_timeout: int = 0,
        lock_ttl: int = 600,
    ) -> dict[str, Any]:
        """Roll the environment back to a recorded deployment.

        The configuration must already be at the deployment's commit. The environment lock
        is held while the plan runs, the question is asked and the apply runs.

        Args:
            deployment_id: Deployment to roll back to.
            auto_approve: Skip the question when the deployment has a recorded commit.
            confirm_callback: Asks the operator; None means no one can be asked.
            lock_timeout: Seconds to wait for the environment lock.
            lock_ttl: Lock time-to-live in seconds.

        Returns:
            The apply results; empty when the operator declined.

        Raises:
            ValueError: If the deployment is missing or has no rollback data.
            RollbackError: If the configuration is not at the deployment's commit, or the
                deployment has no recorded commit and nobody can be asked.
        """
        deployment = self.state_manager.get_deployment_by_id(deployment_id)
        if not deployment:
            raise ValueError(
                f"Deployment {deployment_id} not found. It may have been removed by "
                "'foundry state prune-history'; 'foundry infra rollback list' shows the "
                "rollback points that remain."
            )

        if not deployment.rollback_data:
            raise ValueError(f"Deployment {deployment_id} has no rollback data")

        rollback_data = deployment.rollback_data
        env_name = rollback_data["environment"]
        recorded: str | None = deployment.commit_sha or None
        self._print_header(env_name, deployment_id, deployment, rollback_data)

        require_checkout(recorded, self._read_checkout(env_name), env_name, deployment_id)
        if recorded is None and confirm_callback is None:
            raise RollbackError(
                f"Deployment {deployment_id} has no recorded configuration commit, so the "
                "configuration cannot be checked and the rollback needs a confirmation. "
                "Run it from the CLI and confirm."
            )

        def approve() -> bool:
            if recorded is None:
                self.console.print(
                    f"[bold yellow]Deployment {deployment_id} has no recorded configuration "
                    "commit. Make sure the configuration repository is at the state of that "
                    "deployment; the plan above is what would be applied.[/bold yellow]"
                )
            if (not auto_approve or recorded is None) and not (
                confirm_callback is not None and confirm_callback()
            ):
                return False
            # The question can take a while; check again just before the apply.
            require_checkout(recorded, self._read_checkout(env_name), env_name, deployment_id)
            return True

        # A confirmed rollback gets the guarantee that the plan shown is the plan applied; one
        # that only passes the saved commit asked nobody, so it is not checked (#2083).
        unchecked = auto_approve and recorded is not None
        results = self._run_locked(
            env_name,
            deployment_id,
            approve,
            lock_timeout,
            lock_ttl,
            **({"check_plan": False} if unchecked else {}),
        )
        if results is None:
            self.console.print("[yellow]Rollback cancelled.[/yellow]")
            return {}
        self.console.print(
            f"\n[bold green]✓ Rollback to deployment {deployment_id} completed![/bold green]"
        )
        return results

    def _print_header(
        self,
        env_name: str,
        deployment_id: int,
        deployment: Any,
        rollback_data: dict[str, Any],
    ) -> None:
        self.console.print(
            f"\n[bold yellow]Rolling back {env_name} to deployment {deployment_id}[/bold yellow]"
        )
        if deployment.started_at:
            self.console.print(
                f"[dim]Deployment from: {deployment.started_at.strftime('%Y-%m-%d %H:%M:%S')}[/dim]"
            )
        self.console.print(f"[dim]Resources: {len(rollback_data.get('resources', []))}[/dim]\n")


class ApplyOrchestrator(HookExecutionMixin):
    """Coordinate apply deployments after planning."""

    def __init__(
        self,
        console: Console,
        state_manager: StateManager,
        event_manager: EventManager,
        load_resources: Callable[
            [str], tuple[list[ResourceConfig], dict[str, list[ResourceConfig]]]
        ],
        apply_serial: Callable[..., dict[str, Any]],
        apply_parallel: Callable[..., dict[str, Any]],
        get_current_user: Callable[[], str],
        hook_manager: HookManager | None = None,
        load_environment: Callable[[str], EnvironmentConfig | None] | None = None,
        find_managed_only_providers: (
            Callable[[str, dict[str, list[ResourceConfig]]], list[str]] | None
        ) = None,
        get_providers: Callable[[], dict[str, ProviderBase]] | None = None,
        get_config_commit: Callable[[str], str | None] | None = None,
    ) -> None:
        self.console = console
        self.state_manager = state_manager
        self.event_manager = event_manager
        self._load_resources = load_resources
        self._get_providers = get_providers
        self._get_config_commit = get_config_commit
        self._apply_serial = apply_serial
        self._apply_parallel = apply_parallel
        self._get_current_user = get_current_user
        self._hook_manager = hook_manager
        self._load_environment = load_environment
        self._find_managed_only_providers = find_managed_only_providers

    def apply(
        self,
        env_name: str,
        resource_filter: list[str] | None,
        auto_approve: bool,
        parallel: bool,
        max_workers: int,
        package_filter: str | None = None,
        *,
        add_only: bool = False,
        provider_filter: list[str] | None = None,
        skip_providers: Collection[str] = (),
        planned_deletes: Mapping[str, Collection[str]] | None = None,
        run_handlers: Sequence[RunHandler] = (),
        rollback_from: int | None = None,
        skip_firmware_update: bool = False,
        approval: ApprovedRun | None = None,
    ) -> dict[str, Any]:
        """Apply infrastructure across providers.

        Args:
            env_name: Environment to apply.
            resource_filter: Optional resource names to target.
            auto_approve: Skip the confirmation prompt.
            parallel: Apply providers concurrently.
            max_workers: Worker cap for a parallel apply.
            package_filter: Optional package name to restrict event handlers.
            add_only: Suppress deletes for live resources missing from YAML.
            provider_filter: Optional provider ids to target.
            skip_providers: Provider ids to leave out (offline transient instances, #1753).
            planned_deletes: Resource names per provider id the plan deletes or replaces.
                Their tailnet devices are removed just before the provider that owns
                them is applied (#1771, #2053).
            run_handlers: Package handlers to run after the ``after_apply`` hooks, whether
                or not anything changed (#1974).
            rollback_from: Deployment id this apply rolls back to; recorded on the row (#2026).
            skip_firmware_update: Forwarded to the runners; a firmware update the YAML asks
                for is not started (drift remediation, #2029).
            approval: The approval of a run in which the operator was asked (#2083). Each
                provider is checked against the plan that was approved just before it is
                applied; a hook or handler that ran before the apply marks the run as having
                changed something, so a difference then asks again instead of stopping.
        """
        apply_metadata: RollbackDeploymentMetadata = {
            "resource_filter": resource_filter,
            "auto_approve": auto_approve,
            "provider_filter": provider_filter,
        }
        if rollback_from is not None:
            apply_metadata["rollback_from"] = rollback_from
            apply_metadata["rollback"] = True
        deployment_id = self.state_manager.create_deployment(
            environment=env_name,
            command="apply",
            user=self._get_current_user(),
            commit_sha=self._get_config_commit(env_name) if self._get_config_commit else None,
            dry_run=False,
            metadata=apply_metadata,
        )

        results: dict[str, Any] = {}

        # Load environment config for hooks and event handlers
        env_config = self._load_environment(env_name) if self._load_environment else None
        self._load_event_config(env_config)

        # Set up a per-deployment warnings collection file. Event handlers
        # (local subprocess, jumphost reexec) inherit the env var so they
        # can append JSONL records. The file is read + rendered + unlinked
        # in the `finally` below so the summary prints on both the success
        # and failure paths.
        warnings_tmp = tempfile.NamedTemporaryFile(  # noqa: SIM115  # closed at once; unlinked in the finally below
            mode="w",
            encoding="utf-8",
            suffix=".jsonl",
            prefix=f"infrafoundry-warnings-{deployment_id}-",
            delete=False,
        )
        warnings_path = Path(warnings_tmp.name)
        warnings_tmp.close()
        prior_warnings_env = os.environ.get(infra_warnings.ENV_VAR)
        os.environ[infra_warnings.ENV_VAR] = str(warnings_path)

        try:
            self._print_header("Applying", env_name, resource_filter, "bold green")
            all_resources, resources_by_provider = self._load_resources(env_name)
            # A handler that cannot be built fails the apply now, before anything changes (#2035)
            self.event_manager.raise_on_invalid_handlers()
            self.event_manager.check_resource_handlers(all_resources)
            # after `_load_resources` so package handlers are registered (#1405)
            before_apply_results = self._emit_workflow_event(
                EventType.BEFORE_APPLY,
                env_name,
                {"deployment_id": deployment_id, "auto_approve": auto_approve},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
            if approval is not None and before_apply_results:
                approval.run_changed = True  # a handler may have prepared a device
            if not add_only and not resource_filter:
                resources_by_provider = _add_managed_only_providers(
                    resources_by_provider,
                    env_name,
                    self._find_managed_only_providers,
                    self.console,
                    provider_filter,
                )
            resources_by_provider = _apply_provider_filter(resources_by_provider, provider_filter)
            skipped_ids = [pid for pid in resources_by_provider if pid in set(skip_providers)]
            if skipped_ids:
                resources_by_provider = {
                    pid: res for pid, res in resources_by_provider.items() if pid not in skipped_ids
                }
                self.console.print(f"[yellow]{escape(skipped_line(skipped_ids))}[/yellow]")
            self._store_rollback_snapshot(deployment_id, env_name, all_resources)

            # Convert to set for O(1) lookups
            filter_set = set(resource_filter) if resource_filter else None

            # Execute environment-level before_apply hooks
            if (
                approval is not None
                and env_config
                and getattr(env_config.hooks, "before_apply", None)
            ):
                approval.run_changed = True
            self._execute_env_hooks(env_name, "before_apply", env_config)

            # Execute resource-level before_apply hooks
            for resources in resources_by_provider.values():
                for resource in resources:
                    if not filter_set or resource.name in filter_set:
                        if approval is not None and getattr(resource.hooks, "before_apply", None):
                            approval.run_changed = True
                        self._execute_resource_hooks(
                            env_name, "before_apply", resource, resource.provider
                        )

            # The tailnet device of an instance this apply deletes or replaces goes just before
            # its provider is applied, so an earlier failure leaves it, and before the
            # replacement joins under the same hostname (#1771, #2053).
            doomed_names: Mapping[str, Collection[str]] = (
                approval.planned_deletes if approval is not None else (planned_deletes or {})
            )
            if approval is not None and planned_deletes:
                for provider_id, names in planned_deletes.items():
                    approval.planned_deletes.setdefault(provider_id, set()).update(names)
            tailnet_kwargs: dict[str, Any] = {}
            # With an approval a later provider can gain a replacement, so the hook stays.
            if approval is not None or any(doomed_names.values()):

                def _before_provider(provider_id: str, resources: list[ResourceConfig]) -> None:
                    doomed = [r for r in resources if r.name in doomed_names.get(provider_id, ())]
                    if doomed:
                        _remove_tailnet_devices(self.console, doomed, env_config)

                tailnet_kwargs["before_provider"] = _before_provider
            if approval is not None:
                tailnet_kwargs["approval"] = approval

            if parallel and len(resources_by_provider) > 1:
                results = self._apply_parallel(
                    env_name,
                    deployment_id,
                    resources_by_provider,
                    resource_filter,
                    auto_approve,
                    max_workers,
                    package_filter=package_filter,
                    add_only=add_only,
                    **({"skip_firmware_update": True} if skip_firmware_update else {}),
                    **tailnet_kwargs,
                )
            else:
                results = self._apply_serial(
                    env_name,
                    deployment_id,
                    resources_by_provider,
                    resource_filter,
                    auto_approve,
                    package_filter=package_filter,
                    add_only=add_only,
                    **({"skip_firmware_update": True} if skip_firmware_update else {}),
                    **tailnet_kwargs,
                )

            for pid in skipped_ids:
                results[pid] = {"skipped": SKIPPED_OFFLINE}

            # Move DHCP clients of a renumbered subnet onto their new leases (#2000).
            if self._get_providers is not None:
                settle_dhcp_clients(
                    self.console, env_name, env_config, self._get_providers(), results
                )

            # Execute resource-level after_apply hooks
            for resources in resources_by_provider.values():
                for resource in resources:
                    if not filter_set or resource.name in filter_set:
                        self._execute_resource_hooks(
                            env_name, "after_apply", resource, resource.provider
                        )

            # Execute environment-level after_apply hooks
            self._execute_env_hooks(env_name, "after_apply", env_config)

            if run_handlers:
                self._run_requested_handlers(
                    env_name,
                    deployment_id,
                    run_handlers,
                    resources_by_provider,
                    package_filter,
                )

            self.state_manager.update_deployment_status(deployment_id, DeploymentStatus.COMPLETED)
            self._emit_workflow_event(
                EventType.AFTER_APPLY,
                env_name,
                {"deployment_id": deployment_id, "results": results},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
        except Exception as exc:
            self.state_manager.update_deployment_status(
                deployment_id, DeploymentStatus.FAILED, str(exc)
            )
            self._emit_workflow_event(
                EventType.APPLY_FAILED,
                env_name,
                {"deployment_id": deployment_id, "error": str(exc)},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
            # the CLI renders these cleanly
            if not isinstance(exc, ProviderFilterError | PlanChangedError | ApplyDeclinedError):
                self.console.print(traceback.format_exc(), style="dim red")
            raise
        finally:
            # Render the warnings summary (even on the failure path), then
            # clean up the temp file and restore the prior env var for
            # nesting safety (tests, library callers).
            try:
                collected = infra_warnings.read_warnings(warnings_path)
                infra_warnings.render_warnings_panel(collected, self.console)
            except Exception:
                logger.exception("failed to render warnings summary")
            try:
                warnings_path.unlink(missing_ok=True)
            except OSError as exc:
                logger.debug("failed to unlink warnings file %s: %s", warnings_path, exc)
            if prior_warnings_env is None:
                os.environ.pop(infra_warnings.ENV_VAR, None)
            else:
                os.environ[infra_warnings.ENV_VAR] = prior_warnings_env

        return results

    def _run_requested_handlers(
        self,
        env_name: str,
        deployment_id: int,
        run_handlers: Sequence[RunHandler],
        resources_by_provider: dict[str, list[ResourceConfig]],
        package_filter: str | None,
    ) -> None:
        """Run the handlers named with ``--run-handler`` once per package-variables group.

        Each handler gets the context an apply gives it: the package's resolved variables
        and its resource names as targets. ``requires`` does not gate a forced run.

        Raises:
            EventAbortedError: If a handler fails with ``abort`` set.
        """
        for handler in run_handlers:
            package_resources = handler.config.get("_package_resources")
            package_providers = handler.config.get("_package_providers")
            members = [
                r
                for pid, rs in resources_by_provider.items()
                if package_providers is None or pid in package_providers
                for r in rs
                if package_resources is None or r.name in package_resources
            ]
            if not members:
                self.console.print(
                    f"[yellow]Handler {escape(handler.label)}: no resources of its package "
                    "are in this apply; skipped[/yellow]"
                )
                continue
            self.console.print(f"\n[bold]Running handler {escape(handler.label)}...[/bold]")
            groups = group_by_package_variables((r.name, r.package_variables) for r in members)
            for names, group_vars in groups:
                context = EventContext(
                    event_type=handler.event_type,
                    environment=env_name,
                    data={"action": "run-handler", "resources": names},
                    deployment_id=deployment_id,
                    target_resources=names,
                    package_variables=group_vars,
                    package_filter=package_filter,
                )
                result = self.event_manager.run_handler(handler.event_type, handler.config, context)
                if not result.success and result.abort:
                    raise EventAbortedError(handler.event_type, result)

    def _store_rollback_snapshot(
        self,
        deployment_id: int,
        env_name: str,
        all_resources: list[ResourceConfig],
    ) -> None:
        snapshot: RollbackData = {
            "environment": env_name,
            "timestamp": datetime.now(UTC).isoformat(),
            "resources": [
                {"provider": r.provider, "type": r.type, "name": r.name} for r in all_resources
            ],
        }
        self.state_manager.update_deployment_rollback_data(
            deployment_id=deployment_id, rollback_data=snapshot
        )

    def _print_header(
        self, label: str, env_name: str, resource_filter: list[str] | None, style: str
    ) -> None:
        if resource_filter:
            self.console.print(
                f"\n[{style}]{label} infrastructure for: {env_name} "
                f"(resources: {', '.join(resource_filter)})[/{style}]"
            )
        else:
            self.console.print(f"\n[{style}]{label} infrastructure for: {env_name}[/{style}]")


# Event types a destroy fires, so an unbuildable handler of another type does not block it (#2034).
DESTROY_EVENT_TYPES = (
    EventType.BEFORE_DESTROY,
    EventType.AFTER_DESTROY,
    EventType.DESTROY_FAILED,
    EventType.RESOURCE_DELETING,
    EventType.RESOURCE_DELETED,
)


class DestroyOrchestrator(HookExecutionMixin):
    """Handle destroy operations with consistent tracking."""

    def __init__(
        self,
        console: Console,
        state_manager: StateManager,
        event_manager: EventManager,
        runner_registry: RunnerRegistry,
        get_providers: Callable[[], dict[str, ProviderBase]],
        load_resources: Callable[
            [str], tuple[list[ResourceConfig], dict[str, list[ResourceConfig]]]
        ],
        iter_provider_batches: Callable[
            [dict[str, list[ResourceConfig]], list[str] | None, bool, str | None],
            list[ProviderResourceBatch],
        ],
        get_current_user: Callable[[], str],
        hook_manager: HookManager | None = None,
        load_environment: Callable[[str], EnvironmentConfig | None] | None = None,
        has_policies: Callable[[], bool] | None = None,
        check_policies: Callable[[str, list[ResourceConfig], bool], None] | None = None,
    ) -> None:
        self.console = console
        self.state_manager = state_manager
        self.event_manager = event_manager
        self.runner_registry = runner_registry
        self._get_providers = get_providers
        self._load_resources = load_resources
        self._iter_provider_batches = iter_provider_batches
        self._get_current_user = get_current_user
        self._hook_manager = hook_manager
        self._load_environment = load_environment
        self._has_policies = has_policies
        self._check_policies = check_policies

        # Dynamically create all registered runners
        self.runners: dict[str, BaseRunner] = {}
        for tool_name in self.runner_registry.list_runners():
            runner = self.runner_registry.create_runner(tool_name, console=self.console)
            if runner:
                self.runners[tool_name] = runner

    def destroy(
        self,
        env_name: str,
        resource_filter: list[str] | None,
        auto_approve: bool,
        confirm_callback: Callable[[], bool] | None = None,
        package_filter: str | None = None,
        *,
        provider_filter: list[str] | None = None,
        enforce_policies: bool = False,
        allow_aiqum_leftover: bool = False,
    ) -> dict[str, Any]:
        """Destroy all requested resources.

        Args:
            env_name: Environment to destroy.
            resource_filter: Optional resource names to target.
            auto_approve: Skip the confirmation prompt.
            confirm_callback: Asked for confirmation when ``auto_approve`` is False.
            package_filter: Optional package name to restrict event handlers.
            provider_filter: Optional provider ids to target.
            enforce_policies: If True, check the resources the destroy would remove against
                the policies and stop on an error-level violation, before the
                ``BEFORE_DESTROY`` event, any hook, the prompt or any deletion (#2041).
            allow_aiqum_leftover: Handed to the runners as ``allow_aiqum_leftover``: the AIQUM
                runner leaves a data source AIQUM cannot finish deleting in AIQUM and reports it
                as a ``leftover_resources`` entry, which is recorded failed (#2097).

        Returns:
            Destroy results per provider and tool.
        """
        # Load environment config for hooks and event handlers
        env_config = self._load_environment(env_name) if self._load_environment else None

        # Refuse before any deployment record, event or generated file (#1153).
        if resource_filter:
            self._refuse_unsafe_filtered_destroy(
                env_name, resource_filter, provider_filter, env_config
            )

        destroy_metadata: DestroyDeploymentMetadata = {
            "resource_filter": resource_filter,
            "auto_approve": auto_approve,
            "provider_filter": provider_filter,
        }
        deployment_id = self.state_manager.create_deployment(
            environment=env_name,
            command="destroy",
            user=self._get_current_user(),
            dry_run=False,
            metadata=destroy_metadata,
        )

        results: dict[str, Any] = {}

        self._load_event_config(env_config)

        try:
            _, resources_by_provider = self._load_resources(env_name)
            # A destroy handler that cannot be built fails the destroy now, before anything
            # is destroyed, unless it sets continue_on_error (#2034, as for apply in #2035).
            self._check_destroy_handlers(resources_by_provider, resource_filter, provider_filter)
            if enforce_policies:
                self._enforce_destroy_policies(
                    env_name, resources_by_provider, resource_filter, provider_filter
                )
            # after `_load_resources` so package handlers are registered (#1405)
            self._emit_workflow_event(
                EventType.BEFORE_DESTROY,
                env_name,
                {"deployment_id": deployment_id, "auto_approve": auto_approve},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
            self._print_header("Destroying", env_name, resource_filter, "bold red")

            if not auto_approve:
                if confirm_callback:
                    should_continue = confirm_callback()
                else:
                    # If auto_approve is False and no callback, then CLI should have handled it.
                    # This indicates an improper call from the CLI.
                    self.console.print(
                        "[red]Error: Confirmation callback needed for destroy.[/red]"
                    )
                    self.state_manager.update_deployment_status(
                        deployment_id,
                        DeploymentStatus.FAILED,
                        "Confirmation callback required but not provided",
                    )
                    return {"success": False, "error": "Confirmation not provided"}

                if not should_continue:
                    self.console.print("[yellow]Aborted[/yellow]")
                    self.state_manager.update_deployment_status(
                        deployment_id, DeploymentStatus.FAILED, "User aborted"
                    )
                    return {"success": False, "message": "User aborted"}

            # Unfiltered, so a filtered destroy still finds the DHCP reservation
            # that gives a destroyed VM its IP (#656).
            all_resources = [r for rs in resources_by_provider.values() for r in rs]
            resources_by_provider = _apply_provider_filter(resources_by_provider, provider_filter)
            # Hand each package the values recorded when it was deployed, before any event
            # fires or row is marked destroyed (#1954).
            resources_by_provider = {
                name: self._with_deployed_inputs(env_name, name, rs)
                for name, rs in resources_by_provider.items()
            }
            providers = self._get_providers()
            destroyed_resources: list[ResourceConfig] = []
            # The first failure of the run, raised after the cleanup of what was deleted (#2034).
            failure: Exception | None = None
            cleanup_errors: list[Exception] = []

            # Execute environment-level before_destroy hooks
            self._execute_env_hooks(env_name, "before_destroy", env_config)

            # Use REVERSE order for destroy - application providers (kubernetes) before
            # infrastructure providers (proxmox, opnsense)
            batches = self._iter_provider_batches(
                resources_by_provider, resource_filter, True, env_name
            )

            # Package-level on_destroying handlers run now, while the resources
            # still exist and before any terraform destroy (#1646).
            self._emit_aggregate_destroying_events(
                env_name, [r for b in batches for r in b.resources], package_filter
            )

            for batch in batches:
                provider_name = batch.name
                resources = batch.resources
                provider = providers.get(provider_name)
                if not provider:
                    continue

                self.console.print(f"\n[bold]Destroying {provider_name}...[/bold]")
                try:
                    resource_ids = self._prepare_provider_destroy(
                        deployment_id,
                        env_name,
                        provider,
                        provider_name,
                        resources,
                        resources_by_provider.get(provider_name, []),
                        env_config,
                        resource_filter,
                        package_filter,
                    )
                except Exception as exc:
                    # Nothing of this provider was destroyed; the ones before it still get
                    # their cleanup below (#2034).
                    failure = exc
                    break

                # Best effort: clear what would block the destroy (#1992).
                try:
                    for line in provider.prepare_destroy(resources, env_config):
                        self.console.print(f"  {line}", markup=False)
                except Exception as exc:
                    self.console.print(
                        f"  [yellow]Warning: could not prepare {provider_name} for "
                        f"destroy: {exc}[/yellow]"
                    )

                provider_results: dict[str, Any] = {}
                all_outcomes: list[ResourceOutcome] = []
                provider_failure: Exception | None = None
                owed_reloads = read_owed_reloads(self.state_manager, env_name, provider_name)
                reports_outcomes = False
                verifiers: list[VerifiesDestroy] = []
                still_present: set[str] | None = None
                leftover: set[str] = set()
                verify_failed = False
                active_iac = env_config.iac_tool.value if env_config else IaCTool.TERRAFORM.value
                for tool_name, runner in self.runners.items():
                    # Skip IaC runners that don't match the configured tool
                    if tool_name in _IAC_TOOL_KEYS and tool_name != active_iac:
                        continue
                    # Only IaC runners auto-run; config tools run as event handlers
                    if not runner.is_iac_runner:
                        continue
                    if not isinstance(runner, Destroyable):
                        self.console.print(
                            f"  [dim]Skipping {tool_name}: does not support destroy[/dim]"
                        )
                        continue

                    self.console.print(f"  [dim]Running {tool_name} destroy...[/dim]")

                    starting_event: RunnerEventData = {
                        "provider": provider_name,
                        "runner": tool_name,
                        "phase": "destroy",
                    }
                    warnings.warn(
                        "RUNNER_STARTING event is deprecated. "
                        "Use resource lifecycle events instead.",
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

                    try:
                        if isinstance(runner, ForgetsKeptOnDestroy):
                            runner.forget_kept_on_destroy(provider, resources)
                        extra_kwargs: dict[str, Any] = (
                            {"pending_reloads": owed_reloads} if owed_reloads else {}
                        )
                        if allow_aiqum_leftover:
                            extra_kwargs["allow_aiqum_leftover"] = True
                        runner_result = runner.destroy(
                            provider,
                            auto_approve=auto_approve,
                            target_resources=resource_filter if resource_filter else None,
                            parallelism=provider.terraform_parallelism,
                            resource_names=[
                                r.name
                                for r in (
                                    resources_by_provider.get(provider_name, [])
                                    if resource_filter
                                    else resources
                                )
                            ],
                            **extra_kwargs,
                        )
                        provider_results[tool_name] = runner_result
                        leftover.update(
                            item["name"]
                            for item in collect_leftovers(
                                {provider_name: {tool_name: runner_result}}
                            )
                        )
                        sync_reload_ledger(
                            self.state_manager,
                            deployment_id,
                            provider_name,
                            owed_reloads,
                            runner_result.get("pending_reloads"),
                        )

                        # Collect resource outcomes from IaC runner
                        raw_outcomes = runner_result.get("resource_outcomes", [])
                        outcomes = cast(list[ResourceOutcome], raw_outcomes)
                        all_outcomes.extend(outcomes)
                        reports_outcomes = reports_outcomes or "resource_outcomes" in runner_result

                        # Honor the runner's success flag: if terraform
                        # exited non-zero (e.g. prevent_destroy), raise so
                        # the CLI reports failure rather than printing a
                        # misleading success message. The surrounding
                        # ``except Exception`` handler emits RUNNER_FAILED.
                        raise_on_runner_failure(
                            runner_result,
                            provider_name=provider_name,
                            phase="destroy",
                            runner_name=tool_name,
                        )

                        # Verify state: defense-in-depth check for the case
                        # where terraform exits 0 but a resource is still
                        # present in state.
                        if isinstance(runner, VerifiesDestroy):
                            verifiers.append(runner)
                            expected_names = [r.name for r in resources]
                            remaining = runner.verify_destroyed(provider, expected_names)
                            if remaining:
                                still_present = (still_present or set()) | set(remaining)
                                verify_failed = True
                                raise TerraformError(
                                    (
                                        f"Destroy reported success for provider "
                                        f"'{provider_name}' but "
                                        f"{len(remaining)} resource(s) remain "
                                        f"in state: {remaining}"
                                    ),
                                    exit_code=runner_result.get("exit_code"),
                                )

                        completed_event: RunnerEventData = {
                            "provider": provider_name,
                            "runner": tool_name,
                            "phase": "destroy",
                            "success": bool(runner_result.get("success", False)),
                        }
                        warnings.warn(
                            "RUNNER_COMPLETED event is deprecated. "
                            "Use resource lifecycle events instead.",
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
                            "phase": "destroy",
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
                        # Settled below, resource by resource: what was deleted keeps
                        # its cleanup, the rest is marked failed (#2034).
                        provider_failure = exc
                        if isinstance(runner, VerifiesDestroy) and runner not in verifiers:
                            verifiers.append(runner)
                        break

                settled = self._settle_provider(
                    env_name,
                    provider_name,
                    provider,
                    resources,
                    resource_ids,
                    all_outcomes,
                    reports_outcomes=reports_outcomes,
                    completed=provider_failure is None or verify_failed,
                    verifiers=verifiers,
                    still_present=still_present,
                    leftover=leftover,
                    resource_filter=resource_filter,
                    package_filter=package_filter,
                    cleanup_errors=cleanup_errors,
                )
                destroyed_resources.extend(settled)

                # Replace ResourceOutcome objects with JSON-safe dicts
                for result in provider_results.values():
                    if isinstance(result, dict) and "resource_outcomes" in result:
                        result["resource_outcomes"] = [
                            o.to_dict() if hasattr(o, "to_dict") else o
                            for o in result["resource_outcomes"]
                        ]
                results[provider_name] = provider_results
                if provider_failure is not None:
                    failure = provider_failure
                    break
                if cleanup_errors:
                    # A failed or aborting cleanup ends the run before the next provider.
                    break

            # What was deleted gets its cleanup even when a later provider failed (#2034).
            self._cleanup_destroyed(
                env_name,
                destroyed_resources,
                all_resources,
                env_config,
                package_filter,
                cleanup_errors,
            )

            if failure is not None:
                for cleanup_error in cleanup_errors:
                    failure.add_note(
                        f"cleanup after the failed destroy also failed: {cleanup_error}"
                    )
                raise failure
            if cleanup_errors:
                for extra in cleanup_errors[1:]:
                    cleanup_errors[0].add_note(f"cleanup also failed: {extra}")
                raise cleanup_errors[0]

            # Execute environment-level after_destroy hooks
            self._execute_env_hooks(env_name, "after_destroy", env_config)

            self.state_manager.update_deployment_status(deployment_id, DeploymentStatus.COMPLETED)
            self._emit_workflow_event(
                EventType.AFTER_DESTROY,
                env_name,
                {"deployment_id": deployment_id, "results": results},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
            self._print_leftovers(results)
        except Exception as exc:
            self.state_manager.update_deployment_status(
                deployment_id, DeploymentStatus.FAILED, str(exc)
            )
            self._emit_workflow_event(
                EventType.DESTROY_FAILED,
                env_name,
                {"deployment_id": deployment_id, "error": str(exc)},
                resource_filter=resource_filter,
                package_filter=package_filter,
                provider_filter=provider_filter,
            )
            if not isinstance(exc, ProviderFilterError):  # the CLI renders that one cleanly
                self.console.print(traceback.format_exc(), style="dim red")
            self._print_leftovers(results)
            raise

        return results

    def _print_leftovers(self, results: dict[str, Any]) -> None:
        """Print what a destroy left in place on purpose, so it is not lost (#2097)."""
        for item in collect_leftovers(results):
            self.console.print(f"[yellow]Left in place: {escape(item['message'])}[/yellow]")

    def _prepare_provider_destroy(
        self,
        deployment_id: int,
        env_name: str,
        provider: ProviderBase,
        provider_name: str,
        resources: list[ResourceConfig],
        all_provider_resources: list[ResourceConfig],
        env_config: EnvironmentConfig | None,
        resource_filter: list[str] | None,
        package_filter: str | None,
    ) -> dict[str, int]:
        """Generate a provider's files and run its ``before_destroy`` hooks.

        Args:
            deployment_id: Deployment row of this destroy.
            env_name: Environment name.
            provider: Provider instance.
            provider_name: Provider name.
            resources: Resources of this provider in the destroy.
            all_provider_resources: Every resource of this provider, unfiltered.
            env_config: Environment configuration.
            resource_filter: Optional resource name filter.
            package_filter: Optional package name to restrict event handlers.

        Returns:
            State row id of each resource, recorded as being destroyed.
        """
        provider.set_environment(env_name)

        # Regenerate IaC configs from current resources so terraform
        # destroy operates on the current package configuration, not a
        # stale snapshot from the last plan/apply. Mirrors plan's
        # filter logic: when a filter is active, generate ALL resources
        # for the provider so terraform doesn't see filtered-out
        # resources as deletions (the filter is applied via -target).
        ensure_directories = getattr(provider, "ensure_directories", None)
        if callable(ensure_directories):
            ensure_directories()

        generate_resources = all_provider_resources if resource_filter else resources
        active_iac_value = env_config.iac_tool.value if env_config else IaCTool.TERRAFORM.value
        iac_runners = [
            (tool_name, runner)
            for tool_name, runner in self.runners.items()
            if runner.is_iac_runner
            and not (tool_name in _IAC_TOOL_KEYS and tool_name != active_iac_value)
        ]
        _regenerate_iac_configs(
            provider,
            provider_name,
            generate_resources,
            iac_runners,
            self.console,
        )

        # Execute resource-level before_destroy hooks
        for resource in resources:
            self._execute_resource_hooks(env_name, "before_destroy", resource, provider_name)

        return self._track_destroying_resources(
            deployment_id, env_name, provider_name, resources, package_filter
        )

    def _refuse_unsafe_filtered_destroy(
        self,
        env_name: str,
        resource_filter: list[str],
        provider_filter: list[str] | None,
        env_config: EnvironmentConfig | None,
    ) -> None:
        """Ask each active IaC runner whether the filtered destroy is safe.

        Args:
            env_name: Environment being destroyed
            resource_filter: Resource names the destroy is limited to
            provider_filter: Optional provider names the destroy is limited to
            env_config: Environment config, which selects the active IaC tool

        Raises:
            FilteredDestroyRefusedError: If a runner refuses the destroy
        """
        _, resources_by_provider = self._load_resources(env_name)
        resources_by_provider = _apply_provider_filter(resources_by_provider, provider_filter)
        providers = self._get_providers()
        active_iac = env_config.iac_tool.value if env_config else IaCTool.TERRAFORM.value
        for batch in self._iter_provider_batches(
            resources_by_provider, resource_filter, True, env_name
        ):
            provider = providers.get(batch.name)
            if not provider:
                continue
            for tool_name, runner in self.runners.items():
                if tool_name in _IAC_TOOL_KEYS and tool_name != active_iac:
                    continue
                if runner.is_iac_runner and isinstance(runner, ChecksFilteredDestroy):
                    runner.check_filtered_destroy(provider, batch.resources)

    def _track_destroying_resources(
        self,
        deployment_id: int,
        env_name: str,
        provider_name: str,
        resources: list[ResourceConfig],
        package_filter: str | None = None,
    ) -> dict[str, int]:
        resource_ids: dict[str, int] = {}
        for resource in resources:
            tracked_resource = self.state_manager.track_resource(
                deployment_id=deployment_id,
                environment=env_name,
                provider=provider_name,
                resource_type=resource.type,
                name=resource.name,
                state=ResourceState.DELETING,
                config=stored_config(resource),
            )
            resource_ids[resource.name] = tracked_resource.id
            self.event_manager.emit_event(
                EventType.RESOURCE_DELETING,
                env_name,
                {
                    "resource_id": tracked_resource.id,
                    "provider": provider_name,
                    "name": resource.name,
                    "terraform_id": tracked_resource.terraform_id,
                },
                target_resources=[resource.name],
                package_filter=package_filter,
                resource_scoped=True,
            )
        return resource_ids

    def _finalize_destroyed_resources(
        self,
        env_name: str,
        provider_name: str,
        resource_ids: dict[str, int],
        package_filter: str | None = None,
    ) -> None:
        for resource_name, resource_id in resource_ids.items():
            self.state_manager.update_resource_state(
                resource_id=resource_id,
                state=ResourceState.DELETED,
            )
            self.event_manager.emit_event(
                EventType.RESOURCE_DELETED,
                env_name,
                {"resource_id": resource_id, "provider": provider_name, "name": resource_name},
                target_resources=[resource_name],
                package_filter=package_filter,
                resource_scoped=True,
            )

    def _forget_destroyed_hosts(
        self, destroyed: list[ResourceConfig], all_resources: list[ResourceConfig]
    ) -> None:
        """Remove destroyed hosts from each package jumphost's ``known_hosts`` (#656).

        A failure is reported as a warning; the destroy has already succeeded.

        Args:
            destroyed: Resources the destroy removed.
            all_resources: Every resource in the environment, unfiltered.
        """
        for jumphost, hosts in hosts_to_forget(destroyed, all_resources).items():
            error = forget_on_jumphost(jumphost, hosts)
            if error:
                logger.warning("Could not clear known_hosts on %s: %s", jumphost, error)
                self.console.print(
                    f"[yellow]Warning: could not remove {', '.join(hosts)} from "
                    f"known_hosts on {jumphost}: {error}[/yellow]"
                )
            else:
                self.console.print(f"Removed {', '.join(hosts)} from known_hosts on {jumphost}")

    def _remove_tailnet_devices(
        self, destroyed: list[ResourceConfig], env_config: EnvironmentConfig | None
    ) -> None:
        """Remove the tailnet devices of destroyed instances (#1401, #1776).

        Args:
            destroyed: Resources the destroy removed.
            env_config: The environment config holding the Tailscale credentials.
        """
        _remove_tailnet_devices(self.console, destroyed, env_config, include_cleanup_devices=True)

    def _fire_destroy_lifecycle_events(
        self,
        env_name: str,
        provider_name: str,
        resources: list[ResourceConfig],
        outcomes: list[ResourceOutcome],
        resource_filter: list[str] | None,
        package_filter: str | None = None,
        *,
        errors: list[Exception] | None = None,
    ) -> None:
        """Fire on_destroy resource lifecycle events for the deleted resources.

        Each resource's handlers run once, however many delete outcomes it has.

        Args:
            env_name: Environment name
            provider_name: Provider name
            resources: List of resource configurations
            outcomes: Delete outcomes of the resources to clean up
            resource_filter: Optional resource name filter
            package_filter: Optional package name to restrict event handlers
            errors: When given, a handler error is added here and the other resources still
                get their handlers (#2034); otherwise it is raised.

        Raises:
            EventAbortedError: A handler aborts, or cannot be built and has no
                ``continue_on_error``, and ``errors`` is not given.
        """
        if not outcomes:
            return

        resource_by_name: dict[str, ResourceConfig] = {r.name: r for r in resources}
        done: set[str] = set()

        for outcome in outcomes:
            if outcome.action != "delete" or outcome.resource_name in done:
                continue
            done.add(outcome.resource_name)
            try:
                self._fire_resource_destroy_handlers(
                    env_name, provider_name, resource_by_name, outcome, package_filter
                )
            except Exception as exc:
                if errors is None:
                    raise
                logger.error("on_destroy for '%s' failed: %s", outcome.resource_name, exc)
                errors.append(exc)

    def _fire_resource_destroy_handlers(
        self,
        env_name: str,
        provider_name: str,
        resource_by_name: dict[str, ResourceConfig],
        outcome: ResourceOutcome,
        package_filter: str | None,
    ) -> None:
        """Register and emit one deleted resource's ``on_destroy`` handlers."""
        resource = resource_by_name.get(outcome.resource_name)
        if not resource or not resource.events:
            return

        handlers = resource.events.get("on_destroy", [])
        if not handlers:
            return

        logger.info(
            "Firing on_destroy handlers for resource '%s'",
            outcome.resource_name,
        )

        qualified_owner = f"{provider_name}:{outcome.resource_name}"
        for handler_config in handlers:
            tagged_config = {**handler_config, "_resource_owner": qualified_owner}
            try:
                self.event_manager.register_handler(EventType.RESOURCE_DELETED, tagged_config)
            except ValueError as e:
                logger.error(
                    "Failed to register on_destroy handler for resource '%s': %s",
                    outcome.resource_name,
                    e,
                )
                # Skipping it would drop the cleanup of a resource that is gone (#2034).
                abort = handler_build_abort(EventType.RESOURCE_DELETED, tagged_config, e)
                if abort is not None:
                    raise abort from e
                continue

        handler_results = self.event_manager.emit_event(
            EventType.RESOURCE_DELETED,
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
                raise EventAbortedError(EventType.RESOURCE_DELETED, hr)

    def _check_destroy_handlers(
        self,
        resources_by_provider: dict[str, list[ResourceConfig]],
        resource_filter: list[str] | None,
        provider_filter: list[str] | None,
    ) -> None:
        """Fail before anything is destroyed when a destroy handler cannot be built (#2034).

        Args:
            resources_by_provider: Every resource of the environment, by provider.
            resource_filter: Resource names the destroy is limited to, if any.
            provider_filter: Providers the destroy is limited to, if any.

        Raises:
            EventAbortedError: For the first handler that cannot be built and has no
                ``continue_on_error``.
        """
        self.event_manager.raise_on_invalid_handlers(DESTROY_EVENT_TYPES)
        scoped = _apply_provider_filter(resources_by_provider, provider_filter)
        self.event_manager.check_resource_handlers(
            [
                r
                for rs in scoped.values()
                for r in rs
                if not resource_filter or r.name in resource_filter
            ],
            destroy=True,
        )

    def _settle_provider(
        self,
        env_name: str,
        provider_name: str,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        resource_ids: dict[str, int],
        outcomes: list[ResourceOutcome],
        *,
        reports_outcomes: bool,
        completed: bool,
        verifiers: list[VerifiesDestroy],
        still_present: set[str] | None,
        leftover: set[str] | None = None,
        resource_filter: list[str] | None,
        package_filter: str | None,
        cleanup_errors: list[Exception],
    ) -> list[ResourceConfig]:
        """Record and clean up each resource of a provider by what happened to it (#2034).

        A resource counts as deleted when a runner reported a ``delete`` outcome for its
        primary object and no verifier finds any of its objects still present. A resource
        with several terraform objects is therefore deleted only when all are gone.

        - Every runner returned success: all resources are recorded deleted (a runner that
          succeeded has nothing left to delete; outcomes only list what it changed), except
          those a verifier still finds. Those without a delete outcome are named in the
          output. Cleanup (on_destroy handlers, known_hosts, tailnet) needs a delete outcome,
          because a resource that was never created must not run it. A provider whose
          runners report no per-resource outcomes (the key is absent) has all its resources
          cleaned up, since its success covers all of them.
        - A runner failed: only resources with a delete outcome that no verifier finds are
          deleted. The rest are marked failed, including all resources of a runner that
          reports no outcomes. A verifier that cannot answer counts as "still present".

        Cleanup errors are added to ``cleanup_errors`` and never stop the other resources.

        Args:
            env_name: Environment name.
            provider_name: Provider name.
            provider: Provider instance.
            resources: Resources of this provider in the destroy.
            resource_ids: State row id of each resource.
            outcomes: Resource outcomes of every runner that ran.
            reports_outcomes: Whether any runner returned a ``resource_outcomes`` key.
            completed: Whether every runner reported success.
            verifiers: Runners able to list resources still present.
            still_present: Names a verifier already reported as present, if any.
            leftover: Names a runner left in place on purpose (#2097). They are recorded
                failed with no cleanup, and the destroy goes on.
            resource_filter: Optional resource name filter.
            package_filter: Optional package name to restrict event handlers.
            cleanup_errors: Collects errors of the cleanup.

        Returns:
            The resources that got their cleanup (the ones that were really deleted).
        """
        names = [r.name for r in resources]
        evidence: dict[str, ResourceOutcome] = {}
        for outcome in outcomes:
            if (
                outcome.action == "delete"
                and outcome.resource_name in resource_ids
                and outcome.resource_name not in evidence
                and not is_helper_outcome(provider, outcome)
            ):
                evidence[outcome.resource_name] = outcome

        remaining = set(still_present or ())
        if still_present is None and not completed and verifiers:
            remaining = self._remaining_after_failure(provider, names, verifiers, set(evidence))
        remaining |= set(leftover or ())

        if completed:
            deleted = {n for n in names if n not in remaining}
            cleanup = deleted if not reports_outcomes else deleted & set(evidence)
            quiet = sorted(deleted - set(evidence)) if reports_outcomes else []
            if quiet:
                self.console.print(
                    f"  [dim]{provider_name}: recorded as gone without a delete outcome: "
                    f"{', '.join(quiet)}[/dim]"
                )
        else:
            deleted = set(evidence) - remaining
            cleanup = deleted

        failed_ids = {n: i for n, i in resource_ids.items() if n not in deleted}
        if failed_ids:
            mark_resources_failed(
                self.state_manager,
                self.event_manager,
                env_name,
                provider_name,
                failed_ids,
                phase="destroy",
                package_filter=package_filter,
            )

        cleaned = [r for r in resources if r.name in cleanup]
        delete_outcomes = [
            evidence.get(r.name)
            or ResourceOutcome(address="", action="delete", resource_name=r.name)
            for r in cleaned
        ]
        self._fire_destroy_lifecycle_events(
            env_name,
            provider_name,
            resources,
            delete_outcomes,
            resource_filter,
            package_filter,
            errors=cleanup_errors,
        )
        self._finalize_destroyed_resources(
            env_name,
            provider_name,
            {n: i for n, i in resource_ids.items() if n in deleted},
            package_filter,
        )

        # The resource's own after_destroy hooks follow it, since a second destroy never finds
        # it again. The environment's after_destroy hooks, like after_apply, wait for a
        # destroy that succeeded as a whole.
        for resource in resources:
            if resource.name not in deleted:
                continue
            try:
                self._execute_resource_hooks(env_name, "after_destroy", resource, provider_name)
            except Exception as exc:
                logger.error("after_destroy hook of '%s' failed: %s", resource.name, exc)
                cleanup_errors.append(exc)
        return cleaned

    def _remaining_after_failure(
        self,
        provider: ProviderBase,
        names: list[str],
        verifiers: list[VerifiesDestroy],
        evidence: set[str],
    ) -> set[str]:
        """Ask the verifiers which resources a failed destroy left behind.

        A verifier that raises cannot vouch for anything: every resource with a delete
        outcome then counts as still present.
        """
        remaining: set[str] = set()
        for verifier in verifiers:
            try:
                remaining.update(verifier.verify_destroyed(provider, names))
            except Exception as exc:
                logger.warning("Could not verify the failed destroy: %s", exc)
                self.console.print(
                    f"  [yellow]Warning: could not check what the failed destroy left behind: "
                    f"{exc}[/yellow]"
                )
                return set(names) | evidence
        return remaining

    def _cleanup_destroyed(
        self,
        env_name: str,
        destroyed: list[ResourceConfig],
        all_resources: list[ResourceConfig],
        env_config: EnvironmentConfig | None,
        package_filter: str | None,
        cleanup_errors: list[Exception],
    ) -> None:
        """Run the environment-wide cleanup of the deleted resources, each step on its own.

        Args:
            env_name: Environment name.
            destroyed: Resources that were deleted, across the providers destroyed so far.
            all_resources: Every resource of the environment, unfiltered.
            env_config: Environment configuration.
            package_filter: Optional package name to restrict event handlers.
            cleanup_errors: Collects errors of the steps.
        """
        steps: list[Callable[[], None]] = [
            lambda: self._forget_destroyed_hosts(destroyed, all_resources),
            lambda: self._remove_tailnet_devices(destroyed, env_config),
            # Aggregate RESOURCE_DELETED for group handlers (requires: [...])
            lambda: self._emit_aggregate_destroy_events(env_name, destroyed, package_filter),
        ]
        for step in steps:
            try:
                step()
            except Exception as exc:
                logger.error("Destroy cleanup step failed: %s", exc)
                cleanup_errors.append(exc)

    def _with_deployed_inputs(
        self, env_name: str, provider_name: str, resources: list[ResourceConfig]
    ) -> list[ResourceConfig]:
        """Attach each package's recorded deploy-time values to its resources (#1954).

        A state read error is logged and leaves the resources unchanged, so it never fails
        the destroy.
        """
        try:
            managed_rows = self.state_manager.get_managed_resources(env_name, provider_name)
            return with_deployed_inputs(resources, managed_rows)
        except Exception as exc:
            logger.warning(
                "Could not read recorded deploy-time values for %s: %s", provider_name, exc
            )
            return resources

    def _enforce_destroy_policies(
        self,
        env_name: str,
        resources_by_provider: dict[str, list[ResourceConfig]],
        resource_filter: list[str] | None,
        provider_filter: list[str] | None,
    ) -> None:
        """Block the destroy on an error-level policy violation of a resource it removes (#2041).

        Same check, same blocking and same events as ``infra plan --enforce-policies``, applied
        to the resources the destroy is scoped to.

        Raises:
            Exception: If an error-level policy is violated.
        """
        if self._check_policies is None:
            raise PolicyError(
                "Cannot enforce policies: this destroy has no policy check wired in. "
                "Run without --enforce-policies."
            )
        wanted = set(resource_filter) if resource_filter else None
        scoped = _apply_provider_filter(resources_by_provider, provider_filter)
        in_scope = [r for rs in scoped.values() for r in rs if wanted is None or r.name in wanted]
        self._check_policies(env_name, in_scope, True)

    def _emit_aggregate_destroying_events(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        package_filter: str | None = None,
    ) -> None:
        """Emit one aggregate RESOURCE_DELETING per package-variables group.

        Runs after confirmation and before any provider is destroyed, so group
        handlers (``on_destroying`` with ``requires: [...]``) fire once, with
        their package's variables, while the resources still exist.

        Args:
            env_name: Environment name
            resources: Resources about to be destroyed
            package_filter: Optional package name to restrict event handlers

        Raises:
            EventAbortedError: If a handler fails with ``abort`` set
        """
        groups = group_by_package_variables((r.name, r.package_variables) for r in resources)

        for names, group_vars in groups:
            handler_results = self.event_manager.emit_event(
                EventType.RESOURCE_DELETING,
                env_name,
                {"action": "delete", "resources": names},
                target_resources=names,
                package_variables=group_vars,
                package_filter=package_filter,
            )
            for hr in handler_results:
                if not hr.success and hr.abort:
                    raise EventAbortedError(EventType.RESOURCE_DELETING, hr)

    def _emit_aggregate_destroy_events(
        self,
        env_name: str,
        destroyed_resources: list[ResourceConfig],
        package_filter: str | None = None,
    ) -> None:
        """Emit one aggregate RESOURCE_DELETED per package-variables group.

        Runs after every provider has been destroyed, so group handlers
        (``requires: [...]``) fire once, with their package's variables.

        Args:
            env_name: Environment name
            destroyed_resources: Resources with a delete outcome
            package_filter: Optional package name to restrict event handlers

        Raises:
            EventAbortedError: If a handler fails with ``abort`` set
        """
        groups = group_by_package_variables(
            (r.name, r.package_variables) for r in destroyed_resources
        )

        for names, group_vars in groups:
            handler_results = self.event_manager.emit_event(
                EventType.RESOURCE_DELETED,
                env_name,
                {"action": "delete", "resources": names},
                target_resources=names,
                package_variables=group_vars,
                package_filter=package_filter,
            )
            for hr in handler_results:
                if not hr.success and hr.abort:
                    raise EventAbortedError(EventType.RESOURCE_DELETED, hr)

    def _print_header(
        self, label: str, env_name: str, resource_filter: list[str] | None, style: str
    ) -> None:
        if resource_filter:
            self.console.print(
                f"\n[{style}]{label} infrastructure for: {env_name} "
                f"(resources: {', '.join(resource_filter)})[/{style}]"
            )
        else:
            self.console.print(f"\n[{style}]{label} infrastructure for: {env_name}[/{style}]")
