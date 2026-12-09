"""Tests for secret:// resolution in the webhook handler's url and headers (#1836)."""

import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.events import EventType
from infrafoundry.core.events.bus import UnifiedEventBus
from infrafoundry.core.events.context import EventContext
from infrafoundry.core.events.handlers.webhook import WebhookHandler

_FAKE_URL = "https://hooks.example.com/services/dummy-path-1836"
_FAKE_TOKEN = "dummy-token-1836"
_SECRETS = {"hook": {"url": _FAKE_URL, "token": _FAKE_TOKEN}}


def _loader() -> MagicMock:
    return MagicMock(return_value=EnvironmentConfig(name="dev", secrets=_SECRETS))


def _ctx() -> EventContext:
    return EventContext(event_type=EventType.AFTER_APPLY, environment="dev")


def _handler(loader: Any = None, **config: Any) -> WebhookHandler:
    return WebhookHandler(
        {"type": "webhook", "url": "secret://env_secrets/hook/url", **config},
        env_config_loader=loader,
    )


def _fake_urlopen() -> MagicMock:
    response = MagicMock()
    response.read.return_value = b"ok"
    response.status = 200
    response.__enter__.return_value = response
    return MagicMock(return_value=response)


@pytest.mark.unit
class TestWebhookSecretUris:
    def test_url_and_header_resolved(self) -> None:
        urlopen = _fake_urlopen()
        handler = _handler(
            _loader(), headers={"Authorization": "secret://env_secrets/hook/token", "X-A": "b"}
        )
        with patch("infrafoundry.core.events.handlers.webhook.urlopen", urlopen):
            result = handler.execute(_ctx())
        assert result.success
        req = urlopen.call_args.args[0]
        assert req.full_url == _FAKE_URL
        assert req.get_header("Authorization") == _FAKE_TOKEN
        assert req.get_header("X-a") == "b"

    def test_plain_values_unchanged_and_loader_unused(self) -> None:
        urlopen = _fake_urlopen()
        loader = _loader()
        handler = _handler(loader, url="https://example.com/x", headers={"X-A": "plain"})
        with patch("infrafoundry.core.events.handlers.webhook.urlopen", urlopen):
            assert handler.execute(_ctx()).success
        req = urlopen.call_args.args[0]
        assert req.full_url == "https://example.com/x"
        assert req.get_header("X-a") == "plain"
        loader.assert_not_called()

    def test_validate_config_accepts_secret_url(self) -> None:
        assert _handler(_loader()).validate_config() == []

    @pytest.mark.parametrize("field", ["url", "header"])
    def test_unresolvable_fails_without_sending(self, field: str) -> None:
        urlopen = _fake_urlopen()
        missing = "secret://env_secrets/nope/value"
        if field == "url":
            handler = _handler(_loader(), url=missing)
            expected = f"webhook 'url': '{missing}'"
        else:
            handler = _handler(_loader(), headers={"Authorization": missing})
            expected = f"webhook header 'Authorization': '{missing}'"
        with patch("infrafoundry.core.events.handlers.webhook.urlopen", urlopen):
            result = handler.execute(_ctx())
        assert not result.success
        assert expected in (result.reason or "")
        urlopen.assert_not_called()

    def test_no_loader_fails_without_sending(self) -> None:
        urlopen = _fake_urlopen()
        with patch("infrafoundry.core.events.handlers.webhook.urlopen", urlopen):
            result = _handler(None).execute(_ctx())
        assert not result.success
        urlopen.assert_not_called()

    @pytest.mark.parametrize(("continue_on_error", "abort"), [(False, True), (True, False)])
    def test_abort_follows_continue_on_error(self, continue_on_error: bool, abort: bool) -> None:
        handler = _handler(_loader(), url="secret://env_secrets/nope/x")
        handler.config["continue_on_error"] = continue_on_error
        result = handler.execute(_ctx())
        assert not result.success
        assert result.abort is abort

    def test_error_and_logs_never_carry_values(self, caplog: pytest.LogCaptureFixture) -> None:
        handler = _handler(_loader(), headers={"Authorization": "secret://env_secrets/hook/token"})
        failing = MagicMock(side_effect=ValueError(f"bad url {_FAKE_URL} {_FAKE_TOKEN}"))
        with (
            caplog.at_level(logging.DEBUG),
            patch("infrafoundry.core.events.handlers.webhook.urlopen", failing),
        ):
            result = handler.execute(_ctx())
        assert not result.success
        assert result.reason == "Webhook error: ValueError for https://hooks.example.com"
        for text in (result.reason or "", result.stderr, result.stdout, caplog.text, str(result)):
            assert _FAKE_TOKEN not in text
            assert "dummy-path-1836" not in text

    def test_bus_wires_loader(self, tmp_path: Any) -> None:
        loader = _loader()
        bus = UnifiedEventBus(config_base_dir=tmp_path, env_config_loader=loader)
        handler = bus._create_handler({"type": "webhook", "url": "https://example.com"})
        assert isinstance(handler, WebhookHandler)
        assert handler.env_config_loader is loader
