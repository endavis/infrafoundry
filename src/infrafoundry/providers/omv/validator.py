"""Validation for the OpenMediaVault provider: resources, settings and connectivity."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport

from .client import OmvClient, OmvRpc
from .schema import check_resources
from .settings import PROVIDER_NAME, OmvSettings, load_settings, settings_problems


class OmvValidator:
    """Validates OpenMediaVault resources and the NAS connection."""

    def __init__(
        self,
        env_config: EnvironmentConfig,
        report: ValidationReport,
        config_dir: Path | None = None,
        client_factory: Callable[[OmvSettings], OmvRpc] = OmvClient,
    ) -> None:
        """Initialize the validator.

        Args:
            env_config: Environment configuration.
            report: Report to add findings to.
            config_dir: Configuration directory, to load the connection settings.
            client_factory: Builds the client; replaced in tests.
        """
        self.env_config = env_config
        self.report = report
        self.config_dir = config_dir
        self._client_factory = client_factory

    def validate_offline(self, resources: list[ResourceConfig]) -> None:
        """Check resources and settings; no network.

        Args:
            resources: Resources to validate.
        """
        for finding in check_resources(resources):
            self.report.add_check(
                check_name=f"omv_schema_{finding.resource}",
                passed=False,
                message=finding.message,
                level=finding.level,
            )
        raw: dict[str, Any] = self.env_config.provider_settings.get(PROVIDER_NAME) or {}
        for index, problem in enumerate(settings_problems(raw)):
            self.report.add_check(f"omv_settings_{index}", False, problem)

    def validate_references(self, resources: list[ResourceConfig]) -> None:
        """Offline checks only: shared folders are looked up at plan time."""
        self.validate_offline(resources)

    def validate_connectivity(self) -> None:
        """Check a login works; warn when the NFS service is disabled."""
        try:
            if self.config_dir is None:
                raise InfraFoundryError("omv: no config directory to load settings from")
            client = self._client_factory(load_settings(self.config_dir, self.env_config.name))
            client.login()
            try:
                nfs = client.call("NFS", "getSettings")
            finally:
                client.logout()
        except InfraFoundryError as exc:
            self.report.add_check("omv_connectivity", False, str(exc))
            return
        self.report.add_check("omv_connectivity", True, "OpenMediaVault reachable")
        if not (isinstance(nfs, dict) and nfs.get("enable")):
            self.report.add_check(
                "omv_nfs_enabled",
                False,
                "the NFS service is disabled on the NAS: no entry is exported",
                level=ValidationLevel.WARNING,
            )
