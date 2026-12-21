"""Exception hierarchy for InfraFoundry.

Provides structured exceptions with rich context for better error handling
and debugging throughout the application.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


class InfraFoundryError(Exception):
    """Base exception for all InfraFoundry errors.

    Provides structured error handling with optional context for debugging.
    All custom exceptions should inherit from this base class.
    """

    def __init__(self, message: str, context: dict[str, Any] | None = None) -> None:
        """Initialize error with message and optional context.

        Args:
            message: Human-readable error message
            context: Optional dictionary with additional error context
        """
        self.message = message
        self.context = context or {}
        super().__init__(message)

    def __str__(self) -> str:
        """Return string representation with context if available."""
        if self.context:
            context_str = ", ".join(f"{k}={v}" for k, v in self.context.items())
            return f"{self.message} ({context_str})"
        return self.message


# Configuration and Environment Errors


class ConfigurationError(InfraFoundryError):
    """Configuration-related errors."""


class EnvironmentNotFoundError(ConfigurationError):
    """Requested environment does not exist."""


class InvalidConfigurationError(ConfigurationError):
    """Configuration file is invalid or malformed."""


class DuplicateResourceNameError(InvalidConfigurationError, ValueError):
    """Two resources of one provider share a name within an environment.

    Subclasses ``ValueError`` so callers that caught the earlier plain
    ``ValueError`` keep working.
    """


class MissingConfigurationError(ConfigurationError):
    """Required configuration is missing."""


# Provider Errors


class ProviderError(InfraFoundryError):
    """Provider operation failed."""


class ProviderNotFoundError(ProviderError):
    """Requested provider is not registered."""


class ProviderInitializationError(ProviderError):
    """Provider failed to initialize."""


class UnsupportedResourceTypeError(ProviderError):
    """Provider does not support the requested resource type."""


# API and Network Errors


class APIError(InfraFoundryError):
    """API call failed with error response."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        response: str | None = None,
        provider: str | None = None,
    ) -> None:
        """Initialize API error with HTTP context.

        Args:
            message: Error message
            status_code: HTTP status code if available
            response: Response body or error message
            provider: Provider name that encountered the error
        """
        context: dict[str, Any] = {}
        if status_code is not None:
            context["status_code"] = status_code
        if response is not None:
            context["response"] = response
        if provider is not None:
            context["provider"] = provider
        super().__init__(message, context)
        self.status_code = status_code
        self.response = response
        self.provider = provider


class ConnectionError(APIError):
    """Failed to connect to remote service."""


class AuthenticationError(APIError):
    """Authentication failed."""


class TimeoutError(APIError):
    """Operation timed out."""


class UnsupportedVersionError(APIError):
    """The remote box's current version does not serve what a resource type needs (#1458)."""


# Validation Errors


class ValidationError(InfraFoundryError):
    """Validation failed."""


class ConnectivityValidationError(ValidationError):
    """Provider connectivity validation failed."""


class ReferenceValidationError(ValidationError):
    """Resource reference validation failed."""


class ConfigValidationError(ValidationError):
    """Plan-time provider validation found errors in the configuration."""


class SchemaValidationError(ValidationError):
    """Data does not match expected schema."""


# State Management Errors


class StateError(InfraFoundryError):
    """State management operation failed."""


class DeploymentNotFoundError(StateError):
    """Requested deployment does not exist."""


class ResourceNotFoundError(StateError):
    """Requested resource does not exist."""


class StateInconsistencyError(StateError):
    """State database is inconsistent."""


class EmptyTerraformStateError(StateError):
    """Terraform's state is empty although the state database records its resources (#2028)."""


class PartialExtractionError(InfraFoundryError):
    """Raised when a migrate extraction produced YAML but could not cover everything.

    ``foundry config migrate`` writes nothing on this error unless the operator passes
    ``--allow-partial``; then it writes :attr:`yaml_content`.

    Attributes:
        yaml_content: The YAML the extraction did produce, with the issues in a header
            comment.
        issues: One human-readable line per element that was not exported.
    """

    def __init__(self, message: str, *, yaml_content: str, issues: Sequence[str]) -> None:
        """Initialize the partial-extraction error.

        Args:
            message: Human-readable summary.
            yaml_content: The partial YAML.
            issues: What was not exported, one line each.
        """
        super().__init__(message)
        self.yaml_content = yaml_content
        self.issues: tuple[str, ...] = tuple(issues)


class LockAcquisitionError(InfraFoundryError):
    """Raised when a deployment lock cannot be acquired.

    Carries metadata about the currently-held lock so callers and CLI
    error handlers can render actionable messages.
    """

    def __init__(
        self,
        environment: str,
        locked_by: str,
        acquired_at: Any,
        expires_at: Any,
        message: str | None = None,
    ) -> None:
        """Initialize lock acquisition error.

        Args:
            environment: Environment whose lock could not be acquired.
            locked_by: Identifier of the lock holder (``user@host:pid``).
            acquired_at: When the existing lock was acquired (``datetime``).
            expires_at: When the existing lock expires (``datetime``).
            message: Optional override message; a default is generated otherwise.
        """
        self.environment = environment
        self.locked_by = locked_by
        self.acquired_at = acquired_at
        self.expires_at = expires_at
        if message is None:
            message = (
                f"Environment '{environment}' is locked by {locked_by} "
                f"since {acquired_at} (expires {expires_at})"
            )
        context: dict[str, Any] = {
            "environment": environment,
            "locked_by": locked_by,
            "acquired_at": str(acquired_at),
            "expires_at": str(expires_at),
        }
        super().__init__(message, context)


# Resource Filter Errors


class ResourceFilterError(InfraFoundryError):
    """Raised when resource filter matches no resources."""


class OutputReferenceError(InfraFoundryError):
    """Raised when an ``outputs.<provider>.<output>`` reference cannot be resolved (#1536)."""


class FilteredDestroyRefusedError(InfraFoundryError):
    """Raised when a filtered destroy would cascade beyond the selected resources (#1153)."""


class OrphanedResourceConflictError(InfraFoundryError):
    """Raised when a new resource's VM id is held by an undeclared resource in state (#1459)."""


# Package Errors


class PackageNotFoundError(InfraFoundryError):
    """Raised when a named package is not found in the environment."""


class MissingRequirementsError(InfraFoundryError):
    """Raised when blueprint-declared requirements are not met (#1046).

    The preflight check raises it before any provider or runner work, so a
    missing dependency cannot surface halfway through an apply.
    """


class RequirementInstallError(InfraFoundryError):
    """Raised when ``foundry deps sync`` cannot install a requirement (#1047).

    Either ``uv`` or ``ansible-galaxy`` is not on ``PATH``, or an install
    command exited non-zero.
    """


class ProviderFilterError(InfraFoundryError):
    """Raised when ``--provider`` filter references unknown provider names.

    Carries both the requested names and the providers actually available
    in the target environment so the CLI can render an actionable error.
    """

    def __init__(self, requested: list[str], available: list[str]) -> None:
        """Initialize provider filter error.

        Args:
            requested: Provider names supplied via ``--provider``/``-P``
                that did not match any provider in the environment.
            available: Provider names that are present in the environment.
        """
        self.requested = list(requested)
        self.available = list(available)
        message = (
            f"Unknown provider(s): {sorted(self.requested)}. Available: {sorted(self.available)}"
        )
        context: dict[str, Any] = {
            "requested": self.requested,
            "available": self.available,
        }
        super().__init__(message, context)


class PackageMoveRollbackError(InfraFoundryError):
    """Raised when a package move fails and rollback also encounters errors.

    Carries both the original error that triggered rollback and any errors
    that occurred during the rollback attempt itself.
    """

    def __init__(
        self,
        message: str,
        original_error: Exception,
        rollback_errors: list[Exception],
    ) -> None:
        """Initialize package move rollback error.

        Args:
            message: Human-readable error message
            original_error: The error that triggered the rollback
            rollback_errors: Errors encountered during rollback
        """
        context: dict[str, Any] = {
            "original_error": str(original_error),
            "rollback_error_count": len(rollback_errors),
            "rollback_errors": [str(e) for e in rollback_errors],
        }
        super().__init__(message, context)
        self.original_error = original_error
        self.rollback_errors = rollback_errors


# Deployment and Orchestration Errors


class DeploymentError(InfraFoundryError):
    """Deployment operation failed."""


class TerraformError(DeploymentError):
    """Terraform execution failed."""

    def __init__(
        self,
        message: str,
        exit_code: int | None = None,
        stdout: str | None = None,
        stderr: str | None = None,
    ) -> None:
        """Initialize Terraform error with execution context.

        Args:
            message: Error message
            exit_code: Terraform exit code
            stdout: Standard output from Terraform
            stderr: Standard error from Terraform
        """
        context: dict[str, Any] = {}
        if exit_code is not None:
            context["exit_code"] = exit_code
        if stdout is not None:
            context["stdout"] = stdout
        if stderr is not None:
            context["stderr"] = stderr
        super().__init__(message, context)
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr


class AnsibleError(DeploymentError):
    """Ansible execution failed."""


class RollbackError(DeploymentError):
    """Rollback operation failed."""


class PlanChangedError(DeploymentError):
    """What an apply would do is no longer what the operator approved (#2083).

    Raised before the first write of a provider, so nothing of that provider was changed.
    """


class ApplyDeclinedError(DeploymentError):
    """The operator declined a renewed question partway through an apply (#2083).

    Providers applied before the question stay applied. The CLI reports it as a warning
    and exits 0, like a no at the first question.
    """


# Policy Errors


class PolicyError(InfraFoundryError):
    """Policy-related errors."""


class PolicyViolationError(PolicyError):
    """Policy check failed with violations."""

    def __init__(self, message: str, violations: list[dict[str, Any]] | None = None) -> None:
        """Initialize policy violation error.

        Args:
            message: Error message
            violations: List of policy violations
        """
        context = {"violation_count": len(violations) if violations else 0}
        super().__init__(message, context)
        self.violations = violations or []


class PolicyNotFoundError(PolicyError):
    """Requested policy does not exist."""


# Credential Errors


class CredentialError(InfraFoundryError):
    """Credential-related errors."""


class MissingCredentialError(CredentialError):
    """Required credential is missing."""


class InvalidCredentialError(CredentialError):
    """Credential is invalid or malformed."""


# Secret Management Errors


class SecretError(InfraFoundryError):
    """Secret management operation failed."""


class SecretNotFoundError(SecretError):
    """Requested secret does not exist."""


class SecretDecryptionError(SecretError):
    """Failed to decrypt secret."""


# Dependency Errors


class DependencyError(InfraFoundryError):
    """Dependency resolution failed."""


class CircularDependencyError(DependencyError):
    """Circular dependency detected."""


class MissingDependencyError(DependencyError):
    """Required dependency is missing."""


# Template Errors
class TemplateError(InfraFoundryError):
    """Template rendering or loading failed."""


__all__ = [
    # API/Network
    "APIError",
    "AnsibleError",
    "ApplyDeclinedError",
    "AuthenticationError",
    "CircularDependencyError",
    # Configuration
    "ConfigurationError",
    "ConnectionError",
    "ConnectivityValidationError",
    # Credentials
    "CredentialError",
    # Dependencies
    "DependencyError",
    # Deployment
    "DeploymentError",
    "DeploymentNotFoundError",
    "DuplicateResourceNameError",
    "EnvironmentNotFoundError",
    "FilteredDestroyRefusedError",
    "InfraFoundryError",
    "InvalidConfigurationError",
    "InvalidCredentialError",
    "LockAcquisitionError",
    "MissingConfigurationError",
    "MissingCredentialError",
    "MissingDependencyError",
    "OutputReferenceError",
    # Package
    "PackageMoveRollbackError",
    "PackageNotFoundError",
    "PlanChangedError",
    # Policy
    "PolicyError",
    "PolicyNotFoundError",
    "PolicyViolationError",
    # Provider
    "ProviderError",
    "ProviderFilterError",
    "ProviderInitializationError",
    "ProviderNotFoundError",
    "ReferenceValidationError",
    # Resource Filter
    "ResourceFilterError",
    "ResourceNotFoundError",
    "RollbackError",
    "SchemaValidationError",
    "SecretDecryptionError",
    # Secrets
    "SecretError",
    "SecretNotFoundError",
    # State
    "StateError",
    "StateInconsistencyError",
    # Template
    "TemplateError",
    "TerraformError",
    "TimeoutError",
    "UnsupportedResourceTypeError",
    "UnsupportedVersionError",
    # Validation
    "ValidationError",
]
