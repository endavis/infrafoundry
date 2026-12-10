"""Delivery of health transitions (#1756). No network: ``post`` is injected."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError

import pytest

from infrafoundry.core.config.models import EnvironmentConfig, HealthNotifierConfig
from infrafoundry.core.health.notify import (
    EventMessage,
    HealthNotifyError,
    ResolvedNotifier,
    event_ntfy_request,
    event_webhook_request,
    ntfy_request,
    resolve_notifiers,
    send_event,
    send_transitions,
    webhook_request,
)
from infrafoundry.core.health.transitions import Transition

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
SECRET_VALUE = "resolved-secret-value-42"


def _transition(old: str | None = "ok", new: str = "offline") -> Transition:
    return Transition(
        "prod", "connectivity", "fw-prod", None, old, new, False, "scrubbed", T0, "r1"
    )


def _cfg(**kwargs: object) -> HealthNotifierConfig:
    base: dict[str, object] = {
        "name": "ops",
        "type": "webhook",
        "url": "https://hooks.example.com/x",
    }
    return HealthNotifierConfig.model_validate({**base, **kwargs})


def _env(**secrets: object) -> EnvironmentConfig:
    return EnvironmentConfig(name="prod", secrets={"health": dict(secrets)})


def test_webhook_payload_has_every_field() -> None:
    notifier = ResolvedNotifier("ops", "webhook", "https://hooks.example.com/x", {"X-A": "b"})
    url, body, headers = webhook_request(notifier, _transition(old=None))
    payload = json.loads(body)
    assert url == "https://hooks.example.com/x"
    assert payload == {
        "source": "infrafoundry",
        "event": "health.transition",
        "environment": "prod",
        "check": "connectivity",
        "provider": "fw-prod",
        "resource": None,
        "old_status": None,
        "new_status": "offline",
        "expected": False,
        "message": "scrubbed",
        "checked_at": T0.isoformat(),
        "run_id": "r1",
    }
    assert headers["Content-Type"] == "application/json"
    assert headers["X-A"] == "b"


def test_ntfy_failure_and_recovery() -> None:
    notifier = ResolvedNotifier("ops", "ntfy", "https://ntfy.example.com/t", token="tok")
    _, body, headers = ntfy_request(notifier, _transition())
    assert body == b"scrubbed"
    assert headers["Title"] == "[prod] connectivity fw-prod: ok -> offline"
    assert headers["Priority"] == "high"
    assert headers["Authorization"] == "Bearer tok"
    _, _, recovered = ntfy_request(notifier, _transition(old="offline", new="ok"))
    assert recovered["Priority"] == "default"


def test_ntfy_without_token_has_no_authorization() -> None:
    notifier = ResolvedNotifier("ops", "ntfy", "https://ntfy.example.com/t")
    _, _, headers = ntfy_request(notifier, _transition(old=None))
    assert "Authorization" not in headers
    assert headers["Title"].endswith("new -> offline")


def test_resolve_secret_uris_in_url_token_and_headers() -> None:
    env = _env(url="https://ntfy.example.com/t", token=SECRET_VALUE, hdr="h-value")
    cfg = _cfg(
        type="ntfy",
        url="secret://sops/health/url",
        token="secret://sops/health/token",
        headers={"X-Key": "secret://sops/health/hdr"},
    )
    (notifier,) = resolve_notifiers(env, [cfg])
    assert notifier.url == "https://ntfy.example.com/t"
    assert notifier.token == SECRET_VALUE
    assert notifier.headers == {"X-Key": "h-value"}
    assert SECRET_VALUE not in repr(notifier)


def test_unresolvable_uri_names_the_uri_not_a_value() -> None:
    cfg = _cfg(url="secret://sops/health/missing")
    with pytest.raises(HealthNotifyError) as err:
        resolve_notifiers(_env(other=SECRET_VALUE), [cfg])
    assert "ops" in str(err.value)
    assert SECRET_VALUE not in str(err.value)


def test_resolved_non_http_url_is_rejected() -> None:
    env = _env(url="file:///etc/passwd")
    with pytest.raises(HealthNotifyError, match="http"):
        resolve_notifiers(env, [_cfg(url="secret://sops/health/url")])


def test_send_returns_redacted_errors() -> None:
    notifiers = [ResolvedNotifier("ops", "webhook", "https://user:pw@hooks.example.com/path?k=v")]
    seen: list[tuple[str, int]] = []

    def post(url: str, body: bytes, headers: Mapping[str, str], timeout: int) -> None:
        seen.append((url, timeout))
        raise URLError("boom with https://user:pw@hooks.example.com/path?k=v")

    errors = send_transitions(notifiers, [_transition()], post=post)
    assert errors == ["ops (https://hooks.example.com): connection failed"]
    assert len(seen) == 1


def test_send_reports_http_errors_and_continues() -> None:
    notifiers = [
        ResolvedNotifier("a", "webhook", "https://hooks.example.com/a"),
        ResolvedNotifier("b", "ntfy", "https://ntfy.example.com/b"),
    ]
    calls: list[str] = []

    def post(url: str, body: bytes, headers: Mapping[str, str], timeout: int) -> None:
        calls.append(url)
        if "hooks" in url:
            raise HTTPError(url, 500, "err", None, None)  # type: ignore[arg-type]

    errors = send_transitions(notifiers, [_transition()], post=post)
    assert errors == ["a (https://hooks.example.com): HTTP error 500"]
    assert len(calls) == 2


def test_send_with_no_transitions_posts_nothing() -> None:
    def post(url: str, body: bytes, headers: Mapping[str, str], timeout: int) -> None:
        raise AssertionError("must not post")

    assert (
        send_transitions([ResolvedNotifier("a", "webhook", "https://x.example.com")], [], post=post)
        == []
    )


def _message(severity: str = "warning", event: str = "drift_detected") -> EventMessage:
    return EventMessage(
        event=event,
        environment="prod",
        severity=severity,  # type: ignore[arg-type]
        title="Drift detected",
        message="Drift detected in prod",
        details={"provider": "fw-prod", "to_add": 1},
    )


def test_resolve_fills_events() -> None:
    env = _env(url="https://hooks.example.com/x")
    (notifier,) = resolve_notifiers(
        env, [_cfg(url="secret://sops/health/url", events=["after_apply", "drift_detected"])]
    )
    assert notifier.events == frozenset({"after_apply", "drift_detected"})


def test_event_webhook_payload_has_exactly_the_documented_keys() -> None:
    notifier = ResolvedNotifier("ops", "webhook", "https://hooks.example.com/x", {"X-A": "b"})
    url, body, headers = event_webhook_request(notifier, _message(), now=T0)
    assert url == "https://hooks.example.com/x"
    assert json.loads(body) == {
        "source": "infrafoundry",
        "event": "drift_detected",
        "environment": "prod",
        "severity": "warning",
        "title": "Drift detected",
        "message": "Drift detected in prod",
        "details": {"provider": "fw-prod", "to_add": 1},
        "occurred_at": T0.isoformat(),
    }
    assert headers == {"Content-Type": "application/json", "X-A": "b"}


@pytest.mark.parametrize(
    ("severity", "priority", "tags"),
    [
        ("error", "high", "x"),
        ("warning", "default", "warning"),
        ("info", "default", "white_check_mark"),
    ],
)
def test_event_ntfy_headers_follow_severity(severity: str, priority: str, tags: str) -> None:
    notifier = ResolvedNotifier("ops", "ntfy", "https://ntfy.example.com/t", token="tok")
    _, body, headers = event_ntfy_request(notifier, _message(severity))
    assert body == b"Drift detected in prod"
    assert headers["Title"] == "[prod] Drift detected"
    assert headers["Priority"] == priority
    assert headers["Tags"] == tags
    assert headers["Authorization"] == "Bearer tok"


def test_event_ntfy_without_token_has_no_authorization() -> None:
    notifier = ResolvedNotifier("ops", "ntfy", "https://ntfy.example.com/t", {"X-K": "v"})
    _, _, headers = event_ntfy_request(notifier, _message())
    assert "Authorization" not in headers
    assert headers["X-K"] == "v"


def test_send_event_posts_only_to_subscribed_notifiers() -> None:
    notifiers = [
        ResolvedNotifier(
            "a", "webhook", "https://hooks.example.com/a", events=frozenset({"drift_detected"})
        ),
        ResolvedNotifier(
            "b", "webhook", "https://hooks.example.com/b", events=frozenset({"after_apply"})
        ),
        ResolvedNotifier("c", "webhook", "https://hooks.example.com/c"),
    ]
    urls: list[str] = []

    def post(url: str, body: bytes, headers: Mapping[str, str], timeout: int) -> None:
        urls.append(url)

    assert send_event(notifiers, _message(), post=post) == []
    assert urls == ["https://hooks.example.com/a"]


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (HTTPError("https://x", 503, "err", None, None), "HTTP error 503"),  # type: ignore[arg-type]
        (URLError("boom"), "connection failed"),
        (TimeoutError(), "timed out"),
    ],
)
def test_send_event_returns_redacted_errors(exc: Exception, expected: str) -> None:
    notifiers = [
        ResolvedNotifier(
            "ops",
            "webhook",
            "https://user:pw@hooks.example.com/path?k=v",
            events=frozenset({"drift_detected"}),
        )
    ]

    def post(url: str, body: bytes, headers: Mapping[str, str], timeout: int) -> None:
        raise exc

    assert send_event(notifiers, _message(), post=post) == [
        f"ops (https://hooks.example.com): {expected}"
    ]
