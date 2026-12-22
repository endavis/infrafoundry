"""AIQUM provider: manages Active IQ Unified Manager cluster data sources over its REST API.

InfraFoundry reads the data sources through pynetappfoundry (the optional
``infrafoundry[netapp]`` extra), diffs the declared ``admin.datasources.cluster`` resources
against them and adds or deletes data sources, stopping at the first error. Terraform has
nothing to do here; ``AiqumRestRunner`` plans, applies and destroys (ADR-0042). A create whose
cluster does not answer yet is deferred and retried by the executor after package
``on_create`` (#1378).

Importing this package never imports pynetappfoundry: the provider always registers and a
core-only install fails clearly at plan time.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, override

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_mixins import (
    ResourceGrouperMixin,
    TemplateRendererMixin,
    TerraformGeneratorMixin,
)
from infrafoundry.core.validation import ValidationReport

from .components.manager import AiqumApplyResult, AiqumManager, AiqumPlan
from .schema import SLUG, TYPE_NAME
from .validator import AiqumValidator


class AiqumProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
):
    """Provider for NetApp Active IQ Unified Manager, managed over the REST API."""

    renders_terraform_backend = False

    def __init__(self, config_dir: Path, output_dir: Path) -> None:
        """Initialize the AIQUM provider."""
        super().__init__("aiqum", config_dir, output_dir)
        self._setup_template_environment()

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate an AIQUM resource configuration (the schema checks do the work)."""
        return isinstance(config, dict)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return [TYPE_NAME]

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies."""
        return {TYPE_NAME: []}

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map each type to the pseudo prefix of the runner's outcome addresses."""
        return {TYPE_NAME: [f"aiqum_{SLUG}"]}

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Check AIQUM answers over REST."""
        AiqumValidator(env_config, report, self.config_dir).validate_connectivity()

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run schema and settings checks."""
        AiqumValidator(env_config, report, self.config_dir).validate_offline(resources)

    def validate_references_in_context(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate *resources*; data sources reference nothing, so the context is unused."""
        AiqumValidator(env_config, report, self.config_dir).validate_offline(resources)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run schema, settings and spec checks without touching the network."""
        AiqumValidator(env_config, report, self.config_dir).validate_offline(resources)

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Write an empty ``terraform {}`` block; the REST runner does the work."""
        self.prepare_terraform_generation(resources)
        self.render_and_write_terraform("aiqum/main.tf.j2", output_name="main.tf")

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Create the output directories; there is no Ansible content."""
        self.ensure_directories()

    def generate_aiqum_rest(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``AiqumRestRunner``; the runner reads AIQUM itself."""

    def rest_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> AiqumPlan:
        """Plan the changes for AIQUM; called by ``AiqumRestRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            add_only: Suppress deletes.
            managed_resources: Managed rows by type (ADR-0018).
            target_resources: Restrict to these resource names.
        """
        return AiqumManager(self.config_dir).plan(
            env_name,
            resources,
            add_only=add_only,
            managed_resources=managed_resources,
            target_resources=target_resources,
        )

    def rest_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
        retry_deferred: bool = False,
        progress: Callable[[str], None] | None = None,
    ) -> AiqumApplyResult:
        """Plan against AIQUM, then apply the plan; called by ``AiqumRestRunner``.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            add_only: Suppress deletes.
            managed_resources: Managed rows by type (ADR-0018).
            target_resources: Restrict to these resource names.
            retry_deferred: The executor's second pass over creates whose cluster did not
                answer in the first pass; waits for the cluster for a bounded time and
                retries a create AIQUM answers with HTTP 5xx.
            progress: Receives a line per wait of that retry; defaults to the log.
        """
        manager = AiqumManager(self.config_dir, progress=progress)
        plan = manager.plan(
            env_name,
            resources,
            add_only=add_only,
            managed_resources=managed_resources,
            target_resources=target_resources,
        )
        return manager.apply(env_name, plan, retry_deferred=retry_deferred)

    def rest_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        allow_leftover: bool = False,
    ) -> AiqumApplyResult:
        """Delete the declared data sources that exist and wait for AIQUM to finish.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            target_resources: Restrict to these resource names.
            allow_leftover: Leave a data source AIQUM cannot finish deleting and go on.
        """
        return AiqumManager(self.config_dir).destroy(
            env_name,
            resources,
            target_resources=target_resources,
            allow_leftover=allow_leftover,
        )

    def rest_resource_ids(self, env_name: str, resources: list[ResourceConfig]) -> dict[str, str]:
        """Return ``{resource_name: key}`` for the declared data sources that exist live.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
        """
        return AiqumManager(self.config_dir).resource_ids(env_name, resources)

    @staticmethod
    def deletable_types() -> set[str]:
        """Return the resource types the provider can delete."""
        return {TYPE_NAME}


def register() -> Any:
    """Return provider metadata for plugin discovery (the ``infrafoundry.providers`` entry point).

    Returns:
        A ``ProviderMetadata`` describing the AIQUM provider.
    """
    from infrafoundry.providers.plugin_type import ProviderMetadata

    return ProviderMetadata(
        name="aiqum",
        version="0.1.0",
        description="NetApp Active IQ Unified Manager provider",
        provider_class=AiqumProvider,
        resource_types=[TYPE_NAME],
    )
