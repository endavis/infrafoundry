"""Connection settings for the ONTAP provider, read from ``provider_settings.ontap`` (ADR-0042).

.. code-block:: yaml

    provider_settings:
      ontap:
        host: cluster1.example.com            # the cluster management LIF
        username: secret://sops/ontap/username
        password: secret://sops/ontap/password
        tls_fingerprint: "AB:CD:..."           # SHA-256 of the cluster's certificate
        ca_bundle: certs/ca.pem                # or validate the chain against a CA bundle
        verify_ssl: true                       # or against the system store
        timeout: 30                            # optional, seconds
        api_spec_dir: ~/.infrafoundry/netapp/apis   # optional, holds ontap/all.json

One cluster per environment. ``username`` and ``password`` must be ``secret://`` references.
Under ``--connect-address ontap=<ip>`` (#1915) ``host`` is replaced by the address and the
configured one is kept in ``configured_host``.
Exactly one way to trust the cluster: ``tls_fingerprint``, ``ca_bundle``, ``verify_ssl: true``,
or the unsafe opt-out ``verify_ssl: false`` with no pin. Messages name keys, never values.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from infrafoundry.core.certs.target_lookup import installed_server_name
from infrafoundry.core.config import ConfigManager
from infrafoundry.core.connect_address import connect_address_for
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.tls_pin import normalize_fingerprint
from infrafoundry.providers._netapp.ontap import ConnectionParams
from infrafoundry.providers._netapp.settings import (
    DEFAULT_SPEC_DIR,
    DEFAULT_TIMEOUT,
    REQUIRED_KEYS,
    SPEC_FILE,
)
from infrafoundry.providers._netapp.settings import resolve_path as _resolve_path
from infrafoundry.providers._netapp.settings import settings_problems as _shared_problems
from infrafoundry.secrets.environment import resolved_provider_settings

PROVIDER_NAME = "ontap"
SPEC_API = "ontap"
_REQUIRED = REQUIRED_KEYS
_KNOWN = (
    *_REQUIRED,
    "tls_fingerprint",
    "ca_bundle",
    "verify_ssl",
    "timeout",
    "api_spec_dir",
)


class OntapSettingsError(InfraFoundryError):
    """The ONTAP provider settings are missing or invalid. Never carries a secret."""


@dataclass(frozen=True)
class OntapSettings:
    """How to reach one ONTAP cluster's REST API. Credentials are hidden from ``repr``."""

    host: str
    username: str = field(repr=False)
    password: str = field(repr=False)
    fingerprint: str | None = None
    ca_bundle: Path | None = None
    verify_ssl: bool | None = None
    timeout: int = DEFAULT_TIMEOUT
    api_spec_dir: Path = field(default_factory=lambda: Path(DEFAULT_SPEC_DIR).expanduser())
    tls_server_name: str | None = None
    """Host name to validate the cluster's certificate against.

    Set by ``load_settings`` only once the cluster holds an installed Let's Encrypt production
    certificate (#1684); the client then checks the CA chain and this name, whatever the pin,
    ``ca_bundle`` and ``verify_ssl`` say. ``None`` keeps those settings in charge.
    """
    configured_host: str | None = None
    """The configured ``host`` while ``--connect-address`` points ``host`` at the current
    address (#1915); ``None`` otherwise."""

    @property
    def target_host(self) -> str:
        """The host the cluster answers at once the run is done: the configured one."""
        return self.configured_host or self.host

    @property
    def unverified(self) -> bool:
        """True for the unsafe opt-out: no pin, no CA bundle and no chain validation."""
        return (
            self.fingerprint is None
            and self.ca_bundle is None
            and self.verify_ssl is not True
            and self.tls_server_name is None
        )

    @property
    def spec_file(self) -> Path:
        """Where the OpenAPI spec of the ONTAP REST API is read from."""
        return self.api_spec_dir / SPEC_API / SPEC_FILE

    def _check_host_name(self) -> str | None:
        """The DNS name to check the certificate against while connecting by IP, if any."""
        name = self.configured_host
        if not name or self.tls_server_name is not None or self.fingerprint is not None:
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
            tls_server_name=self.tls_server_name,
            check_host_name=self._check_host_name(),
        )


def spec_file_for(raw: dict[str, Any], config_dir: Path | None) -> Path:
    """Return the spec path a raw settings mapping points at (default ``~/.infrafoundry``)."""
    configured = raw.get("api_spec_dir")
    directory = _resolve_path(
        str(configured) if configured else DEFAULT_SPEC_DIR,
        config_dir,
    )
    return directory / SPEC_API / SPEC_FILE


def settings_problems(
    raw: dict[str, Any],
    *,
    require_secret_refs: bool = True,
    where: str = "provider_settings.ontap",
) -> list[str]:
    """Return what is wrong with the raw ``provider_settings.ontap`` mapping (empty when valid).

    The check is offline and looks at the unresolved mapping. Messages name keys only.

    Args:
        raw: The ``provider_settings.ontap`` mapping.
        require_secret_refs: Require ``username`` and ``password`` to be ``secret://``
            references (False for a mapping whose secrets are already resolved).
        where: Prefix of every message.
    """
    return _shared_problems(raw, where=where, require_secret_refs=require_secret_refs, known=_KNOWN)


def settings_from_mapping(
    resolved: dict[str, Any],
    *,
    config_dir: Path | None = None,
    where: str = "provider_settings.ontap",
) -> OntapSettings:
    """Build settings from an already secret-resolved mapping.

    Args:
        resolved: The ``provider_settings.ontap`` mapping with secrets resolved.
        config_dir: Anchor of relative ``ca_bundle`` and ``api_spec_dir`` paths.
        where: Prefix of every error message.

    Raises:
        OntapSettingsError: On a missing key or an invalid value. Names keys, never values.
    """
    problems = settings_problems(resolved, require_secret_refs=False, where=where)
    if problems:
        raise OntapSettingsError("; ".join(problems))
    bundle = resolved.get("ca_bundle")
    return OntapSettings(
        host=str(resolved["host"]).strip(),
        username=str(resolved["username"]),
        password=str(resolved["password"]),
        fingerprint=normalize_fingerprint(resolved.get("tls_fingerprint")),
        ca_bundle=_resolve_path(str(bundle), config_dir) if bundle else None,
        verify_ssl=resolved.get("verify_ssl"),
        timeout=int(resolved.get("timeout", DEFAULT_TIMEOUT)),
        api_spec_dir=_resolve_path(
            str(resolved.get("api_spec_dir") or DEFAULT_SPEC_DIR), config_dir
        ),
    )


def load_settings(config_dir: Path, env_name: str) -> OntapSettings:
    """Load and secret-resolve ``provider_settings.ontap`` for an environment.

    Args:
        config_dir: Configuration directory.
        env_name: Environment name.

    Raises:
        OntapSettingsError: If the settings are absent or invalid.
        SecretResolutionError: If a ``secret://`` reference cannot be resolved.
    """
    env_config = ConfigManager(config_dir).load_environment(env_name)
    raw = env_config.provider_settings.get(PROVIDER_NAME) if env_config else None
    if not raw or env_config is None:
        raise OntapSettingsError(f"No provider_settings.ontap found for environment '{env_name}'")
    problems = settings_problems(raw)
    if problems:
        raise OntapSettingsError("; ".join(problems))
    resolved = resolved_provider_settings(env_config, PROVIDER_NAME) or {}
    settings = settings_from_mapping(resolved, config_dir=config_dir)
    override = connect_address_for(PROVIDER_NAME)
    if override:
        settings = replace(settings, host=override, configured_host=settings.host)
    try:
        resources = ConfigManager(config_dir).get_all_resources_all_providers(env_name)
    except InfraFoundryError:
        return settings  # resource errors surface where resources are loaded; keep the pin
    server_name = installed_server_name(resources, PROVIDER_NAME, kind="cluster")
    return replace(settings, tls_server_name=server_name) if server_name else settings
