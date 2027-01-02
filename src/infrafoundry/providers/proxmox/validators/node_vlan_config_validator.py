"""Offline validation of the ``node_vlan`` resources (#2186)."""

from __future__ import annotations

from typing import override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox.node_network.spec import check_resources
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext


class NodeVlanConfigValidator(SpecializedValidator[ProxmoxConfigContext]):
    """Checks the fields of each ``node_vlan`` and the resources against each other."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize with the report to add results to."""
        self.report = report

    @override
    def validate(self, context: ProxmoxConfigContext) -> None:
        """Validate the node_vlan resources.

        Args:
            context: Validation context carrying the inputs this validator checks.
        """
        for name, message in check_resources(context.node_vlans):
            self.report.add_check(
                check_name=f"proxmox_node_vlan_{name}",
                passed=False,
                message=message,
                level=ValidationLevel.ERROR,
            )
