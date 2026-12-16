"""Tests for selecting a package's event handlers to run on demand (#1974)."""

from typing import Any

import pytest

from infrafoundry.core.events.run_handler import HandlerSelectionError, select_run_handlers
from infrafoundry.core.events.types import EventType


def _h(name: str | None, package: str = "pkg", **extra: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {"type": "script", "script": "s.sh", "_package": package, **extra}
    if name is not None:
        cfg["name"] = name
    return cfg


def test_bare_name_found_and_event_key_normalised() -> None:
    events = {"ON_CREATE": [_h("setup")], "on_destroy": [_h("cleanup")]}
    [selected] = select_run_handlers(events, "pkg", ["setup"])
    assert selected.event_type is EventType.RESOURCE_CREATED
    assert selected.label == "on_create:setup"
    assert selected.config["name"] == "setup"


def test_full_event_value_key_is_accepted() -> None:
    events = {"resource_updated": [_h("tune")]}
    [selected] = select_run_handlers(events, "pkg", ["tune"])
    assert selected.label == "on_update:tune"


def test_other_packages_are_ignored() -> None:
    events = {"on_create": [_h("setup", package="other")]}
    with pytest.raises(HandlerSelectionError, match="no handler named 'setup'"):
        select_run_handlers(events, "pkg", ["setup"])


def test_unknown_name_lists_valid_names() -> None:
    events = {"on_create": [_h("setup"), _h("seed")], "on_destroy": [_h("cleanup")]}
    with pytest.raises(HandlerSelectionError, match="seed, setup") as exc:
        select_run_handlers(events, "pkg", ["nope"])
    assert "cleanup" not in str(exc.value)


def test_package_without_handlers_says_so() -> None:
    with pytest.raises(HandlerSelectionError, match="declares no named"):
        select_run_handlers({}, "pkg", ["x"])


def test_unnamed_handlers_cannot_be_selected() -> None:
    with pytest.raises(HandlerSelectionError, match="no handler named"):
        select_run_handlers({"on_create": [_h(None)]}, "pkg", ["x"])


def test_non_runnable_event_is_refused_and_named() -> None:
    events = {"on_destroy": [_h("cleanup")]}
    with pytest.raises(HandlerSelectionError, match="declared under resource_deleted"):
        select_run_handlers(events, "pkg", ["cleanup"])


def test_ambiguous_bare_name_is_an_error_and_qualified_form_resolves() -> None:
    events = {"on_create": [_h("setup")], "on_update": [_h("setup")]}
    with pytest.raises(HandlerSelectionError, match="on_create:setup, on_update:setup"):
        select_run_handlers(events, "pkg", ["setup"])
    [selected] = select_run_handlers(events, "pkg", ["on_update:setup"])
    assert selected.event_type is EventType.RESOURCE_UPDATED


def test_unknown_event_prefix_is_an_error() -> None:
    with pytest.raises(HandlerSelectionError, match="unknown event 'bogus'"):
        select_run_handlers({"on_create": [_h("setup")]}, "pkg", ["bogus:setup"])


def test_qualified_form_for_wrong_event_is_unknown() -> None:
    with pytest.raises(HandlerSelectionError, match="no handler named 'on_update:setup'"):
        select_run_handlers({"on_create": [_h("setup")]}, "pkg", ["on_update:setup"])


def test_duplicates_dropped_in_order_and_configs_are_copies() -> None:
    events = {"on_create": [_h("a"), _h("b")]}
    selected = select_run_handlers(events, "pkg", ["b", "a", "b", "on_create:a"])
    assert [s.config["name"] for s in selected] == ["b", "a"]
    selected[0].config["name"] = "changed"
    assert events["on_create"][1]["name"] == "b"
