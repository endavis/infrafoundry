"""OpenMediaVault provider: installs Let's Encrypt certificates on a NAS (ADR-0040).

The provider is certificate-only. It declares no resource types, so plan, apply and doctor
never reach it; ``foundry certs`` finds it through the orchestrator and calls
``install_certificate`` and ``serves_certificate``. The NAS is reached through the web UI's
JSON-RPC endpoint with the credentials of ``provider_settings.omv``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

from infrafoundry.core.certs.install import CertificateTarget, fetch_served_der
from infrafoundry.core.certs.keys import der_sha256
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ProviderBase, ResourceConfig

from .components.certificate import OmvCertificateInstaller
from .settings import OmvSettings, load_settings


class OmvProvider(ProviderBase):
    """Certificate-only provider for an OpenMediaVault NAS."""

    def __init__(self, config_dir: Path, output_dir: Path) -> None:
        """Initialize the OpenMediaVault provider."""
        super().__init__("omv", config_dir, output_dir)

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
        """Validate a configuration (no resource types exist, so only the type is checked)."""
        return isinstance(config, dict)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types (none: the provider only installs certificates)."""
        return []

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map resource types to Terraform types (none)."""
        return {}

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Create the output directories; there is no Terraform content."""
        self.ensure_directories()

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Create the output directories; there is no Ansible content."""
        self.ensure_directories()


def register() -> Any:
    """Return provider metadata (no entry point: ``foundry certs`` finds it in the orchestrator).

    Returns:
        A ``ProviderMetadata`` describing the OpenMediaVault provider.
    """
    from infrafoundry.providers.plugin_type import ProviderMetadata

    return ProviderMetadata(
        name="omv",
        version="0.1.0",
        description="OpenMediaVault: Let's Encrypt certificate install over JSON-RPC",
        provider_class=OmvProvider,
        resource_types=[],
    )
