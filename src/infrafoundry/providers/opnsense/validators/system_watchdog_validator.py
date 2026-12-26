"""Software-watchdog validator for OPNsense (#2123).

Pure-check, never-mutate validator for the ``system.watchdog`` singleton: unknown keys,
types and the limits of ``timeout`` and ``interval``. The rules live in
``services.system_watchdog.config_errors`` so the manager enforces the same ones.
"""

from __future__ import annotations

from typing import override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense.services.system_watchdog import config_errors
from infrafoundry.providers.opnsense.validators.context import OPNsenseValidationContext


class SystemWatchdogValidator(SpecializedValidator[OPNsenseValidationContext]):
    """Validates ``system.watchdog`` singleton resources."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize validator.

        Args:
            report: ValidationReport to add results to.
        """
        self.report = report

    @override
    def validate(self, context: OPNsenseValidationContext) -> None:
        """Validate ``system.watchdog`` resources.

        Args:
            context: Validation context carrying the resources this validator checks.
        """
        for resource in context.resources:
            for index, message in enumerate(config_errors(resource.config)):
                self.report.add_check(
                    check_name=f"system_watchdog_{resource.name}_{index}",
                    passed=False,
                    message=f"system.watchdog '{resource.name}': {message}",
                    level=ValidationLevel.ERROR,
                )
