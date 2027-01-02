"""Proxmox provider for InfraFoundry."""

import copy
import ipaddress
import logging
import os
import shlex
from collections.abc import Collection, Mapping
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, ClassVar, cast, override

from infrafoundry.core.certs.install import CertificateTarget
from infrafoundry.core.certs.ssh_installer import SshCertificateInstaller
from infrafoundry.core.cloud_init_secrets import bind_extra_secret_uris, restore_secret_exprs
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import ConfigurationError, SchemaValidationError
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_mixins import (
    CloudInitMixin,
    ResourceGrouperMixin,
    TemplateRendererMixin,
    TerraformGeneratorMixin,
    collect_terraform_secret_vars,
)
from infrafoundry.core.ssh_host_keys import (
    apply_host_key,
    cloud_config_fragment,
    host_key_problems,
)
from infrafoundry.core.types import ProxmoxProviderSettings
from infrafoundry.core.validation import ValidationLevel, ValidationReport, run_validators
from infrafoundry.core.validation_helpers import resolved_env_or_report

from .cloud_init_network import build_network_data
from .validator import ProxmoxValidator
from .validators import (
    BackupConfigValidator,
    ContainerConfigValidator,
    CorosyncConfigValidator,
    NodeAddressConfigValidator,
    NodeVlanConfigValidator,
    SDNConfigValidator,
    StorageConfigValidator,
    TemplateConfigValidator,
    VMConfigValidator,
)
from .validators.context import ProxmoxConfigContext
from .validators.sdn_config_validator import sdn_id

if TYPE_CHECKING:
    from infrafoundry.core.dhcp_clients import DhcpGuestRestart
    from infrafoundry.providers.plugin_type import ProviderMetadata

    from .api_client import ProxmoxClient
    from .backup.manager import BackupApplyResult
    from .backup.plan import BackupPlan
    from .backup.spec import GuestBackup
    from .corosync.manager import CorosyncApplyResult, CorosyncManager
    from .corosync.plan import CorosyncPlan
    from .corosync.spec import CorosyncSpec
    from .corosync.ssh import NodeSsh
    from .node_address.manager import NodeAddressManager
    from .node_address.plan import NodeAddressPlan
    from .node_network.manager import NodeNetworkManager, NodeNetworkResult
    from .node_network.plan import NodeNetworkPlan
    from .ova_power import OvaPowerApplyResult, OvaPowerPlan
    from .storage_move.manager import StorageMoveManager, StorageMoveResult
    from .storage_move.plan import StorageMove, StorageMovePlan

logger = logging.getLogger(__name__)

_OVA_POWER_SKIPPED = "OVA power state skipped: no Proxmox API credentials in the environment config"


def _customized_image_filename(filename: str) -> str:
    """Insert ``-customized`` before the last suffix: ``a.qcow2`` becomes ``a-customized.qcow2``."""
    path = PurePosixPath(filename)
    return f"{path.stem}-customized{path.suffix}"


def _imports_disk(vm: ResourceConfig) -> bool:
    """Whether a VM is built by importing a disk (an OVA or a raw image) over SSH."""
    return "ova_source" in vm.config or "disk_image_source" in vm.config


def _ipconfig_ipv4(ipconfig: object) -> str | None:
    """Return the static IPv4 address of a Proxmox ``ipconfig`` string, without the prefix.

    ``ip=192.0.2.10/24,gw=192.0.2.1`` gives ``192.0.2.10``. ``dhcp``, ``manual``, an IPv6-only
    string, an invalid address or a non-string gives ``None``.
    """
    if not isinstance(ipconfig, str):
        return None
    for part in ipconfig.split(","):
        key, _, value = part.strip().partition("=")
        if key != "ip":
            continue
        address = value.split("/", 1)[0].strip()
        try:
            return str(ipaddress.IPv4Address(address))
        except ValueError:
            return None
    return None


def _ipv4_literal(value: object) -> str | None:
    """Return ``value`` as a normalised IPv4 address, or ``None`` for anything else."""
    if not isinstance(value, str):
        return None
    try:
        return str(ipaddress.IPv4Address(value.strip()))
    except ValueError:
        return None


def _known_ipv4_addresses(config: dict[str, Any]) -> list[str]:
    """Collect the VM's known IPv4 addresses, deduplicated, in source order.

    Sources: the static ``ipconfig`` address and the ``ip_addresses`` list (a DHCP reservation
    the VM's own settings do not show).
    """
    found: list[str] = []
    static = _ipconfig_ipv4(config.get("ipconfig"))
    if static is not None:
        found.append(static)
    listed = config.get("ip_addresses")
    if isinstance(listed, list):
        found.extend(a for a in map(_ipv4_literal, listed) if a is not None)
    return list(dict.fromkeys(found))


def _with_ip_tags(vm: ResourceConfig) -> ResourceConfig:
    """Add the VM's known IPv4 addresses to its ``tags`` (#1699).

    The tags are bare dotted addresses, merged with the user's tags without duplicates and sorted
    (Proxmox stores tags sorted). A VM without a known IPv4 address, with ``ip_tags: false`` or
    with non-list ``tags`` is returned unchanged.
    """
    config = vm.config
    if config.get("ip_tags") is False:
        return vm
    addresses = _known_ipv4_addresses(config)
    if not addresses:
        return vm
    tags = config.get("tags")
    if tags is not None and not isinstance(tags, list):
        return vm
    merged = sorted({str(t) for t in tags or []} | set(addresses))
    result = copy.deepcopy(vm)
    result.config["tags"] = merged
    return result


def _with_cloud_init_network_data(vm: ResourceConfig) -> ResourceConfig:
    """Add the rendered cloud-init network config as ``cloud_init_network_data`` (#1876).

    Only a VM with ``cloud_init_network: true`` that meets the rules in
    ``cloud_init_network.build_network_data`` gets it; any other VM is returned unchanged.
    The template then uploads the file and passes it as ``network_data_file_id``.
    """
    data = build_network_data(vm.config)
    if data is None:
        return vm
    result = copy.deepcopy(vm)
    result.config["cloud_init_network_data"] = data
    return result


def _raise_host_key_problems(vm: ResourceConfig, cloud_init: dict[Any, Any] | None) -> None:
    """Raise ``SchemaValidationError`` when a VM's ``ssh_host_key`` cannot be delivered."""
    problems = host_key_problems(vm, cloud_init, require_entry=False)
    if problems:
        raise SchemaValidationError(
            "Proxmox VM SSH host key problems:\n" + "\n".join(f"  - {p}" for p in problems)
        )


class ProxmoxProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
    CloudInitMixin,
):
    """Proxmox VE provider for managing VMs, containers, templates, and networks."""

    _PROXMOX_TFVARS_MAPPING: ClassVar[dict[str, str]] = {
        key: f"proxmox_{key}"
        for key in ("api_url", "api_token", "api_token_id", "api_token_secret", "node", "storage")
    }

    def __init__(self, config_dir: Path, output_dir: Path) -> None:
        """Initialize Proxmox provider."""
        super().__init__("proxmox", config_dir, output_dir)
        self.fail_on_missing_snippets = False
        # Serialize terraform operations to avoid CFS lock timeouts when
        # cloning VMs onto shared (NFS/CIFS) storage in a Proxmox cluster.
        self.terraform_parallelism = 1
        # Cache of resources from the most recent generate_terraform call.
        # Used by get_terraform_env_vars to resolve resource-level
        # ``terraform_secrets`` references into TF_VAR_* env vars.
        self._last_terraform_resources: list[ResourceConfig] = []
        # VMs and containers attached to a managed SDN vnet (#1137), set by
        # generate_terraform and read by the VM and container templates.
        self._sdn_dependents: set[str] = set()
        # VM name -> address of the template resource it clones (#1617), set by
        # generate_terraform and read by the VM template.
        self._clone_template_deps: dict[str, str] = {}
        # Storages this run unmounted before Terraform, checked after it (#2189).
        self._moved_storages: list[StorageMove] = []
        self._certificate_installer = SshCertificateInstaller()
        # Use TemplateRendererMixin to set up Jinja2 environment
        self._setup_template_environment()

    def install_certificate(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        """Install an ACME certificate and key on a VM over SSH, or on a node via the API.

        A target with ``kind: node`` goes through the node API (#1705); any other target is a
        VM reached over SSH, which reloads the service (#1682).

        Args:
            target: The resolved install target, with the VM's pinned SSH endpoint.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never logged.

        Raises:
            CertificateInstallError: If the install fails or the reload fails (the previous
                files are restored). The message holds no key material.
        """
        if target.kind == "node":
            from infrafoundry.core.certs.models import CertificateInstallError

            from .node_certificate import install_node_certificate

            client = self._api_client()
            if client is None:
                raise CertificateInstallError(
                    f"no Proxmox API credentials in the environment config; cannot install a "
                    f"certificate on node '{target.resource}'"
                )
            install_node_certificate(client, target.resource, cert_pem, chain_pem, key_pem)
            return
        self._certificate_installer.install(target, cert_pem, chain_pem, key_pem)

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate Proxmox configuration."""
        required_fields = ["name"]
        return all(field in config for field in required_fields)

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Validate connectivity to Proxmox API."""
        resolved = resolved_env_or_report(env_config, "proxmox", report)
        if resolved is None:
            return
        ProxmoxValidator(resolved, report).validate_connectivity()

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate that referenced Proxmox resources exist."""
        resolved = resolved_env_or_report(env_config, "proxmox", report)
        if resolved is None:
            return
        ProxmoxValidator(resolved, report).validate_references(resources)

    def validate_references_in_context(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate *resources*, resolving names against *reference_resources* (#1568)."""
        resolved = resolved_env_or_report(env_config, "proxmox", report)
        if resolved is None:
            return
        ProxmoxValidator(resolved, report).validate_references(resources, reference_resources)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run the checks that need no Proxmox API client (#1433)."""
        ProxmoxValidator(env_config, report).validate_offline(resources)

    @override
    def get_terraform_env_vars(self) -> dict[str, str]:
        """Return TF_VAR_* env vars for Proxmox provider."""
        return self.build_terraform_env_vars(
            provider_name="proxmox",
            mapping=self._PROXMOX_TFVARS_MAPPING,
            include_ssh=True,
            ssh_prefix="proxmox",
            resources=self._last_terraform_resources,
        )

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Generate Terraform configuration for Proxmox resources."""
        resources_by_type = self.prepare_terraform_generation(resources)

        # Field-level schema validation catches malformed configs (e.g., using
        # ``type:`` instead of ``backend:`` for storage) before template
        # rendering silently drops the resource. See issue #621.
        self._validate_resource_configs(resources_by_type)

        # Pre-process VMs FIRST so any ``tailscale:`` blocks auto-populate
        # ``terraform_secrets`` on the resource. This must happen before
        # ``collect_terraform_secret_refs`` runs so the variables.tf
        # template sees the dynamic sensitive vars.
        processed_vms = self._preprocess_vms_for_secrets(resources_by_type.get("vm", []))
        if processed_vms:
            resources_by_type["vm"] = processed_vms

        # Cache the post-processed resources so get_terraform_env_vars can
        # resolve all ``terraform_secrets`` references (including the ones
        # auto-populated by process_tailscale_config) at apply time.
        all_processed: list[ResourceConfig] = []
        for type_resources in resources_by_type.values():
            all_processed.extend(type_resources)
        self._last_terraform_resources = all_processed

        # Generate backend configuration if remote backend is configured
        self.render_backend()

        # Build the set of dynamic sensitive vars driven by resource-level
        # ``terraform_secrets`` references so the variables.tf template can
        # declare them.
        terraform_secret_vars = collect_terraform_secret_vars(all_processed)

        # Generate provider configuration with environment context
        self.render_provider_and_variables(
            variables_context={
                "default_ssh_user": os.getenv("USER", "root"),
                "terraform_secret_vars": terraform_secret_vars,
            },
        )

        # SDN first: VMs and containers on a managed vnet depend on its applier.
        self._sdn_dependents = self._sdn_dependent_names(resources_by_type)
        self._clone_template_deps = self._clone_template_dependencies(resources_by_type)
        if "sdn_zone" in resources_by_type or "sdn_vnet" in resources_by_type:
            self._generate_sdn_terraform(
                resources_by_type.get("sdn_zone", []), resources_by_type.get("sdn_vnet", [])
            )

        # Generate resources by type (storage before VMs/containers so they can reference it)
        if "storage" in resources_by_type:
            self._generate_storage_terraform(resources_by_type["storage"])

        if "vm" in resources_by_type:
            self._generate_vms_terraform(resources_by_type["vm"])

        if "container" in resources_by_type:
            self._generate_containers_terraform(resources_by_type["container"])

        if "template" in resources_by_type:
            self._generate_templates_terraform(resources_by_type["template"])

        if "trigger" in resources_by_type:
            self._generate_triggers_terraform(resources_by_type["trigger"])

        if "network" in resources_by_type:
            self._generate_networks_terraform(resources_by_type["network"])

        # Generate outputs
        self.render_outputs_terraform(resources_by_type)

    def _validate_resource_configs(
        self, resources_by_type: dict[str, list[ResourceConfig]]
    ) -> None:
        """Run field-level config validation on storage, VM, container, SDN and template resources.

        Collects ERROR-level findings from the ``*ConfigValidator`` classes (templates
        are checked for a ``download_image.filename`` Proxmox accepts, #1188) and
        raises ``SchemaValidationError`` with a multi-line summary if any are present.
        WARNING-level findings (e.g., CIFS without ``username``) are collected but do
        not block generation.

        Args:
            resources_by_type: Resources grouped by type, as returned by
                ``prepare_terraform_generation``.

        Raises:
            SchemaValidationError: If one or more resources have ERROR-level
                validation findings. The message lists every failing check by
                name and description.
        """
        report = ValidationReport()
        context = ProxmoxConfigContext(
            storage=resources_by_type.get("storage", []),
            vms=resources_by_type.get("vm", []),
            containers=resources_by_type.get("container", []),
            templates=resources_by_type.get("template", []),
            sdn_zones=resources_by_type.get("sdn_zone", []),
            sdn_vnets=resources_by_type.get("sdn_vnet", []),
            corosync=resources_by_type.get("corosync", []),
            node_vlans=resources_by_type.get("node_vlan", []),
            node_addresses=resources_by_type.get("node_address", []),
        )
        run_validators(
            (
                StorageConfigValidator(report),
                VMConfigValidator(report),
                ContainerConfigValidator(report),
                TemplateConfigValidator(report),
                SDNConfigValidator(report),
                CorosyncConfigValidator(report),
                BackupConfigValidator(report),
                NodeVlanConfigValidator(report),
                NodeAddressConfigValidator(report),
            ),
            context,
        )

        if report.has_errors():
            error_lines = [
                f"  - [{r.check_name}] {r.message}"
                for r in report.results
                if not r.passed and r.level == ValidationLevel.ERROR
            ]
            message = "Proxmox resource configuration validation failed:\n" + "\n".join(error_lines)
            raise SchemaValidationError(message)

    def _preprocess_vms_for_secrets(self, vms: list[ResourceConfig]) -> list[ResourceConfig]:
        """Pre-process VMs so tailscale: blocks auto-populate terraform_secrets.

        Called from ``generate_terraform`` BEFORE ``collect_terraform_secret_refs``
        so that any auto-populated ``terraform_secrets`` entries are visible
        when the variables.tf template renders.

        Issue #212 phase 2: the result is the same list of resources, but
        each VM that has a ``tailscale:`` block has had its
        ``terraform_secrets`` extended with the referenced secret paths.
        ``_generate_vms_terraform`` will later run the full processing
        (snippet merge / tailscale module normalization) on the same
        objects. The tailscale helper is idempotent so the duplicate call
        is safe.
        """
        processed: list[ResourceConfig] = []
        for vm in vms:
            if _imports_disk(vm):
                # OVA and disk-image VMs don't go through cloud-init / tailscale processing.
                processed.append(vm)
            else:
                processed.append(self._process_cloud_init_snippets(vm))
        return processed

    def _generate_vms_terraform(self, vms: list[ResourceConfig]) -> None:
        """Generate Terraform for Proxmox VMs.

        Partitions VMs into regular VMs (using bpg/proxmox provider) and OVA or
        disk-image VMs (using terraform_data with SSH-based qm commands). Regular VMs get cloud-init
        processing; OVA VMs get network normalization only.

        Note: ``generate_terraform`` pre-processes VMs (via
        ``_preprocess_vms_for_secrets``) so the secrets→TF_VAR_* bridge can
        see auto-populated terraform_secrets before variables.tf is rendered.
        The cloud-init processing call here is idempotent and intentional —
        it normalizes VMs that didn't get pre-processed (e.g. when this
        method is called by code paths other than ``generate_terraform``).
        """
        regular_vms = []
        ova_vms = []
        for vm in vms:
            if _imports_disk(vm):
                ova_vms.append(self._normalize_vm_config(vm))
            else:
                processed = self._process_cloud_init_snippets(vm)
                processed = self._normalize_vm_config(processed)
                processed = _with_ip_tags(processed)
                processed = _with_cloud_init_network_data(processed)
                regular_vms.append(processed)

        if regular_vms:
            self.render_and_write_terraform(
                "proxmox/vms.tf.j2",
                context={
                    "vms": regular_vms,
                    "sdn_dependents": self._sdn_dependents,
                    "clone_template_deps": self._clone_template_deps,
                },
                output_name="vms.tf",
            )

        if ova_vms:
            self._generate_ova_vms_terraform(ova_vms)

    def _generate_ova_vms_terraform(self, ova_vms: list[ResourceConfig]) -> None:
        """Generate Terraform for OVA-based Proxmox VMs.

        Uses terraform_data resources with SSH-based local-exec provisioners to
        extract OVA files, import VMDK disks, and configure VMs via qm commands.
        Each VM's target_node is used as the SSH target since qm commands must
        run on the node where the VM will be created.

        Args:
            ova_vms: VM resource configs with ``ova_source`` or ``disk_image_source``.
        """
        self.render_and_write_terraform(
            "proxmox/ova_vms.tf.j2",
            context={"ova_vms": ova_vms, "sdn_dependents": self._sdn_dependents},
            output_name="ova_vms.tf",
        )

    def _generate_containers_terraform(self, containers: list[ResourceConfig]) -> None:
        """Generate Terraform for Proxmox LXC containers."""
        processed_containers = []
        for container in containers:
            processed_containers.append(self._normalize_container_config(container))

        self.render_and_write_terraform(
            "proxmox/containers.tf.j2",
            context={"containers": processed_containers, "sdn_dependents": self._sdn_dependents},
            output_name="containers.tf",
        )

    def _normalize_container_config(self, container: ResourceConfig) -> ResourceConfig:
        """Normalize container config for template consumption.

        Ensures the network and mount_point fields are always lists of dicts,
        even when the user provides a single dict.

        Args:
            container: The container resource config to normalize.

        Returns:
            The container resource config with normalized fields.
        """
        import copy

        ct_copy = copy.deepcopy(container)
        config = ct_copy.config

        # Normalize network: wrap single dict in a list
        network = config.get("network")
        if isinstance(network, dict):
            config["network"] = [network]

        # Normalize mount_point: wrap single dict in a list
        mount_point = config.get("mount_point")
        if isinstance(mount_point, dict):
            config["mount_point"] = [mount_point]

        return ct_copy

    def _normalize_vm_config(self, vm: ResourceConfig) -> ResourceConfig:
        """Normalize VM config for template consumption.

        Ensures the network field is always a list of dicts, even when the user
        provides a single dict. This allows the Jinja2 template to use a simple
        ``{% for nic in vm.config.network %}`` loop without dual dict/list handling.

        Args:
            vm: The VM resource config to normalize.

        Returns:
            The VM resource config with normalized network field.
        """
        import copy

        vm_copy = copy.deepcopy(vm)
        config = vm_copy.config

        # Normalize network: wrap single dict in a list
        network = config.get("network")
        if isinstance(network, dict):
            config["network"] = [network]

        # Normalize clone: wrap scalar VMID in a dict for consistent template handling
        clone = config.get("clone")
        if clone is not None and not isinstance(clone, dict):
            config["clone"] = {"vm_id": clone}

        return vm_copy

    def _process_cloud_init_snippets(self, vm: ResourceConfig) -> ResourceConfig:
        """Process cloud-init snippets or tailscale module and merge into config.

        Two mutually exclusive paths (issue #212 phase 2):

        - If the VM config has a ``tailscale:`` block, it is validated and
          normalized into a ``tailscale_module_config`` dict. The resource's
          ``terraform_secrets`` list is auto-populated with the referenced
          secret paths so the framework's secrets→TF_VAR_* bridge (phase 1
          of #212) injects the values at apply time. The Tailscale module is
          rendered with ``base64_encode = false`` so the bpg/proxmox file
          resource can store the raw multipart MIME directly via
          ``source_raw.data``.
        - Otherwise, any ``cloud_init_snippets`` are loaded, merged, and
          stored as ``cloud_init_user_data`` (YAML string with Terraform
          ``${`` escaping) for the existing template path. A ``cloud_init_extra``
          string value that is wholly a ``secret://`` URI is bound through
          ``terraform_secrets`` and emitted as a Terraform expression (#1837).

        Args:
            vm: VM resource config.

        Returns:
            Copy of the VM config with exactly one of
            ``cloud_init_user_data`` or ``tailscale_module_config`` set
            (or neither, if no cloud-init is configured).
        """
        import copy

        import yaml

        from infrafoundry.core.tailscale import process_tailscale_config

        vm_copy = copy.deepcopy(vm)
        # A VM with ``tailscale:`` returns below, so refuse the combination first (#1581).
        _raise_host_key_problems(vm_copy, None)
        # Proxmox stores cloud-init as a file via ``source_raw``; the
        # Tailscale module's ``rendered`` output is the raw multipart MIME
        # when base64_encode=False, which Proxmox can hand to cloud-init
        # at boot without further decoding.
        tailscale_module_config = process_tailscale_config(vm_copy, base64_encode=False)
        if tailscale_module_config is not None:
            vm_copy.config["tailscale_module_config"] = tailscale_module_config
            return vm_copy

        # Whole-value secret:// URIs in cloud_init_extra become Terraform variables resolved at
        # apply (#1837). The extra stays untouched on the copy so a second call matches.
        extra, secret_exprs = bind_extra_secret_uris(vm_copy)
        merge_config = (
            {**vm_copy.config, "cloud_init_extra": extra} if extra is not None else vm_copy.config
        )
        merged = self._merge_cloud_init_snippets(merge_config)
        _raise_host_key_problems(vm_copy, merged or None)
        yaml_str = yaml.dump(merged, default_flow_style=False, sort_keys=False) if merged else ""
        # Escape the user's snippets first; the host key fragment below holds a real
        # Terraform expression and must stay unescaped (#1581).
        user_data = restore_secret_exprs(yaml_str.replace("${", "$${"), secret_exprs)
        host_key = apply_host_key(vm_copy)
        if host_key is not None:
            user_data += cloud_config_fragment(*host_key)
        if user_data:
            vm_copy.config["cloud_init_user_data"] = user_data
        return vm_copy

    def _generate_templates_terraform(self, templates: list[ResourceConfig]) -> None:
        """Generate Terraform for Proxmox templates.

        Uses native bpg/proxmox provider resources for download_image templates
        (proxmox_virtual_environment_download_file + proxmox_virtual_environment_vm
        with template=true). Clone-based templates use proxmox_virtual_environment_vm
        with template=true directly.

        Templates render their own ``import`` blocks from ``import_id``: the shared name
        match in ``_generate_import_blocks`` cannot reach the ``template_`` prefix.

        A ``download_image`` template with a ``customize`` block gets a ``terraform_data``
        step that installs packages into a copy of the downloaded image (#1622). The
        ``template_customize`` context maps its name to the copy's filename and the
        shell-quoted package list.
        """
        template_customize: dict[str, dict[str, str]] = {}
        for template in templates:
            config = template.config or {}
            customize = config.get("customize")
            download = config.get("download_image")
            if not isinstance(customize, dict) or not isinstance(download, dict):
                continue
            packages = customize.get("packages")
            if not packages or not isinstance(download.get("filename"), str):
                continue
            template_customize[template.name] = {
                "filename": _customized_image_filename(download["filename"]),
                "install": shlex.quote(",".join(packages)),
            }
        self.render_and_write_terraform(
            "proxmox/templates.tf.j2",
            context={"templates": templates, "template_customize": template_customize},
            output_name="templates.tf",
        )

    def _sdn_dependent_names(self, resources_by_type: dict[str, list[ResourceConfig]]) -> set[str]:
        """Return the VMs and containers with a NIC on a managed SDN vnet.

        Args:
            resources_by_type: Resources grouped by type.

        Returns:
            Names of the ``vm`` and ``container`` resources whose ``network``
            has a ``bridge`` equal to a declared ``sdn_vnet``'s ID.
        """
        vnet_ids = {sdn_id(v) for v in resources_by_type.get("sdn_vnet", [])}
        if not vnet_ids:
            return set()
        dependents: set[str] = set()
        for resource in resources_by_type.get("vm", []) + resources_by_type.get("container", []):
            network = (resource.config or {}).get("network") or []
            nics = network if isinstance(network, list) else [network]
            if any(isinstance(n, dict) and n.get("bridge") in vnet_ids for n in nics):
                dependents.add(resource.name)
        return dependents

    @staticmethod
    def _clone_template_dependencies(
        resources_by_type: dict[str, list[ResourceConfig]],
    ) -> dict[str, str]:
        """Map each VM to the managed template resource it clones (#1617).

        Args:
            resources_by_type: Resources grouped by type.

        Returns:
            VM resource name to the Terraform address of the ``template``
            whose ``vmid`` equals the VM's ``clone.vm_id`` (int or numeric string).
        """

        def _as_int(value: Any) -> int | None:
            try:
                return int(value)
            except TypeError, ValueError:
                return None

        templates: dict[int, str] = {}
        for tpl in resources_by_type.get("template", []):
            tpl_config = tpl.config or {}
            tpl_id = _as_int(tpl_config.get("vmid"))
            if tpl_id is not None:
                tpl_name = str(tpl_config.get("name", tpl.name)).replace("-", "_")
                templates[tpl_id] = f"proxmox_virtual_environment_vm.template_{tpl_name}"
        deps: dict[str, str] = {}
        for vm in resources_by_type.get("vm", []):
            clone = (vm.config or {}).get("clone")
            if not isinstance(clone, dict):
                continue
            clone_id = _as_int(clone.get("vm_id"))
            if clone_id is not None and clone_id in templates:
                deps[vm.name] = templates[clone_id]
        return deps

    def _generate_sdn_terraform(
        self, zones: list[ResourceConfig], vnets: list[ResourceConfig]
    ) -> None:
        """Generate Terraform for SDN zones and vnets (#1137).

        Zone and vnet IDs default to the resource name, and a vnet's ``zone``
        may name a zone by resource name or ID; both resolve to the zone ID.

        Args:
            zones: ``sdn_zone`` resources.
            vnets: ``sdn_vnet`` resources.
        """
        zone_ids = {z.name: sdn_id(z) for z in zones}
        zone_ids.update({sdn_id(z): sdn_id(z) for z in zones})
        zone_ctx = []
        for zone in zones:
            config = {**(zone.config or {}), "id": sdn_id(zone)}
            zone_ctx.append(ResourceConfig(**{**zone.model_dump(), "config": config}))
        vnet_ctx = []
        for vnet in vnets:
            config = dict(vnet.config or {})
            config["id"] = sdn_id(vnet)
            config["zone"] = zone_ids.get(config.get("zone", ""), config.get("zone"))
            vnet_ctx.append(ResourceConfig(**{**vnet.model_dump(), "config": config}))
        self.render_and_write_terraform(
            "proxmox/sdn.tf.j2",
            context={"sdn_zones": zone_ctx, "sdn_vnets": vnet_ctx},
            output_name="sdn.tf",
        )

    def _generate_networks_terraform(self, networks: list[ResourceConfig]) -> None:
        """Generate Terraform for Proxmox networks."""
        self.render_and_write_terraform(
            "proxmox/networks.tf.j2",
            context={"networks": networks},
            output_name="networks.tf",
        )

    def _generate_storage_terraform(self, storages: list[ResourceConfig]) -> None:
        """Generate Terraform for Proxmox storage backends."""
        self.render_and_write_terraform(
            "proxmox/storage.tf.j2",
            context={"storages": storages},
            output_name="storage.tf",
        )

    def _copy_tfvars_if_exists(self) -> None:
        """Copy environment-specific terraform.tfvars if it exists."""
        import shutil

        # Look for terraform.tfvars in the config directory
        # The config_dir points to envs/{env}, so we need to go up and check
        potential_tfvars = self.config_dir / "terraform.tfvars"

        if potential_tfvars.exists():
            dest = self.terraform_dir / "terraform.tfvars"
            shutil.copy2(potential_tfvars, dest)

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Generate Ansible playbooks for Proxmox post-configuration."""
        self.ensure_directories()

        # Generate main playbook
        content = self.render_template("proxmox/playbook.yml.j2", {"resources": resources})
        self._write_ansible_file("playbook.yml", content)

        # Generate inventory
        content = self.render_template("proxmox/inventory.yml.j2", {"resources": resources})
        self._write_ansible_file("inventory.yml", content)

        # Create roles directory structure
        roles_dir = self.ansible_dir / "roles"
        roles_dir.mkdir(exist_ok=True)

        # Generate common role for post-configuration
        self._generate_common_role(roles_dir)

    def _generate_common_role(self, roles_dir: Path) -> None:
        """Generate common Ansible role for VM configuration."""
        common_role = roles_dir / "common"
        tasks_dir = common_role / "tasks"
        tasks_dir.mkdir(parents=True, exist_ok=True)

        # Generate main tasks
        content = self.render_template("proxmox/roles/common/main.yml.j2", {})
        (tasks_dir / "main.yml").write_text(content)

    @override
    def generate_pyinfra(self, resources: list[ResourceConfig]) -> None:
        """Generate pyinfra deploy scripts and inventory.

        Args:
            resources: List of resources to generate pyinfra for
        """
        self.ensure_directories()

        # Copy custom pyinfra code if it exists
        # Assuming 'pyinfra' directory at the root of the config repo
        # self.config_dir is envs/{env}, so we go up to the root
        custom_pyinfra_dir = self.config_dir.parent.parent / "pyinfra"
        if not custom_pyinfra_dir.exists():
            # Fallback: maybe config_dir is envs/ (if called from test or strict context)
            custom_pyinfra_dir = self.config_dir.parent / "pyinfra"

        if custom_pyinfra_dir.exists() and custom_pyinfra_dir.is_dir():
            import shutil

            # Copy contents to self.pyinfra_dir (so they are importable directly)
            for item in custom_pyinfra_dir.iterdir():
                dest = self.pyinfra_dir / item.name
                if item.is_dir():
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(item, dest)
                else:
                    shutil.copy2(item, dest)

        # Generate inventory
        content = self.render_template("proxmox/inventory.py.j2", {"resources": resources})
        self._write_pyinfra_file("inventory.py", content)

        # Generate deploy script
        content = self.render_template("proxmox/deploy.py.j2", {"resources": resources})
        self._write_pyinfra_file("deploy.py", content)

    def _generate_triggers_terraform(self, triggers: list[ResourceConfig]) -> None:
        """Generate Terraform for trigger resources.

        Renders lightweight ``terraform_data`` resources that serve as state
        markers for packages without real infrastructure. Useful for triggering
        ``on_create`` lifecycle events in script-only packages.

        Args:
            triggers: List of trigger resource configs.
        """
        self.render_and_write_terraform(
            "proxmox/triggers.tf.j2",
            context={"triggers": triggers},
            output_name="triggers.tf",
        )

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return [
            "vm",
            "container",
            "template",
            "network",
            "storage",
            "trigger",
            "sdn_zone",
            "sdn_vnet",
            "corosync",
            "node_vlan",
            "node_address",
        ]

    @override
    @override
    def get_helper_terraform_name_prefixes(self) -> tuple[str, ...]:
        """Name prefixes of the helper resources of an OVA or disk-image VM (#1854)."""
        return ("ova_vm_spec_", "ova_vm_onboot_")

    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map InfraFoundry resource types to terraform resource types."""
        return {
            "vm": ["proxmox_virtual_environment_vm", "terraform_data"],
            "template": ["proxmox_virtual_environment_vm"],
            "container": ["proxmox_virtual_environment_container"],
            "storage": [
                "proxmox_virtual_environment_storage_nfs",
                "proxmox_virtual_environment_storage_cifs",
                "proxmox_virtual_environment_storage_directory",
            ],
            "trigger": ["terraform_data"],
            "sdn_zone": ["proxmox_sdn_zone_vxlan"],
            "sdn_vnet": ["proxmox_sdn_vnet"],
        }

    @override
    def get_plan_notes(self, resources: list[ResourceConfig]) -> list[str]:
        """Show what the next SDN apply would change (Proxmox VE 9.2+ dry-run).

        Only runs when the resources include ``sdn_zone`` or ``sdn_vnet``. It
        never fails the plan: problems come back as a single skip line.

        Args:
            resources: The provider's full resource list for this run

        Returns:
            Console lines, or an empty list when no SDN objects are managed
        """
        if not any(r.type in ("sdn_zone", "sdn_vnet") for r in resources):
            return []
        from infrafoundry.core.exceptions import APIError

        from .sdn_dry_run import format_sdn_dry_run_report, run_sdn_dry_run

        try:
            client = self._sdn_dry_run_client()
            if client is None:
                return ["SDN dry-run skipped: no Proxmox API credentials in the environment config"]
            return format_sdn_dry_run_report(run_sdn_dry_run(client))
        except APIError as exc:
            return [f"SDN dry-run skipped: {exc.message}"]

    def _sdn_dry_run_client(self) -> ProxmoxClient | None:
        """Build an API client from the environment settings, as the validator does."""
        return self._api_client()

    def _api_client(self) -> ProxmoxClient | None:
        """Build an API client from the environment settings, as the validator does."""
        from infrafoundry.core.credential_override import resolve_settings
        from infrafoundry.secrets.environment import resolve_secret_settings

        from .api_client import ProxmoxClient

        env_config = self._load_environment_config()
        if not env_config:
            return None
        settings = env_config.get_provider_settings("proxmox")
        if not settings:
            return None
        settings = resolve_settings("proxmox", settings, self._PROXMOX_TFVARS_MAPPING)
        settings = resolve_secret_settings(env_config, settings) or {}
        return ProxmoxClient.from_provider_settings(cast(ProxmoxProviderSettings, settings))

    @override
    def restart_dhcp_guests(
        self, macs: Collection[str], env_config: EnvironmentConfig | None
    ) -> DhcpGuestRestart:
        """Reboot the running guests whose NIC MAC is in ``macs`` (#2000, ADR-0058).

        Args:
            macs: Lowercase, colon-separated client MACs.
            env_config: The environment configuration, or None when not loaded.

        Returns:
            The MACs whose guest was rebooted and the lines to print.
        """
        from infrafoundry.core.dhcp_clients import DhcpGuestRestart
        from infrafoundry.secrets.environment import resolved_provider_settings

        from .api_client import ProxmoxClient
        from .dhcp_guests import guests_by_mac, reboot_guests

        settings = resolved_provider_settings(env_config, self.name) if env_config else None
        client = ProxmoxClient.from_provider_settings(cast(ProxmoxProviderSettings, settings or {}))
        if client is None:
            return DhcpGuestRestart(
                lines=["DHCP guest restart skipped: no Proxmox API credentials in the config"]
            )
        guests = guests_by_mac(client, macs)
        outcome = reboot_guests(client, guests.values())
        for mac in sorted(set(macs) - set(guests)):
            outcome.lines.append(f"No running Proxmox guest holds {mac}")
        return outcome

    def generate_proxmox_corosync(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``ProxmoxCorosyncRunner``; the runner works from the API and SSH."""

    def generate_proxmox_node_network(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``ProxmoxNodeNetworkRunner``; the runner works from the API."""

    def generate_proxmox_node_address(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``ProxmoxNodeAddressRunner``; the runner works from the API and SSH."""

    def generate_proxmox_ova_power(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``ProxmoxOvaPowerRunner``; the runner works from the API (#1946)."""

    def generate_proxmox_backup(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``ProxmoxBackupRunner``; the runner works from the API (#2103)."""

    def generate_proxmox_storage(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``ProxmoxStorageRunner``; the runner works from the API and SSH."""

    def generate_proxmox_storage_verify(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``ProxmoxStorageVerifyRunner``, as above."""

    @staticmethod
    def _backup_inputs(
        resources: list[ResourceConfig],
        target_resources: list[str] | None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> tuple[list[GuestBackup], list[GuestBackup], set[str]]:
        """Return the guests in scope, the guests of the last apply, and the declared storages.

        Raises:
            ValueError: If a guest in scope has a malformed ``backup`` key.
        """
        from .backup.spec import guest_from_resource

        def in_scope(resource: ResourceConfig) -> bool:
            return not target_resources or resource.name in target_resources

        kinds = ("vm", "container")
        guests = [guest_from_resource(r) for r in resources if r.type in kinds and in_scope(r)]
        managed: list[GuestBackup] = []
        for kind in kinds:
            for row in (managed_resources or {}).get(kind, []):
                if not in_scope(row):
                    continue
                try:
                    managed.append(guest_from_resource(row))
                except ValueError:
                    logger.debug("skipping a recorded %s with a malformed backup key", kind)
        storages = {
            str((r.config or {}).get("name") or r.name)
            for r in resources
            if r.type == "storage" and "backup" in ((r.config or {}).get("content_types") or [])
        }
        return guests, managed, storages

    def _backup_client(self) -> ProxmoxClient:
        """Return the API client for backups.

        Raises:
            ConfigurationError: Without credentials: a guest that declares ``backup`` would
                otherwise look protected when it is not.
        """
        client = self._api_client()
        if client is None:
            raise ConfigurationError(
                "no Proxmox API credentials in the environment config; cannot manage guest backups"
            )
        return client

    def backup_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> BackupPlan:
        """Plan the guest backup changes; called by ``ProxmoxBackupRunner``.

        The API is called only when a guest in scope, or a recorded guest, has a ``backup`` key.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            managed_resources: The resources of the last apply, by type.
            add_only: Suppress deletes and exclusion removals.
        """
        from .backup.manager import BackupManager
        from .backup.plan import BackupPlan

        guests, managed, storages = self._backup_inputs(
            resources, target_resources, managed_resources
        )
        if not any(g.backup is not None for g in (*guests, *managed)):
            return BackupPlan()
        logger.debug("backup plan for %d guest(s) in %s", len(guests), env_name)
        return BackupManager(self._backup_client()).plan(
            env_name,
            guests,
            managed,
            scoped=bool(target_resources),
            add_only=add_only,
            accepted_storages=storages,
        )

    def backup_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> BackupApplyResult:
        """Apply the guest backup changes; called by ``ProxmoxBackupRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            managed_resources: The resources of the last apply, by type.
            add_only: Suppress deletes and exclusion removals.
        """
        from .backup.manager import BackupApplyResult, BackupManager

        guests, managed, _storages = self._backup_inputs(
            resources, target_resources, managed_resources
        )
        if not any(g.backup is not None for g in (*guests, *managed)):
            return BackupApplyResult()
        logger.debug("backup apply for %d guest(s) in %s", len(guests), env_name)
        return BackupManager(self._backup_client()).apply(
            env_name, guests, managed, scoped=bool(target_resources), add_only=add_only
        )

    def backup_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> BackupApplyResult:
        """Delete the destroyed guests' own jobs and leftover exclusions; keeps the backups.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .backup.manager import BackupApplyResult, BackupManager

        guests, _managed, _storages = self._backup_inputs(resources, target_resources)
        if not any(g.backup is not None for g in guests):
            return BackupApplyResult()
        return BackupManager(self._backup_client()).destroy(env_name, guests)

    @staticmethod
    def _ova_power_vms(
        resources: list[ResourceConfig], target_resources: list[str] | None
    ) -> list[ResourceConfig]:
        """Return the OVA and disk-image VMs in scope."""
        return [
            r
            for r in resources
            if r.type == "vm"
            and _imports_disk(r)
            and (not target_resources or r.name in target_resources)
        ]

    def ova_power_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> OvaPowerPlan:
        """Plan the starts of stopped OVA VMs; called by ``ProxmoxOvaPowerRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .ova_power import OvaPowerPlan, plan_ova_power

        vms = self._ova_power_vms(resources, target_resources)
        if not vms:
            return OvaPowerPlan()
        client = self._api_client()
        if client is None:
            return OvaPowerPlan(warnings=[_OVA_POWER_SKIPPED])
        logger.debug("ova power plan for %d VM(s) in %s", len(vms), env_name)
        return plan_ova_power(client, vms)

    def ova_power_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> OvaPowerApplyResult:
        """Start the stopped OVA VMs; called by ``ProxmoxOvaPowerRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .ova_power import OvaPowerApplyResult, apply_ova_power

        vms = self._ova_power_vms(resources, target_resources)
        if not vms:
            return OvaPowerApplyResult()
        client = self._api_client()
        if client is None:
            return OvaPowerApplyResult(warnings=[_OVA_POWER_SKIPPED])
        logger.debug("ova power apply for %d VM(s) in %s", len(vms), env_name)
        return apply_ova_power(client, vms)

    def ova_power_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> OvaPowerApplyResult:
        """Do nothing: Terraform's destroy provisioner already stops and purges the VM."""
        from .ova_power import OvaPowerApplyResult

        return OvaPowerApplyResult()

    def _node_network_manager(self) -> NodeNetworkManager:
        """Build the node network manager from the environment's API settings.

        Raises:
            ConfigurationError: Without API credentials.
        """
        from .node_network.manager import NodeNetworkManager

        client = self._api_client()
        if client is None:
            raise ConfigurationError(
                "no Proxmox API credentials in the environment config; cannot manage node "
                "interfaces"
            )
        return NodeNetworkManager(client)

    @staticmethod
    def _has_node_network_work(
        resources: list[ResourceConfig],
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> bool:
        """True with a declared or managed ``node_vlan``; else no client is needed."""
        return any(r.type == "node_vlan" for r in resources) or bool(
            (managed_resources or {}).get("node_vlan")
        )

    def node_network_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> NodeNetworkPlan:
        """Plan the node interface changes; called by ``ProxmoxNodeNetworkRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            managed_resources: The resources of the last apply, by type.
            add_only: Suppress the delete of interfaces that left the config.
        """
        from .node_network.plan import NodeNetworkPlan

        if not self._has_node_network_work(resources, managed_resources):
            return NodeNetworkPlan()
        logger.debug("node network plan in %s", env_name)
        return self._node_network_manager().plan(
            resources,
            target_resources=target_resources,
            managed_resources=managed_resources,
            add_only=add_only,
        )

    def node_network_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> NodeNetworkResult:
        """Change the node interfaces; called by ``ProxmoxNodeNetworkRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            managed_resources: The resources of the last apply, by type.
            add_only: Suppress the delete of interfaces that left the config.
        """
        from .node_network.manager import NodeNetworkResult

        if not self._has_node_network_work(resources, managed_resources):
            return NodeNetworkResult()
        logger.debug("node network apply in %s", env_name)
        return self._node_network_manager().apply(
            resources,
            target_resources=target_resources,
            managed_resources=managed_resources,
            add_only=add_only,
        )

    def node_network_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> NodeNetworkResult:
        """Delete the declared node interfaces; called by ``ProxmoxNodeNetworkRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .node_network.manager import NodeNetworkResult

        if not self._has_node_network_work(resources):
            return NodeNetworkResult()
        logger.debug("node network destroy in %s", env_name)
        return self._node_network_manager().destroy(resources, target_resources=target_resources)

    def _node_address_manager(self) -> NodeAddressManager:
        """Build the node address manager from the environment's API and SSH settings.

        Raises:
            ConfigurationError: Without API credentials.
        """
        from .node_address.manager import NodeAddressManager

        env_config = self._load_environment_config()
        client = self._api_client()
        if env_config is None or client is None:
            raise ConfigurationError(
                "no Proxmox API credentials in the environment config; cannot manage node addresses"
            )
        return NodeAddressManager(client, self._node_ssh(env_config))

    @staticmethod
    def _has_node_address_work(
        resources: list[ResourceConfig],
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> bool:
        """True with a declared or managed ``node_address``; else no client is needed."""
        return any(r.type == "node_address" for r in resources) or bool(
            (managed_resources or {}).get("node_address")
        )

    def node_address_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> NodeAddressPlan:
        """Plan the node address changes; called by ``ProxmoxNodeAddressRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            managed_resources: The resources of the last apply, by type.
            add_only: The run releases no row.
        """
        from .node_address.plan import NodeAddressPlan

        if not self._has_node_address_work(resources, managed_resources):
            return NodeAddressPlan()
        logger.debug("node address plan in %s", env_name)
        return self._node_address_manager().plan(
            resources,
            target_resources=target_resources,
            managed_resources=managed_resources,
            add_only=add_only,
        )

    def node_address_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        add_only: bool = False,
    ) -> NodeNetworkResult:
        """Change the node addresses; called by ``ProxmoxNodeAddressRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            managed_resources: The resources of the last apply, by type.
            add_only: The run releases no row.
        """
        from .node_network.manager import NodeNetworkResult

        if not self._has_node_address_work(resources, managed_resources):
            return NodeNetworkResult()
        logger.debug("node address apply in %s", env_name)
        return self._node_address_manager().apply(
            resources,
            target_resources=target_resources,
            managed_resources=managed_resources,
            add_only=add_only,
        )

    def node_address_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> NodeNetworkResult:
        """Do nothing: a node's address is never changed by destroy."""
        from .node_network.manager import NodeNetworkResult

        result = NodeNetworkResult()
        if self._has_node_address_work(resources):
            message = "a node's address is never changed by destroy"
            logger.info("%s (%s)", message, env_name)
            result.warnings.append(message)
        return result

    @staticmethod
    def _corosync_spec(
        resources: list[ResourceConfig], target_resources: list[str] | None
    ) -> CorosyncSpec | None:
        """Return the spec of the one corosync resource in scope, or None."""
        from .corosync.spec import spec_from_resource

        for resource in resources:
            if resource.type != "corosync":
                continue
            if target_resources and resource.name not in target_resources:
                continue
            return spec_from_resource(resource)
        return None

    def _corosync_manager(self) -> CorosyncManager:
        """Build the corosync manager from the environment's API and SSH settings.

        Raises:
            RuntimeError: If the environment config or the API credentials are missing.
        """
        from .corosync.manager import CorosyncManager

        env_config = self._load_environment_config()
        client = self._api_client()
        if env_config is None or client is None:
            raise RuntimeError(
                "no Proxmox API credentials in the environment config; cannot manage corosync links"
            )
        return CorosyncManager(client, self._node_ssh(env_config))

    @staticmethod
    def _node_ssh(env_config: EnvironmentConfig) -> NodeSsh:
        """Build the SSH runner for the cluster nodes from the environment's SSH settings."""
        from .corosync.ssh import NodeSsh

        ssh = env_config.get_ssh_config("proxmox")
        key = ssh.key_path if ssh and ssh.key_path else None
        return NodeSsh(
            user=(ssh.user if ssh and ssh.user else os.getenv("USER", "root")),
            key_file=os.path.expanduser(key) if key else None,
            port=ssh.port if ssh else 22,
        )

    def _storage_move_manager(self) -> StorageMoveManager:
        """Build the storage manager from the environment's API and SSH settings.

        Raises:
            RuntimeError: If the environment config or the API credentials are missing.
        """
        from .storage_move.manager import StorageMoveManager

        env_config = self._load_environment_config()
        client = self._api_client()
        if env_config is None or client is None:
            raise RuntimeError(
                "no Proxmox API credentials in the environment config; cannot check the "
                "storages that change"
            )
        return StorageMoveManager(client, self._node_ssh(env_config))

    def storage_move_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> StorageMovePlan:
        """Plan storage moves and removals; called by ``ProxmoxStorageRunner``.

        The API is called only for a managed NFS or CIFS storage, or an NFS ``import_id``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names; removals are then ignored.
            managed_resources: The resources of the last apply, by type.
        """
        from .storage_move.plan import StorageMovePlan, needs_live

        if not needs_live(resources, target_resources, managed_resources):
            return StorageMovePlan()
        logger.debug("storage move plan in %s", env_name)
        return self._storage_move_manager().plan(resources, target_resources, managed_resources)

    def storage_move_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> StorageMoveResult:
        """Disable and unmount storages before Terraform; called by ``ProxmoxStorageRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names; removals are then ignored.
            managed_resources: The resources of the last apply, by type.
        """
        from .storage_move.manager import StorageMoveResult
        from .storage_move.plan import needs_live

        self._moved_storages = []
        if not needs_live(resources, target_resources, managed_resources):
            return StorageMoveResult()
        logger.debug("storage move apply in %s", env_name)
        result = self._storage_move_manager().release(
            resources, target_resources, managed_resources
        )
        self._moved_storages = list(result.moved)
        return result

    def storage_move_verify(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
    ) -> StorageMoveResult:
        """Check the mounts after Terraform; called by ``ProxmoxStorageVerifyRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            managed_resources: The resources of the last apply, by type.
        """
        from .storage_move.manager import StorageMoveResult
        from .storage_move.plan import unverified

        moved = self._moved_storages
        if not moved and not unverified(resources, target_resources, managed_resources):
            return StorageMoveResult()
        logger.debug("storage move verification in %s", env_name)
        return self._storage_move_manager().verify(
            resources, target_resources, managed_resources, moved
        )

    def storage_move_check_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> StorageMoveResult:
        """Refuse an unsafe destroy of storages; called by ``ProxmoxStorageRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .storage_move.manager import StorageMoveResult

        if not self._has_mounted_storage(resources, target_resources):
            return StorageMoveResult()
        logger.debug("storage destroy check in %s", env_name)
        return self._storage_move_manager().check_destroy(resources, target_resources)

    def storage_move_unmount_destroyed(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> StorageMoveResult:
        """Unmount destroyed storages; called by ``ProxmoxStorageVerifyRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .storage_move.manager import StorageMoveResult

        if not self._has_mounted_storage(resources, target_resources):
            return StorageMoveResult()
        logger.debug("storage unmount after destroy in %s", env_name)
        return self._storage_move_manager().unmount_destroyed(resources, target_resources)

    @staticmethod
    def _has_mounted_storage(
        resources: list[ResourceConfig], target_resources: list[str] | None
    ) -> bool:
        """Whether an NFS or CIFS storage is in scope."""
        return any(
            r.type == "storage"
            and r.config.get("backend") in ("nfs", "cifs")
            and (not target_resources or r.name in target_resources)
            for r in resources
        )

    def corosync_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> CorosyncPlan:
        """Plan the corosync link changes; called by ``ProxmoxCorosyncRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .corosync.plan import CorosyncPlan

        spec = self._corosync_spec(resources, target_resources)
        if spec is None:
            return CorosyncPlan()
        logger.debug("corosync plan for %s in %s", spec.name, env_name)
        return self._corosync_manager().plan(spec)

    def corosync_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> CorosyncApplyResult:
        """Apply the corosync link changes; called by ``ProxmoxCorosyncRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
        """
        from .corosync.manager import CorosyncApplyResult

        spec = self._corosync_spec(resources, target_resources)
        if spec is None:
            return CorosyncApplyResult()
        logger.debug("corosync apply for %s in %s", spec.name, env_name)
        return self._corosync_manager().apply(spec)

    def corosync_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> CorosyncApplyResult:
        """Do nothing: corosync links are never removed by destroy."""
        from .corosync.manager import CorosyncApplyResult

        result = CorosyncApplyResult()
        if self._corosync_spec(resources, target_resources) is not None:
            message = "corosync links are never removed by destroy"
            logger.info("%s (%s)", message, env_name)
            result.warnings.append(message)
        return result

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies."""
        return {
            "vm": ["template", "network", "storage", "sdn_vnet"],
            "container": ["network", "storage", "sdn_vnet"],
            "template": [],
            "network": [],
            "storage": [],
            "trigger": [],
            "sdn_zone": [],
            "sdn_vnet": ["sdn_zone"],
            "corosync": [],
            "node_vlan": [],
            "node_address": [],
        }


def register_cli(provider_group: Any) -> None:
    """Attach Proxmox subcommands to the top-level ``foundry provider`` group.

    Invoked at CLI startup by
    :meth:`infrafoundry.providers.plugin_type.ProviderPluginType.register_cli`
    after the provider's ``ProviderMetadata`` is loaded via entry points.

    Args:
        provider_group: The Click group created by ``register_cli`` for this
            provider (named ``proxmox``). Proxmox's own subcommands are added
            directly to it so the final shape is
            ``foundry provider proxmox {dump,export}``.
    """
    # Import inside the function so that importing the package does not
    # pull click/CLI code when only the provider class is needed.
    from infrafoundry.providers.proxmox.cli import proxmox as proxmox_cli_group

    for name, command in proxmox_cli_group.commands.items():
        provider_group.add_command(command, name=name)


def register() -> ProviderMetadata:
    """Return provider metadata for plugin discovery.

    Referenced from the ``infrafoundry.providers`` entry point in
    ``pyproject.toml``. The generic plugin discovery engine calls this to
    obtain the provider class and its CLI registration hook.

    Returns:
        A ``ProviderMetadata`` describing the Proxmox provider.
    """
    from infrafoundry.providers.plugin_type import ProviderMetadata

    return ProviderMetadata(
        name="proxmox",
        version="0.1.0",
        description="Proxmox Virtual Environment provider",
        provider_class=ProxmoxProvider,
        resource_types=[
            "vm",
            "container",
            "template",
            "network",
            "storage",
            "trigger",
            "corosync",
            "node_vlan",
            "node_address",
        ],
        cli_registration=register_cli,
    )
