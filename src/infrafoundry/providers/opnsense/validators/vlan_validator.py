"""VLAN validation for OPNsense (ADR-0014 plan-time validation)."""

from typing import Any, override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense.services.vlan import device_name_error
from infrafoundry.providers.opnsense.validators.context import OPNsenseValidationContext


class VLANValidator(SpecializedValidator[OPNsenseValidationContext]):
    """Validates OPNsense VLAN configurations against the live API.

    Checks:
        - ``device``: must reference an existing NIC on the box.
        - ``tag``: integer in 1-4094.
        - ``priority``: integer in 0-7.
        - ``lock``: bool if present.
    """

    def __init__(self, report: ValidationReport) -> None:
        """Initialize VLAN validator.

        Args:
            report: ValidationReport to add results to.
        """
        self.report = report

    @override
    def validate(self, context: OPNsenseValidationContext) -> None:
        """Validate VLANs configuration against live state.

        Args:
            context: Validation context carrying the resources and lookups this validator checks.
        """
        vlans = context.vlans
        existing_interfaces = context.existing_interfaces
        for vlan in vlans:
            self._validate_one(vlan, existing_interfaces)

    def _validate_one(self, vlan: ResourceConfig, existing_interfaces: dict[str, Any]) -> None:
        """Run all checks for a single VLAN entry."""
        self._validate_device(vlan, existing_interfaces)
        self._validate_tag(vlan)
        self._validate_priority(vlan)
        self._validate_lock(vlan)

    def _validate_device(self, vlan: ResourceConfig, existing_interfaces: dict[str, Any]) -> None:
        """Check that ``config.device`` references an existing NIC.

        The previous implementation read ``config.parent`` — that bug was
        latent because the YAML/template surface uses ``device``, so the
        validator never matched real configs. Per ADR-0014 §7, plan-time
        validation must catch a bad NIC name here, before apply blows up.
        """
        device = vlan.config.get("device")
        if device is None:
            return  # absence is caught by the load-time required-field check

        if device not in existing_interfaces:
            self.report.add_check(
                check_name=f"vlan_{vlan.name}_device",
                passed=False,
                message=(f"VLAN '{vlan.name}' references undefined parent interface '{device}'"),
                level=ValidationLevel.ERROR,
            )
        else:
            self.report.add_check(
                check_name=f"vlan_{vlan.name}_device",
                passed=True,
                message=f"Parent interface '{device}' found for VLAN '{vlan.name}'",
                level=ValidationLevel.INFO,
            )

    def _validate_tag(self, vlan: ResourceConfig) -> None:
        """Check ``config.tag`` is in the 802.1Q range 1-4094."""
        if "tag" not in vlan.config:
            return
        tag_raw = vlan.config["tag"]
        try:
            tag = int(tag_raw)
        except (TypeError, ValueError):
            self.report.add_check(
                check_name=f"vlan_{vlan.name}_tag",
                passed=False,
                message=f"VLAN '{vlan.name}' tag must be an integer (got {tag_raw!r})",
                level=ValidationLevel.ERROR,
            )
            return
        if not 1 <= tag <= 4094:
            self.report.add_check(
                check_name=f"vlan_{vlan.name}_tag",
                passed=False,
                message=f"VLAN '{vlan.name}' tag {tag} out of range 1-4094",
                level=ValidationLevel.ERROR,
            )

    def _validate_priority(self, vlan: ResourceConfig) -> None:
        """Check ``config.priority`` is in the 802.1p PCP range 0-7."""
        if "priority" not in vlan.config:
            return
        priority_raw = vlan.config["priority"]
        try:
            priority = int(priority_raw)
        except (TypeError, ValueError):
            self.report.add_check(
                check_name=f"vlan_{vlan.name}_priority",
                passed=False,
                message=(f"VLAN '{vlan.name}' priority must be an integer (got {priority_raw!r})"),
                level=ValidationLevel.ERROR,
            )
            return
        if not 0 <= priority <= 7:
            self.report.add_check(
                check_name=f"vlan_{vlan.name}_priority",
                passed=False,
                message=f"VLAN '{vlan.name}' priority {priority} out of range 0-7",
                level=ValidationLevel.ERROR,
            )

    def _validate_lock(self, vlan: ResourceConfig) -> None:
        """Check ``config.lock`` is a bool if present (ADR-0014 §6 amendment)."""
        if "lock" not in vlan.config:
            return
        lock = vlan.config["lock"]
        if not isinstance(lock, bool):
            self.report.add_check(
                check_name=f"vlan_{vlan.name}_lock",
                passed=False,
                message=(
                    f"VLAN '{vlan.name}' lock must be a boolean (true/false), "
                    f"got {type(lock).__name__}"
                ),
                level=ValidationLevel.ERROR,
            )


class VLANDeviceNameValidator(SpecializedValidator[OPNsenseValidationContext]):
    """Validates ``device_name`` of OPNsense VLANs offline (#2129).

    Checks:
        - the name is an allowed VLAN device name for its parent and tag.
        - the name is unique among all VLANs of the firewall, including those a
          package filter leaves out of this run.
    """

    def __init__(self, report: ValidationReport) -> None:
        """Initialize the validator.

        Args:
            report: ValidationReport to add results to.
        """
        self.report = report

    @override
    def validate(self, context: OPNsenseValidationContext) -> None:
        """Check the device names of the VLANs in scope.

        Args:
            context: Validation context carrying the VLAN resources.
        """
        every = context.managed_vlans or context.vlans
        for vlan in context.vlans:
            if "device_name" not in vlan.config:
                continue
            self._validate_format(vlan)
            self._validate_unique(vlan, every)

    def _validate_format(self, vlan: ResourceConfig) -> None:
        """Check the name against the allowed forms."""
        device = vlan.config.get("device")
        tag = vlan.config.get("tag")
        if not isinstance(device, str) or isinstance(tag, bool) or not isinstance(tag, int):
            return  # the required-field checks report these
        problem = device_name_error(vlan.config["device_name"], device, tag)
        if problem is None:
            return
        self.report.add_check(
            check_name=f"vlan_{vlan.name}_device_name",
            passed=False,
            message=f"VLAN '{vlan.name}' {problem}",
            level=ValidationLevel.ERROR,
        )

    def _validate_unique(self, vlan: ResourceConfig, every: list[ResourceConfig]) -> None:
        """Report a name another VLAN of the firewall also declares."""
        name = vlan.config["device_name"]
        if not isinstance(name, str) or not name:
            return
        others = [
            other.name
            for other in every
            if other is not vlan
            and other.name != vlan.name
            and other.config.get("device_name") == name
        ]
        if not others:
            return
        self.report.add_check(
            check_name=f"vlan_{vlan.name}_device_name_unique",
            passed=False,
            message=(
                f"VLAN '{vlan.name}' device_name '{name}' is also used by VLAN "
                f"'{others[0]}'; device names are unique per firewall"
            ),
            level=ValidationLevel.ERROR,
        )
