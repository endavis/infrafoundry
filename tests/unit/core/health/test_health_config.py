"""The ``health:`` section of settings.yaml (#1756)."""

from __future__ import annotations

from typing import Any, get_args

import pytest
from pydantic import ValidationError

from infrafoundry.core.config.models import (
    EnvironmentConfig,
    HealthConfig,
    NotifyEvent,
    interval_seconds,
)
from infrafoundry.core.events import EventType


def _health(**kwargs: Any) -> HealthConfig:
    return HealthConfig.model_validate(kwargs)


@pytest.mark.parametrize(
    ("text", "seconds"), [("60s", 60), ("5m", 300), ("1h", 3600), ("1d", 86400)]
)
def test_interval_accepts(text: str, seconds: int) -> None:
    assert interval_seconds(text) == seconds


@pytest.mark.parametrize("text", ["0m", "5x", "30s", "m", "", "-5m", "5"])
def test_interval_rejects(text: str) -> None:
    with pytest.raises(ValueError, match="interval"):
        interval_seconds(text)


def test_check_interval_validated() -> None:
    assert _health(checks={"connectivity": {"interval": "5m"}}).checks["connectivity"].interval
    with pytest.raises(ValidationError):
        _health(checks={"connectivity": {"interval": "10s"}})


def test_environment_health_defaults_to_none() -> None:
    assert EnvironmentConfig(name="prod").health is None


def test_notifier_names_must_be_unique() -> None:
    entry = {"name": "ops", "type": "ntfy", "url": "https://ntfy.example.com/t"}
    with pytest.raises(ValidationError, match="duplicate notifier"):
        _health(notify=[entry, entry])


def test_notifier_name_pattern_and_url_scheme() -> None:
    with pytest.raises(ValidationError):
        _health(notify=[{"name": "Bad Name", "type": "webhook", "url": "https://x.example.com"}])
    with pytest.raises(ValidationError, match="url must start"):
        _health(notify=[{"name": "ops", "type": "webhook", "url": "file:///etc/passwd"}])
    ok = _health(notify=[{"name": "ops", "type": "webhook", "url": "secret://sops/h/url"}])
    assert ok.notify[0].timeout == 10


def test_token_only_for_ntfy() -> None:
    with pytest.raises(ValidationError, match="only valid for an ntfy"):
        _health(
            notify=[
                {
                    "name": "ops",
                    "type": "webhook",
                    "url": "https://hooks.example.com/x",
                    "token": "t",
                }
            ]
        )
    ntfy = {"name": "ops", "type": "ntfy", "url": "https://ntfy.example.com/t", "token": "t"}
    assert _health(notify=[ntfy]).notify[0].token == "t"


@pytest.mark.parametrize("timeout", [0, 61])
def test_timeout_bounds(timeout: int) -> None:
    with pytest.raises(ValidationError):
        _health(
            notify=[
                {
                    "name": "ops",
                    "type": "webhook",
                    "url": "https://hooks.example.com/x",
                    "timeout": timeout,
                }
            ]
        )


def test_mute_needs_until_or_daily() -> None:
    with pytest.raises(ValidationError, match="until or daily"):
        _health(mute=[{"target": "fw-prod"}])


def test_mute_until_must_be_timezone_aware() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        _health(mute=[{"until": "2026-01-01T06:00:00"}])
    rule = _health(mute=[{"until": "2026-01-01T06:00:00+00:00"}]).mute[0]
    assert rule.until is not None
    assert rule.until.utcoffset() is not None


@pytest.mark.parametrize("daily", ["25:00-02:00", "23:00", "2300-0200", "23:00-02:60"])
def test_mute_daily_format(daily: str) -> None:
    with pytest.raises(ValidationError, match="daily"):
        _health(mute=[{"daily": daily}])


def test_mute_daily_accepts_wrapping_window() -> None:
    assert _health(mute=[{"daily": "23:00-02:00"}]).mute[0].daily == "23:00-02:00"


def _entry(**kwargs: Any) -> dict[str, Any]:
    return {"name": "ops", "type": "webhook", "url": "https://hooks.example.com/x", **kwargs}


def test_notifier_events_default_to_empty() -> None:
    assert _health(notify=[_entry()]).notify[0].events == []


def test_notifier_events_accepts_a_valid_list() -> None:
    cfg = _health(notify=[_entry(events=["drift_detected", "after_apply"])])
    assert cfg.notify[0].events == ["drift_detected", "after_apply"]


def test_notifier_events_rejects_an_unknown_name() -> None:
    with pytest.raises(ValidationError):
        _health(notify=[_entry(events=["before_plan"])])


def test_notifier_events_rejects_duplicates() -> None:
    with pytest.raises(ValidationError, match="duplicates"):
        _health(notify=[_entry(events=["after_apply", "after_apply"])])


def test_every_notify_event_is_an_event_type() -> None:
    assert {EventType(name) for name in get_args(NotifyEvent)}
