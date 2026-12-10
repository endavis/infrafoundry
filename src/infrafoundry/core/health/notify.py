"""Deliver health transitions to webhooks and ntfy topics (#1756).

Notifier settings may hold whole ``secret://`` URIs for the URL, the token and header values.
They are resolved once, before any check runs, so a bad URI fails fast. Error text carries the
redacted URL (scheme and host) and the URI text, never a resolved value. HTTP uses the standard
library, as the webhook event handler does.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from infrafoundry.core.config.models import EnvironmentConfig, HealthNotifierConfig
from infrafoundry.core.events.handlers.webhook import redact_url
from infrafoundry.core.health.transitions import Transition
from infrafoundry.secrets.environment import resolve_secret_settings
from infrafoundry.secrets.resolver import SecretResolutionError

Post = Callable[[str, bytes, Mapping[str, str], int], None]


class HealthNotifyError(Exception):
    """A notifier could not be set up. The message never carries a secret value."""


@dataclass(frozen=True)
class ResolvedNotifier:
    """A notifier with its ``secret://`` values resolved. Never print or log an instance."""

    name: str
    type: str
    url: str = field(repr=False)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    token: str | None = field(default=None, repr=False)
    timeout: int = 10


def resolve_notifiers(
    env_config: EnvironmentConfig, configs: Sequence[HealthNotifierConfig]
) -> list[ResolvedNotifier]:
    """Resolve the ``secret://`` values of every notifier and check the URL schemes.

    Args:
        env_config: The environment, with its decrypted secrets populated.
        configs: The ``health.notify`` entries.

    Returns:
        The resolved notifiers, in order.

    Raises:
        HealthNotifyError: If a URI cannot be resolved or a URL is not http(s).
    """
    out: list[ResolvedNotifier] = []
    for cfg in configs:
        raw: dict[str, object] = {"url": cfg.url, "headers": dict(cfg.headers)}
        if cfg.token is not None:
            raw["token"] = cfg.token
        try:
            resolved = resolve_secret_settings(env_config, raw)
        except SecretResolutionError as exc:
            raise HealthNotifyError(f"notifier '{cfg.name}': {exc}") from None
        except Exception as exc:
            raise HealthNotifyError(
                f"notifier '{cfg.name}': cannot resolve secret values ({type(exc).__name__})"
            ) from None
        if resolved is None:
            raise HealthNotifyError(f"notifier '{cfg.name}': no settings to resolve")
        url = str(resolved["url"])
        if not url.startswith(("http://", "https://")):
            raise HealthNotifyError(
                f"notifier '{cfg.name}': the url must be http:// or https:// "
                f"(configured as {cfg.url if cfg.url.startswith('secret://') else 'a literal'})"
            )
        token = resolved.get("token")
        out.append(
            ResolvedNotifier(
                name=cfg.name,
                type=cfg.type,
                url=url,
                headers={str(k): str(v) for k, v in dict(resolved["headers"]).items()},
                token=str(token) if token is not None else None,
                timeout=cfg.timeout,
            )
        )
    return out


def webhook_request(
    notifier: ResolvedNotifier, transition: Transition
) -> tuple[str, bytes, dict[str, str]]:
    """Build the JSON POST for a webhook notifier.

    Returns:
        ``(url, body, headers)``.
    """
    payload = {
        "source": "infrafoundry",
        "event": "health.transition",
        "environment": transition.environment,
        "check": transition.check_name,
        "provider": transition.provider,
        "resource": transition.resource,
        "old_status": transition.old_status,
        "new_status": transition.new_status,
        "expected": transition.expected,
        "message": transition.message,
        "checked_at": transition.checked_at.isoformat(),
        "run_id": transition.run_id,
    }
    headers = {"Content-Type": "application/json", **notifier.headers}
    return notifier.url, json.dumps(payload).encode("utf-8"), headers


def ntfy_request(
    notifier: ResolvedNotifier, transition: Transition
) -> tuple[str, bytes, dict[str, str]]:
    """Build the POST for an ntfy topic: the message as body, the rest as headers.

    Returns:
        ``(url, body, headers)``.
    """
    old = transition.old_status or "new"
    recovery = transition.is_recovery
    headers = {
        "Title": (
            f"[{transition.environment}] {transition.check_name} {transition.target}: "
            f"{old} -> {transition.new_status}"
        ),
        "Priority": "default" if recovery else "high",
        "Tags": "white_check_mark" if recovery else "warning",
        **notifier.headers,
    }
    if notifier.token:
        headers["Authorization"] = f"Bearer {notifier.token}"
    return notifier.url, transition.message.encode("utf-8"), headers


def _urllib_post(url: str, body: bytes, headers: Mapping[str, str], timeout: int) -> None:
    request = Request(url, data=body, method="POST")
    for key, value in headers.items():
        request.add_header(key, value)
    with urlopen(request, timeout=timeout):  # nosec B310  # user-configured URL
        pass


def send_transitions(
    notifiers: Sequence[ResolvedNotifier],
    transitions: Sequence[Transition],
    *,
    post: Post = _urllib_post,
) -> list[str]:
    """Send every transition to every notifier.

    Args:
        notifiers: Resolved notifiers.
        transitions: The transitions to deliver.
        post: Sends one request; replaced in tests.

    Returns:
        One error line per failed delivery, naming the notifier and the redacted URL only.
    """
    errors: list[str] = []
    for notifier in notifiers:
        build = webhook_request if notifier.type == "webhook" else ntfy_request
        for transition in transitions:
            url, body, headers = build(notifier, transition)
            try:
                post(url, body, headers, notifier.timeout)
            except HTTPError as exc:
                errors.append(f"{notifier.name} ({redact_url(url)}): HTTP error {exc.code}")
            except URLError:
                errors.append(f"{notifier.name} ({redact_url(url)}): connection failed")
            except TimeoutError:
                errors.append(f"{notifier.name} ({redact_url(url)}): timed out")
            except Exception as exc:
                errors.append(f"{notifier.name} ({redact_url(url)}): {type(exc).__name__}")
    return errors
