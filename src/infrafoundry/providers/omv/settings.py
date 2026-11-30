"""Connection settings for the OpenMediaVault provider, read from ``provider_settings.omv``.

.. code-block:: yaml

    provider_settings:
      omv:
        api_url: http://192.0.2.10               # the NAS web UI; http needs allow_http: true
        username: secret://env_secrets/omv/username   # a member of openmediavault-admin
        password: secret://env_secrets/omv/password
        allow_http: true                         # first install only, then use https://
        verify_ssl: true                         # optional
        timeout: 10                              # optional, seconds per RPC call
        apply_timeout: 180                       # optional, seconds for Config.applyChanges
        https_port: 443                          # optional, the web UI's TLS port

One NAS per environment. ``username`` and ``password`` must be ``secret://`` references.
Messages name keys, never values.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from infrafoundry.core.certs.target_lookup import installed_server_name
from infrafoundry.core.config import ConfigManager
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.secrets.environment import resolved_provider_settings
from infrafoundry.secrets.resolver import is_secret_uri

PROVIDER_NAME = "omv"
DEFAULT_TIMEOUT = 10
MIN_TIMEOUT = 1
MAX_TIMEOUT = 300
DEFAULT_APPLY_TIMEOUT = 180
MIN_APPLY_TIMEOUT = 30
MAX_APPLY_TIMEOUT = 1800
DEFAULT_HTTPS_PORT = 443
_REQUIRED = ("api_url", "username", "password")
_KNOWN = (
    *_REQUIRED,
    "verify_ssl",
    "timeout",
    "apply_timeout",
    "https_port",
    "allow_http",
)


class OmvSettingsError(InfraFoundryError):
    """The OpenMediaVault provider settings are missing or invalid. Never carries a secret."""


@dataclass(frozen=True)
class OmvSettings:
    """How to reach one OpenMediaVault web UI over JSON-RPC. The password is hidden."""

    api_url: str
    username: str = field(repr=False)
    password: str = field(repr=False)
    verify_ssl: bool = True
    timeout: int = DEFAULT_TIMEOUT
    apply_timeout: int = DEFAULT_APPLY_TIMEOUT
    https_port: int = DEFAULT_HTTPS_PORT
    tls_server_name: str | None = None
    """Host name to validate the NAS's certificate against.

    Set by ``load_settings`` only once the NAS holds an installed Let's Encrypt production
    certificate (#1729); the client then uses https with the CA chain and this name checked,
    whatever ``api_url`` and ``verify_ssl`` say. ``None`` keeps those settings in charge.
    """

    @property
    def scheme(self) -> str:
        """URL scheme of ``api_url`` (``http`` or ``https``)."""
        return urlparse(self.api_url).scheme or "https"

    @property
    def host(self) -> str:
        """Host part of ``api_url`` (an IP literal or a host name)."""
        return management_host(self.api_url)

    @property
    def base_url(self) -> str:
        """URL requests go to: ``api_url``, or https on ``https_port`` once validated."""
        if self.tls_server_name is None:
            return self.api_url.rstrip("/")
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"https://{host}:{self.https_port}"


def management_host(api_url: str) -> str:
    """Return the host part of ``api_url``.

    Args:
        api_url: The NAS's web UI base URL.

    Raises:
        OmvSettingsError: If the URL has no host.
    """
    host = urlparse(api_url).hostname
    if not host:
        raise OmvSettingsError("provider_settings.omv.api_url has no host")
    return host


def _int_problem(raw: dict[str, Any], key: str, low: int, high: int, where: str) -> str | None:
    if key not in raw:
        return None
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, int):
        return f"{where}.{key} must be an integer number of seconds"
    if not low <= value <= high:
        return f"{where}.{key} must be within {low}-{high} seconds"
    return None


def settings_problems(
    raw: dict[str, Any],
    *,
    require_secret_refs: bool = True,
    where: str = "provider_settings.omv",
) -> list[str]:
    """Return what is wrong with the raw ``provider_settings.omv`` mapping (empty when valid).

    The check is offline. Messages name keys only, never values.

    Args:
        raw: The ``provider_settings.omv`` mapping.
        require_secret_refs: Require ``username`` and ``password`` to be ``secret://``
            references (False for a mapping whose secrets are already resolved).
        where: Prefix of every message.
    """
    problems: list[str] = []
    missing = [key for key in _REQUIRED if not raw.get(key)]
    if missing:
        problems.append(f"{where} is missing: " + ", ".join(missing))
    unknown = sorted(str(k) for k in set(raw) - set(_KNOWN))
    if unknown:
        problems.append(f"{where} has unknown key(s): " + ", ".join(unknown))
    for key in ("username", "password"):
        value = raw.get(key)
        if require_secret_refs and value and not (isinstance(value, str) and is_secret_uri(value)):
            problems.append(f"{where}.{key} must be a secret:// reference")
    problems.extend(_url_problems(raw, where))
    for key in ("verify_ssl", "allow_http"):
        if key in raw and not isinstance(raw[key], bool):
            problems.append(f"{where}.{key} must be true or false")
    for key, low, high in (
        ("timeout", MIN_TIMEOUT, MAX_TIMEOUT),
        ("apply_timeout", MIN_APPLY_TIMEOUT, MAX_APPLY_TIMEOUT),
    ):
        problem = _int_problem(raw, key, low, high, where)
        if problem:
            problems.append(problem)
    port = raw.get("https_port")
    if "https_port" in raw and (
        isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535
    ):
        problems.append(f"{where}.https_port must be a port number")
    return problems


def _url_problems(raw: dict[str, Any], where: str) -> list[str]:
    url = raw.get("api_url")
    if not url:
        return []
    if not isinstance(url, str):
        return [f"{where}.api_url must be a URL"]
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        parsed.port  # noqa: B018  # raises ValueError for a bad port
    except ValueError:
        return [f"{where}.api_url is not a valid URL"]
    if parsed.scheme not in ("http", "https") or not hostname:
        return [f"{where}.api_url must be an http:// or https:// URL with a host"]
    if parsed.scheme == "http" and raw.get("allow_http") is not True:
        return [
            f"{where}.api_url is http: the login and the private key would travel in "
            "plaintext. Set allow_http: true for the first install on a trusted network "
            "segment, then switch api_url to https://"
        ]
    return []


def settings_from_mapping(
    resolved: dict[str, Any], *, where: str = "provider_settings.omv"
) -> OmvSettings:
    """Build settings from an already secret-resolved mapping.

    Args:
        resolved: The ``provider_settings.omv`` mapping with secrets resolved.
        where: Prefix of every error message.

    Raises:
        OmvSettingsError: On a missing key or an invalid value. Names keys, never values.
    """
    problems = settings_problems(resolved, require_secret_refs=False, where=where)
    if problems:
        raise OmvSettingsError("; ".join(problems))
    api_url = str(resolved["api_url"]).rstrip("/")
    parsed = urlparse(api_url)
    default_port = (parsed.port or DEFAULT_HTTPS_PORT) if parsed.scheme == "https" else None
    return OmvSettings(
        api_url=api_url,
        username=str(resolved["username"]),
        password=str(resolved["password"]),
        verify_ssl=resolved.get("verify_ssl", True) is not False,
        timeout=int(resolved.get("timeout", DEFAULT_TIMEOUT)),
        apply_timeout=int(resolved.get("apply_timeout", DEFAULT_APPLY_TIMEOUT)),
        https_port=int(resolved.get("https_port") or default_port or DEFAULT_HTTPS_PORT),
    )


def load_settings(config_dir: Path, env_name: str) -> OmvSettings:
    """Load and secret-resolve ``provider_settings.omv`` for an environment.

    Args:
        config_dir: Configuration directory.
        env_name: Environment name.

    Raises:
        OmvSettingsError: If the settings are absent or invalid.
        SecretResolutionError: If a ``secret://`` reference cannot be resolved.
    """
    env_config = ConfigManager(config_dir).load_environment(env_name)
    raw = env_config.provider_settings.get(PROVIDER_NAME) if env_config else None
    if not raw or env_config is None:
        raise OmvSettingsError(f"No provider_settings.omv found for environment '{env_name}'")
    problems = settings_problems(raw)
    if problems:
        raise OmvSettingsError("; ".join(problems))
    resolved = resolved_provider_settings(env_config, PROVIDER_NAME) or {}
    settings = settings_from_mapping(resolved)
    try:
        resources = ConfigManager(config_dir).get_all_resources_all_providers(env_name)
    except InfraFoundryError:
        return settings  # resource errors surface where resources are loaded; keep verify_ssl
    server_name = installed_server_name(resources, PROVIDER_NAME)
    return replace(settings, tls_server_name=server_name) if server_name else settings
