"""AWS provider for InfraFoundry.

Generates ``hashicorp/aws`` Terraform for EC2 instances, security groups,
EBS volumes, S3 buckets and IAM users, policies and access keys.
Credentials come from Terraform's standard AWS chain; only the
region and profile are passed through ``provider_settings.aws``.
"""

import copy
import json
import logging
from pathlib import Path
from typing import Any, ClassVar, override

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
from infrafoundry.core.tailscale import process_tailscale_config
from infrafoundry.core.validation import ValidationLevel, ValidationReport, run_validators
from infrafoundry.providers.tailscale.hcl import hcl_list, hcl_string

from .validator import AWSValidator, check_tailscale_blocks, env_region_set
from .validators import (
    BucketValidator,
    EbsVolumeValidator,
    IamValidator,
    InstanceValidator,
    SecurityGroupValidator,
    SettingsValidator,
)
from .validators.context import AWSConfigContext, AWSSettingsContext

logger = logging.getLogger(__name__)


def _hcl_json(value: Any) -> str:
    """Render ``value`` as a JSON object that HCL reads, with interpolation escaped."""
    return json.dumps(value).replace("${", "$${").replace("%{", "%%{")


class AWSProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
    CloudInitMixin,
):
    """AWS provider for security groups, EC2 instances, EBS volumes and S3 buckets."""

    _AWS_TFVARS_MAPPING: ClassVar[dict[str, str]] = {
        "region": "aws_region",
        "profile": "aws_profile",
    }

    def __init__(self, config_dir: Path, output_dir: Path) -> None:
        """Initialize AWS provider."""
        super().__init__("aws", config_dir, output_dir)
        self.fail_on_missing_snippets = False
        # Resources from the most recent generate_terraform call, so
        # get_terraform_env_vars can resolve their ``terraform_secrets``.
        self._last_terraform_resources: list[ResourceConfig] = []
        self._setup_template_environment()
        self.jinja_env.filters["hcl_string"] = hcl_string
        self.jinja_env.filters["hcl_list"] = hcl_list
        self.jinja_env.filters["hcl_json"] = _hcl_json

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate AWS resource configuration."""
        return all(field in config for field in ["name"])

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Check the provider settings (config only, no network call)."""
        AWSValidator(env_config, report).validate_connectivity()

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate AWS resource configuration and cross-references."""
        AWSValidator(env_config, report).validate_references(resources)

    def validate_references_in_context(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate *resources*, resolving names against *reference_resources* (#1568)."""
        AWSValidator(env_config, report).validate_references(resources, reference_resources)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run AWS validation, which is already offline (#1433)."""
        # validate_references of this provider makes no network call, so it is the offline part.
        AWSValidator(env_config, report).validate_references(resources)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return [
            "security_group",
            "instance",
            "ebs_volume",
            "bucket",
            "iam_user",
            "iam_policy",
            "iam_access_key",
        ]

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map InfraFoundry resource types to terraform resource types."""
        return {
            "security_group": ["aws_security_group"],
            "instance": ["aws_instance"],
            "ebs_volume": ["aws_ebs_volume"],
            "bucket": ["aws_s3_bucket"],
            "iam_user": ["aws_iam_user"],
            "iam_policy": ["aws_iam_user_policy"],
            "iam_access_key": ["aws_iam_access_key"],
        }

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies."""
        return {
            "security_group": [],
            "instance": ["security_group"],
            "ebs_volume": ["instance"],
            "bucket": [],
            "iam_user": [],
            "iam_policy": ["iam_user"],
            "iam_access_key": ["iam_user"],
        }

    @override
    def get_state_addresses_kept_on_destroy(self, resources: list[ResourceConfig]) -> list[str]:
        """Return the protected ``ebs_volume`` and ``bucket`` addresses to forget on destroy.

        A volume or bucket with ``prevent_destroy`` (the default) cannot be
        destroyed by Terraform, so it is dropped from state and left in AWS. A
        bucket's companion resources (versioning, encryption, public access
        block and lifecycle) go with it so none is left half-destroyed.

        Args:
            resources: The resources this destroy covers.

        Returns:
            Terraform addresses of protected ``ebs_volume`` and ``bucket`` resources.
        """
        addresses: list[str] = []
        for r in resources:
            if r.type not in ("ebs_volume", "bucket"):
                continue
            if r.config.get("prevent_destroy", True) is False:
                continue
            n = r.name.replace("-", "_")
            if r.type == "ebs_volume":
                addresses.append(f"aws_ebs_volume.{n}")
                continue
            addresses.extend(
                [
                    f"aws_s3_bucket.{n}",
                    f"aws_s3_bucket_versioning.{n}_versioning",
                    f"aws_s3_bucket_server_side_encryption_configuration.{n}_encryption",
                    f"aws_s3_bucket_public_access_block.{n}_public_access_block",
                    f"aws_s3_bucket_lifecycle_configuration.{n}_lifecycle",
                ]
            )
        return addresses

    @override
    def get_terraform_env_vars(self) -> dict[str, str]:
        """Return TF_VAR_* env vars (region, profile and resource secrets)."""
        return self.build_terraform_env_vars(
            "aws", self._AWS_TFVARS_MAPPING, resources=self._last_terraform_resources
        )

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Generate Terraform configuration for AWS resources."""
        resources_by_type = self.prepare_terraform_generation(resources)
        self._validate_resource_configs(resources)
        resources_by_type = self._resolve_iam_refs(resources_by_type)

        # Process instances first so ``tailscale:`` blocks populate
        # ``terraform_secrets`` before the secret variables are collected.
        instances = [
            self._process_cloud_init_snippets(i) for i in resources_by_type.get("instance", [])
        ]
        if instances:
            resources_by_type["instance"] = instances
        processed = [r for group in resources_by_type.values() for r in group]
        self._last_terraform_resources = processed

        self.render_backend()
        secret_vars = collect_terraform_secret_vars(processed)
        self.render_provider_and_variables(variables_context={"terraform_secret_vars": secret_vars})

        groups = resources_by_type.get("security_group", [])
        if groups:
            self.render_and_write_terraform(
                "aws/security_groups.tf.j2",
                context={"security_groups": groups},
                output_name="security_groups.tf",
            )
        if instances:
            self.render_and_write_terraform(
                "aws/instances.tf.j2",
                context={"instances": instances, "security_group_names": [g.name for g in groups]},
                output_name="instances.tf",
            )
        volumes = resources_by_type.get("ebs_volume", [])
        if volumes:
            self.render_and_write_terraform(
                "aws/ebs_volumes.tf.j2",
                context={"ebs_volumes": volumes},
                output_name="ebs_volumes.tf",
            )
        buckets = resources_by_type.get("bucket", [])
        if buckets:
            self.render_and_write_terraform(
                "aws/s3_buckets.tf.j2",
                context={"buckets": buckets},
                output_name="s3_buckets.tf",
            )
        iam_users = resources_by_type.get("iam_user", [])
        iam_policies = resources_by_type.get("iam_policy", [])
        iam_keys = resources_by_type.get("iam_access_key", [])
        if iam_users or iam_policies or iam_keys:
            self.render_and_write_terraform(
                "aws/iam.tf.j2",
                context={
                    "iam_users": iam_users,
                    "iam_policies": iam_policies,
                    "iam_access_keys": iam_keys,
                },
                output_name="iam.tf",
            )
        self.render_outputs_terraform(resources_by_type)

    @staticmethod
    def _policy_document(statements: list[dict[str, Any]]) -> dict[str, Any]:
        """Build the IAM policy document for an ``iam_policy``'s statements."""
        rendered: list[dict[str, Any]] = []
        for s in statements:
            item: dict[str, Any] = {}
            if s.get("sid"):
                item["Sid"] = s["sid"]
            item["Effect"] = s.get("effect", "Allow")
            item["Action"] = list(s["actions"])
            item["Resource"] = list(s["resources"])
            rendered.append(item)
        return {"Version": "2012-10-17", "Statement": rendered}

    @classmethod
    def _resolve_iam_refs(
        cls, resources_by_type: dict[str, list[ResourceConfig]]
    ) -> dict[str, list[ResourceConfig]]:
        """Resolve the ``user`` of policies and keys, and build the policy documents.

        Sets ``user_tf`` on policies and keys and ``policy_document`` on policies, on
        deep copies.

        Raises:
            ConfigurationError: If a reference names an undefined ``iam_user``.
        """
        users = {u.name for u in resources_by_type.get("iam_user", [])}
        resolved = dict(resources_by_type)
        for type_name in ("iam_policy", "iam_access_key"):
            copies: list[ResourceConfig] = []
            for resource in resources_by_type.get(type_name, []):
                item = copy.deepcopy(resource)
                ref = item.config.get("user")
                if not isinstance(ref, str) or ref not in users:
                    raise ConfigurationError(
                        f"AWS {type_name} '{item.name}' references undefined iam_user '{ref}'"
                    )
                item.config["user_tf"] = ref.replace("-", "_")
                if type_name == "iam_policy":
                    item.config["policy_document"] = cls._policy_document(
                        item.config.get("statements") or []
                    )
                copies.append(item)
            if copies:
                resolved[type_name] = copies
        return resolved

    def _process_cloud_init_snippets(self, instance: ResourceConfig) -> ResourceConfig:
        """Merge cloud-init snippets or the tailscale module into the instance config.

        Args:
            instance: Instance resource config.

        Returns:
            A copy with ``tailscale_module_config`` or ``cloud_init_merged`` set,
            or neither when no cloud-init is configured.
        """
        instance_copy = copy.deepcopy(instance)
        # user_data_base64 expects base64, the module's default.
        tailscale_module_config = process_tailscale_config(instance_copy, base64_encode=True)
        if tailscale_module_config is not None:
            instance_copy.config["tailscale_module_config"] = tailscale_module_config
            return instance_copy
        merged = self._merge_cloud_init_snippets(instance_copy.config)
        if merged:
            instance_copy.config["cloud_init_merged"] = merged
        return instance_copy

    def _validate_resource_configs(self, resources: list[ResourceConfig]) -> None:
        """Run the config validators; raise on ERROR-level findings.

        Args:
            resources: All resources being generated.

        Raises:
            SchemaValidationError: If any check failed at ERROR level.
        """
        report = ValidationReport()
        env_config = self._load_environment_config()
        settings = dict(env_config.get_provider_settings("aws") or {}) if env_config else {}
        run_validators(
            (SettingsValidator(report),),
            AWSSettingsContext(provider_settings=settings, env_region=env_region_set()),
        )
        check_tailscale_blocks(resources, report)
        run_validators(
            (
                SecurityGroupValidator(report),
                InstanceValidator(report),
                EbsVolumeValidator(report),
                BucketValidator(report),
                IamValidator(report),
            ),
            AWSConfigContext.from_resources(resources),
        )
        for result in report.results:
            if not result.passed and result.level == ValidationLevel.WARNING:
                logger.warning("[%s] %s", result.check_name, result.message)
        if report.has_errors():
            lines = [
                f"  - [{r.check_name}] {r.message}"
                for r in report.results
                if not r.passed and r.level == ValidationLevel.ERROR
            ]
            raise SchemaValidationError(
                "AWS resource configuration validation failed:\n" + "\n".join(lines)
            )

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """AWS is Terraform-only; create the output directories."""
        self.ensure_directories()
