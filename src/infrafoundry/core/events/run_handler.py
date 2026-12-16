"""Select a package's event handlers to run on demand (#1974).

``foundry infra apply -p <package> --run-handler <name>`` runs the named event handlers of
one package after the apply, whether or not anything changed. This module holds the pure
selection logic: it turns the requested names into the handler configs to run and refuses
names that are unknown, ambiguous or declared under an event that is not safe to force.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.events.bus import resolve_event_key
from infrafoundry.core.events.types import EventType

# Only create and update handlers can be forced. Destroy handlers would deregister or clean
# up a live package; before_apply and after_apply already run on every in-scope apply.
RUNNABLE_EVENTS: dict[EventType, str] = {
    EventType.RESOURCE_CREATED: "on_create",
    EventType.RESOURCE_UPDATED: "on_update",
}


class HandlerSelectionError(ValueError):
    """A requested handler name cannot be selected."""


@dataclass(frozen=True)
class RunHandler:
    """One handler selected to run on demand.

    Attributes:
        event_key: Short event name the handler is declared under (``on_create``).
        event_type: Event the handler is declared under.
        config: Copy of the handler configuration.
    """

    event_key: str
    event_type: EventType
    config: dict[str, Any]

    @property
    def label(self) -> str:
        """``<event>:<name>`` form, accepted back by :func:`select_run_handlers`."""
        return f"{self.event_key}:{self.config.get('name', '')}"


def _named_handlers(
    events: Mapping[str, Sequence[Mapping[str, Any]]], package: str
) -> list[tuple[str, EventType | None, Mapping[str, Any]]]:
    """Return ``(resolved key, event type or None, config)`` for the package's named handlers."""
    found: list[tuple[str, EventType | None, Mapping[str, Any]]] = []
    for event_name, handlers in events.items():
        key = resolve_event_key(event_name)
        try:
            event_type: EventType | None = EventType(key)
        except ValueError:
            event_type = None
        for config in handlers:
            if config.get("_package") == package and config.get("name"):
                found.append((key, event_type, config))
    return found


def _valid_names(named: Iterable[tuple[str, EventType | None, Mapping[str, Any]]]) -> str:
    names = sorted({str(c["name"]) for _k, et, c in named if et in RUNNABLE_EVENTS})
    if not names:
        return "none (the package declares no named on_create or on_update handler)"
    return ", ".join(names)


def select_run_handlers(
    events: Mapping[str, Sequence[Mapping[str, Any]]],
    package: str,
    requested: Iterable[str],
) -> list[RunHandler]:
    """Pick the handlers to run for the requested names.

    A bare name is looked up across the package's runnable events. ``<event>:<name>``
    (for example ``on_update:setup``) picks one when a name is declared under both.

    Args:
        events: Package-level handler configs keyed by event name as declared.
        package: Package whose handlers may be selected.
        requested: Requested names, in command-line order. Repeats are dropped.

    Returns:
        The selected handlers, deduplicated, in request order.

    Raises:
        HandlerSelectionError: If a name is unknown, ambiguous, declared under an event
            that cannot be forced, or has an unknown event prefix.
    """
    named = _named_handlers(events, package)
    selected: list[RunHandler] = []
    seen: set[tuple[EventType, int]] = set()
    for raw in requested:
        prefix, sep, rest = raw.partition(":")
        if sep:
            key = resolve_event_key(prefix)
            try:
                wanted_type: EventType | None = EventType(key)
            except ValueError:
                raise HandlerSelectionError(f"unknown event '{prefix}' in '{raw}'") from None
            name = rest
            matches = [m for m in named if m[1] == wanted_type and m[2]["name"] == name]
        else:
            name = raw
            matches = [m for m in named if m[2]["name"] == name]
        if not matches:
            raise HandlerSelectionError(
                f"package '{package}' has no handler named '{raw}'; "
                f"runnable handlers: {_valid_names(named)}"
            )
        runnable = [m for m in matches if m[1] in RUNNABLE_EVENTS]
        if not runnable:
            events_found = ", ".join(sorted({m[0] for m in matches}))
            raise HandlerSelectionError(
                f"handler '{raw}' is declared under {events_found}; only on_create and "
                "on_update handlers can be run on demand"
            )
        if len(runnable) > 1:
            forms = ", ".join(
                sorted(f"{RUNNABLE_EVENTS[m[1]]}:{name}" for m in runnable if m[1] is not None)
            )
            raise HandlerSelectionError(
                f"handler name '{raw}' is declared more than once; pick one of: {forms}"
            )
        _key, event_type, config = runnable[0]
        if event_type is None:  # unreachable: runnable matches always have an event type
            raise HandlerSelectionError(f"handler '{raw}' has no event type")
        marker = (event_type, id(config))
        if marker in seen:
            continue
        seen.add(marker)
        selected.append(
            RunHandler(RUNNABLE_EVENTS[event_type], event_type, copy.deepcopy(dict(config)))
        )
    return selected
