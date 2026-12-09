"""Shared run-time resolution of whole-value ``secret://`` URIs for event handlers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig


class SecretUriError(Exception):
    """A ``secret://`` value in a handler's configuration did not resolve.

    The message names the field and the URI and never carries a secret value.
    """


def lookup_secret_uris(
    env_config_loader: Callable[[str], EnvironmentConfig] | None,
    uris: Mapping[str, str],
    env_name: str,
    label: str,
) -> dict[str, str]:
    """Look up whole ``secret://`` URIs through the environment's secret backends.

    Args:
        env_config_loader: Loads an environment's config with decrypted secrets
        uris: Map of name to URI
        env_name: Environment name for the config lookup
        label: Prefix naming what the key is in errors (``env``, ``webhook header``, ...)

    Returns:
        Map of name to resolved value

    Raises:
        SecretUriError: If a URI cannot be resolved; the message never has a value
    """
    if not uris:
        return {}

    from infrafoundry.secrets.environment import SecretRefLookup

    first_key, first_uri = next(iter(uris.items()))
    if env_config_loader is None:
        raise SecretUriError(
            f"{label} '{first_key}': '{first_uri}': "
            "no environment loader to resolve secret:// values"
        )
    try:
        env_config = env_config_loader(env_name)
    except Exception as exc:
        raise SecretUriError(
            f"{label} '{first_key}': '{first_uri}': "
            f"cannot load environment '{env_name}' ({type(exc).__name__})"
        ) from None

    resolved: dict[str, str] = {}
    with SecretRefLookup(env_config) as lookup:
        for key, uri in uris.items():
            try:
                resolved[key] = lookup.lookup(uri)
            except KeyError as exc:
                raise SecretUriError(f"{label} '{key}': '{uri}': {exc.args[0]}") from None
    return resolved
