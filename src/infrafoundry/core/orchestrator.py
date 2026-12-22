"""Core orchestration for infrastructure deployment."""

import logging
import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.console import Console

from infrafoundry.core.approved_plan import APPROVED_PLAN_DIRNAME, ApprovedRun
from infrafoundry.core.audit import AuditLogger
from infrafoundry.core.backend_keys import (
    assign_backend_peers,
    backend_provider_ids,
    left_behind_warning,
    read_recorded_backend,
)
from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.backend_config import BackendConfig
from infrafoundry.core.config_checkout import read_checkout, recordable_commit
from infrafoundry.core.dependencies import DependencyGraph
from infrafoundry.core.deployment_executor import (
    BeforeProvider,
    DeploymentExecutor,
    default_max_workers,
)
from infrafoundry.core.drift_detector import DriftDetector
from infrafoundry.core.events import EventManager
from infrafoundry.core.events.run_handler import RunHandler, select_run_handlers
from infrafoundry.core.exceptions import PlanChangedError, ProviderFilterError, ResourceFilterError
from infrafoundry.core.execution_planner import ExecutionPlanner
from infrafoundry.core.health.event_notify import EventNotifier
from infrafoundry.core.health.types import HealthContext
from infrafoundry.core.hooks import HookManager
from infrafoundry.core.orchestrator_workflows import (
    ApplyOrchestrator,
    DestroyOrchestrator,
    DriftOrchestrator,
    PlanOrchestrator,
    ProviderResourceBatch,
    RollbackOrchestrator,
    StatusOrchestrator,
    ValidationOrchestrator,
    find_managed_only_providers,
    planned_deletes,
)
from infrafoundry.core.paths import output_root
from infrafoundry.core.plan_details import has_deferred
from infrafoundry.core.policy import PolicyEngine, PolicyViolation
from infrafoundry.core.policy_checker import PolicyChecker
from infrafoundry.core.protocols import HasSnippetStrictness
from infrafoundry.core.provider import (
    ProviderBase,
    ResourceConfig,
    unsupported_resource_message,
    unsupported_resource_reason,
)
from infrafoundry.core.provider_instances import register_instance_providers
from infrafoundry.core.provider_registry_service import ProviderRegistryService
from infrafoundry.core.requirements.manager import RequirementsManager
from infrafoundry.core.runners import RunnerRegistry
from infrafoundry.core.secrets.secret_manager import SecretManager
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.lock_context import build_lock_holder_id, environment_lock
from infrafoundry.core.tailscale import describe_destroy_cleanup
from infrafoundry.core.terraform_outputs import output_ref_dependencies
from infrafoundry.core.transient import skipped_offline
from infrafoundry.core.warnings import emit_warning

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class OrchestratorStrictConfig:
    """Configuration for strict-mode safeguards."""

    strict_mode: bool = False
    fail_on_missing_secrets: bool = False
    fail_on_missing_snippets: bool = False

    def __post_init__(self) -> None:
        if self.strict_mode:
            self.fail_on_missing_secrets = True
            self.fail_on_missing_snippets = True


class Orchestrator:
    """Orchestrates infrastructure deployment across providers."""

    def __init__(
        self,
        config_manager: ConfigManager,
        output_dir: Path | None = None,
        state_manager: StateManager | None = None,
        event_manager: EventManager | None = None,
        policy_dir: Path | None = None,
        notifications_config: Path | None = None,
        strict_config: OrchestratorStrictConfig | None = None,
    ) -> None:
        """Initialize orchestrator.

        Args:
            config_manager: Configuration manager instance
            output_dir: Directory for generated files (defaults to ``output_root()``)
            state_manager: State manager instance (creates default if None)
            event_manager: Event manager instance (creates default if None)
            policy_dir: Directory containing policy files (defaults to ./policies)
            notifications_config: Ignored; deprecated (#1895). Orchestration events are
                delivered through the ``health.notify`` notifiers.
            strict_config: Configuration for strict-mode safeguards
        """
        # Kept only so the public constructor signature does not change (#1895).
        del notifications_config
        self.config_manager = config_manager
        self.output_dir = output_dir or output_root()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.console = Console()
        self.strict_config = strict_config or OrchestratorStrictConfig()
        # (env, provider id, new location) warnings already shown in this process (#1796)
        self._backend_warnings_shown: set[tuple[str, str, str | None]] = set()

        # Initialize state, event, policy, and notification managers
        self.state_manager = state_manager or StateManager()
        self.state_manager.initialize()  # Initialize database schema
        self.event_manager = event_manager or EventManager()
        # Script handlers resolve secret:// values in their env block through this (#1833)
        self.event_manager.env_config_loader = self.config_manager.load_environment
        self.policy_engine = PolicyEngine(policy_dir)
        # Orchestration events go to the opted-in health.notify notifiers (#1895)
        self.event_notifier = EventNotifier(self.config_manager.load_environment, self.console)

        # Initialize audit logger with event bus subscription
        self.audit_logger = AuditLogger(
            session_factory=self.state_manager.SessionLocal,
            event_bus=self.event_manager,
            get_current_user=self._get_current_user,
        )

        # Provider and runner management
        self.provider_registry = ProviderRegistryService(
            base_output_dir=self.output_dir,
            config_manager=self.config_manager,
            runner_registry_factory=RunnerRegistry,
        )
        self._providers = self.provider_registry.providers
        self.runner_registry = self.provider_registry.runner_registry

        # Hook manager for lifecycle hooks
        self.hook_manager = HookManager(
            config_base_dir=self.config_manager.base_dir,
            secret_manager_factory=self._create_secret_manager,
            env_config_loader=self.config_manager.load_environment,
        )

        # Initialize helper classes for orchestration tasks
        self.policy_checker = PolicyChecker(self.policy_engine, self.event_manager, self.console)
        self.drift_detector = DriftDetector(
            self.config_manager,
            self.runner_registry,
            self.event_manager,
            self.providers,
            state_manager=self.state_manager,
        )
        self.requirements_manager = RequirementsManager(
            self.config_manager, providers=self.providers
        )
        self.deployment_executor = DeploymentExecutor(
            self.runner_registry,
            self.state_manager,
            self.event_manager,
            self.providers,
            self.console,
        )
        self.validation_orchestrator = ValidationOrchestrator(
            config_manager=self.config_manager,
            console=self.console,
            get_providers=self._get_providers,
            load_resources=self._load_resources,
            iter_provider_batches=self._iter_provider_batches,
        )
        self.plan_orchestrator = PlanOrchestrator(
            console=self.console,
            state_manager=self.state_manager,
            event_manager=self.event_manager,
            runner_registry=self.runner_registry,
            get_providers=self._get_providers,
            load_resources=self._load_resources,
            iter_provider_batches=self._iter_provider_batches,
            validate_resources=self.validate_resources,
            has_policies=self._has_policies,
            check_policies=self._check_policies_wrapper,
            secret_manager_factory=self._create_secret_manager,
            get_current_user=self._get_current_user,
            fail_on_missing_secrets=self.strict_config.fail_on_missing_secrets,
            get_runner_priorities=self.provider_registry.get_runner_priorities,
            hook_manager=self.hook_manager,
            load_environment=self.config_manager.load_environment,
            find_managed_only_providers=self._find_managed_only_providers,
            validate_offline=self.validation_orchestrator.validate_offline,
        )
        self.apply_orchestrator = ApplyOrchestrator(
            console=self.console,
            state_manager=self.state_manager,
            event_manager=self.event_manager,
            load_resources=self._load_resources,
            apply_serial=self._apply_providers_serial,
            apply_parallel=self._apply_providers_parallel,
            get_current_user=self._get_current_user,
            hook_manager=self.hook_manager,
            load_environment=self.config_manager.load_environment,
            find_managed_only_providers=self._find_managed_only_providers,
            get_providers=self._get_providers,
            get_config_commit=lambda env: recordable_commit(self.config_manager.base_dir, env),
        )
        self.destroy_orchestrator = DestroyOrchestrator(
            console=self.console,
            state_manager=self.state_manager,
            event_manager=self.event_manager,
            runner_registry=self.runner_registry,
            get_providers=self._get_providers,
            load_resources=self._load_resources,
            iter_provider_batches=self._iter_provider_batches,
            get_current_user=self._get_current_user,
            hook_manager=self.hook_manager,
            load_environment=self.config_manager.load_environment,
            has_policies=self._has_policies,
            check_policies=self._check_policies_wrapper,
        )
        self.rollback_orchestrator = RollbackOrchestrator(
            console=self.console,
            state_manager=self.state_manager,
            run_locked=self._locked_rollback_apply,
            read_checkout=lambda env: read_checkout(self.config_manager.base_dir, env),
        )
        self.drift_orchestrator = DriftOrchestrator(
            drift_detector=self.drift_detector,
            get_providers=self._get_providers,
        )
        self.status_orchestrator = StatusOrchestrator(
            console=self.console,
            config_manager=self.config_manager,
            get_providers=self._get_providers,
        )

        # Subscribe the event notifier to the events notifiers can opt in to
        self.event_notifier.subscribe(self.event_manager)

    def _get_current_user(self) -> str:
        """Get current system user."""
        return os.environ.get("USER") or os.environ.get("USERNAME") or "unknown"

    def _get_providers(self) -> dict[str, ProviderBase]:
        """Get registered providers."""
        return self.providers

    def _has_policies(self) -> bool:
        """Check if policies are loaded."""
        return bool(self.policy_engine.policies)

    def _create_secret_manager(self, env_name: str) -> SecretManager:
        """Create a secret manager for an environment."""
        return SecretManager(env_name=env_name)

    def _check_policies_wrapper(
        self, env_name: str, resources: list[ResourceConfig], enforce: bool
    ) -> None:
        """Wrapper for check_policies to match PlanOrchestrator interface."""
        self.check_policies(env_name, resources, enforce=enforce)

    def register_provider(self, provider: ProviderBase) -> None:
        """Register a provider plugin.

        Args:
            provider: Provider instance to register
        """
        self._providers[provider.name] = provider
        if isinstance(provider, HasSnippetStrictness):
            provider.fail_on_missing_snippets = self.strict_config.fail_on_missing_snippets
        # Sync providers to helper classes that need them
        self.deployment_executor.providers = self._providers
        self.drift_detector.providers = self._providers

    @property
    def providers(self) -> dict[str, ProviderBase]:
        """Registered providers."""
        return self._providers

    @providers.setter
    def providers(self, value: dict[str, ProviderBase]) -> None:
        """Set providers and propagate to dependent components."""
        self._providers = value
        self.deployment_executor.providers = self._providers
        self.drift_detector.providers = self._providers

    def _find_managed_only_providers(
        self,
        env_name: str,
        resources_by_provider: dict[str, list[ResourceConfig]],
        provider_filter: list[str] | None = None,
    ) -> list[str]:
        """Find providers with managed objects but no YAML resources (#1260).

        A provider the environment does not configure is not dispatched; a warning
        names it and its managed row count instead (#1601).
        """
        configured: set[str] | None = None
        try:
            env_config = self.config_manager.load_environment(env_name)
        except FileNotFoundError:
            pass
        else:
            listed: Any = env_config.providers
            settings: Any = env_config.provider_settings
            if isinstance(listed, list | tuple | set) or isinstance(settings, dict):
                configured = set(listed) if isinstance(listed, list | tuple | set) else set()
                if isinstance(settings, dict):
                    configured.update(settings)

        def warn_unconfigured(name: str, rows: int) -> None:
            message = (
                f"{name}: {rows} managed row(s) in state but the provider is not configured "
                f"in environment '{env_name}'; not dispatching. Remove the rows with "
                f"`foundry state prune --env {env_name} --provider {name}`"
            )
            self.console.print(f"[yellow]WARNING: {message}[/yellow]")
            logger.warning(message)

        return find_managed_only_providers(
            env_name,
            resources_by_provider,
            providers=self.providers,
            runners=list(self.deployment_executor.runners.values()),
            get_managed_resources=self.state_manager.get_managed_resources,
            configured=configured,
            provider_filter=provider_filter,
            on_unconfigured=warn_unconfigured,
        )

    def _load_resources(
        self, env_name: str
    ) -> tuple[list[ResourceConfig], dict[str, list[ResourceConfig]]]:
        """Load all resources for an environment and group them by provider."""
        all_resources = self.config_manager.get_all_resources_all_providers(env_name)
        backend: BackendConfig | None = None
        try:
            env_config = self.config_manager.load_environment(env_name)
        except FileNotFoundError:
            # No settings.yaml: nothing to declare firewalls in.
            pass
        else:
            register_instance_providers(self.providers, env_config.provider_settings)
            if isinstance(env_config.backend, BackendConfig):
                backend = env_config.backend
        resources_by_provider: dict[str, list[ResourceConfig]] = {}
        for resource in all_resources:
            resources_by_provider.setdefault(resource.provider, []).append(resource)

        # Tell each provider which providers share the environment's remote state (#1464)
        for location in assign_backend_peers(self.providers, resources_by_provider, backend):
            if backend is None:
                continue
            tf_dir = self.output_dir / env_name / "terraform" / location.provider_id
            message = left_behind_warning(
                location, backend, read_recorded_backend(tf_dir), env_name=env_name
            )
            if message is None:
                continue
            shown = (env_name, location.provider_id, location.new)
            if shown in self._backend_warnings_shown:
                continue
            self._backend_warnings_shown.add(shown)
            self.console.print(f"[yellow]Warning: {message}[/yellow]")
            logger.debug(message)
            emit_warning("backend_state_key", message)

        # Register package events discovered during resource loading
        package_events = self.config_manager.get_package_events()
        if isinstance(package_events, dict) and package_events and self.event_manager:
            self.event_manager.load_config(package_events)

        return all_resources, resources_by_provider

    def _create_execution_planner(
        self,
        env_name: str,
        resources_by_provider: dict[str, list[ResourceConfig]] | None = None,
    ) -> ExecutionPlanner:
        """Create an execution planner for an environment.

        Args:
            env_name: Environment name
            resources_by_provider: The run's resources, used to order a provider that
                reads another's Terraform outputs after it (#1536)

        Returns:
            ExecutionPlanner configured with environment's provider order
        """
        env_config = self.config_manager.load_environment(env_name)
        provider_order = None
        if env_config and env_config.provider_order:
            provider_order = env_config.provider_order

        # Optionally include dependency graph for cross-provider deps
        dependency_graph = self.build_dependency_graph(env_name)

        return ExecutionPlanner(
            provider_order=provider_order,
            dependency_graph=dependency_graph,
            provider_dependencies=output_ref_dependencies(self.providers, resources_by_provider),
        )

    def _iter_provider_batches(
        self,
        resources_by_provider: dict[str, list[ResourceConfig]],
        resource_filter: list[str] | None,
        reverse: bool = False,
        env_name: str | None = None,
    ) -> list[ProviderResourceBatch]:
        """Yield provider batches applying an optional resource name filter.

        Args:
            resources_by_provider: Dict mapping provider names to resources
            resource_filter: Optional list of resource names to filter by
            reverse: If True, return batches in reverse order (for destroy)
            env_name: Optional environment name for loading provider order config

        Returns:
            List of ProviderResourceBatch in execution order
        """
        # Create execution planner with environment config
        planner = (
            self._create_execution_planner(env_name, resources_by_provider)
            if env_name
            else ExecutionPlanner()
        )

        # Convert to set for O(1) lookups
        filter_set = set(resource_filter) if resource_filter else None

        # Get sorted provider order
        sorted_providers = planner.sort_providers(
            list(resources_by_provider.keys()), reverse=reverse
        )

        batches: list[ProviderResourceBatch] = []
        for provider_name in sorted_providers:
            resources = resources_by_provider.get(provider_name, [])
            original_count = len(resources)
            filtered_resources = resources
            if filter_set:
                filtered_resources = [r for r in resources if r.name in filter_set]
                if not filtered_resources:
                    continue
            batches.append(
                ProviderResourceBatch(
                    name=provider_name,
                    resources=filtered_resources,
                    original_count=original_count,
                )
            )

        # Validate resource filter results
        if filter_set:
            matched_names = {r.name for batch in batches for r in batch.resources}
            unmatched = filter_set - matched_names
            if not matched_names:
                all_names = sorted(
                    {r.name for resources in resources_by_provider.values() for r in resources}
                )
                raise ResourceFilterError(
                    f"No resources matched filter: {', '.join(sorted(filter_set))}. "
                    f"Available resources: {', '.join(all_names)}"
                )
            elif unmatched:
                self.console.print(
                    f"[yellow]Warning: Some resources not found: "
                    f"{', '.join(sorted(unmatched))}[/yellow]"
                )

        return batches

    def validate_resources(self, resources: list[ResourceConfig]) -> None:
        """Validate that all resources have providers that support their types.

        Args:
            resources: List of ResourceConfig objects to validate

        Raises:
            ValueError: If a resource's provider doesn't support its type; the
                message carries the provider's reason when it lists one (#1149)
        """
        for resource in resources:
            provider_name = resource.provider
            resource_type = resource.type

            # Check if provider is registered
            if provider_name not in self.providers:
                raise ValueError(
                    f"Provider '{provider_name}' not registered for resource "
                    f"'{resource.name}' (type: {resource_type})"
                )

            # Check if provider supports the resource type
            provider = self.providers[provider_name]
            supported_types = provider.get_resource_types()
            if resource_type not in supported_types:
                reason = unsupported_resource_reason(provider, resource_type)
                if reason is not None:
                    raise ValueError(
                        unsupported_resource_message(
                            provider_name, resource.name, resource_type, reason
                        )
                    )
                raise ValueError(
                    f"Provider '{provider_name}' does not support resource type "
                    f"'{resource_type}' for resource '{resource.name}'. "
                    f"Supported types: {', '.join(supported_types)}"
                )

    def build_dependency_graph(self, env_name: str) -> DependencyGraph:
        """Build dependency graph for an environment.

        Args:
            env_name: Environment name

        Returns:
            DependencyGraph with all resources and dependencies
        """
        graph = DependencyGraph()

        # Get all resources for the environment
        all_resources = self.config_manager.get_all_resources_all_providers(env_name)

        # Build a map of resources by provider and type for dependency resolution
        resources_by_provider: dict[str, list[ResourceConfig]] = {}
        for resource in all_resources:
            if resource.provider not in resources_by_provider:
                resources_by_provider[resource.provider] = []
            resources_by_provider[resource.provider].append(resource)

        # Add all resources to graph with their dependencies
        for resource in all_resources:
            provider_name = resource.provider
            dependencies: list[str] = []

            if provider_name in self.providers:
                provider = self.providers[provider_name]
                dependency_rules = provider.get_dependencies()

                # Check if this resource type has dependencies
                if resource.type in dependency_rules:
                    required_types = dependency_rules[resource.type]

                    # Find resources of required types from same provider
                    provider_resources = resources_by_provider.get(provider_name, [])
                    for other_resource in provider_resources:
                        if (
                            other_resource.type in required_types
                            and other_resource.name != resource.name
                        ):
                            dependencies.append(other_resource.name)

            graph.add_resource(
                provider=resource.provider,
                resource_type=resource.type,
                name=resource.name,
                dependencies=dependencies,
            )

        return graph

    def check_policies(
        self, env_name: str, resources: list[ResourceConfig], enforce: bool = False
    ) -> tuple[bool, list[PolicyViolation]]:
        """Check resources against policies.

        Delegates to PolicyChecker.

        Args:
            env_name: Environment name
            resources: List of resources to check
            enforce: If True, raise exception on ERROR-level violations

        Returns:
            Tuple of (passed, violations)

        Raises:
            Exception: If enforce=True and ERROR-level violations exist
        """
        return self.policy_checker.check(env_name, resources, enforce)

    def detect_drift(
        self, env_name: str, *, strict: bool = False, provider_filter: list[str] | None = None
    ) -> dict[str, Any]:
        """Detect infrastructure drift from declared configuration.

        Delegates to DriftDetector.

        Args:
            env_name: Environment name
            strict: If True, an unreachable transient instance fails the run
                instead of being skipped (#1753).
            provider_filter: Exact provider ids to check; ``None`` checks every provider.

        Returns:
            Dict with drift detection results per provider
        """
        kwargs: dict[str, Any] = {}
        if strict:
            kwargs["strict"] = True
        if provider_filter:
            kwargs["provider_filter"] = provider_filter
        return self.drift_orchestrator.detect(env_name, **kwargs)

    def validate(
        self,
        env_name: str,
        resource_filter: list[str] | None = None,
        verbose: bool = False,
        *,
        provider_filter: list[str] | None = None,
    ) -> dict[str, Any]:
        """Validate infrastructure configuration against provider APIs.

        Performs pre-flight validation checks:
        - Connectivity to provider APIs
        - Referenced resources exist (templates, networks, storage, etc.)
        - No conflicts (duplicate VMIDs, MAC addresses, etc.)

        Args:
            env_name: Environment name
            resource_filter: Optional list of resource names to validate
            verbose: If True, show detailed validation output
            provider_filter: Optional provider names to limit validation to

        Returns:
            Dict with validation results per provider:
            {
                "provider_name": {
                    "passed": bool,
                    "report": ValidationReport,
                "errors": int,
                "warnings": int
                }
            }
        """
        return self.validation_orchestrator.validate(
            env_name, resource_filter, verbose, provider_filter=provider_filter
        )

    def validate_offline_errors(self, env_name: str) -> list[str]:
        """Return the network-free validation errors of an environment.

        Used after a config edit to decide whether to keep it. The config cache is cleared
        first, and a load failure comes back as one error.

        Args:
            env_name: Environment name.

        Returns:
            Error messages; empty when the environment is valid.
        """
        return self.validation_orchestrator.check_environment_offline(env_name)

    def health_context(self, env_name: str) -> HealthContext:
        """Return what the health checks work on: the environment's providers and resources.

        Args:
            env_name: Environment name.

        Returns:
            A context mapping each provider id that has resources to
            ``(provider, resources)``, with the environment set on the provider.
        """
        env_config = self.config_manager.load_environment(env_name)
        _, resources_by_provider = self._load_resources(env_name)
        providers: dict[str, tuple[ProviderBase, list[ResourceConfig]]] = {}
        for pid, resources in resources_by_provider.items():
            provider = self.providers.get(pid)
            if provider is None:
                continue
            provider.set_environment(env_name)
            providers[pid] = (provider, resources)
        return HealthContext(env_name=env_name, env_config=env_config, providers=providers)

    def backend_providers(
        self, env_name: str, provider_filter: list[str] | None = None
    ) -> dict[str, ProviderBase]:
        """Return the providers that render a Terraform backend, ready to render it.

        The peer set behind each provider's state location comes from the unfiltered
        resources, so ``provider_filter`` never changes a location (ADR-0025).

        Args:
            env_name: Environment name.
            provider_filter: Provider ids to keep; ``None`` or empty keeps all.

        Returns:
            Providers by id, sorted, with the environment set.

        Raises:
            ProviderFilterError: If a filtered id is not a backend-rendering provider
                of the environment.
        """
        _, resources_by_provider = self._load_resources(env_name)
        peers = sorted(backend_provider_ids(self.providers, resources_by_provider))
        wanted = peers
        if provider_filter:
            requested = list(dict.fromkeys(provider_filter))
            unknown = [pid for pid in requested if pid not in peers]
            if unknown:
                raise ProviderFilterError(requested=unknown, available=peers)
            wanted = [pid for pid in peers if pid in requested]
        selected: dict[str, ProviderBase] = {}
        for pid in wanted:
            provider = self.providers[pid]
            provider.set_environment(env_name)
            selected[pid] = provider
        return selected

    @contextmanager
    def environment_lock(
        self, env_name: str, *, timeout: int = 0, ttl: int = 600
    ) -> Iterator[None]:
        """Hold the environment's deployment lock for the duration of the block.

        For commands outside ``apply``/``destroy`` that must exclude them, such as the
        firmware upgrade. The heartbeat extends the lock while the block runs.

        Args:
            env_name: Environment to lock.
            timeout: Seconds to wait for a held lock; 0 fails fast.
            ttl: Lock time-to-live in seconds, renewed by the heartbeat.

        Raises:
            LockAcquisitionError: If the lock stays held by another run.
        """
        with environment_lock(
            self.state_manager,
            env_name,
            ttl=ttl,
            locked_by=_build_lock_holder_id(),
            timeout=timeout,
            event_manager=self.event_manager,
        ):
            yield

    def plan(
        self,
        env_name: str,
        dry_run: bool = False,
        resource_filter: list[str] | None = None,
        enforce_policies: bool = False,
        package_filter: str | None = None,
        add_only: bool = False,
        provider_filter: list[str] | None = None,
        *,
        verbose: bool = False,
        strict: bool = False,
        skip_firmware_update: bool = False,
        approval: ApprovedRun | None = None,
    ) -> dict[str, Any]:
        """Plan infrastructure changes.

        Args:
            env_name: Environment name
            dry_run: If True, only show what would be done
            resource_filter: Optional list of resource names to target
            enforce_policies: If True, block on policy violations
            package_filter: Optional package name to restrict event handlers
            add_only: If True, suppress deletes for live resources not
                described in YAML. Honored by direct-API runners; other
                runners accept and ignore.
            provider_filter: Optional list of provider names to target.
                Cross-provider dependency edges pointing at filtered-out
                providers are silently skipped for this run. Raises
                ``ProviderFilterError`` if any name is unknown.
            verbose: If True, print the full captured terraform plan diff
                in addition to the always-on per-provider summary line.
            strict: If True, a transient instance that is offline fails the
                run instead of being skipped (#1753).
            skip_firmware_update: If True, a firmware update the YAML asks for is not
                planned or started (drift remediation, #2029).
            approval: The approval of an apply that asks (#2083); each runner's plan is kept
                for the check before its provider is applied. Without it nothing changes.

        Returns:
            Dict with plan results per provider

        Raises:
            MissingRequirementsError: If a blueprint in scope has unmet
                requirements. Checked before any provider work; ``apply``
                inherits the check through this call.
            ConfigValidationError: If a provider's offline validation finds
                errors; ``apply`` inherits this too.
        """
        self.requirements_manager.ensure(
            env_name, package_filter, provider_filter, **_resource_scope(resource_filter)
        )
        options: dict[str, Any] = {}
        if strict:
            options["strict"] = True
        if skip_firmware_update:
            options["skip_firmware_update"] = True
        if approval is not None:
            options["approval"] = approval
        return self.plan_orchestrator.plan(
            env_name,
            dry_run,
            resource_filter,
            enforce_policies,
            package_filter,
            add_only=add_only,
            provider_filter=provider_filter,
            verbose=verbose,
            **options,
        )

    def resolve_run_handlers(
        self, env_name: str, package_name: str, names: Sequence[str]
    ) -> list[RunHandler]:
        """Resolve ``--run-handler`` names to a package's handlers (#1974).

        Args:
            env_name: Environment name.
            package_name: Package whose handlers may be selected.
            names: Requested handler names, bare or ``<event>:<name>``.

        Returns:
            The handlers to pass to :meth:`apply` as ``run_handlers``.

        Raises:
            HandlerSelectionError: If a name cannot be selected.
        """
        events = self.config_manager.get_package_handler_configs(env_name, package_name)
        return select_run_handlers(events, package_name, names)

    def apply(
        self,
        env_name: str,
        auto_approve: bool = False,
        resource_filter: list[str] | None = None,
        parallel: bool = False,
        max_workers: int | None = None,
        package_filter: str | None = None,
        lock_timeout: int = 0,
        lock_ttl: int = 600,
        add_only: bool = False,
        provider_filter: list[str] | None = None,
        *,
        strict: bool = False,
        run_handlers: Sequence[RunHandler] = (),
        skip_firmware_update: bool = False,
        enforce_policies: bool = False,
        approve: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Apply infrastructure changes.

        Args:
            env_name: Environment name
            auto_approve: If True, skip confirmation prompts
            resource_filter: Optional list of resource names to target
            parallel: If True, apply resources in parallel where possible
            max_workers: Maximum number of parallel workers. ``None`` (default)
                uses the CPU count, falling back to 4.
            package_filter: Optional package name to restrict event handlers
            lock_timeout: Seconds to wait for the environment lock before
                failing. ``0`` (default) fails fast.
            lock_ttl: Lock TTL in seconds (default: 10 minutes). The lock is
                extended automatically while the process runs, so this only
                governs stale-lock recovery after a crash.
            add_only: If True, suppress deletes for live resources not
                described in YAML. Honored by direct-API runners; other
                runners accept and ignore.
            provider_filter: Optional list of provider names to target.
                Cross-provider dependency edges pointing at filtered-out
                providers are silently skipped for this run. Raises
                ``ProviderFilterError`` if any name is unknown.
            strict: If True, a transient instance that is offline fails the
                run instead of being skipped (#1753).
            run_handlers: Package event handlers to run after the apply whether or
                not anything changed (#1974), from :meth:`resolve_run_handlers`.
            skip_firmware_update: If True, a firmware update the YAML asks for (OPNsense
                ``system.firmware`` with ``update: true``) is neither planned nor started;
                the run says so and applies the rest. Drift remediation sets it (#2029).
            enforce_policies: If True, an error-level policy violation stops the run during
                the plan step, before ``before_apply`` hooks, handlers or any device change
                (#2041). Default False: violations are not checked.
            approve: Asked after the plan has printed and before anything is applied, with
                the environment lock held (#2080). It is always asked once the plan step
                returned without raising, also when nothing was planned (every provider
                skipped as offline); the output then says so above the question. What was
                approved is what is applied, or the run stops (#2083): a Terraform provider
                applies the plan file that was shown, a direct runner is planned again just
                before its provider and compared, and an edit to the configuration files
                stops the run. A difference stops the run before that provider's first write
                (``PlanChangedError``); once an earlier provider was applied the new plan is
                shown and the question is asked again, a no raising ``ApplyDeclinedError``.
                Hooks, handlers, owed reloads, a deferred-resource retry and runners without
                a fingerprint are not covered. False stops the run: nothing is applied, no
                hook or handler runs and ``{}`` is returned. An exception it raises
                (``click.Abort`` on Ctrl-C or end of input) propagates after the lock is
                released. When it is given the apply runs without a further approval, as in
                a rollback. Without it nothing is asked here and ``auto_approve`` behaves as
                before, with no check.

        Returns:
            Dict with apply results per provider; empty when ``approve`` declined.

        Raises:
            Exception: If ``enforce_policies`` is set and an error-level policy is violated.
        """
        if max_workers is None:
            max_workers = default_max_workers()
        locked_by = _build_lock_holder_id()
        with environment_lock(
            self.state_manager,
            env_name,
            ttl=lock_ttl,
            locked_by=locked_by,
            timeout=lock_timeout,
            event_manager=self.event_manager,
        ):
            results = self._plan_and_apply(
                env_name,
                auto_approve=auto_approve or approve is not None,
                resource_filter=resource_filter,
                parallel=parallel,
                max_workers=max_workers,
                package_filter=package_filter,
                add_only=add_only,
                provider_filter=provider_filter,
                strict=strict,
                run_handlers=run_handlers,
                skip_firmware_update=skip_firmware_update,
                enforce_policies=enforce_policies,
                approve=approve,
                review_plan=approve is not None,
            )
        return results if results is not None else {}  # None only when an approval declines

    def _plan_and_apply(
        self,
        env_name: str,
        *,
        auto_approve: bool,
        resource_filter: list[str] | None,
        parallel: bool,
        max_workers: int,
        package_filter: str | None = None,
        add_only: bool = False,
        provider_filter: list[str] | None = None,
        strict: bool = False,
        run_handlers: Sequence[RunHandler] = (),
        skip_firmware_update: bool = False,
        approve: Callable[[], bool] | None = None,
        rollback_from: int | None = None,
        enforce_policies: bool = False,
        review_plan: bool = False,
        check_plan: bool = True,
    ) -> dict[str, Any] | None:
        """Plan, then apply. The caller holds the environment lock.

        Args:
            env_name: Environment name.
            auto_approve: Passed through to the apply.
            resource_filter: Optional resource names to target.
            parallel: Apply providers concurrently.
            max_workers: Worker cap for a parallel apply.
            package_filter: Optional package name to restrict event handlers.
            add_only: Suppress deletes for live resources missing from YAML.
            provider_filter: Optional provider names to target.
            strict: A transient instance that is offline fails the run.
            run_handlers: Package handlers to run after the apply.
            skip_firmware_update: Do not plan or start a firmware update (#2029).
            approve: Asked after the plan, before the apply; False stops the run.
            rollback_from: Deployment id the apply rolls back to (#2026).
            enforce_policies: Block on error-level policy violations in the plan step (#2041).
            review_plan: The plan is shown for the operator to review (``infra apply``,
                #2080): say what could not be planned yet, and say so when nothing was
                planned. The question is asked either way.
            check_plan: Hold the apply to the plan that was approved (#2083). Only used with
                ``approve``; False for a rollback that asked nobody.

        Returns:
            The apply results, or None when ``approve`` returned False.

        Raises:
            PlanChangedError: The configuration changed after the plan, or a provider's plan
                differs from the approved one before anything was applied.
        """
        approval: ApprovedRun | None = None
        if approve is not None and check_plan:
            approval = ApprovedRun(approve, self.output_dir / env_name / APPROVED_PLAN_DIRNAME)
        try:
            return self._plan_and_apply_checked(
                env_name,
                approval,
                auto_approve=auto_approve,
                resource_filter=resource_filter,
                parallel=parallel,
                max_workers=max_workers,
                package_filter=package_filter,
                add_only=add_only,
                provider_filter=provider_filter,
                strict=strict,
                run_handlers=run_handlers,
                skip_firmware_update=skip_firmware_update,
                approve=approve,
                rollback_from=rollback_from,
                enforce_policies=enforce_policies,
                review_plan=review_plan,
            )
        finally:
            # Success, failure, a refusal, a later refusal, Ctrl-C: the saved plans go.
            if approval is not None:
                approval.cleanup()

    def _plan_and_apply_checked(
        self,
        env_name: str,
        approval: ApprovedRun | None,
        *,
        auto_approve: bool,
        resource_filter: list[str] | None,
        parallel: bool,
        max_workers: int,
        package_filter: str | None,
        add_only: bool,
        provider_filter: list[str] | None,
        strict: bool,
        run_handlers: Sequence[RunHandler],
        skip_firmware_update: bool,
        approve: Callable[[], bool] | None,
        rollback_from: int | None,
        enforce_policies: bool,
        review_plan: bool,
    ) -> dict[str, Any] | None:
        """Run :meth:`_plan_and_apply` with an approval whose files the caller removes."""
        digest: str | None = None
        if approval is not None:
            approval.begin()  # the lock is held, so a leftover of a killed run is not in use
            digest = self.config_manager.config_digest(env_name, approval.key)
            approval.config_digest = digest

            def verify_config() -> None:
                if self.config_manager.config_digest(env_name, approval.key) != digest:
                    raise PlanChangedError(
                        f"The configuration of '{env_name}' changed after the plan was made, "
                        "so the plan shown is no longer what would be applied. Nothing was "
                        "applied for it; run the command again to review the new plan."
                    )

            approval.config_check = verify_config
        # First, generate the plans
        plan_options: dict[str, Any] = {}
        if strict:
            plan_options["strict"] = True
        if skip_firmware_update:
            plan_options["skip_firmware_update"] = True
        if enforce_policies:
            plan_options["enforce_policies"] = True
        if approval is not None:
            plan_options["approval"] = approval
        plan_results = self.plan(
            env_name,
            dry_run=False,
            resource_filter=resource_filter,
            package_filter=package_filter,
            add_only=add_only,
            provider_filter=provider_filter,
            **plan_options,
        )
        if approve is not None:
            if review_plan and (
                not isinstance(plan_results, dict)
                or not plan_results
                or all(
                    isinstance(r, dict) and bool(r.get("skipped")) for r in plan_results.values()
                )
            ):
                self.console.print(
                    "[yellow]Nothing was planned: no provider produced a plan (all were "
                    "skipped or there is nothing to do).[/yellow]"
                )
            if review_plan and has_deferred(plan_results):
                self.console.print(
                    "[yellow]Some resources cannot be planned until earlier changes are "
                    "applied (listed above as deferred). They are not part of the plan "
                    "shown.[/yellow]"
                )
            if not approve():
                return None
            if approval is not None:
                approval.check_config()  # an edit while the question waited
        # Offline transient instances the plan skipped are left out of the apply (#1753).
        skipped = skipped_offline(plan_results)
        # Instances the plan deletes or replaces lose their tailnet device first (#1771).
        planned = planned_deletes(plan_results)
        extra: dict[str, Any] = {}
        if skipped:
            extra["skip_providers"] = skipped
        if planned:
            extra["planned_deletes"] = planned
        if run_handlers:
            extra["run_handlers"] = list(run_handlers)
        if rollback_from is not None:
            extra["rollback_from"] = rollback_from
        if skip_firmware_update:
            extra["skip_firmware_update"] = True
        if approval is not None:
            extra["approval"] = approval
        return self.apply_orchestrator.apply(
            env_name=env_name,
            resource_filter=resource_filter,
            auto_approve=auto_approve,
            parallel=parallel,
            max_workers=max_workers,
            package_filter=package_filter,
            add_only=add_only,
            provider_filter=provider_filter,
            **extra,
        )

    def _locked_rollback_apply(
        self,
        env_name: str,
        deployment_id: int,
        approve: Callable[[], bool],
        lock_timeout: int,
        lock_ttl: int,
        check_plan: bool = True,
    ) -> dict[str, Any] | None:
        """Plan and apply a rollback under the environment lock, asking in between.

        With ``check_plan`` (the default) the apply is held to the plan that was approved
        (#2083); a rollback that asks nobody passes False.
        """
        with self.environment_lock(env_name, timeout=lock_timeout, ttl=lock_ttl):
            return self._plan_and_apply(
                env_name,
                auto_approve=True,
                resource_filter=None,
                parallel=False,
                max_workers=default_max_workers(),
                approve=approve,
                rollback_from=deployment_id,
                check_plan=check_plan,
            )

    def _apply_providers_serial(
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
        """Apply providers sequentially."""
        # Load runner priorities, IaC tool, and provider order from environment config
        env_config = self.config_manager.load_environment(env_name)
        if env_config:
            self.deployment_executor.runner_priorities = env_config.runner_priorities
            self.deployment_executor.iac_tool = env_config.iac_tool
            # Update execution planner with environment-specific provider order
            self.deployment_executor.provider_order = env_config.provider_order or None
            self.deployment_executor.execution_planner = ExecutionPlanner(
                provider_order=env_config.provider_order or None,
                provider_dependencies=output_ref_dependencies(
                    self.providers, resources_by_provider
                ),
            )

        apply_options: dict[str, Any] = {}
        if skip_firmware_update:
            apply_options["skip_firmware_update"] = True
        if approval is not None:
            apply_options["approval"] = approval
        return self.deployment_executor.apply_serial(
            env_name,
            deployment_id,
            resources_by_provider,
            resource_filter,
            auto_approve,
            package_filter=package_filter,
            add_only=add_only,
            before_provider=before_provider,
            **apply_options,
        )

    def _apply_providers_parallel(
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
        """Apply providers in parallel."""
        # Load runner priorities, IaC tool, and provider order from environment config
        env_config = self.config_manager.load_environment(env_name)
        if env_config:
            self.deployment_executor.runner_priorities = env_config.runner_priorities
            self.deployment_executor.iac_tool = env_config.iac_tool
            # Update execution planner with environment-specific provider order
            self.deployment_executor.provider_order = env_config.provider_order or None
            self.deployment_executor.execution_planner = ExecutionPlanner(
                provider_order=env_config.provider_order or None,
                provider_dependencies=output_ref_dependencies(
                    self.providers, resources_by_provider
                ),
            )

        apply_options: dict[str, Any] = {}
        if skip_firmware_update:
            apply_options["skip_firmware_update"] = True
        if approval is not None:
            apply_options["approval"] = approval
        return self.deployment_executor.apply_parallel(
            env_name,
            deployment_id,
            resources_by_provider,
            resource_filter,
            auto_approve,
            max_workers,
            package_filter=package_filter,
            add_only=add_only,
            before_provider=before_provider,
            **apply_options,
        )

    def _apply_single_provider(
        self,
        env_name: str,
        deployment_id: int,
        provider_name: str,
        provider: ProviderBase,
        resources: list[ResourceConfig],
        auto_approve: bool,
    ) -> dict[str, Any]:
        """Apply a single provider's resources."""
        self.deployment_executor.providers = self.providers
        return self.deployment_executor.apply_single_provider(
            env_name, deployment_id, provider_name, provider, resources, auto_approve
        )

    def destroy(
        self,
        env_name: str,
        auto_approve: bool = False,
        resource_filter: list[str] | None = None,
        confirm_callback: Callable[[], bool] | None = None,
        package_filter: str | None = None,
        lock_timeout: int = 0,
        lock_ttl: int = 600,
        provider_filter: list[str] | None = None,
        enforce_policies: bool = False,
        allow_aiqum_leftover: bool = False,
    ) -> dict[str, Any]:
        """Destroy infrastructure.

        Args:
            env_name: Environment name
            auto_approve: If True, skip confirmation prompts
            resource_filter: Optional list of resource names to target
            confirm_callback: Optional callback for user confirmation
            package_filter: Optional package name to restrict event handlers
            lock_timeout: Seconds to wait for the environment lock before
                failing. ``0`` (default) fails fast.
            lock_ttl: Lock TTL in seconds (default: 10 minutes). The lock is
                extended automatically while the process runs, so this only
                governs stale-lock recovery after a crash.
            provider_filter: Optional list of provider names to target.
                Cross-provider dependency edges pointing at filtered-out
                providers are silently skipped for this run. Raises
                ``ProviderFilterError`` if any name is unknown.
            enforce_policies: If True, an error-level policy violation by a resource the
                destroy would remove stops it before any event, hook or deletion (#2041).
                Default False.
            allow_aiqum_leftover: If True, a data source AIQUM cannot finish deleting is left
                in AIQUM, reported, and the destroy goes on (#2097). Default False.

        Returns:
            Dict with destroy results per provider

        Raises:
            Exception: If ``enforce_policies`` is set and an error-level policy is violated.
            MissingRequirementsError: If a blueprint in scope has unmet
                requirements. Checked before the lock is taken, since
                ``before_destroy`` handlers may need them.
        """
        self.requirements_manager.ensure(
            env_name, package_filter, provider_filter, **_resource_scope(resource_filter)
        )
        locked_by = _build_lock_holder_id()
        with environment_lock(
            self.state_manager,
            env_name,
            ttl=lock_ttl,
            locked_by=locked_by,
            timeout=lock_timeout,
            event_manager=self.event_manager,
        ):
            return self.destroy_orchestrator.destroy(
                env_name,
                resource_filter,
                auto_approve,
                confirm_callback,
                package_filter,
                provider_filter=provider_filter,
                **({"enforce_policies": True} if enforce_policies else {}),
                **({"allow_aiqum_leftover": True} if allow_aiqum_leftover else {}),
            )

    def preview_destroy_tailnet_cleanup(
        self,
        env_name: str,
        resource_filter: list[str] | None = None,
        provider_filter: list[str] | None = None,
    ) -> list[str]:
        """Describe the tailnet devices a destroy would remove (#1776).

        Reads the configuration only: no API call, no provider or event registration.

        Args:
            env_name: Environment name.
            resource_filter: Optional resource names the destroy targets.
            provider_filter: Optional provider names the destroy targets.

        Returns:
            One line per device and per skipped instance; empty when nothing applies.
        """
        resources = self.config_manager.get_all_resources_all_providers(env_name)
        if resource_filter:
            wanted = set(resource_filter)
            resources = [r for r in resources if r.name in wanted]
        if provider_filter:
            providers = set(provider_filter)
            resources = [r for r in resources if r.provider in providers]
        return describe_destroy_cleanup(resources)

    def rollback(
        self,
        deployment_id: int,
        auto_approve: bool = False,
        confirm_callback: Callable[[], bool] | None = None,
        lock_timeout: int = 0,
        lock_ttl: int = 600,
    ) -> dict[str, Any]:
        """Rollback infrastructure to a previous deployment state.

        The configuration repository must already be at the deployment's commit. The
        environment lock is held across the plan, the question and the apply (#2026).

        Args:
            deployment_id: ID of deployment to rollback to
            auto_approve: If True, skip the question (not for a deployment without a
                recorded commit)
            confirm_callback: Optional callback for user confirmation
            lock_timeout: Seconds to wait for the environment lock; 0 fails fast.
            lock_ttl: Lock TTL in seconds.

        Returns:
            Dict with rollback results; empty when declined

        Raises:
            ValueError: If deployment not found or has no rollback data
            RollbackError: If the configuration is not at the deployment's commit
        """
        return self.rollback_orchestrator.rollback(
            deployment_id, auto_approve, confirm_callback, lock_timeout, lock_ttl
        )

    def status(self, env_name: str) -> None:
        """Show status of infrastructure.

        Args:
            env_name: Environment name
        """
        self.status_orchestrator.show(env_name)


def _build_lock_holder_id() -> str:
    """Construct a ``user@host:pid`` identifier for the current process."""
    return build_lock_holder_id()


def _resource_scope(resource_filter: list[str] | None) -> dict[str, list[str]]:
    """Keyword arguments narrowing the requirements check to the targeted resources."""
    return {"resource_filter": resource_filter} if resource_filter else {}
