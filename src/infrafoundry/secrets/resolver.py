"""Secret resolution system.

This module provides the secret resolution system that resolves "secret://" URIs
in configuration to actual secret values from backends.

Example:
    >>> from infrafoundry.secrets.resolver import SecretResolver
    >>> resolver = SecretResolver()
    >>> resolver.configure_backend('env', {'prefix': 'INFRAFOUNDRY_'})
    >>> value = resolver.resolve('secret://env/proxmox/token')
"""

import logging
import re
import threading
from typing import TYPE_CHECKING, Any

from infrafoundry.secrets.protocol import (
    SecretBackend,
    SecretBackendError,
    SecretNotFoundError,
)

if TYPE_CHECKING:
    from infrafoundry.core.plugin_system import PluginRegistry

logger = logging.getLogger(__name__)

_DISCOVERY_LOCK = threading.Lock()

# Pattern for secret:// URIs
SECRET_URI_PATTERN = re.compile(r"^secret://([^/]+)/(.+)$")


# ``sops`` names the environment's decrypted SOPS secrets; ``env_secrets`` is its deprecated alias.
SOPS_BACKENDS = frozenset({"sops", "env_secrets"})
SOPS_URI_PREFIXES = ("secret://sops/", "secret://env_secrets/")


def sops_uri_path(value: str) -> str | None:
    """Return the path of a ``secret://sops/`` (or deprecated ``secret://env_secrets/``) URI.

    Returns:
        The path after the prefix, or ``None`` when ``value`` is neither.
    """
    for prefix in SOPS_URI_PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix) :]
    return None


def is_secret_uri(value: str) -> bool:
    """Return True when ``value`` starts with ``secret://`` (well-formed or not).

    A malformed ``secret://`` value is still a URI attempt: callers report it as an error
    instead of treating it as some other kind of reference.
    """
    return value.startswith("secret://")


def parse_secret_uri(value: str) -> tuple[str, str]:
    """Split a ``secret://<backend>/<key>`` URI into ``(backend, key)``.

    Raises:
        SecretResolutionError: If the URI does not match ``secret://<backend>/<key>``.
    """
    match = SECRET_URI_PATTERN.match(value)
    if not match:
        raise SecretResolutionError(
            f"Invalid secret URI format: {value}. Expected: secret://<backend>/<key>"
        )
    return match.group(1), match.group(2)


def ensure_secret_backends_registered(registry: "PluginRegistry") -> None:
    """Discover installed ``secret_backend`` plugins and register missing ones.

    Idempotent: plugins already present in the registry (for example ones a
    caller registered explicitly) are left untouched, so calling this again
    never raises or duplicates entries. Safe to call from several threads.

    Args:
        registry: Plugin registry to populate.
    """
    from infrafoundry.core.plugin_system import PluginConflictError, PluginDiscovery
    from infrafoundry.secrets.plugin_type import SecretBackendPluginType

    with _DISCOVERY_LOCK:
        for metadata in PluginDiscovery().discover_plugins(SecretBackendPluginType()):
            if registry.has_plugin(metadata.plugin_type, metadata.name):
                continue
            try:
                registry.register(metadata)
            except PluginConflictError:
                continue


class SecretResolutionError(Exception):
    """Failed to resolve a secret."""

    pass


class SecretResolver:
    """Resolves secret:// URIs to actual values using configured backends.

    This class manages secret backend instances and resolves secret references
    in configuration values.

    Example:
        >>> resolver = SecretResolver()
        >>> resolver.configure_backend('env', {'prefix': 'APP_'})
        >>> value = resolver.resolve('secret://env/db/password')
        >>> print(value)
        'super-secret'
    """

    def __init__(self) -> None:
        """Initialize the secret resolver.

        Example:
            >>> resolver = SecretResolver()
        """
        self._backends: dict[str, SecretBackend] = {}
        self._backend_configs: dict[str, dict[str, Any]] = {}
        logger.debug("Initialized SecretResolver")

    def configure_backend(self, backend_name: str, config: dict[str, Any]) -> None:
        """Configure a secret backend for use.

        The backend will be instantiated on first use.

        Args:
            backend_name: Backend name (e.g., "env", "env_secrets", "bitwarden")
            config: Backend-specific configuration

        Example:
            >>> resolver = SecretResolver()
            >>> resolver.configure_backend('env', {'prefix': 'APP_'})
        """
        self._backend_configs[backend_name] = config
        # Clear any cached backend instance
        if backend_name in self._backends:
            self._close_backend(backend_name)
            del self._backends[backend_name]

        logger.debug(f"Configured backend: {backend_name}")

    def _close_backend(self, backend_name: str) -> None:
        """Close a backend if it has a close method.

        Args:
            backend_name: Backend name to close
        """
        backend = self._backends.get(backend_name)
        if backend and hasattr(backend, "close"):
            try:
                backend.close()
                logger.debug(f"Closed backend: {backend_name}")
            except Exception as e:
                logger.warning(f"Error closing backend {backend_name}: {e}")

    def get_backend(self, backend_name: str) -> SecretBackend:
        """Return the configured backend instance, creating it on first use.

        Args:
            backend_name: Backend name (e.g., "bitwarden")

        Returns:
            Backend instance

        Raises:
            SecretResolutionError: If the backend is not configured or cannot be loaded
        """
        return self._get_backend(backend_name)

    def _get_backend(self, backend_name: str) -> SecretBackend:
        """Get or create a backend instance.

        Args:
            backend_name: Backend name (e.g., "env", "bitwarden")

        Returns:
            Backend instance

        Raises:
            SecretResolutionError: If backend not configured or cannot be loaded
        """
        # Return cached backend if available
        if backend_name in self._backends:
            return self._backends[backend_name]

        # Check if backend is configured
        if backend_name not in self._backend_configs:
            raise SecretResolutionError(
                f"Backend '{backend_name}' not configured. "
                f"Available backends: {list(self._backend_configs.keys())}"
            )

        # Load backend class from registry
        try:
            from infrafoundry.core.plugin_system import get_registry

            registry = get_registry()
            ensure_secret_backends_registered(registry)
            metadata = registry.get("secret_backend", backend_name)
            backend_class = metadata.implementation

            # Instantiate backend
            config = self._backend_configs[backend_name]
            backend: SecretBackend = backend_class(config)

            # Cache it
            self._backends[backend_name] = backend

            return backend

        except Exception as e:
            raise SecretResolutionError(f"Failed to load backend '{backend_name}': {e}") from e

    def is_secret_uri(self, value: Any) -> bool:
        """Check if a value is a secret:// URI.

        Args:
            value: Value to check (can be any type)

        Returns:
            True if value is a secret URI, False otherwise

        Example:
            >>> resolver = SecretResolver()
            >>> resolver.is_secret_uri('secret://env/db/password')
            True
            >>> resolver.is_secret_uri('plain-value')
            False
            >>> resolver.is_secret_uri(123)
            False
        """
        if not isinstance(value, str):
            return False
        return SECRET_URI_PATTERN.match(value) is not None

    def parse_secret_uri(self, uri: str) -> tuple[str, str]:
        """Parse a secret:// URI into backend name and key.

        Args:
            uri: Secret URI (e.g., "secret://env/proxmox/token")

        Returns:
            Tuple of (backend_name, secret_key)

        Raises:
            SecretResolutionError: If URI format is invalid

        Example:
            >>> resolver = SecretResolver()
            >>> backend, key = resolver.parse_secret_uri('secret://env/db/password')
            >>> print(backend, key)
            'env' 'db/password'
        """
        return parse_secret_uri(uri)

    def resolve(self, value: str) -> str:
        """Resolve a secret:// URI to its actual value.

        Args:
            value: Secret URI to resolve (e.g., "secret://env/proxmox/token")

        Returns:
            Resolved secret value

        Raises:
            SecretResolutionError: If URI is invalid or resolution fails

        Example:
            >>> import os
            >>> os.environ['APP_DB_PASSWORD'] = 'secret123'
            >>> resolver = SecretResolver()
            >>> resolver.configure_backend('env', {'prefix': 'APP_'})
            >>> value = resolver.resolve('secret://env/db/password')
            >>> print(value)
            'secret123'
        """
        # Parse URI
        backend_name, secret_key = self.parse_secret_uri(value)

        try:
            # Get backend
            backend = self._get_backend(backend_name)

            # Resolve secret
            secret_value = backend.get_secret(secret_key)

            return secret_value

        except (SecretBackendError, SecretNotFoundError) as e:
            raise SecretResolutionError(f"Failed to resolve secret '{value}': {e}") from e

    def resolve_config(self, config: dict[str, Any]) -> dict[str, Any]:
        """Recursively resolve all secret:// URIs in a configuration dict.

        This walks through the configuration and replaces any string values
        that are secret:// URIs with their resolved values.

        Args:
            config: Configuration dictionary that may contain secret URIs

        Returns:
            New dictionary with all secrets resolved

        Raises:
            SecretResolutionError: If any secret resolution fails

        Example:
            >>> import os
            >>> os.environ['APP_TOKEN'] = 'secret-token'
            >>> resolver = SecretResolver()
            >>> resolver.configure_backend('env', {'prefix': 'APP_'})
            >>> config = {
            ...     'api_url': 'https://example.com',
            ...     'api_token': 'secret://env/token',
            ...     'database': {
            ...         'host': 'localhost',
            ...         'password': 'secret://env/db/password'
            ...     }
            ... }
            >>> resolved = resolver.resolve_config(config)
            >>> print(resolved['api_token'])
            'secret-token'
        """
        result: dict[str, Any] = {}

        for key, value in config.items():
            if isinstance(value, str) and self.is_secret_uri(value):
                # Resolve secret URI
                result[key] = self.resolve(value)
            elif isinstance(value, dict):
                # Recursively resolve nested dict
                result[key] = self.resolve_config(value)
            elif isinstance(value, list):
                # Recursively resolve list items
                result[key] = [
                    self.resolve(item)
                    if isinstance(item, str) and self.is_secret_uri(item)
                    else self.resolve_config(item)
                    if isinstance(item, dict)
                    else item
                    for item in value
                ]
            else:
                # Keep non-secret values as-is
                result[key] = value

        return result

    def close(self) -> None:
        """Close all backend connections.

        This should be called when the resolver is no longer needed to
        clean up any resources (file handles, network connections, etc.).

        Example:
            >>> resolver = SecretResolver()
            >>> resolver.configure_backend('vault', {...})
            >>> # Use resolver...
            >>> resolver.close()
        """
        for backend_name in list(self._backends.keys()):
            self._close_backend(backend_name)
        self._backends.clear()
        logger.debug("Closed all backends")

    def __enter__(self) -> "SecretResolver":
        """Context manager entry.

        Example:
            >>> with SecretResolver() as resolver:
            ...     resolver.configure_backend('env', {})
            ...     value = resolver.resolve('secret://env/key')
        """
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Context manager exit."""
        self.close()


# Global resolver instance
_resolver: SecretResolver | None = None


def get_resolver() -> SecretResolver:
    """Get the global secret resolver instance.

    Returns:
        Global SecretResolver instance

    Example:
        >>> from infrafoundry.secrets.resolver import get_resolver
        >>> resolver = get_resolver()
        >>> resolver.configure_backend('env', {})
    """
    global _resolver
    if _resolver is None:
        _resolver = SecretResolver()
    return _resolver


def _reset_resolver() -> None:
    """Reset the global resolver (for testing).

    Example:
        >>> from infrafoundry.secrets.resolver import _reset_resolver
        >>> _reset_resolver()  # Clean state for tests
    """
    global _resolver
    if _resolver is not None:
        _resolver.close()
    _resolver = None
