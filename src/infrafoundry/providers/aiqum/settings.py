"""Connection settings for the AIQUM provider, read from ``provider_settings.aiqum`` (ADR-0042).

.. code-block:: yaml

    provider_settings:
      aiqum:
        host: aiqum.example.com               # the Unified Manager address
        username: secret://sops/aiqum/username
        password: secret://sops/aiqum/password
        tls_fingerprint: "AB:CD:..."           # SHA-256 of AIQUM's certificate
        ca_bundle: certs/aiqum-ca.pem          # or validate the chain against a CA bundle
        verify_ssl: true                       # or against the system store
        timeout: 30                            # optional, seconds
        api_spec_dir: ~/.infrafoundry/netapp/apis   # optional, holds aiqum/all.json

One AIQUM per environment. ``username`` and ``password`` must be ``secret://`` references.
Exactly one way to trust AIQUM: ``tls_fingerprint``, ``ca_bundle``, ``verify_ssl: true``, or
the unsafe opt-out ``verify_ssl: false`` with no pin. Messages name keys, never values.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.connect_address import connect_address_for
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.tls_pin import normalize_fingerprint
from infrafoundry.providers._netapp.ontap import ConnectionParams
from infrafoundry.providers._netapp.settings import (
    COMMON_KEYS,
    DEFAULT_SPEC_DIR,
    DEFAULT_TIMEOUT,
    SPEC_FILE,
    resolve_path,
)
from infrafoundry.providers._netapp.settings import settings_problems as _shared_problems
from infrafoundry.secrets.environment import resolved_provider_settings

PROVIDER_NAME = "aiqum"
SPEC_API = "aiqum"


class AiqumSettingsError(InfraFoundryError):
    """The AIQUM provider settings are missing or invalid. Never carries a secret."""


@dataclass(frozen=True)
class AiqumSettings:
    """How to reach one AIQUM's REST API. Credentials are hidden from ``repr``."""

    host: str
    username: str = field(repr=False)
    password: str = field(repr=False)
    fingerprint: str | None = None
    ca_bundle: Path | None = None
    verify_ssl: bool | None = None
    timeout: int = DEFAULT_TIMEOUT
    api_spec_dir: Path = field(default_factory=lambda: Path(DEFAULT_SPEC_DIR).expanduser())
    configured_host: str | None = None
    """The configured ``host`` while ``--connect-address`` points ``host`` at the current
    address (#1920); ``None`` otherwise."""

    @property
    def unverified(self) -> bool:
        """True for the unsafe opt-out: no pin, no CA bundle and no chain validation."""
        return self.fingerprint is None and self.ca_bundle is None and self.verify_ssl is not True

    @property
    def spec_file(self) -> Path:
        """Where the OpenAPI spec of the AIQUM REST API is read from."""
        return self.api_spec_dir / SPEC_API / SPEC_FILE

    def _check_host_name(self) -> str | None:
        """The DNS name to check the certificate against while connecting by IP, if any."""
        name = self.configured_host
        if not name or self.fingerprint is not None:
            return None
        try:
            ipaddress.ip_address(name)
        except ValueError:
            return name
        return None

    def connection_params(self) -> ConnectionParams:
        """Return what the shared service layer needs to connect."""
        return ConnectionParams(
            host=self.host,
            username=self.username,
            password=self.password,
            fingerprint=self.fingerprint,
            ca_bundle=self.ca_bundle,
            verify_ssl=self.verify_ssl,
            timeout=self.timeout,
            spec_file=self.spec_file,
            check_host_name=self._check_host_name(),
        )


def spec_file_for(raw: dict[str, Any], config_dir: Path | None) -> Path:
    """Return the spec path a raw settings mapping points at (default ``~/.infrafoundry``)."""
    configured = raw.get("api_spec_dir")
    directory = resolve_path(str(configured) if configured else DEFAULT_SPEC_DIR, config_dir)
    return directory / SPEC_API / SPEC_FILE


def settings_problems(
    raw: dict[str, Any],
    *,
    require_secret_refs: bool = True,
    where: str = "provider_settings.aiqum",
) -> list[str]:
    """Return what is wrong with the raw ``provider_settings.aiqum`` mapping (empty when valid).

    Args:
        raw: The ``provider_settings.aiqum`` mapping.
        require_secret_refs: Require ``username`` and ``password`` to be ``secret://``
            references (False for a mapping whose secrets are already resolved).
        where: Prefix of every message.
    """
    return _shared_problems(
        raw,
        where=where,
        require_secret_refs=require_secret_refs,
        subject="server",
        known=COMMON_KEYS,
    )


def settings_from_mapping(
    resolved: dict[str, Any],
    *,
    config_dir: Path | None = None,
    where: str = "provider_settings.aiqum",
) -> AiqumSettings:
    """Build settings from an already secret-resolved mapping.

    Args:
        resolved: The ``provider_settings.aiqum`` mapping with secrets resolved.
        config_dir: Anchor of relative ``ca_bundle`` and ``api_spec_dir`` paths.
        where: Prefix of every error message.

    Raises:
        AiqumSettingsError: On a missing key or an invalid value. Names keys, never values.
    """
    problems = settings_problems(resolved, require_secret_refs=False, where=where)
    if problems:
        raise AiqumSettingsError("; ".join(problems))
    bundle = resolved.get("ca_bundle")
    return AiqumSettings(
        host=str(resolved["host"]).strip(),
        username=str(resolved["username"]),
        password=str(resolved["password"]),
        fingerprint=normalize_fingerprint(resolved.get("tls_fingerprint")),
        ca_bundle=resolve_path(str(bundle), config_dir) if bundle else None,
        verify_ssl=resolved.get("verify_ssl"),
        timeout=int(resolved.get("timeout", DEFAULT_TIMEOUT)),
        api_spec_dir=resolve_path(
            str(resolved.get("api_spec_dir") or DEFAULT_SPEC_DIR), config_dir
        ),
    )


def load_settings(config_dir: Path, env_name: str) -> AiqumSettings:
    """Load and secret-resolve ``provider_settings.aiqum`` for an environment.

    Args:
        config_dir: Configuration directory.
        env_name: Environment name.

    Returns:
        The settings. ``host`` is the ``--connect-address`` override when one is set for
        ``aiqum`` (#1914), otherwise the configured host.

    Raises:
        AiqumSettingsError: If the settings are absent or invalid.
        SecretResolutionError: If a ``secret://`` reference cannot be resolved.
    """
    env_config = ConfigManager(config_dir).load_environment(env_name)
    raw = env_config.provider_settings.get(PROVIDER_NAME) if env_config else None
    if not raw or env_config is None:
        raise AiqumSettingsError(f"No provider_settings.aiqum found for environment '{env_name}'")
    problems = settings_problems(raw)
    if problems:
        raise AiqumSettingsError("; ".join(problems))
    resolved = resolved_provider_settings(env_config, PROVIDER_NAME) or {}
    settings = settings_from_mapping(resolved, config_dir=config_dir)
    override = connect_address_for(PROVIDER_NAME)
    if not override:
        return settings
    return replace(settings, host=override, configured_host=settings.host)
