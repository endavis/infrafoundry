"""Protocol classes for structural subtyping in InfraFoundry.

Protocols provide duck-typing interfaces without requiring inheritance,
offering more flexibility than abstract base classes (ABCs) in type hints.

Example:
    >>> from infrafoundry.core.protocols import HasLogger
    >>>
    >>> def log_operation(obj: HasLogger, message: str) -> None:
    ...     obj.logger.info(message)
    >>>
    >>> # Works with any object that has a logger property
    >>> log_operation(my_manager, "Operation started")
    >>> log_operation(my_provider, "Generation complete")
"""

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, TypeVar, runtime_checkable

from jinja2 import Template

from infrafoundry.core.result_types import ApplyResult, DestroyResult, DriftInfo, PlanResult

if TYPE_CHECKING:
    from infrafoundry.core.certs.install import CertificateTarget
    from infrafoundry.core.config.models import EnvironmentConfig
    from infrafoundry.core.managed_set import ManagedResources
    from infrafoundry.core.provider import ProviderBase, ResourceConfig
    from infrafoundry.core.validation import ValidationContext, ValidationReport

ContextT_contra = TypeVar("ContextT_contra", bound="ValidationContext", contravariant=True)


@runtime_checkable
class HasLogger(Protocol):
    """Protocol for objects that have a logger.

    Any class with a `logger` property that returns a logging.Logger
    satisfies this protocol, enabling flexible logging across the codebase.

    Example:
        >>> def debug_log(obj: HasLogger, message: str) -> None:
        ...     obj.logger.debug(message)
    """

    @property
    def logger(self) -> logging.Logger:
        """Logger instance for this object."""
        ...


@runtime_checkable
class HasTemplateRenderer(Protocol):
    """Protocol for objects that can render Jinja2 templates.

    Classes implementing TemplateRendererMixin or providing equivalent
    functionality satisfy this protocol.

    Example:
        >>> def render_config(obj: HasTemplateRenderer, template: str) -> str:
        ...     return obj.render_template(template, {"env": "prod"})
    """

    def render_template(self, template_name: str, context: dict[str, Any]) -> str:
        """Render a template with given context.

        Args:
            template_name: Name or path of the template
            context: Template variables

        Returns:
            Rendered template content
        """
        ...

    def get_template(self, template_name: str) -> Template:
        """Load a template by name.

        Args:
            template_name: Name or path of the template

        Returns:
            Loaded Jinja2 template object
        """
        ...


@runtime_checkable
class HasResourceGrouper(Protocol):
    """Protocol for objects that can group resources by type.

    Classes implementing ResourceGrouperMixin or providing equivalent
    functionality satisfy this protocol.

    Example:
        >>> def process_by_type(obj: HasResourceGrouper, resources: list) -> None:
        ...     grouped = obj.group_resources_by_type(resources)
        ...     for type_name, items in grouped.items():
        ...         print(f"Processing {len(items)} {type_name} resources")
    """

    def group_resources_by_type(
        self, resources: list["ResourceConfig"]
    ) -> dict[str, list["ResourceConfig"]]:
        """Group resources by their type field.

        Args:
            resources: List of resource configurations

        Returns:
            Dictionary mapping resource types to lists of resources
        """
        ...


# Runner Protocol Interfaces (for Interface Segregation)


@runtime_checkable
class Plannable(Protocol):
    """Protocol for runners that can generate execution plans.

    Runners supporting plan operations (like Terraform) satisfy this protocol.

    Example:
        >>> def create_plan(runner: Plannable, provider: ProviderBase) -> PlanResult:
        ...     return runner.plan(provider)
    """

    def plan(self, provider: "ProviderBase", **kwargs: Any) -> PlanResult:
        """Generate an execution plan.

        Args:
            provider: Provider instance to plan for
            **kwargs: Additional plan options

        Returns:
            Plan result with success flag and optional changes info
        """
        ...


@runtime_checkable
class Applyable(Protocol):
    """Protocol for runners that can apply infrastructure changes.

    All runners supporting apply operations satisfy this protocol.

    Example:
        >>> def apply_changes(runner: Applyable, provider: ProviderBase) -> ApplyResult:
        ...     return runner.apply(provider, auto_approve=True)
    """

    def apply(
        self, provider: "ProviderBase", auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Apply infrastructure changes.

        Args:
            provider: Provider instance to apply
            auto_approve: Whether to auto-approve changes (default: True)
                         Interpretation is runner-specific (e.g., Ansible uses for check mode)
            **kwargs: Additional apply options

        Returns:
            Apply result with success flag and optional resource counts
        """
        ...


@runtime_checkable
class Destroyable(Protocol):
    """Protocol for runners that can destroy infrastructure.

    All runners supporting destroy operations satisfy this protocol.

    Example:
        >>> def cleanup(runner: Destroyable, provider: ProviderBase) -> DestroyResult:
        ...     return runner.destroy(provider, auto_approve=True)
    """

    def destroy(
        self, provider: "ProviderBase", auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Destroy infrastructure resources.

        Args:
            provider: Provider instance to destroy
            auto_approve: Whether to auto-approve destruction (default: True)
            **kwargs: Additional destroy options

        Returns:
            Destroy result with success flag and optional resource counts
        """
        ...


@runtime_checkable
class VerifiesDestroy(Protocol):
    """Protocol for runners that can confirm resources left state after a destroy.

    ``isinstance`` against it checks that ``verify_destroyed`` exists, as the
    ``hasattr`` guard it replaced did (#1121).
    """

    def verify_destroyed(
        self, provider: "ProviderBase", expected_destroyed_names: list[str]
    ) -> list[str]:
        """Return the names of expected-destroyed resources still present in state.

        Args:
            provider: Provider whose state to inspect
            expected_destroyed_names: Names of resources that should be gone

        Returns:
            Names still present in state
        """
        ...


@runtime_checkable
class DispatchesManagedSet(Protocol):
    """Protocol for runners that delete from the managed set (#1260).

    ``isinstance`` against it checks that ``needs_managed_dispatch`` exists. The
    orchestrator asks it whether a provider absent from the YAML still has
    managed objects the runner must remove.
    """

    def needs_managed_dispatch(
        self, provider: "ProviderBase", managed_resources: "ManagedResources"
    ) -> bool:
        """Return True if the runner must run for ``provider`` with no YAML resources.

        Args:
            provider: Provider that has no resources in the environment's YAML
            managed_resources: Managed resources by type

        Returns:
            True if managed objects need deleting
        """
        ...


@runtime_checkable
class ChecksFilteredDestroy(Protocol):
    """Protocol for runners that can refuse an unsafe filtered destroy (#1153).

    ``isinstance`` against it checks that ``check_filtered_destroy`` exists.
    """

    def check_filtered_destroy(
        self, provider: "ProviderBase", resources: "list[ResourceConfig]"
    ) -> None:
        """Raise if destroying ``resources`` with a filter would cascade.

        Args:
            provider: Provider whose resources are being destroyed
            resources: The resources the filter selected for this provider

        Raises:
            FilteredDestroyRefusedError: If the destroy is unsafe
        """
        ...


@runtime_checkable
class ForgetsKeptOnDestroy(Protocol):
    """Protocol for runners that can drop opted-out resources from state (#1349).

    ``isinstance`` against it checks that ``forget_kept_on_destroy`` exists.
    """

    def forget_kept_on_destroy(
        self, provider: "ProviderBase", resources: "list[ResourceConfig]"
    ) -> list[str]:
        """Remove the resources the provider keeps on destroy from state.

        Args:
            provider: Provider whose resources are being destroyed
            resources: The resources this destroy covers

        Returns:
            Addresses removed from state
        """
        ...


@runtime_checkable
class HasSnippetStrictness(Protocol):
    """Protocol for providers that can fail on missing cloud-init snippets.

    ``isinstance`` against it checks that ``fail_on_missing_snippets`` exists,
    as the ``hasattr`` guard it replaced did (#1121).
    """

    fail_on_missing_snippets: bool


@runtime_checkable
class SpecializedValidator(Protocol[ContextT_contra]):
    """Contract for a provider sub-validator: ``validate(context) -> None``.

    Each validator names the context type it needs (a ``ValidationContext``
    subclass) and adds its findings to ``report``. Subclass it explicitly and
    mark ``validate`` with ``@override`` so mypy rejects a drifting signature.
    """

    report: "ValidationReport"

    def validate(self, context: ContextT_contra, /) -> None:
        """Validate ``context`` and add results to ``report``."""
        ...


@runtime_checkable
class ValidatesReferencesInContext(Protocol):
    """Protocol for providers that resolve references beyond the resources checked.

    A filtered ``infra doctor`` run validates only the resources in the
    filter, but their references may name resources outside it, such as a
    DHCP reservation naming a subnet from another package (#1133). A provider
    implementing this checks *resources* and resolves names against
    *reference_resources*. Providers without it get ``validate_references``
    with the filtered list, as before.
    """

    def validate_references_in_context(
        self,
        resources: list["ResourceConfig"],
        reference_resources: list["ResourceConfig"],
        env_config: "EnvironmentConfig",
        report: "ValidationReport",
    ) -> None:
        """Validate *resources*, resolving references against *reference_resources*.

        Args:
            resources: Resources to validate
            reference_resources: All of the provider's resources in the environment
            env_config: Environment configuration including credentials
            report: ValidationReport to add results to
        """
        ...


@runtime_checkable
class ValidatesConnectivityForResources(Protocol):
    """Protocol for providers whose connectivity checks depend on the resources declared.

    A provider implementing this gets the resources in scope with the connectivity check,
    so it can skip the device prerequisites no declared resource needs. Providers without
    it get ``validate_connectivity``, as before.
    """

    def validate_connectivity_for_resources(
        self,
        resources: list["ResourceConfig"],
        env_config: "EnvironmentConfig",
        report: "ValidationReport",
    ) -> None:
        """Validate connectivity, scoped to *resources*.

        Args:
            resources: The provider's resources the check covers
            env_config: Environment configuration including credentials
            report: ValidationReport to add results to
        """


@runtime_checkable
class ValidatesOffline(Protocol):
    """Protocol for providers that validate configuration without the network.

    ``infra plan`` and ``infra apply`` call ``validate_offline`` on every
    provider that implements it, before any runner work (#1433). It must make
    no network or subprocess calls, and it checks a subset of what
    ``validate_references`` checks. Live checks stay in ``infra doctor``.
    """

    def validate_offline(
        self,
        resources: list["ResourceConfig"],
        reference_resources: list["ResourceConfig"],
        env_config: "EnvironmentConfig",
        report: "ValidationReport",
    ) -> None:
        """Validate *resources* offline, resolving names against *reference_resources*.

        Args:
            resources: Resources to validate
            reference_resources: All of the provider's resources in the environment
            env_config: Environment configuration
            report: ValidationReport to add results to
        """
        ...


@runtime_checkable
class InstallsCertificate(Protocol):
    """Protocol for providers that can install an ACME certificate on a device (#1682).

    ``foundry certs issue`` calls ``install_certificate`` on the provider a certificate's
    ``target`` names, then verifies what the device serves. It is optional: a provider that
    does not implement it cannot be a target.
    """

    def install_certificate(
        self,
        target: "CertificateTarget",
        cert_pem: str,
        chain_pem: str,
        key_pem: str,
    ) -> None:
        """Install the certificate and key on the device and reload its service.

        Args:
            target: The resolved install target.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never log it.

        Raises:
            CertificateInstallError: If the install fails. The message holds no key material.
        """
        ...


@runtime_checkable
class ChecksServedCertificate(Protocol):
    """Protocol for providers that can tell whether a device serves the installed certificate.

    Optional (#1687): ``foundry certs issue`` and ``renew`` call it for a certificate whose
    store entry says it is installed, and reinstall the certificate when the device serves
    another one (for example after a firmware upgrade replaced the files).
    """

    def serves_certificate(self, target: "CertificateTarget", expected_sha256: str) -> bool:
        """Return whether the device serves the certificate with this SHA-256.

        Args:
            target: The resolved install target (``env`` is set).
            expected_sha256: SHA-256 of the installed leaf certificate's DER.

        Raises:
            OSError: If the device cannot be reached.
            InfraFoundryError: If the device's settings are unusable.
        """
        ...


@runtime_checkable
class DriftDetectable(Protocol):
    """Protocol for runners that can detect configuration drift.

    Runners supporting drift detection (like Terraform) satisfy this protocol.

    Example:
        >>> def check_drift(runner: DriftDetectable, plan: PlanResult) -> DriftInfo:
        ...     return runner.parse_plan_for_drift(plan)
    """

    def parse_plan_for_drift(self, plan_result: PlanResult) -> DriftInfo:
        """Parse plan output to detect configuration drift.

        Args:
            plan_result: Plan result to analyze for drift

        Returns:
            Drift information with has_changes flag and summary
        """
        ...


@runtime_checkable
class StateAware(Protocol):
    """Protocol for runners that track infrastructure state.

    Runners that manage state (like Terraform) satisfy this protocol.

    Example:
        >>> def list_resources(runner: StateAware, provider: ProviderBase) -> dict:
        ...     return runner.get_resource_ids(provider)
    """

    def get_resource_ids(self, provider: "ProviderBase") -> dict[str, str]:
        """Get mapping of resource names to their IDs from state.

        Args:
            provider: Provider instance to query state for

        Returns:
            Dictionary mapping resource names to infrastructure IDs
        """
        ...


# Path-related Protocols


@runtime_checkable
class HasPathResolution(Protocol):
    """Protocol for objects that can resolve filesystem paths.

    Managers implementing PathBasedManager or equivalent functionality
    satisfy this protocol.

    Example:
        >>> def get_config_path(obj: HasPathResolution) -> Path:
        ...     return obj._resolve_path(None, env_var="CONFIG_DIR", default="config")
    """

    def _resolve_path(
        self,
        path: Path | str | None,
        env_var: str | None = None,
        default: str | Path | None = None,
        create: bool = False,
    ) -> Path:
        """Resolve a path with environment variable and default fallback.

        Args:
            path: Explicit path to use
            env_var: Environment variable name to check
            default: Default path if neither path nor env_var is set
            create: Whether to create the directory if it doesn't exist

        Returns:
            Resolved Path object
        """
        ...


# Logging Helper Protocols


@runtime_checkable
class HasStructuredLogging(Protocol):
    """Protocol for objects with structured logging methods.

    Classes inheriting from BaseManager or implementing equivalent logging
    methods satisfy this protocol.

    Example:
        >>> def log_operation(obj: HasStructuredLogging, operation: str) -> None:
        ...     obj._log_info(f"Starting {operation}")
        ...     try:
        ...         # ... operation logic ...
        ...         obj._log_info(f"Completed {operation}")
        ...     except Exception as e:
        ...         obj._log_error(f"Failed {operation}", exception=e)
    """

    def _log_info(self, message: str, **kwargs: Any) -> None:
        """Log info message with optional context."""
        ...

    def _log_warning(self, message: str, **kwargs: Any) -> None:
        """Log warning message with optional context."""
        ...

    def _log_error(self, message: str, exception: Exception | None = None, **kwargs: Any) -> None:
        """Log error message with optional exception and context."""
        ...

    def _log_debug(self, message: str, **kwargs: Any) -> None:
        """Log debug message with optional context."""
        ...
