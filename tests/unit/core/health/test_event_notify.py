"""Orchestration events delivered through the health notifiers (#1895). No network."""

from __future__ import annotations

import io
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, get_args
from unittest.mock import patch

import pytest
from rich.console import Console

from infrafoundry.core.config.models import EnvironmentConfig, NotifyEvent
from infrafoundry.core.events import Event, EventManager, EventType
from infrafoundry.core.health import event_notify
from infrafoundry.core.health.event_notify import EventNotifier, event_message

SENTINEL = "sentinel-raw-plan-output-9f3"
SECRET_VALUE = "resolved-secret-value-42"

Sent = list[tuple[str, dict[str, Any], dict[str, str]]]


def _env(events: list[str] | None, url: str = "https://hooks.example.com/x") -> EnvironmentConfig:
    entry: dict[str, Any] = {"name": "ops", "type": "webhook", "url": url}
    if events is not None:
        entry["events"] = events
    return EnvironmentConfig.model_validate(
        {
            "name": "fw-prod",
            "health": {"notify": [entry]},
            "secrets": {"health": {"u": SECRET_VALUE}},
        }
    )


class _Harness:
    def __init__(self, env: EnvironmentConfig | Exception) -> None:
        self.sent: Sent = []
        self.loads = 0
        self.fail: Exception | None = None
        self._env = env
        self.out = io.StringIO()
        self.notifier = EventNotifier(self._load, Console(file=self.out, width=200), self._post)

    def _load(self, name: str) -> EnvironmentConfig:
        self.loads += 1
        if isinstance(self._env, Exception):
            raise self._env
        return self._env

    def _post(self, url: str, body: bytes, headers: Mapping[str, str], timeout: int) -> None:
        if self.fail is not None:
            raise self.fail
        self.sent.append((url, json.loads(body), dict(headers)))


def _event(event_type: EventType, data: dict[str, Any] | None = None) -> Event:
    return Event(event_type, "fw-prod", data or {})


def test_subscribe_registers_exactly_the_notify_events() -> None:
    manager = EventManager()
    notifier = EventNotifier(lambda n: _env(None), Console(file=io.StringIO()))
    notifier.subscribe(manager)
    subscribed = {t for t in EventType if notifier.handle in manager._callbacks[t]}
    assert subscribed == {EventType(name) for name in get_args(NotifyEvent)}


def test_drift_event_reaches_an_opted_in_webhook_without_raw_output() -> None:
    h = _Harness(_env(["drift_detected"]))
    data = {
        "provider": "fw-prod",
        "changes": {
            "has_changes": True,
            "to_add": 1,
            "to_change": 2,
            "to_destroy": 3,
            "summary": "x",
            "raw_output": SENTINEL,
        },
    }
    h.notifier.handle(_event(EventType.DRIFT_DETECTED, data))
    ((url, payload, _),) = h.sent
    assert url == "https://hooks.example.com/x"
    assert payload["event"] == "drift_detected"
    assert payload["severity"] == "warning"
    assert payload["details"] == {
        "provider": "fw-prod",
        "to_add": 1,
        "to_change": 2,
        "to_destroy": 3,
    }
    assert SENTINEL not in json.dumps(payload)


def test_notifier_without_events_receives_nothing_and_resolves_nothing() -> None:
    h = _Harness(_env(None))
    with patch.object(event_notify, "resolve_notifiers") as resolve:
        h.notifier.handle(_event(EventType.AFTER_APPLY, {"deployment_id": 1, "results": {}}))
    resolve.assert_not_called()
    assert h.sent == []


def test_environment_is_loaded_and_resolved_once() -> None:
    h = _Harness(_env(["after_apply"]))
    with patch.object(
        event_notify, "resolve_notifiers", wraps=event_notify.resolve_notifiers
    ) as resolve:
        h.notifier.handle(_event(EventType.AFTER_APPLY, {"deployment_id": 1, "results": {}}))
        h.notifier.handle(_event(EventType.AFTER_APPLY, {"deployment_id": 2, "results": {}}))
    assert h.loads == 1
    assert resolve.call_count == 1
    assert len(h.sent) == 2


def test_unresolvable_secret_warns_once_and_never_raises() -> None:
    h = _Harness(_env(["after_apply"], url="secret://sops/health/missing"))
    for _ in range(2):
        h.notifier.handle(_event(EventType.AFTER_APPLY, {"results": {}}))
    output = h.out.getvalue()
    assert output.count("event notifications disabled for fw-prod") == 1
    assert SECRET_VALUE not in output
    assert h.sent == []


def test_delivery_failure_warns_emits_and_returns_normally() -> None:
    h = _Harness(_env(["after_apply"]))
    h.fail = RuntimeError("boom")
    with patch.object(event_notify, "emit_warning") as emit:
        h.notifier.handle(_event(EventType.AFTER_APPLY, {"results": {}}))
    assert "event notification failed: ops (https://hooks.example.com): RuntimeError" in (
        h.out.getvalue()
    )
    emit.assert_called_once_with("notify", "ops (https://hooks.example.com): RuntimeError")


def test_automated_events_are_skipped() -> None:
    h = _Harness(_env(["drift_detected", "after_apply"]))
    h.notifier.handle(_event(EventType.DRIFT_DETECTED, {"providers": ["a"], "automated": True}))
    h.notifier.handle(_event(EventType.AFTER_APPLY, {"results": {}, "automated": True}))
    assert h.sent == []
    assert h.loads == 0


def test_missing_settings_file_means_no_delivery_and_no_warning() -> None:
    h = _Harness(FileNotFoundError("nope"))
    h.notifier.handle(_event(EventType.AFTER_APPLY, {"results": {}}))
    assert h.sent == []
    assert h.out.getvalue() == ""


def test_unexpected_loader_error_warns_without_raising() -> None:
    h = _Harness(ValueError(SECRET_VALUE))
    h.notifier.handle(_event(EventType.AFTER_APPLY, {"results": {}}))
    assert "event notifications disabled for fw-prod: ValueError" in h.out.getvalue()
    assert SECRET_VALUE not in h.out.getvalue()


def test_apply_failed_error_text_is_scrubbed() -> None:
    h = _Harness(_env(["apply_failed"]))
    h.notifier.handle(
        _event(
            EventType.APPLY_FAILED,
            {"deployment_id": 7, "error": "failed https://u:pw@host.example.com/x"},
        )
    )
    ((_, payload, _),) = h.sent
    assert payload["severity"] == "error"
    assert "pw@" not in json.dumps(payload)
    assert payload["details"]["deployment_id"] == 7


@pytest.mark.parametrize(("level", "severity"), [("error", "error"), ("warning", "warning")])
def test_policy_violation_severity_follows_level(level: str, severity: str) -> None:
    msg = event_message(
        "policy_violation",
        "fw-prod",
        {"policy": "no-open-ssh", "resource": "rule-1", "level": level, "message": "bad"},
    )
    assert msg.severity == severity
    assert msg.details == {"policy": "no-open-ssh", "resource": "rule-1", "level": level}
    assert msg.message == "bad"


def test_policy_check_failed_counts() -> None:
    msg = event_message("policy_check_failed", "fw-prod", {"errors": 2, "warnings": 1})
    assert msg.severity == "error"
    assert msg.details == {"errors": 2, "warnings": 1}


def test_remediator_aggregate_drift_shape() -> None:
    msg = event_message(
        "drift_detected",
        "fw-prod",
        {"providers": ["proxmox", "fw-prod"], "changes": {"to_add": 1, "raw_output": SENTINEL}},
    )
    assert msg.details == {"providers": ["fw-prod", "proxmox"], "to_add": 1}


def test_after_apply_lists_sorted_providers_not_results() -> None:
    msg = event_message(
        "after_apply", "fw-prod", {"deployment_id": 3, "results": {"b": SENTINEL, "a": {}}}
    )
    assert msg.severity == "info"
    assert msg.details == {"deployment_id": 3, "providers": ["a", "b"]}
    assert SENTINEL not in json.dumps(msg.details)


def test_handle_swallows_unexpected_errors(tmp_path: Path) -> None:
    h = _Harness(_env(["after_apply"]))
    with patch.object(event_notify, "event_message", side_effect=RuntimeError("x")):
        h.notifier.handle(_event(EventType.AFTER_APPLY, {"results": {}}))
    assert h.sent == []
