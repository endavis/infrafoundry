"""Notify the ``health.notify`` notifiers of orchestration events (#1895).

An :class:`EventNotifier` subscribes to the events a notifier can opt in to
(:data:`~infrafoundry.core.config.models.NotifyEvent`). On the first matching event of an
environment it loads that environment, resolves only the notifiers that listed ``events`` and
caches the result. A setup or delivery failure prints a warning and never raises, so a
notification problem cannot change the result of a plan, apply or drift run.

Payloads are whitelisted: counts, names and scrubbed one-line messages. Raw tool output
(``changes.raw_output``) and apply results are never forwarded.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from typing import Any, Literal, get_args

from rich.console import Console

from infrafoundry.core.config.models import EnvironmentConfig, HealthConfig, NotifyEvent
from infrafoundry.core.events import Event, EventManager, EventType
from infrafoundry.core.health.notify import (
    EventDetails,
    EventMessage,
    HealthNotifyError,
    Post,
    ResolvedNotifier,
    _urllib_post,
    resolve_notifiers,
    send_event,
)
from infrafoundry.core.health.types import scrub_message
from infrafoundry.core.warnings import emit_warning

logger = logging.getLogger(__name__)

_DRIFT_COUNTS = ("to_add", "to_change", "to_destroy")


def _int_details(source: object, keys: tuple[str, ...]) -> EventDetails:
    """Return the integer values of ``keys`` found in ``source``, if it is a mapping."""
    details: EventDetails = {}
    if isinstance(source, Mapping):
        for key in keys:
            value = source.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                details[key] = value
    return details


def _providers(results: object) -> list[str]:
    """Return the sorted provider names of an apply or destroy ``results`` mapping."""
    if isinstance(results, Mapping):
        return sorted(str(name) for name in results)
    return []


def event_message(event_type: str, environment: str, data: Mapping[str, Any]) -> EventMessage:
    """Reduce an orchestration event to a notification message.

    Args:
        event_type: The ``EventType`` value, one of the ``NotifyEvent`` names.
        environment: The environment the event belongs to.
        data: The event data. Only whitelisted fields are read from it.

    Returns:
        The message, with every free-text field scrubbed of credentials.
    """
    details: EventDetails = {}
    severity: Literal["info", "warning", "error"] = "info"
    title = event_type
    text = ""
    if event_type == "drift_detected":
        severity = "warning"
        provider = data.get("provider")
        providers = data.get("providers")
        if isinstance(providers, list | tuple | set):
            details["providers"] = sorted(str(p) for p in providers)
        elif provider is not None:
            details["provider"] = str(provider)
        details.update(_int_details(data.get("changes"), _DRIFT_COUNTS))
        title = "Drift detected"
        text = f"Drift detected in {environment}"
    elif event_type == "policy_violation":
        level = str(data.get("level", "warning"))
        severity = "error" if level == "error" else "warning"
        details["policy"] = scrub_message(str(data.get("policy", "")))
        details["resource"] = scrub_message(str(data.get("resource", "")))
        details["level"] = level
        title = f"Policy {level}: {details['policy']}"
        text = scrub_message(str(data.get("message", "")))
    elif event_type == "policy_check_failed":
        severity = "error"
        details.update(_int_details(data, ("errors", "warnings")))
        title = "Policy check failed"
        text = f"Policy check failed in {environment}"
    elif event_type in ("after_apply", "after_destroy"):
        action = "Apply" if event_type == "after_apply" else "Destroy"
        details["deployment_id"] = _scalar(data.get("deployment_id"))
        details["providers"] = _providers(data.get("results"))
        title = f"{action} completed"
        text = f"{action} completed in {environment}"
    else:  # plan_failed, apply_failed, destroy_failed
        severity = "error"
        action = event_type.removesuffix("_failed").capitalize()
        details["deployment_id"] = _scalar(data.get("deployment_id"))
        details["error"] = scrub_message(str(data.get("error", "")))
        title = f"{action} failed"
        text = f"{action} failed in {environment}: {details['error']}"
    return EventMessage(
        event=event_type,
        environment=environment,
        severity=severity,
        title=title,
        message=text,
        details=details,
    )


def _scalar(value: object) -> str | int | None:
    """Return ``value`` as a short scalar, or ``None``."""
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return scrub_message(str(value))


class EventNotifier:
    """Delivers orchestration events to the opted-in ``health.notify`` notifiers."""

    def __init__(
        self,
        load_environment: Callable[[str], EnvironmentConfig],
        console: Console,
        post: Post | None = None,
    ) -> None:
        """Create the notifier. Nothing is loaded or resolved until an event arrives.

        Args:
            load_environment: Loads an environment with its secrets populated.
            console: Where warnings are printed.
            post: Sends one request; replaced in tests.
        """
        self._load_environment = load_environment
        self._console = console
        self._post: Post = post or _urllib_post
        self._lock = threading.Lock()
        self._cache: dict[str, list[ResolvedNotifier]] = {}

    def subscribe(self, event_manager: EventManager) -> None:
        """Subscribe :meth:`handle` to every event a notifier can opt in to."""
        for name in get_args(NotifyEvent):
            event_manager.subscribe(EventType(name), self.handle)

    def _notifiers(self, environment: str) -> list[ResolvedNotifier]:
        """Return the environment's opted-in notifiers, resolving them once."""
        with self._lock:
            cached = self._cache.get(environment)
            if cached is not None:
                return cached
            notifiers: list[ResolvedNotifier] = []
            try:
                env_config = self._load_environment(environment)
                health: HealthConfig | None = env_config.health
                opted_in = [n for n in (health.notify if health else []) if n.events]
                if opted_in:
                    notifiers = resolve_notifiers(env_config, opted_in)
            except FileNotFoundError:
                notifiers = []
            except Exception as exc:
                self._warn(f"event notifications disabled for {environment}: {_reason(exc)}")
                notifiers = []
            self._cache[environment] = notifiers
            return notifiers

    def _warn(self, text: str) -> None:
        self._console.print(f"[yellow]Warning: {text}[/yellow]")
        logger.warning(text)

    def handle(self, event: Event) -> None:
        """Send one event. Never raises."""
        try:
            if event.data.get("automated"):
                return  # the remediator re-emits events the detector and apply already sent
            notifiers = self._notifiers(event.environment)
            if not notifiers:
                return
            message = event_message(event.event_type.value, event.environment, event.data)
            for line in send_event(notifiers, message, post=self._post):
                self._warn(f"event notification failed: {line}")
                emit_warning("notify", line)
        except Exception as exc:
            logger.warning("event notification skipped: %s", type(exc).__name__)


def _reason(exc: Exception) -> str:
    """Return a message for ``exc`` without leaking values: our own errors carry none."""
    if isinstance(exc, HealthNotifyError):
        return scrub_message(str(exc))
    return type(exc).__name__
