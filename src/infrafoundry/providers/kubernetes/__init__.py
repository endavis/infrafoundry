"""Kubernetes provider for InfraFoundry."""

from pathlib import Path
from typing import Any, ClassVar, Self, override

import yaml

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.hcl import hcl_string
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_instances import qualified_provider_id
from infrafoundry.core.provider_mixins import (
    ResourceGrouperMixin,
    TemplateRendererMixin,
    TerraformGeneratorMixin,
    collect_terraform_secret_vars,
    secret_ref_tf_var,
)
from infrafoundry.core.terraform_outputs import output_refs
from infrafoundry.core.validation import ValidationReport
from infrafoundry.core.validation_helpers import resolved_env_or_report
from infrafoundry.providers.kubernetes.clusters import (
    allows_env_override,
    cluster_settings,
    kubeconfig_env_override,
)
from infrafoundry.providers.kubernetes.names import CONFIG_NAME_TYPES, kubernetes_object_name
from infrafoundry.providers.kubernetes.secret_refs import with_terraform_secrets
from infrafoundry.providers.kubernetes.validator import KubernetesValidator

RESOURCE_TYPES: tuple[str, ...] = (
    # Core resources
    "namespaces",
    "configmaps",
    "secrets",
    "persistentvolumeclaims",
    # RBAC resources
    "serviceaccounts",
    "roles",
    "rolebindings",
    "clusterroles",
    "clusterrolebindings",
    # Workload resources
    "deployments",
    "services",
    "ingresses",
    "jobs",
    "cronjobs",
    # Helm
    "helm_releases",
    # Custom manifests (CRDs, etc.)
    "manifests",
)


class KubernetesProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
):
    """Kubernetes provider for managing deployments, services, secrets, RBAC, and Helm releases."""

    # Mapping from settings.yaml keys to terraform variable names
    _KUBERNETES_TFVARS_MAPPING: ClassVar[dict[str, str]] = {
        "kubeconfig_path": "kubeconfig_path",
        "context": "kubeconfig_context",
    }

    def __init__(self, config_dir: Path, output_dir: Path, cluster: str | None = None) -> None:
        """Initialize Kubernetes provider.

        Args:
            config_dir: Configuration directory.
            output_dir: Base output directory.
            cluster: Cluster name for a provider instance (#1539); the id becomes
                ``kubernetes@<cluster>``. ``None`` is the primary (plain ``kubernetes``).
        """
        super().__init__(qualified_provider_id("kubernetes", cluster), config_dir, output_dir)
        # Use TemplateRendererMixin to set up Jinja2 environment
        self._setup_template_environment()
        # Add custom filter for YAML serialization
        self.jinja_env.filters["toyaml"] = lambda x: yaml.dump(x, default_flow_style=False).rstrip()
        # Every YAML value written into a Terraform string goes through this (#2045): it
        # escapes quotes, backslashes, newlines and the ``${`` / ``%{`` template sequences
        self.jinja_env.filters["hcl_string"] = hcl_string
        # Variable name for a ``terraform_secrets`` ref (``app.token`` -> ``app_token``); a resource
        # argument names ``package.<key>`` refs after the owning package
        self.jinja_env.filters["secret_tf_var"] = secret_ref_tf_var
        # Resources of the last ``generate_terraform`` call, for ``TF_VAR_*`` secret injection
        self._last_terraform_resources: list[ResourceConfig] = []

    def spawn_instance(self, name: str) -> Self:
        """Return a provider for the named cluster instance (#1539).

        Args:
            name: Cluster name from ``provider_settings.kubernetes.clusters``.

        Returns:
            A new provider named ``kubernetes@<name>`` sharing this provider's directories.
        """
        instance = type(self)(self.config_dir, self.base_output_dir, cluster=name)
        current = getattr(self, "_current_environment", None)
        if current:
            instance.set_environment(current)
        return instance

    def _validator(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> KubernetesValidator:
        """Build the validator for this provider's cluster (the primary uses the default)."""
        if self.name == "kubernetes":
            return KubernetesValidator(env_config, report)
        return KubernetesValidator(env_config, report, provider_name=self.name)

    @override
    def _terraform_provider_settings(
        self, env_config: EnvironmentConfig, provider_name: str
    ) -> dict[str, Any] | None:
        """Return this cluster's own settings, not the raw ``kubernetes`` mapping."""
        return cluster_settings(env_config, provider_name)

    @override
    def _allows_settings_env_override(self, provider_name: str) -> bool:
        """Allow gated env overrides for the primary cluster only (ADR-0024, ADR-0030)."""
        return allows_env_override(provider_name)

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate Kubernetes configuration."""
        required_fields = ["name"]
        return all(field in config for field in required_fields)

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Validate the kubeconfig and connectivity to the Kubernetes API."""
        resolved = resolved_env_or_report(env_config, self.name, report)
        if resolved is None:
            return
        self._validator(resolved, report).validate_connectivity()

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate Kubernetes references, including cluster checks when connected."""
        resolved = resolved_env_or_report(env_config, self.name, report)
        if resolved is None:
            return
        self._validator(resolved, report).validate_references(resources)

    def validate_references_in_context(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate *resources*, resolving names against *reference_resources* (#1435)."""
        resolved = resolved_env_or_report(env_config, self.name, report)
        if resolved is None:
            return
        self._validator(resolved, report).validate_references(resources, reference_resources)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run the checks that need no kubeconfig or network (#1435)."""
        self._validator(env_config, report).validate_offline(resources, reference_resources)

    @override
    def prepare_destroy(
        self, resources: list[ResourceConfig], env_config: EnvironmentConfig | None
    ) -> list[str]:
        """Delete the kept backup and restore Jobs that would block the destroy (#1992).

        A kept Job's pod still mounts its claim, so the claim never finishes deleting.
        Only this cluster's Jobs InfraFoundry labelled, in the namespaces of the
        namespace and claim resources being destroyed, are deleted. Any other pod that
        still mounts a claim being destroyed is named in a warning and left alone.
        """
        from infrafoundry.providers.kubernetes.restore.cleanup import (
            delete_kept_jobs,
            destroyed_claims,
            destroyed_namespaces,
            warn_pods_using_claims,
        )
        from infrafoundry.providers.kubernetes.restore.client import connect

        namespaces = destroyed_namespaces(resources)
        if not namespaces or env_config is None:
            return []
        lines: list[str] = []
        kube = connect(env_config, self.name)
        try:
            deleted = delete_kept_jobs(kube, namespaces, lines.append)
            warn_pods_using_claims(kube, destroyed_claims(resources), deleted, lines.append)
        finally:
            kube.close()
        return lines

    # Resource types whose templates label the Terraform resource from ``config.name``.
    # Every other type labels from the top-level ``name``.
    _CONFIG_NAME_LABEL_TYPES: ClassVar[frozenset[str]] = CONFIG_NAME_TYPES

    @override
    def get_terraform_env_vars(self) -> dict[str, str]:
        """Return TF_VAR_* env vars for Kubernetes provider."""
        result = self.build_terraform_env_vars(
            provider_name=self.name,
            mapping=self._KUBERNETES_TFVARS_MAPPING,
            resources=self._last_terraform_resources,
        )
        # KUBECONFIG overrides kubeconfig_path for a flat configuration only (ADR-0030).
        env_kubeconfig = kubeconfig_env_override(self._load_environment_config())
        if env_kubeconfig:
            result["TF_VAR_kubeconfig_path"] = env_kubeconfig
        return result

    @override
    def get_terraform_output_refs(self, resources: list[ResourceConfig] | None = None) -> list[str]:
        """Return the ``outputs.<provider>.<output>`` refs the resources use (#1536).

        Args:
            resources: Resources to scan; ``None`` uses the last generation's.

        Returns:
            Ordered, de-duplicated output references.
        """
        source = self._last_terraform_resources if resources is None else resources
        folded = [with_terraform_secrets(r) for r in source]
        return output_refs(self.collect_terraform_secret_refs(folded))

    def _terraform_label(self, resource: ResourceConfig) -> str:
        """Return the Terraform resource label the templates declare for a resource.

        Must stay in step with the ``resource "<type>" "<label>"`` lines in the templates:
        namespaces, configmaps, deployments and services use ``config.name``; every other
        type uses the top-level ``name``. ``config.name`` falls back to ``name`` when missing.

        Args:
            resource: Resource to label.

        Returns:
            The label, with ``-`` replaced by ``_``.
        """
        return kubernetes_object_name(resource).replace("-", "_")

    def _build_dependency_refs(
        self,
        resources_by_type: dict[str, list[ResourceConfig]],
    ) -> dict[str, list[str]]:
        """Build Terraform resource references from the dependency graph.

        Uses ``get_dependencies()`` and ``get_terraform_resource_types()`` to map
        each resource type to the concrete Terraform resource references it depends on,
        based on which dependency types are actually present in ``resources_by_type``.

        Args:
            resources_by_type: Resources grouped by InfraFoundry type.

        Returns:
            Mapping of resource type to list of Terraform resource references,
            e.g. ``{"secrets": ["kubernetes_namespace.my_ns"]}``.
        """
        deps = self.get_dependencies()
        tf_types = self.get_terraform_resource_types()
        result: dict[str, list[str]] = {}

        for resource_type, dep_types in deps.items():
            refs: list[str] = []
            for dep_type in dep_types:
                # Only add refs for dependency types that actually have resources
                dep_resources = resources_by_type.get(dep_type, [])
                if not dep_resources:
                    continue
                tf_resource_types = tf_types.get(dep_type, [])
                for tf_type in tf_resource_types:
                    for resource in dep_resources:
                        ref = f"{tf_type}.{self._terraform_label(resource)}"
                        refs.append(ref)
            result[resource_type] = refs

        return result

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Generate Terraform configuration for Kubernetes resources."""
        resources_by_type = self.prepare_terraform_generation(resources)

        # Fold value-secret refs into ``terraform_secrets`` so the variables are declared
        # and injected by the shared secrets bridge.
        resources_by_type = {
            rtype: [with_terraform_secrets(r) for r in group]
            for rtype, group in resources_by_type.items()
        }
        processed = [r for group in resources_by_type.values() for r in group]
        self._last_terraform_resources = processed
        secret_vars = collect_terraform_secret_vars(processed)

        # Build dependency refs once for all templates
        dep_refs = self._build_dependency_refs(resources_by_type)

        # Generate backend configuration if remote backend is configured
        self.render_backend()

        # Check if we have helm releases to conditionally include helm provider
        has_helm_releases = "helm_releases" in resources_by_type

        # Generate provider configuration with helm flag
        self._render_provider_with_helm(has_helm_releases)

        # Generate variables configuration
        self.render_and_write_terraform(
            "kubernetes/variables.tf.j2",
            context={"terraform_secret_vars": secret_vars},
            output_name="variables.tf",
        )

        # Generate resources by type - Core resources
        if "namespaces" in resources_by_type:
            self._generate_namespaces_terraform(resources_by_type["namespaces"])

        if "configmaps" in resources_by_type:
            self._generate_configmaps_terraform(
                resources_by_type["configmaps"],
                dep_refs.get("configmaps", []),
            )

        if "secrets" in resources_by_type:
            self._generate_secrets_terraform(
                resources_by_type["secrets"],
                dep_refs.get("secrets", []),
            )

        if "persistentvolumeclaims" in resources_by_type:
            self._generate_pvcs_terraform(
                resources_by_type["persistentvolumeclaims"],
                dep_refs.get("persistentvolumeclaims", []),
            )

        # RBAC resources
        self._generate_rbac_terraform(resources_by_type, dep_refs)

        # Workload resources
        if "deployments" in resources_by_type:
            self._generate_deployments_terraform(
                resources_by_type["deployments"],
                dep_refs.get("deployments", []),
            )

        if "services" in resources_by_type:
            self._generate_services_terraform(
                resources_by_type["services"],
                dep_refs.get("services", []),
            )

        if "ingresses" in resources_by_type:
            self._generate_ingresses_terraform(
                resources_by_type["ingresses"],
                dep_refs.get("ingresses", []),
            )

        if "jobs" in resources_by_type:
            self._generate_jobs_terraform(
                resources_by_type["jobs"],
                dep_refs.get("jobs", []),
            )

        if "cronjobs" in resources_by_type:
            self._generate_cronjobs_terraform(
                resources_by_type["cronjobs"],
                dep_refs.get("cronjobs", []),
            )

        # Helm releases
        if "helm_releases" in resources_by_type:
            self._generate_helm_releases_terraform(
                resources_by_type["helm_releases"],
                dep_refs.get("helm_releases", []),
            )

        # Custom manifests (CRDs, etc.)
        if "manifests" in resources_by_type:
            self._generate_manifests_terraform(
                resources_by_type["manifests"],
                dep_refs.get("manifests", []),
            )

        # Generate outputs
        self.render_outputs_terraform(resources_by_type)

    def _render_provider_with_helm(self, has_helm_releases: bool) -> None:
        """Render provider.tf with conditional Helm provider."""
        self.render_and_write_terraform(
            "kubernetes/provider.tf.j2",
            context={"has_helm_releases": has_helm_releases},
            output_name="provider.tf",
        )

    def _generate_namespaces_terraform(self, namespaces: list[ResourceConfig]) -> None:
        """Generate Terraform for Kubernetes namespaces."""
        self.render_and_write_terraform(
            "kubernetes/namespaces.tf.j2",
            context={"namespaces": namespaces},
            output_name="namespaces.tf",
        )

    def _generate_configmaps_terraform(
        self,
        configmaps: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes configmaps."""
        self.render_and_write_terraform(
            "kubernetes/configmaps.tf.j2",
            context={"configmaps": configmaps, "dependency_refs": dependency_refs},
            output_name="configmaps.tf",
        )

    def _generate_secrets_terraform(
        self,
        secrets: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes secrets."""
        self.render_and_write_terraform(
            "kubernetes/secrets.tf.j2",
            context={"secrets": secrets, "dependency_refs": dependency_refs},
            output_name="secrets.tf",
        )

    def _generate_pvcs_terraform(
        self,
        pvcs: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes persistent volume claims."""
        self.render_and_write_terraform(
            "kubernetes/pvc.tf.j2",
            context={"pvcs": pvcs, "dependency_refs": dependency_refs},
            output_name="pvc.tf",
        )

    def _generate_rbac_terraform(
        self,
        resources_by_type: dict[str, list[ResourceConfig]],
        dep_refs: dict[str, list[str]],
    ) -> None:
        """Generate Terraform for RBAC resources."""
        # Collect all RBAC resource types
        serviceaccounts = resources_by_type.get("serviceaccounts", [])
        roles = resources_by_type.get("roles", [])
        rolebindings = resources_by_type.get("rolebindings", [])
        clusterroles = resources_by_type.get("clusterroles", [])
        clusterrolebindings = resources_by_type.get("clusterrolebindings", [])

        # Only generate if we have any RBAC resources
        if any([serviceaccounts, roles, rolebindings, clusterroles, clusterrolebindings]):
            self.render_and_write_terraform(
                "kubernetes/rbac.tf.j2",
                context={
                    "serviceaccounts": serviceaccounts,
                    "roles": roles,
                    "rolebindings": rolebindings,
                    "clusterroles": clusterroles,
                    "clusterrolebindings": clusterrolebindings,
                    "sa_dependency_refs": dep_refs.get("serviceaccounts", []),
                    "role_dependency_refs": dep_refs.get("roles", []),
                    "rolebinding_dependency_refs": dep_refs.get("rolebindings", []),
                    "clusterrole_dependency_refs": dep_refs.get("clusterroles", []),
                    "clusterrolebinding_dependency_refs": dep_refs.get("clusterrolebindings", []),
                },
                output_name="rbac.tf",
            )

    def _generate_deployments_terraform(
        self,
        deployments: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes deployments."""
        self.render_and_write_terraform(
            "kubernetes/deployments.tf.j2",
            context={"deployments": deployments, "dependency_refs": dependency_refs},
            output_name="deployments.tf",
        )

    def _generate_services_terraform(
        self,
        services: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes services."""
        self.render_and_write_terraform(
            "kubernetes/services.tf.j2",
            context={"services": services, "dependency_refs": dependency_refs},
            output_name="services.tf",
        )

    def _generate_ingresses_terraform(
        self,
        ingresses: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes ingresses."""
        self.render_and_write_terraform(
            "kubernetes/ingress.tf.j2",
            context={"ingresses": ingresses, "dependency_refs": dependency_refs},
            output_name="ingress.tf",
        )

    def _generate_jobs_terraform(
        self,
        jobs: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes jobs."""
        self.render_and_write_terraform(
            "kubernetes/jobs.tf.j2",
            context={"jobs": jobs, "dependency_refs": dependency_refs},
            output_name="jobs.tf",
        )

    def _generate_cronjobs_terraform(
        self,
        cronjobs: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Kubernetes cron jobs."""
        self.render_and_write_terraform(
            "kubernetes/cronjobs.tf.j2",
            context={"cronjobs": cronjobs, "dependency_refs": dependency_refs},
            output_name="cronjobs.tf",
        )

    def _generate_helm_releases_terraform(
        self,
        helm_releases: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for Helm releases."""
        self.render_and_write_terraform(
            "kubernetes/helm_releases.tf.j2",
            context={"helm_releases": helm_releases, "dependency_refs": dependency_refs},
            output_name="helm_releases.tf",
        )

    def _generate_manifests_terraform(
        self,
        manifests: list[ResourceConfig],
        dependency_refs: list[str],
    ) -> None:
        """Generate Terraform for custom Kubernetes manifests (CRDs, etc.).

        Args:
            manifests: List of manifest resources to generate.
            dependency_refs: Terraform resource references for automatic depends_on.
        """
        self.render_and_write_terraform(
            "kubernetes/manifests.tf.j2",
            context={"manifests": manifests, "dependency_refs": dependency_refs},
            output_name="manifests.tf",
        )

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Generate Ansible playbooks for Kubernetes post-configuration."""
        self.ensure_directories()

        # Generate main playbook
        content = self.render_template("kubernetes/playbook.yml.j2", {"resources": resources})
        self._write_ansible_file("playbook.yml", content)

        # Generate inventory (localhost for kubectl operations)
        content = self.render_template("kubernetes/inventory.yml.j2", {})
        self._write_ansible_file("inventory.yml", content)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return list(RESOURCE_TYPES)

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map InfraFoundry resource types to terraform resource types."""
        return {
            "deployments": ["kubernetes_deployment"],
            "services": ["kubernetes_service"],
            "namespaces": ["kubernetes_namespace"],
            "configmaps": ["kubernetes_config_map"],
            "secrets": ["kubernetes_secret"],
            "helm_releases": ["helm_release"],
            "cronjobs": ["kubernetes_cron_job_v1"],
            "jobs": ["kubernetes_job"],
            "ingresses": ["kubernetes_ingress_v1"],
            "persistentvolumeclaims": ["kubernetes_persistent_volume_claim"],
            "manifests": ["kubernetes_manifest"],
            "serviceaccounts": ["kubernetes_service_account"],
            "roles": ["kubernetes_role"],
            "rolebindings": ["kubernetes_role_binding"],
            "clusterroles": ["kubernetes_cluster_role"],
            "clusterrolebindings": ["kubernetes_cluster_role_binding"],
        }

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies for proper ordering."""
        return {
            # Core resources - namespace is base
            "namespaces": [],
            "configmaps": ["namespaces"],
            "secrets": ["namespaces"],
            "persistentvolumeclaims": ["namespaces"],
            # RBAC - service accounts first, then roles, then bindings
            "serviceaccounts": ["namespaces"],
            "roles": ["namespaces"],
            "rolebindings": ["namespaces", "roles", "serviceaccounts"],
            "clusterroles": [],
            "clusterrolebindings": ["clusterroles", "serviceaccounts"],
            # Workloads depend on config/secrets/RBAC
            "deployments": [
                "namespaces",
                "configmaps",
                "secrets",
                "serviceaccounts",
                "persistentvolumeclaims",
            ],
            "services": ["namespaces", "deployments"],
            "ingresses": ["namespaces", "services"],
            "jobs": [
                "namespaces",
                "configmaps",
                "secrets",
                "serviceaccounts",
            ],
            "cronjobs": [
                "namespaces",
                "configmaps",
                "secrets",
                "serviceaccounts",
            ],
            # Helm can create its own namespace
            "helm_releases": ["namespaces"],
            # Custom manifests depend on namespaces and potentially helm (for CRDs)
            "manifests": ["namespaces", "helm_releases"],
        }


def register_cli(provider_group: Any) -> None:
    """Attach the Kubernetes subcommands to the ``foundry provider kubernetes`` group.

    Args:
        provider_group: The Click group created for this provider.
    """
    # Imported here so that importing the provider does not pull in the CLI code.
    from .cli import kubernetes as kubernetes_cli_group

    for name, command in kubernetes_cli_group.commands.items():
        provider_group.add_command(command, name=name)


def register() -> Any:
    """Return provider metadata for plugin discovery (the ``infrafoundry.providers`` entry point).

    Returns:
        A ``ProviderMetadata`` describing the Kubernetes provider.
    """
    from infrafoundry.providers.plugin_type import ProviderMetadata

    return ProviderMetadata(
        name="kubernetes",
        version="0.1.0",
        description="Kubernetes provider",
        provider_class=KubernetesProvider,
        resource_types=list(RESOURCE_TYPES),
        cli_registration=register_cli,
    )
