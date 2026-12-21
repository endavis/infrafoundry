"""Unified event bus for InfraFoundry.

Replaces both EventManager and HookManager with a single event system.
"""

import traceback
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.console import Console

from infrafoundry.core.base_manager import BaseManager
from infrafoundry.core.events.context import Event, EventContext, EventResult
from infrafoundry.core.events.handlers.base import BaseHandler
from infrafoundry.core.events.handlers.python import PythonHandler
from infrafoundry.core.events.handlers.script import ScriptHandler
from infrafoundry.core.events.handlers.webhook import WebhookHandler
from infrafoundry.core.events.types import ABORTABLE_EVENTS, EventType, HandlerType

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig


# Lifecycle shorthand names mapped to EventType values.
LIFECYCLE_ALIASES: dict[str, str] = {
    "on_create": EventType.RESOURCE_CREATED.value,
    "on_destroying": EventType.RESOURCE_DELETING.value,
    "on_destroy": EventType.RESOURCE_DELETED.value,
    "on_update": EventType.RESOURCE_UPDATED.value,
}


def resolve_event_key(event_name: str) -> str:
    """Normalise an event key the way :meth:`UnifiedEventBus.load_config` does.

    Args:
        event_name: Event key from a config (any case, ``on_*`` aliases allowed).

    Returns:
        The lower-case key with a lifecycle alias replaced by its EventType value.
    """
    lowered = event_name.lower()
    return LIFECYCLE_ALIASES.get(lowered, lowered)


class EventAbortedError(Exception):
    """Raised when an event handler aborts the workflow."""

    def __init__(self, event_type: EventType, result: EventResult) -> None:
        """Initialize abort exception.

        Args:
            event_type: Event that was aborted
            result: Handler result that caused the abort
        """
        self.event_type = event_type
        self.result = result
        message = f"Event {event_type.value} aborted by {result.handler_name}: {result.reason}"
        super().__init__(message)


def handler_build_abort(
    event_type: EventType, handler_config: dict[str, Any], error: Exception | str
) -> EventAbortedError | None:
    """Build the abort for a configured handler that cannot be built.

    Args:
        event_type: Event the handler is declared under.
        handler_config: The handler's configuration.
        error: Why the handler could not be built.

    Returns:
        An ``EventAbortedError`` unless the handler sets ``continue_on_error``, in
        which case the handler is skipped (None).
    """
    if handler_config.get("continue_on_error", False):
        return None
    name = str(handler_config.get("name") or handler_config.get("type") or "handler")
    result = EventResult(
        success=False,
        abort=True,
        reason=f"Cannot build handler: {error}. Fix it or set continue_on_error: true.",
        handler_name=name,
    )
    return EventAbortedError(event_type, result)


class EventHandlerError(Exception):
    """Error raised when an event handler fails.

    Backward compatibility class from legacy EventManager.
    """

    def __init__(
        self,
        handler: Any,
        event: Event,
        original: Exception,
    ) -> None:
        """Initialize handler error.

        Args:
            handler: The handler that failed
            event: The event being processed
            original: The original exception
        """
        self.handler = handler
        self.event = event
        self.original = original
        self.handler_name = self._describe_handler(handler)
        message = f"Handler '{self.handler_name}' failed for {event.event_type.value}: {original}"
        super().__init__(message)

    @staticmethod
    def _describe_handler(handler: Any) -> str:
        """Return a human-friendly handler name for logging."""
        if hasattr(handler, "__qualname__"):
            return str(handler.__qualname__)
        if hasattr(handler, "__name__"):
            return str(handler.__name__)
        return repr(handler)


class UnifiedEventBus(BaseManager):
    """Unified event bus for all InfraFoundry events.

    Supports multiple handler types:
    - Python callables
    - Shell scripts
    - Webhooks

    Handlers can:
    - React to any event type
    - Return abort signals for abortable events
    - Access rich event context
    - Chain with previous handler results
    """

    def __init__(
        self,
        config_base_dir: Path | None = None,
        secret_resolver: Callable[[str, str], str] | None = None,
        console: Console | None = None,
        env_config_loader: Callable[[str], "EnvironmentConfig"] | None = None,
    ) -> None:
        """Initialize the event bus.

        Args:
            config_base_dir: Base directory for config (for script handlers)
            secret_resolver: Function to resolve secrets (env_name, secret_path) -> value
            console: Rich console for user-facing output
            env_config_loader: Loads an environment's config with decrypted secrets; script
                handlers use it to resolve ``secret://`` values in their ``env`` block
        """
        super().__init__()
        self.config_base_dir = config_base_dir or Path.cwd()
        self.secret_resolver = secret_resolver
        self.console = console or Console()
        self.env_config_loader = env_config_loader

        # Handlers by event type
        self._handlers: dict[EventType, list[BaseHandler]] = defaultdict(list)

        # Handlers load_config could not build: (event type, config, error)
        self._invalid_handlers: list[tuple[EventType, dict[str, Any], str]] = []

        # Legacy Python callbacks (for backward compatibility)
        self._callbacks: dict[EventType, list[Callable[[Event], None]]] = defaultdict(list)
        self._global_callbacks: list[Callable[[Event], None]] = []

        self._log_debug("UnifiedEventBus initialized")

    def register_handler(
        self,
        event_type: EventType,
        handler_config: dict[str, Any],
    ) -> None:
        """Register a handler from configuration.

        Args:
            event_type: Event type to handle
            handler_config: Handler configuration dict with 'type' field

        Raises:
            ValueError: If handler type is unknown or config is invalid
        """
        handler = self._create_handler(handler_config)
        errors = handler.validate_config()
        if errors:
            raise ValueError(f"Invalid handler config: {', '.join(errors)}")

        self._handlers[event_type].append(handler)
        self._log_debug(f"Registered {handler.name} for {event_type.value}")

    def raise_on_invalid_handlers(self, event_types: Collection[EventType] | None = None) -> None:
        """Abort when a handler loaded from config could not be built.

        ``load_config`` logs and records a handler it cannot build. Workflows that
        change infrastructure call this before they start, so a skipped handler fails
        the run up front instead of being silently dropped.

        Args:
            event_types: Only consider handlers declared under these events (a destroy
                ignores handlers of events it never fires). ``None`` considers all.

        Raises:
            EventAbortedError: For the first invalid handler without ``continue_on_error``.
        """
        for event_type, config, error in self._invalid_handlers:
            if event_types is not None and event_type not in event_types:
                continue
            abort = handler_build_abort(event_type, config, error)
            if abort is not None:
                raise abort

    def check_resource_handlers(self, resources: Any, *, destroy: bool = False) -> None:
        """Abort when a resource's handler config cannot be built.

        Covers ``on_create``/``on_update`` style handlers declared on resources; with
        ``destroy`` it covers only the destroy handlers (``on_destroying``, ``on_destroy``)
        and leaves the others alone (#2034).

        Args:
            resources: Resources whose ``events`` mapping is checked.
            destroy: Check the destroy handlers instead of the apply-time ones.

        Raises:
            EventAbortedError: For the first invalid handler without ``continue_on_error``.
        """
        for resource in resources:
            events = getattr(resource, "events", None)
            if not isinstance(events, dict):
                continue
            for key, handler_configs in events.items():
                resolved = resolve_event_key(str(key))
                is_destroy_key = resolved in (
                    EventType.RESOURCE_DELETING.value,
                    EventType.RESOURCE_DELETED.value,
                )
                if is_destroy_key != destroy:
                    continue
                try:
                    event_type = EventType(resolved)
                except ValueError:
                    continue
                for config in handler_configs or []:
                    try:
                        handler = self._create_handler(config)
                        errors = handler.validate_config()
                    except ValueError as e:
                        errors = [str(e)]
                    if errors:
                        abort = handler_build_abort(event_type, config, "; ".join(errors))
                        if abort is not None:
                            raise abort

    def _create_handler(self, config: dict[str, Any]) -> BaseHandler:
        """Create a handler instance from configuration.

        Args:
            config: Handler configuration

        Returns:
            Handler instance

        Raises:
            ValueError: If handler type is unknown
        """
        handler_type = config.get("type", HandlerType.PYTHON.value)

        if handler_type == HandlerType.PYTHON.value:
            return PythonHandler(config)

        elif handler_type == HandlerType.SCRIPT.value:
            return ScriptHandler(
                config,
                config_base_dir=self.config_base_dir,
                secret_resolver=self.secret_resolver,
                console=self.console,
                env_config_loader=self.env_config_loader,
            )

        elif handler_type == HandlerType.WEBHOOK.value:
            return WebhookHandler(config, env_config_loader=self.env_config_loader)

        else:
            raise ValueError(f"Unknown handler type: {handler_type}")

    def run_handler(
        self,
        event_type: EventType,
        handler_config: dict[str, Any],
        context: EventContext,
    ) -> EventResult:
        """Run one configured handler on demand and print its result.

        Unlike :meth:`emit` this does not check the handler's scope (``requires``,
        ``resources``, package, resource or provider filters): the caller named the
        handler, so it runs.

        Args:
            event_type: Event the handler is declared under (for logging).
            handler_config: Handler configuration dict with a ``type`` field.
            context: Event context the handler runs with.

        Returns:
            The handler's result.

        Raises:
            ValueError: If the handler type is unknown or its config is invalid.
        """
        handler = self._create_handler(handler_config)
        errors = handler.validate_config()
        if errors:
            raise ValueError(f"Invalid handler config: {', '.join(errors)}")
        self._log_debug(f"Running {handler.name} on demand for {event_type.value}")
        result = self._execute_handler(handler, context, [])
        self._print_handler_result(handler, result)
        return result

    def subscribe(
        self,
        event_type: EventType,
        callback: Callable[[Event], None],
    ) -> None:
        """Subscribe a Python callback to an event type.

        This is the legacy API for backward compatibility with EventManager.

        Args:
            event_type: Event type to subscribe to
            callback: Function to call when event is emitted
        """
        self._callbacks[event_type].append(callback)
        self._log_debug(f"Subscribed callback to {event_type.value}")

    def subscribe_all(self, callback: Callable[[Event], None]) -> None:
        """Subscribe a callback to all events.

        Args:
            callback: Function to call for any event
        """
        self._global_callbacks.append(callback)

    def unsubscribe(
        self,
        event_type: EventType,
        callback: Callable[[Event], None],
    ) -> None:
        """Unsubscribe a callback from an event type.

        Args:
            event_type: Event type to unsubscribe from
            callback: Callback to remove
        """
        if callback in self._callbacks[event_type]:
            self._callbacks[event_type].remove(callback)

    def emit(
        self,
        context: EventContext,
        abort_on_failure: bool = True,
        resource_scoped: bool = False,
    ) -> list[EventResult]:
        """Emit an event to all registered handlers.

        Args:
            context: Event context with all relevant information
            abort_on_failure: If True, raise EventAbortedError on handler abort
            resource_scoped: If True, only fire handlers that have
                ``_resource_owner`` set (i.e., resource-level handlers).
                Package-level handlers (without ``_resource_owner``) are
                skipped. This prevents package-level ``on_create`` handlers
                from firing on per-resource events.

        Returns:
            List of results from all handlers

        Raises:
            EventAbortedError: If a handler aborts and abort_on_failure is True
        """
        event_type = context.event_type
        self._log_debug(f"Emitting event: {event_type.value}")

        results: list[EventResult] = []
        aborted: EventResult | None = None
        event = Event(context)

        # Execute registered handlers
        for handler in self._handlers[event_type]:
            if resource_scoped and not handler.is_resource_scoped:
                self._log_debug(
                    f"Skipping handler {handler.name}: "
                    f"resource_scoped emit but handler has no _resource_owner"
                )
                continue
            if not handler.matches_scope(context):
                self._log_debug(
                    f"Skipping handler {handler.name}: out of scope for "
                    f"package={context.package_filter}, "
                    f"resources={context.target_resources}, "
                    f"providers={context.provider_filter}"
                )
                continue
            result = self._execute_handler(handler, context, results)
            results.append(result)
            self._print_handler_result(handler, result)

            # A configured handler's abort stops the later handlers; subscribers
            # (audit, notifications, health) still see the event before it raises.
            if result.abort and abort_on_failure and event_type in ABORTABLE_EVENTS:
                aborted = result
                break

        # Execute subscriber callbacks; their errors are logged, never raised
        for callback in self._callbacks[event_type]:
            self._invoke_callback(callback, event)

        for callback in self._global_callbacks:
            self._invoke_callback(callback, event)

        if aborted is not None:
            raise EventAbortedError(event_type, aborted)

        return results

    def emit_event(
        self,
        event_type: EventType,
        environment: str,
        data: Mapping[str, Any] | None = None,
        *,
        resource_scoped: bool = False,
        **kwargs: Any,
    ) -> list[EventResult]:
        """Convenience method to create context and emit.

        This matches the legacy EventManager API.

        Args:
            event_type: Type of event
            environment: Environment name
            data: Event-specific data (dict or TypedDict)
            resource_scoped: If True, only fire resource-level handlers
                (those with ``_resource_owner`` set).
            **kwargs: Additional context fields (provider, resource, etc.)

        Returns:
            List of handler results
        """
        context = EventContext(
            event_type=event_type,
            environment=environment,
            data=dict(data) if data else {},
            **kwargs,
        )
        return self.emit(context, resource_scoped=resource_scoped)

    def _execute_handler(
        self,
        handler: BaseHandler,
        context: EventContext,
        previous_results: list[EventResult],
    ) -> EventResult:
        """Execute a single handler with error handling.

        Args:
            handler: Handler to execute
            context: Event context
            previous_results: Results from previous handlers

        Returns:
            Handler result
        """
        # Update context with previous results
        context.previous_results = previous_results

        try:
            return handler.execute(context)

        except Exception as e:
            if isinstance(handler, WebhookHandler):
                # A webhook's error text can carry its header values: type only.
                detail = type(e).__name__
                self.logger.error(
                    "Handler %s failed for %s: %s", handler.name, context.event_type.value, detail
                )
            else:
                detail = str(e)
                self.logger.error(
                    "Handler %s failed for %s: %s\n%s",
                    handler.name,
                    context.event_type.value,
                    e,
                    traceback.format_exc(),
                )
            return EventResult(
                success=False,
                abort=handler.abort_on_failure,
                reason=f"Handler error: {detail}",
                handler_name=handler.name,
            )

    def _print_handler_result(
        self,
        handler: BaseHandler,
        result: EventResult,
    ) -> None:
        """Print handler execution result to console.

        For ScriptHandlers with a console, output was already streamed in
        real-time, so only the summary line is printed (not stdout/stderr).

        Args:
            handler: The handler that was executed
            result: The result from the handler
        """
        name = handler.name
        already_streamed = isinstance(handler, ScriptHandler) and handler.console is not None

        if result.success:
            self.console.print(f"  [green]✓[/green] Event handler [bold]{name}[/bold] completed")
            if result.stdout and not already_streamed:
                for line in result.stdout.strip().splitlines():
                    self.console.print(f"    {line}")
        else:
            self.console.print(
                f"  [red]✗[/red] Event handler [bold]{name}[/bold] failed: {result.reason}"
            )
            if not already_streamed:
                if result.stderr:
                    for line in result.stderr.strip().splitlines():
                        self.console.print(f"    [red]{line}[/red]")
                if result.stdout:
                    for line in result.stdout.strip().splitlines():
                        self.console.print(f"    {line}")

    def _invoke_callback(
        self,
        callback: Callable[[Event], None],
        event: Event,
    ) -> None:
        """Invoke a legacy callback with error handling.

        Args:
            callback: Callback to invoke
            event: Event to pass
        """
        try:
            callback(event)
        except Exception as e:
            self.logger.error(
                "Callback failed for %s: %s\n%s",
                event.event_type.value,
                e,
                traceback.format_exc(),
            )

    def load_config(self, events_config: dict[str, list[dict[str, Any]]]) -> None:
        """Load handlers from configuration dictionary.

        Args:
            events_config: Dict mapping event type names to handler configs

        Example:
            {
                "AFTER_PLAN": [
                    {"type": "python", "module": "hooks.approval"},
                    {"type": "script", "script": "scripts/notify.sh"},
                ],
                "DRIFT_DETECTED": [
                    {"type": "webhook", "url": "https://slack.com/..."},
                ],
            }
        """
        for event_name, handlers in events_config.items():
            resolved_name = resolve_event_key(event_name)
            try:
                event_type = EventType(resolved_name)
            except ValueError:
                self._log_warning(f"Unknown event type in config: {event_name}")
                continue

            for handler_config in handlers:
                try:
                    self.register_handler(event_type, handler_config)
                except ValueError as e:
                    self._log_error(f"Failed to register handler: {e}")
                    self._invalid_handlers.append((event_type, handler_config, str(e)))

    def clear_handlers(self) -> None:
        """Remove all registered handlers (not legacy callbacks).

        Use this before re-loading config-based handlers to prevent
        duplicate registrations across repeated workflow calls.
        """
        handler_count = sum(len(h) for h in self._handlers.values())
        self._handlers.clear()
        self._invalid_handlers.clear()
        self._log_debug(f"Cleared {handler_count} config handlers")

    def clear(self) -> None:
        """Clear all handlers and callbacks."""
        handler_count = self.handler_count()
        self._handlers.clear()
        self._invalid_handlers.clear()
        self._callbacks.clear()
        self._global_callbacks.clear()
        self._log_debug(f"Cleared {handler_count} handlers")

    def handler_count(self, event_type: EventType | None = None) -> int:
        """Get count of registered handlers.

        Args:
            event_type: Specific event type, or None for total

        Returns:
            Number of handlers registered
        """
        if event_type:
            return len(self._handlers[event_type]) + len(self._callbacks[event_type])

        total = sum(len(h) for h in self._handlers.values())
        total += sum(len(c) for c in self._callbacks.values())
        total += len(self._global_callbacks)
        return total

    def cleanup(self) -> None:
        """Cleanup resources (required by BaseManager)."""
        self.clear()
        self._log_debug("UnifiedEventBus cleanup complete")


# Backward compatibility alias
EventManager = UnifiedEventBus
