"""VM configuration field-level validation for Proxmox."""

from __future__ import annotations

import ipaddress
import re
from typing import Any, override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox.cloud_init_network import fallback_reason
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext
from infrafoundry.providers.proxmox.validators.import_id import import_id_problems


def _is_ipv4(value: object) -> bool:
    """Whether ``value`` is a string holding an IPv4 address."""
    if not isinstance(value, str):
        return False
    try:
        ipaddress.IPv4Address(value.strip())
    except ValueError:
        return False
    return True


# Known valid values for advisory warnings
KNOWN_CPU_TYPES = frozenset(
    {
        "host",
        "kvm64",
        "kvm32",
        "qemu64",
        "qemu32",
        "max",
        "x86-64-v2",
        "x86-64-v2-AES",
        "x86-64-v3",
        "x86-64-v4",
    }
)

VALID_MACHINE_TYPES = frozenset({"q35", "i440fx"})
VALID_BIOS_TYPES = frozenset({"seabios", "ovmf"})
VALID_DISK_TYPES = frozenset({"virtio", "scsi", "sata"})
VALID_NIC_MODELS = frozenset({"virtio", "e1000", "e1000e", "rtl8139", "vmxnet3"})

# Pattern: storage_id:iso/filename.iso (e.g., "local:iso/ubuntu.iso")
ISO_PATH_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+:iso/.+\.iso$")

# A disk image is imported from a path on the PVE host or downloaded from a URL (#1094).
DISK_IMAGE_SOURCE_PATTERN = re.compile(r"^(/|https?://).+\.img(\.bz2|\.gz|\.zip)?$")
# Terraform duration string: one or more <number><s|m|h> parts, e.g. "2m" or "1m30s".
AGENT_TIMEOUT_PATTERN = re.compile(r"^(\d+(\.\d+)?[smh])+$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class VMConfigValidator(SpecializedValidator[ProxmoxConfigContext]):
    """Validates VM configuration fields before Terraform generation.

    Performs field-level validation with appropriate severity levels:
    - ERROR for invalid values that would cause Terraform failures
    - WARNING for unusual but potentially valid values
    - ERROR for an ``import_id`` that is malformed, disagrees with ``vmid``/``target_node``, or
      is set on an OVA/disk-image VM, which renders no importable VM resource
    """

    def __init__(self, report: ValidationReport) -> None:
        """Initialize VM config validator.

        Args:
            report: ValidationReport to add results to.
        """
        self.report = report

    @override
    def validate(self, context: ProxmoxConfigContext) -> None:
        """Validate VM-specific configuration fields.

        Args:
            context: Validation context carrying the inputs this validator checks.
        """
        resources = context.vms
        for resource in resources:
            if resource.type != "vm":
                continue
            config = resource.config or {}
            name = resource.name
            self._validate_cpu_type(name, config)
            self._validate_machine(name, config)
            self._validate_bios(name, config)
            self._validate_balloon(name, config)
            self._validate_iso(name, config)
            self._validate_disk_type(name, config)
            self._validate_network_models(name, config)
            self._validate_ovmf_efi_disk(name, config)
            self._validate_disk_image(name, config)
            self._validate_disk_size(name, config)
            self._validate_started(name, config)
            self._validate_import_id(name, resource.import_id, config)
            self._validate_agent_timeout(name, config)
            self._validate_ip_tags(name, config)
            self._validate_cloud_init_network(name, config)
            self._validate_ip_addresses(name, config)

    def _validate_ip_addresses(self, name: str, config: dict[str, Any]) -> None:
        """Error if ip_addresses is not a list of IPv4 addresses."""
        if "ip_addresses" not in config:
            return
        value = config["ip_addresses"]
        valid = isinstance(value, list) and all(_is_ipv4(a) for a in value)
        if valid:
            return
        self.report.add_check(
            check_name=f"proxmox_vm_{name}_ip_addresses",
            passed=False,
            message=(
                f"VM '{name}': ip_addresses '{value}' is invalid. Must be a list of IPv4 addresses."
            ),
            level=ValidationLevel.ERROR,
        )

    def _validate_ip_tags(self, name: str, config: dict[str, Any]) -> None:
        """Error if ip_tags is not a boolean."""
        if "ip_tags" not in config or isinstance(config["ip_tags"], bool):
            return
        self.report.add_check(
            check_name=f"proxmox_vm_{name}_ip_tags",
            passed=False,
            message=(
                f"VM '{name}': ip_tags '{config['ip_tags']}' is invalid. Must be true or false."
            ),
            level=ValidationLevel.ERROR,
        )

    def _validate_cloud_init_network(self, name: str, config: dict[str, Any]) -> None:
        """Error if cloud_init_network is not a boolean; warn when the opt-in cannot apply."""
        if "cloud_init_network" not in config:
            return
        value = config["cloud_init_network"]
        if not isinstance(value, bool):
            self._error(
                name,
                "cloud_init_network",
                f"cloud_init_network '{value}' is invalid. Must be true or false.",
            )
            return
        if "ova_source" in config or "disk_image_source" in config:
            return
        # User-data is only built at generation time; any source of it counts here.
        probe = dict(config)
        if any(k in config for k in ("cloud_init_snippets", "cloud_init_extra", "tailscale")):
            probe["cloud_init_user_data"] = ""
        reason = fallback_reason(probe)
        if reason is None:
            return
        self.report.add_check(
            check_name=f"proxmox_vm_{name}_cloud_init_network",
            passed=False,
            message=(
                f"VM '{name}': cloud_init_network is set but not applied: {reason}. "
                "Proxmox keeps generating the network config."
            ),
            level=ValidationLevel.WARNING,
        )

    def _validate_agent_timeout(self, name: str, config: dict[str, Any]) -> None:
        """Error if agent_timeout is not a duration string or the agent is not enabled."""
        if "agent_timeout" not in config:
            return
        timeout = config["agent_timeout"]
        if not isinstance(timeout, str) or not AGENT_TIMEOUT_PATTERN.match(timeout):
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_agent_timeout",
                passed=False,
                message=(
                    f"VM '{name}': agent_timeout '{timeout}' is invalid. Must be a duration "
                    f"string such as '2m', '90s' or '1m30s' (<number><s|m|h>)."
                ),
                level=ValidationLevel.ERROR,
            )
            return
        if config.get("agent") != 1:  # YAML true compares equal to 1
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_agent_timeout",
                passed=False,
                message=(
                    f"VM '{name}': agent_timeout requires the guest agent to be enabled "
                    f"(agent: 1); without it no agent block is rendered."
                ),
                level=ValidationLevel.ERROR,
            )

    def _validate_cpu_type(self, name: str, config: dict[str, Any]) -> None:
        """Warn if cpu_type is not in the known set."""
        cpu_type = config.get("cpu_type")
        if cpu_type is not None and cpu_type not in KNOWN_CPU_TYPES:
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_cpu_type",
                passed=True,
                message=(
                    f"VM '{name}': cpu_type '{cpu_type}' is not in the common set "
                    f"{sorted(KNOWN_CPU_TYPES)}. Verify this is a valid QEMU CPU type."
                ),
                level=ValidationLevel.WARNING,
            )

    def _validate_machine(self, name: str, config: dict[str, Any]) -> None:
        """Error if machine type is invalid."""
        machine = config.get("machine")
        if machine is not None and machine not in VALID_MACHINE_TYPES:
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_machine",
                passed=False,
                message=(
                    f"VM '{name}': machine type '{machine}' is invalid. "
                    f"Must be one of: {sorted(VALID_MACHINE_TYPES)}"
                ),
                level=ValidationLevel.ERROR,
            )

    def _validate_bios(self, name: str, config: dict[str, Any]) -> None:
        """Error if BIOS type is invalid."""
        bios = config.get("bios")
        if bios is not None and bios not in VALID_BIOS_TYPES:
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_bios",
                passed=False,
                message=(
                    f"VM '{name}': bios '{bios}' is invalid. "
                    f"Must be one of: {sorted(VALID_BIOS_TYPES)}"
                ),
                level=ValidationLevel.ERROR,
            )

    def _validate_balloon(self, name: str, config: dict[str, Any]) -> None:
        """Error if balloon is not a non-negative integer."""
        balloon = config.get("balloon")
        if balloon is None:
            return
        if not isinstance(balloon, int) or balloon < 0:
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_balloon",
                passed=False,
                message=(
                    f"VM '{name}': balloon value '{balloon}' is invalid. "
                    f"Must be a non-negative integer (0 to disable)."
                ),
                level=ValidationLevel.ERROR,
            )

    def _validate_iso(self, name: str, config: dict[str, Any]) -> None:
        """Validate ISO path format."""
        iso = config.get("iso")
        if iso is not None and not ISO_PATH_PATTERN.match(iso):
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_iso",
                passed=False,
                message=(
                    f"VM '{name}': iso path '{iso}' does not match expected format "
                    f"'storage:iso/filename.iso'."
                ),
                level=ValidationLevel.ERROR,
            )

    def _validate_disk_type(self, name: str, config: dict[str, Any]) -> None:
        """Error if disk type is invalid."""
        disk = config.get("disk")
        if isinstance(disk, dict):
            disk_type = disk.get("type")
            if disk_type is not None and disk_type not in VALID_DISK_TYPES:
                self.report.add_check(
                    check_name=f"proxmox_vm_{name}_disk_type",
                    passed=False,
                    message=(
                        f"VM '{name}': disk type '{disk_type}' is invalid. "
                        f"Must be one of: {sorted(VALID_DISK_TYPES)}"
                    ),
                    level=ValidationLevel.ERROR,
                )

    def _validate_network_models(self, name: str, config: dict[str, Any]) -> None:
        """Warn if NIC model is not in the known valid set."""
        network = config.get("network")
        if network is None:
            return
        nic_list: list[dict[str, Any]] = []
        if isinstance(network, dict):
            nic_list = [network]
        elif isinstance(network, list):
            nic_list = [n for n in network if isinstance(n, dict)]

        for i, nic in enumerate(nic_list):
            model = nic.get("model")
            if model is not None and model not in VALID_NIC_MODELS:
                self.report.add_check(
                    check_name=f"proxmox_vm_{name}_nic{i}_model",
                    passed=True,
                    message=(
                        f"VM '{name}': NIC {i} model '{model}' is not in the known set "
                        f"{sorted(VALID_NIC_MODELS)}. Verify this is valid."
                    ),
                    level=ValidationLevel.WARNING,
                )

    def _validate_ovmf_efi_disk(self, name: str, config: dict[str, Any]) -> None:
        """Warn if OVMF BIOS is used without an EFI disk."""
        if config.get("bios") == "ovmf" and "efi_disk" not in config:
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_ovmf_efi_disk",
                passed=True,
                message=(
                    f"VM '{name}': bios is 'ovmf' but no 'efi_disk' is configured. "
                    f"UEFI boot typically requires an EFI disk."
                ),
                level=ValidationLevel.WARNING,
            )

    def _validate_disk_image(self, name: str, config: dict[str, Any]) -> None:
        """Validate the raw disk image import fields (#1094)."""
        source = config.get("disk_image_source")
        sha256 = config.get("disk_image_sha256")
        if source is None:
            if sha256 is not None:
                self._error(name, "disk_image_sha256", "disk_image_sha256 needs disk_image_source.")
            return
        if "ova_source" in config:
            self._error(
                name,
                "disk_image_source",
                "ova_source and disk_image_source are mutually exclusive.",
            )
        if not isinstance(source, str) or not DISK_IMAGE_SOURCE_PATTERN.match(source):
            self._error(
                name,
                "disk_image_source",
                f"disk_image_source '{source}' must be an absolute path on the PVE host "
                "or an http(s) URL ending in .img, .img.bz2, .img.gz or .img.zip.",
            )
        if sha256 is not None and not (isinstance(sha256, str) and SHA256_PATTERN.match(sha256)):
            self._error(
                name, "disk_image_sha256", "disk_image_sha256 must be 64 lowercase hex characters."
            )

    def _validate_disk_size(self, name: str, config: dict[str, Any]) -> None:
        """Check ``disk_size`` is a positive integer and only used with a disk image.

        Whether it exceeds the image's own size is decided at apply time.
        """
        disk_size = config.get("disk_size")
        if disk_size is None:
            return
        if not config.get("disk_image_source"):
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_disk_size",
                passed=True,
                message=(
                    f"VM '{name}': disk_size only applies to VMs with disk_image_source; "
                    "it is ignored."
                ),
                level=ValidationLevel.WARNING,
            )
            return
        if isinstance(disk_size, bool) or not isinstance(disk_size, int) or disk_size <= 0:
            self._error(name, "disk_size", "disk_size must be a positive integer (GiB).")

    def _validate_started(self, name: str, config: dict[str, Any]) -> None:
        """Check ``started`` is a bool and only used on OVA or disk-image VMs (#1946)."""
        if "started" not in config:
            return
        if not isinstance(config["started"], bool):
            self._error(name, "started", "started must be true or false.")
            return
        if "ova_source" not in config and "disk_image_source" not in config:
            self.report.add_check(
                check_name=f"proxmox_vm_{name}_started",
                passed=True,
                message=(
                    f"VM '{name}': started only applies to VMs with ova_source or "
                    "disk_image_source; it is ignored (use oncreate)."
                ),
                level=ValidationLevel.WARNING,
            )

    def _validate_import_id(self, name: str, import_id: str | None, config: dict[str, Any]) -> None:
        """Error if import_id is malformed, mismatched, or set on an OVA/disk-image VM."""
        if import_id is None:
            return
        if "ova_source" in config or "disk_image_source" in config:
            self._error(
                name,
                "import_id",
                "import_id is not supported for OVA/disk-image VMs; they render no "
                "importable proxmox_virtual_environment_vm resource.",
            )
            return
        for problem in import_id_problems(import_id, config):
            self._error(name, "import_id", problem)

    def _error(self, name: str, field: str, message: str) -> None:
        self.report.add_check(
            check_name=f"proxmox_vm_{name}_{field}",
            passed=False,
            message=f"VM '{name}': {message}",
            level=ValidationLevel.ERROR,
        )
