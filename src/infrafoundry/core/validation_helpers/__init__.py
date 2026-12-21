"""Validation helpers for infrastructure provider validation.

This package provides specialized validators for common validation tasks:
- Credential validation (configuration + environment variables)
- API connectivity testing
- Validation report helpers

Main classes:
    - BaseProviderValidator: Unified interface composing all validators
    - CredentialValidator: Validates provider credentials
    - ConnectivityValidator: Tests API/HTTP connectivity
    - ValidationReportHelper: Convenience methods for reporting

Example:
    >>> from infrafoundry.core.validation_helpers import BaseProviderValidator
    >>> validator = BaseProviderValidator("proxmox", env_config, report)
    >>> credentials = validator.validate_credentials(["api_url", "api_token"])
    >>> if credentials:
    ...     validator.check_api_connectivity(credentials['api_url'])
"""

from infrafoundry.core.validation_helpers.api_validator import BaseAPIValidator
from infrafoundry.core.validation_helpers.base_validator import BaseProviderValidator
from infrafoundry.core.validation_helpers.connectivity_validator import ConnectivityValidator
from infrafoundry.core.validation_helpers.credential_validator import CredentialValidator
from infrafoundry.core.validation_helpers.package_variable_secrets import (
    report_package_variable_secret_problems,
)
from infrafoundry.core.validation_helpers.report_helper import ValidationReportHelper
from infrafoundry.core.validation_helpers.settings_secrets import (
    report_settings_secret_problems,
    resolved_env_or_report,
)
from infrafoundry.core.validation_helpers.short_package_secrets import (
    report_short_package_secret_uses,
)
from infrafoundry.core.validation_helpers.terraform_secrets_validator import (
    validate_terraform_secrets_references,
)

__all__ = [
    "BaseAPIValidator",
    "BaseProviderValidator",
    "ConnectivityValidator",
    "CredentialValidator",
    "ValidationReportHelper",
    "report_package_variable_secret_problems",
    "report_settings_secret_problems",
    "report_short_package_secret_uses",
    "resolved_env_or_report",
    "validate_terraform_secrets_references",
]
