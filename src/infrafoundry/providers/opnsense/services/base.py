"""Base service class for OPNsense operations."""

import logging
from abc import ABC
from pathlib import Path
from typing import Any, Self

from infrafoundry.core.connect_address import connect_address_for, replace_url_host
from infrafoundry.core.exceptions import APIError

from ..api_client import OPNsenseClient
from ..firewalls import allows_env_override, firewall_settings
from ._credentials import resolve_credentials

logger = logging.getLogger(__name__)


class BaseService(ABC):  # noqa: B024  # ABC marks the base; no abstract methods by design
    """Base class for OPNsense service operations.

    Services provide low-level API operations for specific OPNsense components.
    They handle direct API communication and data transformation.
    """

    def __init__(self, client: OPNsenseClient) -> None:
        """Initialize service with API client.

        Args:
            client: Configured OPNsense API client
        """
        self.client = client

    @staticmethod
    def client_from_environment(
        env_name: str,
        provider_name: str,
        config_dir: Path,
        *,
        timeout: int | None = None,
    ) -> OPNsenseClient:
        """Build an authenticated API client from environment configuration.

        Args:
            env_name: Environment name (e.g., 'prod', 'dev')
            provider_name: Provider name (e.g., 'opnsense')
            config_dir: Path to configuration directory
            timeout: Per-request timeout in seconds; ``None`` keeps the client default.

        Returns:
            Configured :class:`OPNsenseClient`

        Raises:
            ValueError: If provider settings not found
            SecretResolutionError: If a ``secret://`` setting cannot be resolved.
        """
        from infrafoundry.core.config import ConfigManager

        config_manager = ConfigManager(config_dir)
        env_config = config_manager.load_environment(env_name)
        from infrafoundry.secrets.environment import resolve_secret_settings

        # Resolve ``secret://`` URIs here so ``resolve_credentials`` stays pure and the
        # redirect warning compares the env URL against the resolved settings URL.
        provider_settings = resolve_secret_settings(
            env_config, firewall_settings(env_config, provider_name)
        )

        if not provider_settings:
            raise ValueError(
                f"No {provider_name} provider settings found for environment {env_name}"
            )

        api_url, api_key, api_secret, verify_ssl, proxy = resolve_credentials(
            provider_settings, allow_env_override=allows_env_override(provider_name)
        )
        override = connect_address_for(provider_name)
        if override:
            api_url = replace_url_host(api_url, override)
            logger.info("%s: connecting at %s (--connect-address)", provider_name, override)
        extra: dict[str, Any] = {} if timeout is None else {"timeout": timeout}
        client = OPNsenseClient(
            api_key=api_key,
            api_secret=api_secret,
            base_url=api_url,
            verify_ssl=verify_ssl,
            proxy=proxy,
            **extra,
        )
        return client

    @classmethod
    def from_environment(
        cls,
        env_name: str,
        provider_name: str,
        config_dir: Path,
    ) -> Self:
        """Create service instance from environment configuration.

        Resolves credentials via ``resolve_credentials`` so that, when
        ``INFRAFOUNDRY_ALLOW_ENV_OVERRIDE=1`` is set, ``OPNSENSE_API_URL``
        / ``OPNSENSE_API_KEY`` / ``OPNSENSE_API_SECRET`` /
        ``OPNSENSE_VERIFY_SSL`` / ``OPNSENSE_PROXY`` env vars take precedence
        over ``settings.yaml``. See
        ``infrafoundry.providers.opnsense.services._credentials`` and
        ADR-0014 §"Secrets handling" → "Runtime credential resolution".

        Args:
            env_name: Environment name (e.g., 'prod', 'dev')
            provider_name: Provider name (e.g., 'opnsense')
            config_dir: Path to configuration directory

        Returns:
            Configured service instance

        Raises:
            ValueError: If provider settings not found
        """
        return cls(cls.client_from_environment(env_name, provider_name, config_dir))


def raise_on_failed_write(response: Any, action: str) -> Any:
    """Raise when an MVC write or reconfigure was rejected (#1151, #2010).

    OPNsense rejects a write that fails model validation with HTTP 200 and
    ``{"result": "failed", "validations": {...}}``, so the HTTP layer never
    sees an error. The reconfigure/apply endpoints report failure as
    ``{"status": "failed"}`` instead. Both shapes are failures here. Every
    caller passes the reply of an add/set/del/reconfigure/apply or an
    action-start call; none feeds a status-polling reply (those are read
    directly, e.g. the firmware status in ``system_firmware``), so
    ``status == "failed"`` is never a legitimate value for a caller.

    Args:
        response: Decoded response from an add/set/del/reconfigure call.
        action: What was attempted, for the error message (e.g.
            ``"add static route 192.0.2.0/24"``).

    Returns:
        ``response`` unchanged when the write did not fail.

    Raises:
        APIError: If the response's ``result`` or ``status`` is ``"failed"``.
    """
    if not isinstance(response, dict):
        return response
    if response.get("result") == "failed":
        validations = response.get("validations")
        raise APIError(
            f"OPNsense rejected {action}: {validations or 'no validation details'}",
            response=str(response),
            provider="opnsense",
        )
    if response.get("status") == "failed":
        raise APIError(
            f"OPNsense rejected {action}: status failed",
            response=str(response),
            provider="opnsense",
        )
    return response
