"""Validation for the AIQUM provider: schema, settings, spec and connectivity."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers._netapp.aiqum import AiqumService
from infrafoundry.providers._netapp.ontap import spec_hint
from infrafoundry.secrets.resolver import sops_uri_path

from .components.manager import default_service_factory
from .schema import check_resources
from .settings import PROVIDER_NAME, AiqumSettings, load_settings, settings_problems, spec_file_for

ServiceFactory = Callable[[AiqumSettings], AiqumService]


class AiqumValidator:
    """Validates AIQUM resources and the AIQUM connection for ``infra doctor``."""

    def __init__(
        self,
        env_config: EnvironmentConfig,
        report: ValidationReport,
        config_dir: Path | None = None,
        service_factory: ServiceFactory | None = None,
    ) -> None:
        """Initialize the validator.

        Args:
            env_config: Environment configuration (holds the decrypted secrets).
            report: Report to add findings to.
            config_dir: Configuration directory, to load the connection settings.
            service_factory: Builds the AIQUM service; replaced in tests.
        """
        self.env_config = env_config
        self.report = report
        self.config_dir = config_dir
        self._factory: ServiceFactory = service_factory or default_service_factory

    def validate_offline(self, resources: list[ResourceConfig]) -> None:
        """Check schema, settings, secret references and the spec file; no network.

        Args:
            resources: Resources to validate; only AIQUM types are checked.
        """
        for finding in check_resources(resources):
            self.report.add_check(
                check_name=f"aiqum_schema_{finding.resource}",
                passed=False,
                message=finding.message,
                level=finding.level,
            )
        self._check_settings()

    def _check_settings(self) -> None:
        raw: dict[str, Any] = self.env_config.provider_settings.get(PROVIDER_NAME) or {}
        for problem in settings_problems(raw):
            self.report.add_check("aiqum_settings", False, problem)
        flat = _flatten(self.env_config.secrets or {})
        for key, value in raw.items():
            secret_path = sops_uri_path(value) if isinstance(value, str) else None
            if secret_path is not None:
                path = secret_path.replace("/", ".")
                if path not in flat:
                    self.report.add_check(
                        f"aiqum_secret_{key}",
                        False,
                        f"provider_settings.aiqum.{key} references a secret that is not "
                        f"in the environment secrets ('{path}')",
                    )
        if raw:
            spec = spec_file_for(raw, self.config_dir)
            if not spec.is_file():
                self.report.add_check("aiqum_spec", False, _spec_message(spec))

    def validate_connectivity(self) -> None:
        """Check AIQUM answers over REST and lists its cluster data sources."""
        try:
            if self.config_dir is None:
                raise InfraFoundryError("aiqum: no config directory to load settings from")
            settings = load_settings(self.config_dir, self.env_config.name)
            sources = self._factory(settings).list_cluster_sources()
        except InfraFoundryError as exc:
            self.report.add_check("aiqum_connectivity", False, str(exc))
            return
        self.report.add_check(
            "aiqum_reachable", True, f"AIQUM reachable ({len(sources)} cluster data source(s))"
        )


def _spec_message(spec: Path) -> str:
    """Name the missing spec and, when pynetappfoundry is installed, where to get it."""
    try:
        return spec_hint(spec, "aiqum")
    except ImportError:
        return (
            f"the AIQUM OpenAPI spec is missing at {spec}, and pynetappfoundry is not "
            "installed: pip install 'infrafoundry[netapp]'"
        )


def _flatten(tree: dict[str, Any], prefix: str = "") -> set[str]:
    """Return the dotted leaf paths of a nested secrets tree."""
    paths: set[str] = set()
    for key, value in tree.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            paths |= _flatten(value, path + ".")
        elif value is not None:
            paths.add(path)
    return paths
