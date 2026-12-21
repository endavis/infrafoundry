"""Webhook handler for events."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, override
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from infrafoundry.core.events.context import EventContext, EventResult
from infrafoundry.core.events.handlers.base import BaseHandler
from infrafoundry.core.events.handlers.secret_uris import SecretUriError, lookup_secret_uris
from infrafoundry.secrets.resolver import is_secret_uri

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig


class WebhookHandler(BaseHandler):
    """Handler that sends event data to a webhook URL.

    Configuration:
        url: Webhook URL to POST to
        headers: Additional HTTP headers (optional)
        timeout: Request timeout in seconds (default: 30)
        include_context: If True, include full context in payload (default: True)

    The webhook receives a JSON payload with:
        - event_type: Event type string
        - environment: Environment name
        - data: Event data
        - provider: Provider name (if applicable)
        - resource: Resource name (if applicable)

    Example config:
        type: webhook
        url: https://hooks.slack.com/services/xxx
        headers:
          Authorization: "Bearer ${SLACK_TOKEN}"
        timeout: 10

    The ``url`` and each ``headers`` value may be a whole ``secret://<backend>/<key>`` URI.
    It is resolved when the handler runs. An unresolvable URI fails the handler with a
    reason naming the field and the URI (never a value) and no request is sent; with
    ``continue_on_error`` unset the failure also aborts the workflow. A resolved URL is
    shown redacted (scheme and host only) in any message.
    """

    def __init__(
        self,
        config: dict[str, Any],
        env_config_loader: Callable[[str], EnvironmentConfig] | None = None,
    ) -> None:
        """Initialize webhook handler.

        Args:
            config: Handler configuration
            env_config_loader: Loads an environment's config with decrypted secrets, used to
                resolve ``secret://`` values in ``url`` and ``headers``
        """
        super().__init__(config)
        self.env_config_loader = env_config_loader

    @override
    def validate_config(self) -> list[str]:
        """Validate handler configuration."""
        errors: list[str] = []

        if "url" not in self.config:
            errors.append("Webhook handler requires 'url' field")

        url = self.config.get("url", "")
        if (
            url
            and not is_secret_uri(url)
            and not (url.startswith("http://") or url.startswith("https://"))
        ):
            errors.append("Webhook URL must start with http:// or https://")

        timeout = self.config.get("timeout", 30)
        if not isinstance(timeout, int) or timeout < 1 or timeout > 300:
            errors.append("Timeout must be an integer between 1 and 300")

        return errors

    @override
    def execute(self, context: EventContext) -> EventResult:
        """Execute the webhook handler.

        Args:
            context: Event context

        Returns:
            EventResult with webhook response
        """
        url = self.config["url"]
        timeout = self.config.get("timeout", 30)
        headers = self.config.get("headers", {})
        try:
            url, headers = self._resolve_secret_uris(url, headers, context.environment)
        except SecretUriError as exc:
            return EventResult(
                success=False,
                abort=self.abort_on_failure,
                reason=f"Cannot resolve webhook secret: {exc}",
                handler_name=self.name,
            )
        bad_header = self._invalid_header(headers)
        if bad_header is not None:
            return EventResult(
                success=False,
                abort=self.abort_on_failure,
                reason=bad_header,
                handler_name=self.name,
            )
        include_context = self.config.get("include_context", True)

        # Build payload
        payload = self._build_payload(context, include_context)

        start_time = time.monotonic()
        try:
            # Prepare request
            data = json.dumps(payload).encode("utf-8")
            req = Request(url, data=data, method="POST")
            req.add_header("Content-Type", "application/json")

            # Add custom headers
            for key, value in headers.items():
                req.add_header(key, value)

            # Send request
            with urlopen(req, timeout=timeout) as response:  # nosec B310  # user-configured URL
                response_body = response.read().decode("utf-8")
                duration = time.monotonic() - start_time

                return EventResult(
                    success=True,
                    stdout=response_body,
                    duration_seconds=duration,
                    handler_name=self.name,
                    data={"status_code": response.status},
                )

        except HTTPError as e:
            duration = time.monotonic() - start_time
            return EventResult(
                success=False,
                abort=self.abort_on_failure,
                reason=f"HTTP error {e.code}: {e.reason}",
                stderr=e.read().decode("utf-8") if e.fp else "",
                duration_seconds=duration,
                handler_name=self.name,
                data={"status_code": e.code},
            )

        except URLError as e:
            duration = time.monotonic() - start_time
            return EventResult(
                success=False,
                abort=self.abort_on_failure,
                reason=f"URL error: {e.reason}",
                duration_seconds=duration,
                handler_name=self.name,
            )

        except TimeoutError:
            duration = time.monotonic() - start_time
            return EventResult(
                success=False,
                abort=self.abort_on_failure,
                reason=f"Request timeout after {timeout} seconds",
                duration_seconds=duration,
                handler_name=self.name,
            )

        except Exception as e:
            duration = time.monotonic() - start_time
            # The exception text can carry header values, so only its type is reported.
            return EventResult(
                success=False,
                abort=self.abort_on_failure,
                reason=f"Webhook error: {type(e).__name__} for {redact_url(url)}",
                duration_seconds=duration,
                handler_name=self.name,
            )

    @staticmethod
    def _invalid_header(headers: dict[str, Any]) -> str | None:
        """Name the first header whose name or value has a line break.

        Args:
            headers: Resolved request headers.

        Returns:
            An error naming the header (never its value), or None when all are valid.
        """
        for key, value in headers.items():
            if any(ch in str(key) for ch in "\r\n"):
                return "Invalid webhook header name: it contains a line break"
            if any(ch in str(value) for ch in "\r\n"):
                return f"Invalid value for webhook header '{key}': it contains a line break"
        return None

    def _resolve_secret_uris(
        self, url: str, headers: dict[str, Any], env_name: str
    ) -> tuple[str, dict[str, Any]]:
        """Resolve the ``url`` and ``headers`` values that are whole ``secret://`` URIs.

        Args:
            url: Configured URL
            headers: Configured headers
            env_name: Environment name for the config lookup

        Returns:
            The URL and headers with the URI values replaced; other values unchanged

        Raises:
            SecretUriError: If a URI cannot be resolved
        """
        header_uris = {k: v for k, v in headers.items() if isinstance(v, str) and is_secret_uri(v)}
        url_uris = {"url": url} if isinstance(url, str) and is_secret_uri(url) else {}
        if url_uris:
            url = lookup_secret_uris(self.env_config_loader, url_uris, env_name, "webhook")["url"]
        if header_uris:
            resolved = lookup_secret_uris(
                self.env_config_loader, header_uris, env_name, "webhook header"
            )
            headers = {**headers, **resolved}
        return url, headers

    def _build_payload(
        self,
        context: EventContext,
        include_context: bool,
    ) -> dict[str, Any]:
        """Build webhook payload from event context.

        Args:
            context: Event context
            include_context: Whether to include full context

        Returns:
            Payload dictionary
        """
        payload: dict[str, Any] = {
            "event_type": context.event_type.value,
            "environment": context.environment,
        }

        if include_context:
            payload["data"] = context.data

            if context.provider:
                payload["provider"] = context.provider

            if context.resource:
                payload["resource"] = context.resource

            if context.deployment_id:
                payload["deployment_id"] = context.deployment_id

        return payload


def redact_url(url: str) -> str:
    """Reduce a URL to scheme and host, dropping path, query, userinfo and port."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return "<redacted url>"
    return f"{parts.scheme}://{host}" if parts.scheme and host else "<redacted url>"
