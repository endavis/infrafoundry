"""Validation for the MikroTik provider: schema, settings, connectivity and references."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.secrets.resolver import sops_uri_path

from .client import RouterOSClient, RouterOSReader
from .components.update import check_update_resources
from .schema import SPECS, check_resources, desired_from_resources
from .settings import PROVIDER_NAME, MikroTikSettings, load_settings, upgrade_timeout_problem

MIN_MAJOR_VERSION = 7
_REQUIRED = ("api_url", "username", "password")
_REFERENCES: dict[str, tuple[str, ...]] = {
    "interface.bridge.port": ("interface", "bridge"),
    "interface.vlan": ("interface",),
    "interface.bridge.vlan": ("bridge",),
    "ip.address": ("interface",),
    "ip.dhcp-client": ("interface",),
}

ClientFactory = Callable[[MikroTikSettings], RouterOSReader]


class MikroTikValidator:
    """Validates MikroTik resources and the device connection for ``infra doctor``."""

    def __init__(
        self,
        env_config: EnvironmentConfig,
        report: ValidationReport,
        config_dir: Path | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        """Initialize the validator.

        Args:
            env_config: Environment configuration (holds the decrypted secrets).
            report: Report to add findings to.
            config_dir: Configuration directory, to load the connection settings.
            client_factory: Builds the REST client; replaced in tests.
        """
        self.env_config = env_config
        self.report = report
        self.config_dir = config_dir
        self._client_factory: ClientFactory = client_factory or RouterOSClient

    def validate_offline(self, resources: list[ResourceConfig]) -> None:
        """Check schema, settings presence and secret references; no network.

        Args:
            resources: Resources to validate; only MikroTik types are checked.
        """
        for finding in [*check_resources(resources), *check_update_resources(resources)]:
            self.report.add_check(
                check_name=f"mikrotik_schema_{finding.resource}",
                passed=False,
                message=finding.message,
                level=finding.level,
            )
        self._check_settings()

    def _check_settings(self) -> None:
        raw: dict[str, Any] = self.env_config.provider_settings.get(PROVIDER_NAME) or {}
        missing = [key for key in _REQUIRED if not raw.get(key)]
        if missing:
            self.report.add_check(
                "mikrotik_settings",
                False,
                "provider_settings.mikrotik is missing: " + ", ".join(missing),
            )
        timeout_problem = upgrade_timeout_problem(raw.get("upgrade_timeout"))
        if timeout_problem:
            self.report.add_check("mikrotik_upgrade_timeout", False, timeout_problem)
        flat = _flatten(self.env_config.secrets or {})
        for key, value in raw.items():
            secret_path = sops_uri_path(value) if isinstance(value, str) else None
            if secret_path is not None:
                path = secret_path.replace("/", ".")
                if path not in flat:
                    self.report.add_check(
                        f"mikrotik_secret_{key}",
                        False,
                        f"provider_settings.mikrotik.{key} references a secret that is not "
                        f"in the environment secrets ('{path}')",
                    )

    def validate_connectivity(self) -> None:
        """Check the device answers and runs RouterOS 7 or later; warn on plain http."""
        try:
            settings, client = self._connect()
            rows = client.get("system/resource")
        except InfraFoundryError as exc:
            self.report.add_check("mikrotik_connectivity", False, str(exc))
            return
        version = str(rows[0].get("version", "")) if rows else ""
        match = re.match(r"(\d+)\.", version)
        major = int(match.group(1)) if match else 0
        self.report.add_check(
            "mikrotik_version",
            major >= MIN_MAJOR_VERSION,
            f"RouterOS {version} reachable"
            if major >= MIN_MAJOR_VERSION
            else f"RouterOS {version or 'unknown version'}: the REST API needs RouterOS 7 or later",
        )
        if settings.scheme == "http":
            self.report.add_check(
                "mikrotik_http",
                False,
                "api_url uses http: basic-auth credentials travel in plaintext",
                level=ValidationLevel.WARNING,
            )

    def validate_references(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig] | None = None,
    ) -> None:
        """Check schema and settings, then that every referenced interface exists.

        An interface or bridge exists when the device holds it or a resource declares it.

        Args:
            resources: Resources to validate; only MikroTik types are checked.
            reference_resources: Every MikroTik resource in the environment; the
                interfaces and bridges they declare count as existing (#1568).
        """
        self.validate_offline(resources)
        selected = {(r.type, r.name) for r in resources}
        others = [r for r in reference_resources or [] if (r.type, r.name) not in selected]
        declared = {
            str(obj.fields.get("name"))
            for obj in _safe_desired([*others, *resources])
            if obj.type_name in ("interface.bridge", "interface.vlan")
        }
        try:
            _settings, client = self._connect()
            known = {str(r.get("name")) for r in client.get("interface")}
            live_addresses = [str(r.get("address", "")) for r in client.get("ip/address")]
        except InfraFoundryError as exc:
            self.report.add_check("mikrotik_references", False, str(exc))
            return
        self._check_route_gateways(resources, others, known | declared, live_addresses)
        for obj in _safe_desired(resources):
            for name in _REFERENCES.get(obj.type_name, ()):
                target = str(obj.fields.get(name, ""))
                if target and target not in known | declared:
                    self.report.add_check(
                        f"mikrotik_reference_{obj.resource_name}",
                        False,
                        f"{obj.type_name} '{obj.resource_name}' references '{target}', which "
                        "is neither on the device nor declared",
                    )

    def _check_route_gateways(
        self,
        resources: list[ResourceConfig],
        others: list[ResourceConfig],
        interfaces: set[str],
        live_addresses: list[str],
    ) -> None:
        """Check each ``ip.route`` gateway: an interface must exist, an IP should be on-link."""
        networks = [
            net
            for text in [
                *live_addresses,
                *(
                    str(o.fields.get("address", ""))
                    for o in _safe_desired([*others, *resources])
                    if o.type_name == "ip.address" and not o.absent
                ),
            ]
            if (net := _network_of(text)) is not None
        ]
        for obj in _safe_desired(resources):
            if obj.type_name != "ip.route" or obj.absent:
                continue
            gateway = str(obj.fields.get("gateway", ""))
            check = f"mikrotik_reference_{obj.resource_name}"
            try:
                ip = ipaddress.IPv4Address(gateway)
            except ValueError:
                if gateway not in interfaces:
                    self.report.add_check(
                        check,
                        False,
                        f"ip.route '{obj.resource_name}' gateway '{gateway}' is neither an "
                        "IPv4 address nor an interface on the device or declared",
                    )
                continue
            if not any(ip in net for net in networks):
                self.report.add_check(
                    check,
                    False,
                    f"ip.route '{obj.resource_name}' gateway {ip} is in no live or declared "
                    "ip.address network, so RouterOS may not resolve it",
                    level=ValidationLevel.WARNING,
                )

    def _connect(self) -> tuple[MikroTikSettings, RouterOSReader]:
        if self.config_dir is None:
            raise InfraFoundryError("mikrotik: no config directory to load settings from")
        settings = load_settings(self.config_dir, self.env_config.name)
        return settings, self._client_factory(settings)


def _network_of(text: str) -> ipaddress.IPv4Network | None:
    """Return the IPv4 network of an ``address/prefix`` text, or ``None``."""
    try:
        interface = ipaddress.ip_interface(text)
    except ValueError:
        return None
    return interface.network if isinstance(interface.network, ipaddress.IPv4Network) else None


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


def _safe_desired(resources: list[ResourceConfig]) -> list[Any]:
    """Declared objects, or none when the schema is broken (schema errors are reported)."""
    if check_resources(resources):
        return []
    return desired_from_resources([r for r in resources if r.type in SPECS])
