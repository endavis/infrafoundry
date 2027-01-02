"""OpenMediaVault provider: NFS access entries and Let's Encrypt certificates on a NAS.

``nfs_share`` resources are diffed against the NAS and written by ``OmvRpcRunner`` through
:class:`NfsShareManager` (ADR-0064); Terraform has nothing to do here. ``foundry certs`` finds
the provider through the orchestrator and calls ``install_certificate`` and
``serves_certificate`` (ADR-0040). The NAS is reached through the web UI's JSON-RPC endpoint
with the credentials of ``provider_settings.omv``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, override

from infrafoundry.core.certs.install import CertificateTarget, fetch_served_der
from infrafoundry.core.certs.keys import der_sha256
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_mixins import (
    ResourceGrouperMixin,
    TemplateRendererMixin,
    TerraformGeneratorMixin,
)
from infrafoundry.core.validation import ValidationReport

from .components.certificate import OmvCertificateInstaller
from .components.nfs_share import NfsApplyResult, NfsPlan, NfsShareManager
from .schema import SLUG, TYPE_NAME
from .settings import OmvSettings, load_settings
from .validator import OmvValidator


class OmvProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
):
    """Provider for an OpenMediaVault NAS."""

    renders_terraform_backend = False

    def __init__(self, config_dir: Path, output_dir: Path) -> None:
        """Initialize the OpenMediaVault provider."""
        super().__init__("omv", config_dir, output_dir)
        self._setup_template_environment()

    def _settings(self, target: CertificateTarget) -> OmvSettings:
        if not target.env:
            raise CertificateInstallError("the install target carries no environment name")
        try:
            return load_settings(self.config_dir, target.env)
        except InfraFoundryError as exc:
            raise CertificateInstallError(f"omv settings are unusable: {exc}") from None

    def install_certificate(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        """Install an ACME certificate on the NAS over JSON-RPC and verify it (#1729).

        Args:
            target: The resolved install target; ``env`` names the environment whose
                ``provider_settings.omv`` reach the NAS.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never logged.

        Raises:
            CertificateInstallError: If the install fails or the settings are unusable. The
                message holds no key material.
        """
        settings = self._settings(target)
        OmvCertificateInstaller(settings).install(target, cert_pem, chain_pem, key_pem)

    def serves_certificate(self, target: CertificateTarget, expected_sha256: str) -> bool:
        """Return whether the NAS serves the certificate with this SHA-256 (#1729).

        Reads only: one TLS handshake, no login.

        Args:
            target: The resolved install target (``env`` is set).
            expected_sha256: SHA-256 of the installed leaf certificate's DER.

        Raises:
            CertificateInstallError: If the NAS's settings are unusable.
            OSError: If the NAS cannot be reached.
        """
        settings = self._settings(target)
        server_name = target.verify_server_name
        if not server_name:
            return True
        port = target.verify_port or settings.https_port
        return der_sha256(fetch_served_der(settings.host, port, server_name)) == expected_sha256

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate a resource configuration (the schema checks do the work)."""
        return isinstance(config, dict)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return [TYPE_NAME]

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies (none)."""
        return {TYPE_NAME: []}

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map each type to the pseudo prefix of the runner's outcome addresses."""
        return {TYPE_NAME: [SLUG]}

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Check a login works and NFS is enabled."""
        OmvValidator(env_config, report, self.config_dir).validate_connectivity()

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run resource and settings checks."""
        OmvValidator(env_config, report, self.config_dir).validate_references(resources)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run resource and settings checks without touching the network."""
        OmvValidator(env_config, report, self.config_dir).validate_offline(resources)

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Write an empty ``terraform {}`` block; the RPC runner does the work."""
        self.prepare_terraform_generation(resources)
        self.render_and_write_terraform("omv/main.tf.j2", output_name="main.tf")

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Create the output directories; there is no Ansible content."""
        self.ensure_directories()

    def generate_omv_rpc(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``OmvRpcRunner``; the runner reads the NAS itself."""

    def rpc_plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> NfsPlan:
        """Plan the NFS access changes; see ``NfsShareManager.plan``."""
        return NfsShareManager(self.config_dir).plan(
            env_name,
            resources,
            add_only=add_only,
            managed_resources=managed_resources,
            target_resources=target_resources,
        )

    def rpc_apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> NfsApplyResult:
        """Apply the NFS access changes; see ``NfsShareManager.apply``."""
        return NfsShareManager(self.config_dir).apply(
            env_name,
            resources,
            add_only=add_only,
            managed_resources=managed_resources,
            target_resources=target_resources,
        )

    def rpc_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> NfsApplyResult:
        """Delete the declared entries; see ``NfsShareManager.destroy``."""
        return NfsShareManager(self.config_dir).destroy(
            env_name, resources, target_resources=target_resources
        )

    def rpc_resource_ids(self, env_name: str, resources: list[ResourceConfig]) -> dict[str, str]:
        """Return ``{resource_name: uuid}`` for the declared entries that exist."""
        return NfsShareManager(self.config_dir).resource_ids(env_name, resources)

    @staticmethod
    def deletable_types() -> set[str]:
        """Return the resource types the provider can delete."""
        return {TYPE_NAME}


def register() -> Any:
    """Return provider metadata (no entry point: there are no ``foundry provider`` commands).

    Returns:
        A ``ProviderMetadata`` describing the OpenMediaVault provider.
    """
    from infrafoundry.providers.plugin_type import ProviderMetadata

    return ProviderMetadata(
        name="omv",
        version="0.1.0",
        description="OpenMediaVault: NFS access and Let's Encrypt certificates over JSON-RPC",
        provider_class=OmvProvider,
        resource_types=[TYPE_NAME],
    )
