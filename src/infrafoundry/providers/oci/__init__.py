"""OCI (Oracle Cloud Infrastructure) provider for InfraFoundry."""

import copy
from pathlib import Path
from typing import Any, ClassVar, override

from infrafoundry.core.certs.install import CertificateTarget
from infrafoundry.core.certs.ssh_installer import SshCertificateInstaller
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
    cloud_config_part,
    oci_host_key_problems,
)
from infrafoundry.core.tailscale import process_tailscale_config
from infrafoundry.core.validation import ValidationReport
from infrafoundry.core.validation_helpers import resolved_env_or_report

from .compartments import (
    compartment_id_expr,
    parent_id_expr,
    tenancy_compartment_id_expr,
    terraform_name,
)
from .validator import OCIValidator


def _raise_host_key_problems(instance: ResourceConfig, parts: list[dict[str, Any]] | None) -> None:
    """Raise ``SchemaValidationError`` when an instance's ``ssh_host_key`` cannot be delivered."""
    problems = oci_host_key_problems(instance, parts)
    if problems:
        raise SchemaValidationError(
            "OCI instance SSH host key problems:\n" + "\n".join(f"  - {p}" for p in problems)
        )


class OCIProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
    CloudInitMixin,
):
    """OCI provider for managing VCNs, subnets, and compute instances."""

    # Built with zip, not a dict literal: bandit B105 mistakes a variable name for a password.
    _OCI_SECRET_TFVARS: ClassVar[dict[str, str]] = dict(
        zip(("pass_phrase",), ("oci_private_key_password",), strict=True)
    )
    _OCI_TFVARS_MAPPING: ClassVar[dict[str, str]] = {
        "tenancy_ocid": "oci_tenancy_ocid",
        "user_ocid": "oci_user_ocid",
        "fingerprint": "oci_fingerprint",
        "private_key_path": "oci_private_key_path",
        "region": "oci_region",
        "compartment_ocid": "oci_compartment_ocid",
        **_OCI_SECRET_TFVARS,
    }

    def __init__(self, config_dir: Path, output_dir: Path) -> None:
        """Initialize OCI provider."""
        super().__init__("oci", config_dir, output_dir)
        self.fail_on_missing_snippets = False
        # Cache of resources from the most recent generate_terraform call.
        # Used by get_terraform_env_vars to resolve resource-level
        # ``terraform_secrets`` references into TF_VAR_* env vars.
        self._last_terraform_resources: list[ResourceConfig] = []
        self._certificate_installer = SshCertificateInstaller()
        self._setup_template_environment()

    def install_certificate(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        """Install an ACME certificate and key on a VM over SSH, then reload (#1682).

        Args:
            target: The resolved install target, with the VM's pinned SSH endpoint.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never logged.

        Raises:
            CertificateInstallError: If the install fails or the reload fails (the previous
                files are restored). The message holds no key material.
        """
        self._certificate_installer.install(target, cert_pem, chain_pem, key_pem)

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate OCI resource configuration."""
        required_fields = ["name"]
        return all(field in config for field in required_fields)

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Validate connectivity to OCI API."""
        resolved = resolved_env_or_report(env_config, "oci", report)
        if resolved is None:
            return
        OCIValidator(resolved, report).validate_connectivity()

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate that referenced OCI resources exist."""
        resolved = resolved_env_or_report(env_config, "oci", report)
        if resolved is None:
            return
        OCIValidator(resolved, report).validate_references(resources)

    def validate_references_in_context(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate *resources*, resolving names against *reference_resources* (#1568)."""
        resolved = resolved_env_or_report(env_config, "oci", report)
        if resolved is None:
            return
        OCIValidator(resolved, report).validate_references(resources, reference_resources)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run the checks that need no OCI API call (#1433)."""
        OCIValidator(env_config, report).validate_offline(resources, reference_resources)

    @override
    def get_terraform_env_vars(self) -> dict[str, str]:
        """Return TF_VAR_* env vars for OCI provider."""
        return self.build_terraform_env_vars(
            provider_name="oci",
            mapping=self._OCI_TFVARS_MAPPING,
            resources=self._last_terraform_resources,
        )

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Generate Terraform configuration for OCI resources."""
        resources_by_type = self._resolve_iam_refs(
            self._resolve_compartments(self.prepare_terraform_generation(resources))
        )

        # Pre-process instances FIRST so any ``tailscale:`` blocks
        # auto-populate ``terraform_secrets`` on the resource. This must
        # happen before ``collect_terraform_secret_refs`` runs so the
        # variables.tf template sees the dynamic sensitive vars.
        processed_instances = [
            self._process_cloud_init_snippets(instance)
            for instance in resources_by_type.get("instance", [])
        ]
        if processed_instances:
            resources_by_type["instance"] = processed_instances

        # Cache the post-processed resources so get_terraform_env_vars can
        # resolve all ``terraform_secrets`` references (including the ones
        # auto-populated by process_tailscale_config) at apply time.
        all_processed: list[ResourceConfig] = []
        for type_name, type_resources in resources_by_type.items():
            if type_name == "instance":
                all_processed.extend(type_resources)
            else:
                all_processed.extend(type_resources)
        self._last_terraform_resources = all_processed

        # Generate backend configuration if remote backend is configured
        self.render_backend()

        # Build the set of dynamic sensitive vars driven by resource-level
        # ``terraform_secrets`` references so the variables.tf template can
        # declare them.
        terraform_secret_vars = collect_terraform_secret_vars(all_processed)

        # Generate provider configuration and variables
        # The key passphrase variable exists only when a pass_phrase is configured, so an
        # unencrypted-key setup generates the same files as before.
        has_key_password = self._has_key_password()
        self.render_provider_and_variables(
            variables_context={
                "terraform_secret_vars": terraform_secret_vars,
                "private_key_password": has_key_password,
            },
            provider_context={
                "private_key_password": has_key_password,
                "tls": bool(resources_by_type.get("api_key")),
            },
        )

        # Compartments come first in the file set; Terraform orders by reference.
        if resources_by_type.get("compartment"):
            self.render_and_write_terraform(
                "oci/compartments.tf.j2",
                context={"compartments": resources_by_type["compartment"]},
                output_name="compartments.tf",
            )

        # Generate VCN and subnet resources
        if "vcn" in resources_by_type or "subnet" in resources_by_type:
            self._generate_vcn_terraform(
                resources_by_type.get("vcn", []),
                resources_by_type.get("subnet", []),
            )

        if resources_by_type.get("bucket"):
            self.render_and_write_terraform(
                "oci/object_storage.tf.j2",
                context={"buckets": resources_by_type["bucket"]},
                output_name="object_storage.tf",
            )

        if any(
            resources_by_type.get(t)
            for t in ("iam_user", "iam_group", "iam_policy", "customer_secret_key", "api_key")
        ):
            self.render_and_write_terraform(
                "oci/iam.tf.j2",
                context={
                    "users": resources_by_type.get("iam_user", []),
                    "groups": resources_by_type.get("iam_group", []),
                    "policies": resources_by_type.get("iam_policy", []),
                    "keys": resources_by_type.get("customer_secret_key", []),
                    "api_keys": resources_by_type.get("api_key", []),
                },
                output_name="iam.tf",
            )

        # Generate compute instances (already processed above)
        if processed_instances:
            self.render_and_write_terraform(
                "oci/instances.tf.j2",
                context={"instances": processed_instances},
                output_name="instances.tf",
            )

        # Generate outputs
        self.render_outputs_terraform(resources_by_type)

    def _has_key_password(self) -> bool:
        """Return whether the key passphrase resolves to a non-empty value.

        Uses the resolution ``get_terraform_env_vars`` applies, so a ``secret://`` URI
        that resolves to an empty string counts as unset and the variable is not declared
        (#1828). The value is never read out. An unresolvable URI raises
        ``SecretResolutionError`` here, as it would when the env vars are built for apply.
        """
        env_vars = self.build_terraform_env_vars(
            provider_name="oci", mapping=self._OCI_SECRET_TFVARS
        )
        return bool(env_vars)

    @staticmethod
    def _resolve_compartments(
        resources_by_type: dict[str, list[ResourceConfig]],
    ) -> dict[str, list[ResourceConfig]]:
        """Store each resource's compartment expression on a copy of its config.

        Compartments get ``parent_id_expr``; VCNs, subnets and instances get
        ``compartment_id_expr``. Resources without a reference are left as they are,
        so templates fall back to ``var.oci_compartment_ocid``.

        Raises:
            ConfigurationError: If a reference names an undefined compartment.
        """
        names = {c.name for c in resources_by_type.get("compartment", [])}
        resolved: dict[str, list[ResourceConfig]] = {}
        for type_name, type_resources in resources_by_type.items():
            if type_name == "compartment":
                key, field, fn = "parent_id_expr", "parent", parent_id_expr
            elif type_name in ("vcn", "subnet", "instance", "bucket"):
                key, field, fn = "compartment_id_expr", "compartment", compartment_id_expr
            elif type_name == "iam_policy":
                key, field, fn = "compartment_id_expr", "compartment", tenancy_compartment_id_expr
            else:
                resolved[type_name] = type_resources
                continue
            copies: list[ResourceConfig] = []
            for resource in type_resources:
                item = copy.deepcopy(resource)
                ref = item.config.get(field)
                if ref:
                    item.config[key] = fn(ref, names)
                copies.append(item)
            resolved[type_name] = copies
        return resolved

    @staticmethod
    def _resolve_iam_refs(
        resources_by_type: dict[str, list[ResourceConfig]],
    ) -> dict[str, list[ResourceConfig]]:
        """Resolve ``iam_group.members`` and the ``user`` of keys to Terraform names.

        Raises:
            ConfigurationError: If a reference names an undefined ``iam_user``.
        """
        users = {u.name for u in resources_by_type.get("iam_user", [])}

        def lookup(owner: str, ref: object) -> str:
            if not isinstance(ref, str) or ref not in users:
                raise ConfigurationError(f"OCI {owner} references undefined iam_user '{ref}'")
            return terraform_name(ref)

        resolved = dict(resources_by_type)
        groups: list[ResourceConfig] = []
        for group in resources_by_type.get("iam_group", []):
            item = copy.deepcopy(group)
            item.config["members_tf"] = [
                lookup(f"iam_group '{item.name}'", m) for m in item.config.get("members") or []
            ]
            groups.append(item)
        if groups:
            resolved["iam_group"] = groups
        for type_name in ("customer_secret_key", "api_key"):
            keys: list[ResourceConfig] = []
            for key in resources_by_type.get(type_name, []):
                item = copy.deepcopy(key)
                item.config["user_tf"] = lookup(
                    f"{type_name} '{item.name}'", item.config.get("user")
                )
                keys.append(item)
            if keys:
                resolved[type_name] = keys
        return resolved

    def _generate_vcn_terraform(
        self, vcns: list[ResourceConfig], subnets: list[ResourceConfig]
    ) -> None:
        """Generate Terraform for OCI VCNs and subnets."""
        self.render_and_write_terraform(
            "oci/vcn.tf.j2",
            context={"vcns": vcns, "subnets": subnets},
            output_name="vcn.tf",
        )

    def _generate_instances_terraform(self, instances: list[ResourceConfig]) -> None:
        """Generate Terraform for OCI compute instances.

        Note: ``generate_terraform`` now pre-processes instances inline so
        the secrets→TF_VAR_* bridge can see auto-populated terraform_secrets
        before variables.tf is rendered. This method is kept for backwards
        compatibility but the inline path in ``generate_terraform`` is the
        primary entry point.
        """
        processed_instances = [self._process_cloud_init_snippets(i) for i in instances]
        self.render_and_write_terraform(
            "oci/instances.tf.j2",
            context={"instances": processed_instances},
            output_name="instances.tf",
        )

    def _process_cloud_init_snippets(self, instance: ResourceConfig) -> ResourceConfig:
        """Process cloud-init snippets or tailscale module and merge into config.

        Two mutually exclusive paths:

        - If the instance config has a ``tailscale:`` block, it is validated
          and normalized into a ``tailscale_module_config`` dict. The
          resource's ``terraform_secrets`` list is auto-populated with the
          referenced secret paths so the framework's secrets→TF_VAR_* bridge
          (phase 1 of #212) injects the values at apply time.
        - Otherwise, any ``cloud_init_snippets`` are loaded, merged, and
          stored as ``cloud_init_merged`` for the existing template path.

        Args:
            instance: Instance resource config.

        Returns:
            Copy of the instance config with exactly one of
            ``cloud_init_merged`` or ``tailscale_module_config`` set
            (or neither, if no cloud-init is configured).
        """
        instance_copy = copy.deepcopy(instance)
        # OCI's user_data expects base64; the Tailscale module's default
        # ``base64_encode = true`` matches that, so we pass True here.
        tailscale_module_config = process_tailscale_config(instance_copy, base64_encode=True)
        if tailscale_module_config is not None:
            _raise_host_key_problems(instance_copy, tailscale_module_config["additional_parts"])
            host_key = apply_host_key(instance_copy)
            if host_key is not None:
                tailscale_module_config["additional_parts"] = [
                    *tailscale_module_config["additional_parts"],
                    cloud_config_part(*host_key),
                ]
            instance_copy.config["tailscale_module_config"] = tailscale_module_config
            return instance_copy
        _raise_host_key_problems(instance_copy, None)
        merged = self._merge_cloud_init_snippets(instance_copy.config)
        if merged:
            instance_copy.config["cloud_init_merged"] = merged
        return instance_copy

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Generate Ansible playbooks for OCI post-configuration."""
        self.ensure_directories()

        instances = [r for r in resources if r.type == "instance"]

        # Generate ansible.cfg with roles_path
        # config_dir is {config_repo}/envs, parent is config repo root
        roles_dir = self.config_dir.parent / "roles"
        content = self.render_template(
            "oci/ansible.cfg.j2",
            {
                "roles_path": str(roles_dir.resolve()),
            },
        )
        self._write_ansible_file("ansible.cfg", content)

        # Build role_groups: ordered dict of {role_name: [instances]}
        role_groups: dict[str, list[ResourceConfig]] = {}
        for inst in instances:
            for role in inst.config.get("ansible_roles", []):
                if role not in role_groups:
                    role_groups[role] = []
                role_groups[role].append(inst)

        # Generate playbook and inventory with role grouping
        content = self.render_template("oci/playbook.yml.j2", {"role_groups": role_groups})
        self._write_ansible_file("playbook.yml", content)

        content = self.render_template("oci/inventory.yml.j2", {"role_groups": role_groups})
        self._write_ansible_file("inventory.yml", content)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return [
            "compartment",
            "vcn",
            "subnet",
            "instance",
            "bucket",
            "iam_user",
            "iam_group",
            "iam_policy",
            "customer_secret_key",
            "api_key",
        ]

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map InfraFoundry resource types to terraform resource types."""
        return {
            "compartment": ["oci_identity_compartment"],
            "instance": ["oci_core_instance"],
            "vcn": ["oci_core_vcn"],
            "bucket": ["oci_objectstorage_bucket"],
            "iam_user": ["oci_identity_user"],
            "iam_group": ["oci_identity_group"],
            "iam_policy": ["oci_identity_policy"],
            "customer_secret_key": ["oci_identity_customer_secret_key"],
            "api_key": ["oci_identity_api_key"],
        }

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies."""
        return {
            "compartment": [],
            "instance": ["vcn", "subnet"],
            "subnet": ["vcn"],
            "vcn": [],
            "bucket": [],
            "iam_user": [],
            "iam_group": [],
            "iam_policy": ["iam_group"],
        }
