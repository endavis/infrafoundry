"""Offline validation of the ``node_address`` resources (#2188)."""

from __future__ import annotations

from typing import override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox.node_address.spec import check_resources
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext


class NodeAddressConfigValidator(SpecializedValidator[ProxmoxConfigContext]):
    """Checks the fields of each ``node_address`` and the resources against each other."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize with the report to add results to."""
        self.report = report

    @override
    def validate(self, context: ProxmoxConfigContext) -> None:
        """Validate the node_address resources.

        Args:
            context: Validation context carrying the inputs this validator checks.
        """
        for name, message in check_resources(context.node_addresses):
            self.report.add_check(
                check_name=f"proxmox_node_address_{name}",
                passed=False,
                message=message,
                level=ValidationLevel.ERROR,
            )
