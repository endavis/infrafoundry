"""Every configured event handler failure follows ``continue_on_error`` (#2035)."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import pytest

from infrafoundry.core.events import EventAbortedError, EventType
from infrafoundry.core.events.bus import UnifiedEventBus
from infrafoundry.core.events.context import Event, EventContext, EventResult
from infrafoundry.core.events.handlers.base import BaseHandler
from infrafoundry.core.events.handlers.python import PythonHandler
from infrafoundry.core.events.handlers.script import ScriptHandler
from infrafoundry.core.events.handlers.webhook import WebhookHandler

_URL = "https://hooks.example.com/dummy-2035"
_FOLLOWS = pytest.mark.parametrize(
    ("continue_on_error", "expected"), [(False, True), (True, False)]
)


def _ctx(event_type: EventType = EventType.RESOURCE_CREATED) -> EventContext:
    return EventContext(event_type=event_type, environment="dev")


def _script(tmp_path: Path, script: str, continue_on_error: bool) -> ScriptHandler:
    config = {"type": "script", "script": script, "continue_on_error": continue_on_error}
    return ScriptHandler(config, config_base_dir=tmp_path)


def _ok_script(tmp_path: Path) -> str:
    script = tmp_path / "ok.sh"
    script.write_text("#!/bin/sh\nexit 0\n")
    script.chmod(0o755)
    return str(script)


@_FOLLOWS
class TestScriptFailuresFollowContinueOnError:
    def test_script_not_found(
        self, tmp_path: Path, continue_on_error: bool, expected: bool
    ) -> None:
        handler = _script(tmp_path, str(tmp_path / "gone.sh"), continue_on_error)

        result = handler.execute(_ctx())

        assert "not found" in (result.reason or "")
        assert result.abort is expected

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bit")
    def test_script_not_executable(
        self, tmp_path: Path, continue_on_error: bool, expected: bool
    ) -> None:
        plain = tmp_path / "plain.sh"
        plain.write_text("#!/bin/sh\nexit 0\n")
        plain.chmod(0o644)

        result = _script(tmp_path, str(plain), continue_on_error).execute(_ctx())

        assert "not executable" in (result.reason or "")
        assert result.abort is expected

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bit")
    def test_permission_denied(
        self, tmp_path: Path, continue_on_error: bool, expected: bool
    ) -> None:
        handler = _script(tmp_path, _ok_script(tmp_path), continue_on_error)

        with patch("subprocess.Popen", side_effect=PermissionError("denied")):
            result = handler.execute(_ctx())

        assert "Permission denied" in (result.reason or "")
        assert result.abort is expected

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bit")
    def test_os_error(self, tmp_path: Path, continue_on_error: bool, expected: bool) -> None:
        handler = _script(tmp_path, _ok_script(tmp_path), continue_on_error)

        with patch("subprocess.Popen", side_effect=OSError("boom")):
            result = handler.execute(_ctx())

        assert "OS error" in (result.reason or "")
        assert result.abort is expected


@_FOLLOWS
class TestPythonFailuresFollowContinueOnError:
    @staticmethod
    def _handler(continue_on_error: bool) -> PythonHandler:
        return PythonHandler(
            {"type": "python", "module": "x.y", "continue_on_error": continue_on_error}
        )

    def test_import_error(self, continue_on_error: bool, expected: bool) -> None:
        with patch("importlib.import_module", side_effect=ImportError("nope")):
            result = self._handler(continue_on_error).execute(_ctx())

        assert not result.success
        assert result.abort is expected

    def test_function_not_found(self, continue_on_error: bool, expected: bool) -> None:
        with patch("importlib.import_module", return_value=MagicMock(spec=[])):
            result = self._handler(continue_on_error).execute(_ctx())

        assert "Function not found" in (result.reason or "")
        assert result.abort is expected

    def test_function_raises(self, continue_on_error: bool, expected: bool) -> None:
        module = MagicMock()
        module.handle.side_effect = RuntimeError("bad")
        with patch("importlib.import_module", return_value=module):
            result = self._handler(continue_on_error).execute(_ctx())

        assert "Handler error" in (result.reason or "")
        assert result.abort is expected

    def test_function_returns_failed_result(self, continue_on_error: bool, expected: bool) -> None:
        module = MagicMock()
        module.handle.return_value = EventResult(success=False, reason="no")
        with patch("importlib.import_module", return_value=module):
            result = self._handler(continue_on_error).execute(_ctx())

        assert result.abort is expected

    def test_function_success_never_aborts(self, continue_on_error: bool, expected: bool) -> None:
        module = MagicMock()
        module.handle.return_value = EventResult(success=True)
        with patch("importlib.import_module", return_value=module):
            result = self._handler(continue_on_error).execute(_ctx())

        assert result.success
        assert not result.abort


@_FOLLOWS
class TestWebhookFailuresFollowContinueOnError:
    @pytest.mark.parametrize(
        "error",
        [
            HTTPError(_URL, 500, "Server Error", {}, None),  # type: ignore[arg-type]
            URLError("unreachable"),
            TimeoutError(),
            ValueError("odd"),
        ],
        ids=["http", "url", "timeout", "other"],
    )
    def test_request_failures(
        self, error: Exception, continue_on_error: bool, expected: bool
    ) -> None:
        handler = WebhookHandler(
            {"type": "webhook", "url": _URL, "continue_on_error": continue_on_error}
        )

        with patch("infrafoundry.core.events.handlers.webhook.urlopen", side_effect=error):
            result = handler.execute(_ctx())

        assert not result.success
        assert result.abort is expected


@_FOLLOWS
def test_bus_converts_a_raised_handler_exception(continue_on_error: bool, expected: bool) -> None:
    bus = UnifiedEventBus()
    handler = MagicMock(spec=BaseHandler)
    handler.name = "boom"
    handler.abort_on_failure = expected
    handler.execute.side_effect = RuntimeError("kaput")

    result = bus._execute_handler(handler, _ctx(), [])

    assert not result.success
    assert result.abort is expected


def test_bus_raised_exception_follows_real_handler_config() -> None:
    bus = UnifiedEventBus()
    bus.register_handler(EventType.BEFORE_APPLY, {"type": "python", "module": "x.y"})
    bus.register_handler(
        EventType.BEFORE_PLAN, {"type": "python", "module": "x.y", "continue_on_error": True}
    )
    with patch.object(PythonHandler, "execute", side_effect=RuntimeError("kaput")):
        with pytest.raises(EventAbortedError):
            bus.emit(_ctx(EventType.BEFORE_APPLY))
        results = bus.emit(_ctx(EventType.BEFORE_PLAN))

    assert results[0].success is False
    assert results[0].abort is False


def test_failing_on_create_handler_reports_abort_through_the_bus() -> None:
    """A missing script on RESOURCE_CREATED returns abort; the executor raises on it."""
    bus = UnifiedEventBus()
    bus.register_handler(EventType.RESOURCE_CREATED, {"type": "script", "script": "gone.sh"})

    results = bus.emit(_ctx(EventType.RESOURCE_CREATED))

    assert [r.abort for r in results] == [True]


def test_subscriber_failures_stay_non_fatal() -> None:
    """Audit, notification and health subscribers use callbacks; their errors never abort."""
    bus = UnifiedEventBus()
    seen: list[Event] = []

    def broken(event: Event) -> None:
        raise RuntimeError("subscriber down")

    bus.subscribe(EventType.BEFORE_APPLY, broken)
    bus.subscribe_all(seen.append)

    assert bus.emit(_ctx(EventType.BEFORE_APPLY)) == []
    assert len(seen) == 1


def test_subscribers_still_see_an_aborted_event() -> None:
    bus = UnifiedEventBus()
    seen: list[Event] = []
    bus.subscribe(EventType.BEFORE_APPLY, seen.append)
    bus.register_handler(EventType.BEFORE_APPLY, {"type": "script", "script": "gone.sh"})

    with pytest.raises(EventAbortedError):
        bus.emit(_ctx(EventType.BEFORE_APPLY))

    assert len(seen) == 1


def test_failure_on_non_abortable_event_does_not_raise() -> None:
    """Error-handling events (APPLY_FAILED, PLAN_FAILED) never hide the original error."""
    bus = UnifiedEventBus()
    bus.register_handler(EventType.APPLY_FAILED, {"type": "script", "script": "gone.sh"})

    results = bus.emit(_ctx(EventType.APPLY_FAILED))

    assert results[0].abort is True
    assert results[0].success is False


# ---------------------------------------------------------------------------
# Webhook errors name the header, not its value
# ---------------------------------------------------------------------------

_DUMMY_VALUE = "dummy-header-value-2035\nX-Extra: more"
_DUMMY_TOKEN = "dummy-header-value-2035"


def _secret_loader() -> MagicMock:
    from infrafoundry.core.config.models import EnvironmentConfig

    secrets = {"hook": {"url": _URL, "token": _DUMMY_VALUE}}
    return MagicMock(return_value=EnvironmentConfig(name="dev", secrets=secrets))


def _no_value_anywhere(text: str) -> bool:
    return _DUMMY_TOKEN not in text and "X-Extra" not in text


@_FOLLOWS
def test_webhook_header_with_line_break_is_rejected_by_name(
    continue_on_error: bool, expected: bool, caplog: pytest.LogCaptureFixture
) -> None:
    handler = WebhookHandler(
        {
            "type": "webhook",
            "url": _URL,
            "headers": {"Authorization": "secret://env_secrets/hook/token"},
            "continue_on_error": continue_on_error,
        },
        env_config_loader=_secret_loader(),
    )
    urlopen = MagicMock()

    with (
        caplog.at_level("DEBUG"),
        patch("infrafoundry.core.events.handlers.webhook.urlopen", urlopen),
    ):
        result = handler.execute(_ctx())

    urlopen.assert_not_called()
    assert not result.success
    assert result.abort is expected
    assert "'Authorization'" in (result.reason or "")
    for text in (result.reason or "", result.stderr, result.stdout, str(result), caplog.text):
        assert _no_value_anywhere(text)


def test_webhook_raised_error_reports_only_the_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    handler = WebhookHandler(
        {"type": "webhook", "url": _URL, "headers": {"X-Token": "plain"}},
    )
    failing = MagicMock(side_effect=ValueError(f"Invalid header value {_DUMMY_VALUE!r}"))

    with (
        caplog.at_level("DEBUG"),
        patch("infrafoundry.core.events.handlers.webhook.urlopen", failing),
    ):
        result = handler.execute(_ctx())

    assert result.reason == "Webhook error: ValueError for https://hooks.example.com"
    assert _no_value_anywhere(caplog.text + str(result))


def test_bus_does_not_echo_a_webhook_exception_message(
    caplog: pytest.LogCaptureFixture,
) -> None:

    from rich.console import Console

    out = io.StringIO()
    bus = UnifiedEventBus(console=Console(file=out, force_terminal=False))
    bus.register_handler(EventType.BEFORE_APPLY, {"type": "webhook", "url": _URL})

    with (
        caplog.at_level("DEBUG"),
        patch.object(WebhookHandler, "execute", side_effect=ValueError(f"bad {_DUMMY_VALUE!r}")),
        pytest.raises(EventAbortedError) as raised,
    ):
        bus.emit(_ctx(EventType.BEFORE_APPLY))

    shown = out.getvalue() + caplog.text + str(raised.value) + str(raised.value.result)
    assert "Handler error: ValueError" in str(raised.value)
    assert _no_value_anywhere(shown)


# ---------------------------------------------------------------------------
# Handlers that cannot be built
# ---------------------------------------------------------------------------


def _resource(events: dict[str, Any]) -> MagicMock:
    res = MagicMock()
    res.events = events
    return res


def test_load_config_records_an_unbuildable_handler_and_it_aborts() -> None:
    bus = UnifiedEventBus()
    bus.load_config({"on_create": [{"type": "bogus"}]})

    with pytest.raises(EventAbortedError, match="Cannot build handler"):
        bus.raise_on_invalid_handlers()


def test_load_config_unbuildable_handler_with_continue_on_error_is_skipped() -> None:
    bus = UnifiedEventBus()
    bus.load_config({"on_create": [{"type": "bogus", "continue_on_error": True}]})

    bus.raise_on_invalid_handlers()


def test_clear_handlers_forgets_unbuildable_handlers() -> None:
    bus = UnifiedEventBus()
    bus.load_config({"on_create": [{"type": "bogus"}]})
    bus.clear_handlers()

    bus.raise_on_invalid_handlers()


def test_check_resource_handlers_rejects_a_missing_required_key() -> None:
    bus = UnifiedEventBus()

    with pytest.raises(EventAbortedError, match="Cannot build handler"):
        bus.check_resource_handlers([_resource({"on_create": [{"type": "script"}]})])


def test_check_resource_handlers_honours_continue_on_error_and_skips_destroy() -> None:
    bus = UnifiedEventBus()
    bus.check_resource_handlers(
        [
            _resource({"on_create": [{"type": "script", "continue_on_error": True}]}),
            _resource({"on_destroy": [{"type": "script"}]}),
            _resource({"on_update": [{"type": "script", "script": "x.sh"}]}),
        ]
    )


# ---------------------------------------------------------------------------
# Destroy handlers (#2034)
# ---------------------------------------------------------------------------


def test_check_resource_handlers_leaves_destroy_handlers_alone_by_default() -> None:
    bus = UnifiedEventBus()

    bus.check_resource_handlers([_resource({"on_destroy": [{"type": "script"}]})])


def test_check_resource_handlers_destroy_checks_only_destroy_handlers() -> None:
    bus = UnifiedEventBus()
    resources = [_resource({"on_create": [{"type": "script"}]})]

    bus.check_resource_handlers(resources, destroy=True)

    for key in ("on_destroy", "on_destroying"):
        with pytest.raises(EventAbortedError, match="Cannot build handler"):
            bus.check_resource_handlers([_resource({key: [{"type": "script"}]})], destroy=True)


def test_check_resource_handlers_destroy_follows_continue_on_error() -> None:
    bus = UnifiedEventBus()

    bus.check_resource_handlers(
        [_resource({"on_destroy": [{"type": "script", "continue_on_error": True}]})], destroy=True
    )


def test_raise_on_invalid_handlers_can_be_limited_to_event_types() -> None:
    bus = UnifiedEventBus()
    bus.load_config({"on_create": [{"type": "bogus"}]})

    bus.raise_on_invalid_handlers([EventType.RESOURCE_DELETED])
    with pytest.raises(EventAbortedError):
        bus.raise_on_invalid_handlers([EventType.RESOURCE_CREATED])
