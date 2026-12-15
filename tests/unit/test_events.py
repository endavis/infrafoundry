"""Unit tests for EventManager and event handlers."""

import json
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Never
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.events import Event, EventHandlerError, EventManager, EventType
from infrafoundry.core.events.bus import UnifiedEventBus
from infrafoundry.core.events.context import EventContext, EventResult
from infrafoundry.core.events.handlers.script import (
    JUMPHOST_FORWARDED_ENV,
    ScriptHandler,
    _build_remote_bash,
    _EnvSecretError,
    _terminate_process_group,
)


@pytest.mark.unit
class TestEventManager:
    """Tests for EventManager."""

    def test_init(self) -> None:
        """Test EventManager initialization."""
        manager = EventManager()
        assert manager.handler_count() == 0

    def test_subscribe(self) -> None:
        """Test subscribing to events."""
        manager = EventManager()
        called = []

        def handler(event: Event) -> None:
            called.append(event.event_type)

        manager.subscribe(EventType.BEFORE_PLAN, handler)
        assert manager.handler_count(EventType.BEFORE_PLAN) == 1

    def test_emit_event(self) -> None:
        """Test emitting events."""
        manager = EventManager()
        events_received = []

        def handler(event: Event) -> None:
            events_received.append((event.event_type, event.environment, event.data))

        manager.subscribe(EventType.BEFORE_PLAN, handler)
        manager.emit_event(EventType.BEFORE_PLAN, "dev", {"resource": "test-vm"})

        assert len(events_received) == 1
        assert events_received[0][0] == EventType.BEFORE_PLAN
        assert events_received[0][1] == "dev"
        assert events_received[0][2]["resource"] == "test-vm"

    def test_global_handler(self) -> None:
        """Test global event handlers."""
        manager = EventManager()
        events = []

        def global_handler(event: Event) -> None:
            events.append(event.event_type)

        manager.subscribe_all(global_handler)

        manager.emit_event(EventType.BEFORE_PLAN, "dev", {})
        manager.emit_event(EventType.AFTER_APPLY, "prod", {})

        assert len(events) == 2
        assert EventType.BEFORE_PLAN in events
        assert EventType.AFTER_APPLY in events

    def test_multiple_handlers(self) -> None:
        """Test multiple handlers for same event."""
        manager = EventManager()
        calls = []

        def handler1(event: Event) -> None:
            calls.append("handler1")

        def handler2(event: Event) -> None:
            calls.append("handler2")

        manager.subscribe(EventType.BEFORE_PLAN, handler1)
        manager.subscribe(EventType.BEFORE_PLAN, handler2)

        manager.emit_event(EventType.BEFORE_PLAN, "dev", {})

        assert len(calls) == 2
        assert "handler1" in calls
        assert "handler2" in calls

    def test_handler_error_handling(self) -> None:
        """Test that handler errors don't stop other handlers."""
        manager = EventManager()
        calls = []

        def failing_handler(event: Event) -> Never:
            raise ValueError("Handler error")

        def working_handler(event: Event) -> None:
            calls.append("success")

        manager.subscribe(EventType.BEFORE_PLAN, failing_handler)
        manager.subscribe(EventType.BEFORE_PLAN, working_handler)

        # Should not raise exception
        manager.emit_event(EventType.BEFORE_PLAN, "dev", {})

        # Working handler should still be called
        assert "success" in calls

    def test_clear_handlers(self) -> None:
        """Test clearing all handlers."""
        manager = EventManager()

        def handler(event: Event) -> None:
            pass

        manager.subscribe(EventType.BEFORE_PLAN, handler)
        assert manager.handler_count(EventType.BEFORE_PLAN) == 1

        manager.clear()
        assert manager.handler_count(EventType.BEFORE_PLAN) == 0

    def test_event_object(self) -> None:
        """Test Event object creation."""
        event = Event(EventType.BEFORE_PLAN, "dev", {"key": "value"})
        assert event.event_type == EventType.BEFORE_PLAN
        assert event.environment == "dev"
        assert event.data["key"] == "value"

    def test_event_repr(self) -> None:
        """Test Event string representation."""
        event = Event(EventType.BEFORE_PLAN, "dev", {"resource": "vm-01"})
        repr_str = repr(event)
        assert "before_plan" in repr_str
        assert "dev" in repr_str

    def test_global_handler_error_handling(self) -> None:
        """Test that global handler errors don't stop other handlers."""
        manager = EventManager()
        calls = []

        def failing_global_handler(event: Event) -> Never:
            raise RuntimeError("Global handler error")

        def working_global_handler(event: Event) -> None:
            calls.append("global_success")

        manager.subscribe_all(failing_global_handler)
        manager.subscribe_all(working_global_handler)

        # Should not raise exception
        manager.emit_event(EventType.BEFORE_PLAN, "dev", {})

        # Working global handler should still be called
        assert "global_success" in calls

    def test_unsubscribe(self) -> None:
        """Test unsubscribing a handler from an event."""
        manager = EventManager()
        calls = []

        def handler1(event: Event) -> None:
            calls.append("handler1")

        def handler2(event: Event) -> None:
            calls.append("handler2")

        # Subscribe both handlers
        manager.subscribe(EventType.BEFORE_PLAN, handler1)
        manager.subscribe(EventType.BEFORE_PLAN, handler2)

        # Emit - both should be called
        manager.emit_event(EventType.BEFORE_PLAN, "dev", {})
        assert len(calls) == 2

        # Unsubscribe handler1
        calls.clear()
        manager.unsubscribe(EventType.BEFORE_PLAN, handler1)

        # Emit again - only handler2 should be called
        manager.emit_event(EventType.BEFORE_PLAN, "dev", {})
        assert len(calls) == 1
        assert "handler2" in calls
        assert "handler1" not in calls

    def test_handler_error_metadata(self) -> None:
        """Ensure EventHandlerError exposes handler name and message."""

        def failing_handler(event: Event) -> None:
            raise ValueError("boom")

        event = Event(EventType.BEFORE_PLAN, "dev")
        error = EventHandlerError(failing_handler, event, ValueError("boom"))
        assert "failing_handler" in str(error)
        assert error.handler_name.endswith("failing_handler")

    def test_unsubscribe_nonexistent_handler(self) -> None:
        """Test unsubscribing a handler that was never subscribed."""
        manager = EventManager()

        def handler(event: Event) -> None:
            pass

        # Should not raise exception when unsubscribing non-existent handler
        manager.unsubscribe(EventType.BEFORE_PLAN, handler)


@pytest.mark.unit
class TestScriptHandlerEnvironment:
    """Tests for ScriptHandler._prepare_environment."""

    def test_runner_env_var_injected_when_present(self, tmp_path: Path) -> None:
        """INFRAFOUNDRY_RUNNER is set when context.runner is provided."""
        handler = ScriptHandler({"script": "test.sh"}, config_base_dir=tmp_path)
        context = EventContext(
            event_type=EventType.RUNNER_COMPLETED,
            environment="dev",
            runner="terraform",
            provider="proxmox",
        )
        env = handler._prepare_environment(context, tmp_path)
        assert env["INFRAFOUNDRY_RUNNER"] == "terraform"

    def test_runner_env_var_omitted_when_none(self, tmp_path: Path) -> None:
        """INFRAFOUNDRY_RUNNER is not set when context.runner is None."""
        handler = ScriptHandler({"script": "test.sh"}, config_base_dir=tmp_path)
        context = EventContext(
            event_type=EventType.BEFORE_PLAN,
            environment="dev",
        )
        env = handler._prepare_environment(context, tmp_path)
        assert "INFRAFOUNDRY_RUNNER" not in env


_FAKE_SECRET = "dummy-secret-value-1833"


def _env_loader(secrets: dict[str, Any] | None = None, **kwargs: Any) -> MagicMock:
    """A loader returning an EnvironmentConfig with the given decrypted secrets."""
    from infrafoundry.core.config.models import EnvironmentConfig

    config = EnvironmentConfig(name="dev", secrets=secrets or {}, **kwargs)
    return MagicMock(return_value=config)


@pytest.mark.unit
class TestScriptHandlerSecretUriEnv:
    """secret:// values in a handler's env block resolve when it runs (#1833)."""

    def _ctx(self, **kwargs: Any) -> EventContext:
        return EventContext(event_type=EventType.AFTER_APPLY, environment="dev", **kwargs)

    def _handler(
        self, tmp_path: Path, env: dict[str, Any], loader: Any = None, **config: Any
    ) -> ScriptHandler:
        return ScriptHandler(
            {"script": "run.sh", "env": env, **config},
            config_base_dir=tmp_path,
            env_config_loader=loader,
        )

    def test_env_secrets_uri_resolves(self, tmp_path: Path) -> None:
        loader = _env_loader({"a": {"b": _FAKE_SECRET}})
        handler = self._handler(tmp_path, {"K": "secret://env_secrets/a/b"}, loader)

        env = handler._prepare_environment(self._ctx(), tmp_path)

        assert env["K"] == _FAKE_SECRET
        loader.assert_called_once_with("dev")

    def test_other_values_stay_unchanged(self, tmp_path: Path) -> None:
        loader = _env_loader({"a": {"b": _FAKE_SECRET}})
        env_block = {
            "PLAIN": "hello",
            "PARTWAY": "x secret://env_secrets/a/b",
            "URI": "secret://env_secrets/a/b",
        }
        handler = self._handler(tmp_path, env_block, loader)

        env = handler._prepare_environment(self._ctx(), tmp_path)

        assert env["PLAIN"] == "hello"
        assert env["PARTWAY"] == "x secret://env_secrets/a/b"
        assert env["URI"] == _FAKE_SECRET

    def test_loader_not_called_without_a_uri(self, tmp_path: Path) -> None:
        loader = _env_loader()
        handler = self._handler(tmp_path, {"PLAIN": "hello"}, loader)

        handler._prepare_environment(self._ctx(), tmp_path)

        loader.assert_not_called()

    def test_bitwarden_uri_resolves_and_closes_the_lookup(self, tmp_path: Path) -> None:
        from infrafoundry.secrets import environment as env_mod

        loader = _env_loader()
        handler = self._handler(tmp_path, {"K": "secret://bitwarden/item/field"}, loader)
        closed: list[bool] = []
        real_close = env_mod.SecretRefLookup.close

        def fake_lookup(self: Any, ref: str) -> str:
            assert ref == "secret://bitwarden/item/field"
            return _FAKE_SECRET

        def fake_close(self: Any) -> None:
            closed.append(True)
            real_close(self)

        with (
            patch.object(env_mod.SecretRefLookup, "lookup", fake_lookup),
            patch.object(env_mod.SecretRefLookup, "close", fake_close),
        ):
            env = handler._prepare_environment(self._ctx(), tmp_path)

        assert env["K"] == _FAKE_SECRET
        assert closed == [True]

    @pytest.mark.parametrize(
        ("uri", "loader_factory"),
        [
            ("secret://env_secrets/a/missing", lambda: _env_loader({"a": {"b": _FAKE_SECRET}})),
            ("secret://env/HOME", lambda: _env_loader({"a": {"b": _FAKE_SECRET}})),
            ("secret://bitwarden/item/field", lambda: _env_loader()),
            ("secret://env_secrets/a/b", lambda: None),
            ("secret://env_secrets/a/b", lambda: MagicMock(side_effect=RuntimeError(_FAKE_SECRET))),
        ],
        ids=["missing-path", "env-backend", "bitwarden-unconfigured", "no-loader", "loader-raises"],
    )
    @pytest.mark.parametrize("continue_on_error", [False, True])
    def test_unresolvable_uri_fails_the_handler(
        self,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
        uri: str,
        loader_factory: Any,
        continue_on_error: bool,
    ) -> None:
        marker = tmp_path / "ran"
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True)
        script = env_dir / "run.sh"
        script.write_text(f"#!/bin/bash\ntouch {marker}\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        handler = self._handler(
            tmp_path,
            {"MY_KEY": uri},
            loader_factory(),
            continue_on_error=continue_on_error,
        )

        with caplog.at_level("DEBUG"):
            result = handler.execute(self._ctx())

        assert result.success is False
        assert result.abort is (not continue_on_error)
        assert result.reason is not None
        assert "MY_KEY" in result.reason
        assert uri in result.reason
        assert _FAKE_SECRET not in result.reason
        assert not marker.exists()
        assert _FAKE_SECRET not in caplog.text

    def test_resolved_value_reaches_the_script_and_the_package_vars(self, tmp_path: Path) -> None:
        script_rel, out_file = _make_dump_env_script(tmp_path, "dump.sh")
        handler = ScriptHandler(
            {"script": str(script_rel), "env": {"MY_KEY": "secret://env_secrets/a/b"}},
            config_base_dir=tmp_path,
            env_config_loader=_env_loader({"a": {"b": _FAKE_SECRET}}),
        )
        context = self._ctx(package_variables={"automation_key": "secret://env_secrets/a/b"})

        result = handler.execute(context)

        assert result.success, result.reason
        dumped = _parse_env_dump(out_file)
        assert dumped["MY_KEY"] == _FAKE_SECRET
        # whole-URI package variables resolve too (#1852)
        assert dumped["INFRAFOUNDRY_VAR_automation_key"] == _FAKE_SECRET
        assert json.loads(dumped["INFRAFOUNDRY_PACKAGE_VARS"]) == {"automation_key": _FAKE_SECRET}
        assert _FAKE_SECRET not in result.stdout + result.stderr
        assert _FAKE_SECRET not in repr(result)

    def test_resolved_value_is_not_forwarded_to_the_jumphost(self, tmp_path: Path) -> None:
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True)
        script = env_dir / "run.sh"
        script.write_text("#!/bin/bash\necho hi\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        handler = self._handler(
            tmp_path,
            {"MY_KEY": "secret://env_secrets/a/b"},
            _env_loader({"a": {"b": _FAKE_SECRET}}),
        )
        run_result = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen,
        ):
            mock_popen.return_value = _make_fake_process(returncode=0)
            result = handler.execute(self._ctx(package_variables={"jumphost": "ansible@jump"}))

        assert result.success
        cmd = mock_popen.call_args[0][0]
        assert "MY_KEY" not in cmd[-1]
        assert _FAKE_SECRET not in " ".join(str(c) for c in cmd)

    def test_bus_passes_the_loader_to_script_handlers(self, tmp_path: Path) -> None:
        loader = _env_loader()
        bus = UnifiedEventBus(config_base_dir=tmp_path, env_config_loader=loader)

        handler = bus._create_handler({"type": "script", "script": "x.sh"})

        assert isinstance(handler, ScriptHandler)
        assert handler.env_config_loader is loader

    def test_bus_loader_can_be_set_after_construction(self, tmp_path: Path) -> None:
        bus = UnifiedEventBus(config_base_dir=tmp_path)
        assert bus.env_config_loader is None
        loader = _env_loader()
        bus.env_config_loader = loader

        handler = bus._create_handler({"type": "script", "script": "x.sh"})

        assert isinstance(handler, ScriptHandler)
        assert handler.env_config_loader is loader


def _make_dump_env_script(tmp_path: Path, name: str) -> tuple[Path, Path]:
    """Create an executable script that dumps its environment to a file.

    Returns:
        (script_rel_path, output_file_path) where ``script_rel_path`` is the
        filename relative to ``envs/dev/`` and ``output_file_path`` is the
        absolute path the script writes to.
    """
    env_dir = tmp_path / "envs" / "dev"
    env_dir.mkdir(parents=True, exist_ok=True)
    out_file = tmp_path / "env-dump.txt"
    script = env_dir / name
    script.write_text(f"#!/bin/bash\nenv > {out_file}\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return Path(name), out_file


def _parse_env_dump(path: Path) -> dict[str, str]:
    """Parse a file produced by ``env`` into a dict."""
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            result[k] = v
    return result


@pytest.mark.unit
class TestScriptHandlerInventoryInjection:
    """Tests for INFRAFOUNDRY_INVENTORY / INFRAFOUNDRY_PACKAGE_DIR injection from _package_dir."""

    def test_injects_inventory_env_when_package_dir_has_generated_inventory(
        self, tmp_path: Path
    ) -> None:
        """INFRAFOUNDRY_INVENTORY is set when _package_dir contains .generated-inventory.yml."""
        script_rel, out_file = _make_dump_env_script(tmp_path, "dump.sh")

        # Create a fake package dir with a generated inventory file
        pkg_dir = tmp_path / "envs" / "dev" / "proxmox" / "my-pkg"
        pkg_dir.mkdir(parents=True, exist_ok=True)
        inventory_path = pkg_dir / ".generated-inventory.yml"
        inventory_path.write_text("groups: {}\n")

        handler = ScriptHandler(
            {"script": str(script_rel), "_package_dir": str(pkg_dir)},
            config_base_dir=tmp_path,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)
        assert result.success, result.reason

        env = _parse_env_dump(out_file)
        assert env.get("INFRAFOUNDRY_INVENTORY") == str(inventory_path)

    def test_does_not_inject_inventory_when_file_missing(self, tmp_path: Path) -> None:
        """INFRAFOUNDRY_INVENTORY is not set when _package_dir has no inventory file."""
        script_rel, out_file = _make_dump_env_script(tmp_path, "dump-no-inv.sh")

        pkg_dir = tmp_path / "envs" / "dev" / "proxmox" / "no-inv-pkg"
        pkg_dir.mkdir(parents=True, exist_ok=True)
        # No .generated-inventory.yml created

        handler = ScriptHandler(
            {"script": str(script_rel), "_package_dir": str(pkg_dir)},
            config_base_dir=tmp_path,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)
        assert result.success, result.reason

        env = _parse_env_dump(out_file)
        assert "INFRAFOUNDRY_INVENTORY" not in env

    def test_does_not_inject_inventory_when_package_dir_absent(self, tmp_path: Path) -> None:
        """INFRAFOUNDRY_INVENTORY is unset when config has no _package_dir (env-level handler)."""
        script_rel, out_file = _make_dump_env_script(tmp_path, "dump-no-pkg.sh")

        handler = ScriptHandler(
            {"script": str(script_rel)},
            config_base_dir=tmp_path,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)
        assert result.success, result.reason

        env = _parse_env_dump(out_file)
        assert "INFRAFOUNDRY_INVENTORY" not in env

    def test_injects_package_dir_env_when_package_dir_configured(self, tmp_path: Path) -> None:
        """INFRAFOUNDRY_PACKAGE_DIR is set to the configured _package_dir."""
        script_rel, out_file = _make_dump_env_script(tmp_path, "dump-pkg-dir.sh")

        pkg_dir = tmp_path / "envs" / "dev" / "proxmox" / "some-pkg"
        pkg_dir.mkdir(parents=True, exist_ok=True)

        handler = ScriptHandler(
            {"script": str(script_rel), "_package_dir": str(pkg_dir)},
            config_base_dir=tmp_path,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)
        assert result.success, result.reason

        env = _parse_env_dump(out_file)
        assert env.get("INFRAFOUNDRY_PACKAGE_DIR") == str(pkg_dir)

    def test_does_not_inject_package_dir_when_not_configured(self, tmp_path: Path) -> None:
        """INFRAFOUNDRY_PACKAGE_DIR is unset when config has no _package_dir."""
        script_rel, out_file = _make_dump_env_script(tmp_path, "dump-no-pkg-dir.sh")

        handler = ScriptHandler(
            {"script": str(script_rel)},
            config_base_dir=tmp_path,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)
        assert result.success, result.reason

        env = _parse_env_dump(out_file)
        assert "INFRAFOUNDRY_PACKAGE_DIR" not in env


def _make_script(tmp_path: Path, name: str, content: str) -> Path:
    """Create an executable script in the expected directory structure.

    Args:
        tmp_path: Pytest temporary directory
        name: Script filename
        content: Script content

    Returns:
        Path to the script relative to envs/dev/
    """
    env_dir = tmp_path / "envs" / "dev"
    env_dir.mkdir(parents=True, exist_ok=True)
    script = env_dir / name
    script.write_text(content)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return Path(name)


@pytest.mark.unit
class TestScriptHandlerStreaming:
    """Tests for ScriptHandler real-time output streaming."""

    def test_streaming_prints_stdout_to_console(self, tmp_path: Path) -> None:
        """Stdout lines are printed to console in real-time."""
        script_rel = _make_script(
            tmp_path,
            "echo.sh",
            "#!/bin/bash\necho line1\necho line2\n",
        )
        console = MagicMock()
        handler = ScriptHandler(
            {"script": str(script_rel)},
            config_base_dir=tmp_path,
            console=console,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)

        assert result.success
        assert "line1" in result.stdout
        assert "line2" in result.stdout
        # Console should have been called with each line
        print_calls = [str(c) for c in console.print.call_args_list]
        assert any("line1" in c for c in print_calls)
        assert any("line2" in c for c in print_calls)

    def test_streaming_prints_stderr_with_red_style(self, tmp_path: Path) -> None:
        """Stderr lines are printed to console with red styling."""
        script_rel = _make_script(
            tmp_path,
            "stderr.sh",
            "#!/bin/bash\necho err_msg >&2\n",
        )
        console = MagicMock()
        handler = ScriptHandler(
            {"script": str(script_rel)},
            config_base_dir=tmp_path,
            console=console,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)

        assert "err_msg" in result.stderr
        print_calls = [str(c) for c in console.print.call_args_list]
        assert any("[red]" in c and "err_msg" in c for c in print_calls)

    def test_stdout_and_stderr_captured_in_result(self, tmp_path: Path) -> None:
        """EventResult still contains full stdout and stderr."""
        script_rel = _make_script(
            tmp_path,
            "both.sh",
            "#!/bin/bash\necho out_line\necho err_line >&2\n",
        )
        console = MagicMock()
        handler = ScriptHandler(
            {"script": str(script_rel)},
            config_base_dir=tmp_path,
            console=console,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)

        assert result.success
        assert "out_line" in result.stdout
        assert "err_line" in result.stderr

    def test_no_console_backward_compat(self, tmp_path: Path) -> None:
        """ScriptHandler works without console (backward compatibility)."""
        script_rel = _make_script(
            tmp_path,
            "compat.sh",
            "#!/bin/bash\necho hello\n",
        )
        handler = ScriptHandler(
            {"script": str(script_rel)},
            config_base_dir=tmp_path,
        )
        assert handler.console is None

        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)

        assert result.success
        assert "hello" in result.stdout

    def test_timeout_kills_process_returns_partial(self, tmp_path: Path) -> None:
        """Timeout kills the process and returns partial output."""
        script_rel = _make_script(
            tmp_path,
            "slow.sh",
            "#!/bin/bash\necho partial_out\nsleep 60\n",
        )
        console = MagicMock()
        handler = ScriptHandler(
            {"script": str(script_rel), "timeout": 1},
            config_base_dir=tmp_path,
            console=console,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)

        assert not result.success
        assert "Timeout" in (result.reason or "")
        assert "partial_out" in result.stdout

    def test_empty_output(self, tmp_path: Path) -> None:
        """Empty output produces empty strings in result."""
        script_rel = _make_script(
            tmp_path,
            "empty.sh",
            "#!/bin/bash\n",
        )
        handler = ScriptHandler(
            {"script": str(script_rel)},
            config_base_dir=tmp_path,
        )
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
        )
        result = handler.execute(context)

        assert result.success
        assert result.stdout == ""
        assert result.stderr == ""


@pytest.mark.unit
class TestPrintHandlerResultStreaming:
    """Tests for _print_handler_result with streaming behavior."""

    def test_skips_reprinting_for_streamed_script_handler(self) -> None:
        """Output is not re-printed for ScriptHandler with console."""
        console = MagicMock()
        bus = UnifiedEventBus(console=console)

        handler = ScriptHandler(
            {"type": "script", "script": "test.sh"},
            console=console,
        )
        result = EventResult(
            success=True,
            stdout="already streamed line",
            handler_name="test",
        )

        console.reset_mock()
        bus._print_handler_result(handler, result)

        # Should print summary but NOT re-print stdout
        calls = [str(c) for c in console.print.call_args_list]
        assert any("completed" in c for c in calls)
        assert not any("already streamed line" in c for c in calls)

    def test_skips_reprinting_stderr_for_streamed_script_handler(self) -> None:
        """Stderr is not re-printed for failed ScriptHandler with console."""
        console = MagicMock()
        bus = UnifiedEventBus(console=console)

        handler = ScriptHandler(
            {"type": "script", "script": "test.sh"},
            console=console,
        )
        result = EventResult(
            success=False,
            reason="Exit code: 1",
            stdout="some output",
            stderr="some error",
            handler_name="test",
        )

        console.reset_mock()
        bus._print_handler_result(handler, result)

        calls = [str(c) for c in console.print.call_args_list]
        assert any("failed" in c for c in calls)
        assert not any("some output" in c for c in calls)
        assert not any("some error" in c for c in calls)

    def test_prints_output_for_non_script_handler(self) -> None:
        """Output is still printed for non-script handlers."""
        from infrafoundry.core.events.handlers.python import PythonHandler

        console = MagicMock()
        bus = UnifiedEventBus(console=console)

        handler = PythonHandler({"type": "python", "module": "test"})
        result = EventResult(
            success=True,
            stdout="python handler output",
            handler_name="test",
        )

        console.reset_mock()
        bus._print_handler_result(handler, result)

        calls = [str(c) for c in console.print.call_args_list]
        assert any("python handler output" in c for c in calls)

    def test_prints_output_for_script_handler_without_console(self) -> None:
        """Output is printed for ScriptHandler without console (no streaming)."""
        console = MagicMock()
        bus = UnifiedEventBus(console=console)

        handler = ScriptHandler(
            {"type": "script", "script": "test.sh"},
            console=None,
        )
        result = EventResult(
            success=True,
            stdout="buffered output",
            handler_name="test",
        )

        console.reset_mock()
        bus._print_handler_result(handler, result)

        calls = [str(c) for c in console.print.call_args_list]
        assert any("buffered output" in c for c in calls)


@pytest.mark.unit
class TestPackageEventsIntegration:
    """Tests for package events wiring through orchestrator."""

    def test_package_events_registered_after_resource_load(self, tmp_path: Path) -> None:
        """Verify orchestrator registers package events after resource loading."""
        from unittest.mock import Mock, patch

        from infrafoundry.core.config import ConfigManager
        from infrafoundry.core.events import EventManager

        # Create env structure with a package that has events
        envs_dir = tmp_path / "envs"
        dev_dir = envs_dir / "dev"
        dev_dir.mkdir(parents=True)
        (dev_dir / "settings.yaml").write_text("name: dev\ndescription: Test\n")

        proxmox_dir = dev_dir / "proxmox"
        proxmox_dir.mkdir()

        pkg_dir = proxmox_dir / "my-pkg"
        pkg_dir.mkdir()
        import yaml

        manifest = {
            "name": "my-pkg",
            "events": {"AFTER_APPLY": [{"type": "webhook", "url": "https://example.com/hook"}]},
        }
        with open(pkg_dir / "infrafoundry.yml", "w", encoding="utf-8") as f:
            yaml.dump(manifest, f)

        config_manager = ConfigManager(envs_dir)
        event_manager = EventManager()

        # Spy on load_config
        original_load_config = event_manager.load_config
        load_config_calls: list[dict[str, Any]] = []

        def spy_load_config(config: dict[str, Any]) -> None:
            load_config_calls.append(config)
            original_load_config(config)

        event_manager.load_config = spy_load_config  # type: ignore[assignment]

        # Patch Orchestrator to avoid full initialization
        with (
            patch("infrafoundry.core.orchestrator.StateManager"),
            patch("infrafoundry.core.orchestrator.PolicyEngine"),
            patch("infrafoundry.core.orchestrator.AuditLogger"),
            patch("infrafoundry.core.orchestrator.ProviderRegistryService") as mock_prs,
        ):
            mock_prs.return_value.providers = {}
            mock_runner_registry = Mock()
            mock_runner_registry.list_runners.return_value = []
            mock_prs.return_value.runner_registry = mock_runner_registry

            from infrafoundry.core.orchestrator import Orchestrator

            orch = Orchestrator(
                config_manager=config_manager,
                output_dir=tmp_path / "generated",
                event_manager=event_manager,
            )

            # Call _load_resources which should trigger package event registration
            orch._load_resources("dev")

            # Verify load_config was called with package events
            assert len(load_config_calls) > 0
            # Find the call that has AFTER_APPLY
            pkg_event_calls = [c for c in load_config_calls if "AFTER_APPLY" in c]
            assert len(pkg_event_calls) == 1
            assert pkg_event_calls[0]["AFTER_APPLY"][0]["type"] == "webhook"


def _make_fake_process(
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
    wait_raises: BaseException | None = None,
) -> MagicMock:
    """Build a mock subprocess.Popen result used by jumphost reexec tests.

    The ``_read_stream`` helper iterates line-by-line with ``for line in
    stream``, so ``stdout``/``stderr`` are exposed as iterators over the
    configured content. ``stdin`` supports ``write`` and ``close``.
    """
    import io

    proc = MagicMock()
    proc.stdout = io.StringIO(stdout)
    proc.stderr = io.StringIO(stderr)
    proc.stdin = MagicMock()
    proc.stdin.write = MagicMock()
    proc.stdin.close = MagicMock()
    proc.returncode = returncode
    if wait_raises is not None:
        proc.wait = MagicMock(side_effect=wait_raises)
    else:
        proc.wait = MagicMock(return_value=returncode)
    proc.kill = MagicMock()
    return proc


@pytest.mark.unit
class TestScriptHandlerJumphostReexec:
    """Tests for ScriptHandler jumphost reexec dispatch (#544)."""

    def _handler(self, tmp_path: Path, script_name: str = "run.sh") -> tuple[ScriptHandler, Path]:
        """Create a ScriptHandler with a minimal executable script on disk."""
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True, exist_ok=True)
        script = env_dir / script_name
        script.write_text("#!/bin/bash\necho hi\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        handler = ScriptHandler(
            {"script": script_name},
            config_base_dir=tmp_path,
        )
        return handler, script

    def _context(self, **vars: object) -> EventContext:
        """Build an EventContext carrying the given package variables."""
        return EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
            package_variables=dict(vars),
        )

    def test_no_jumphost_runs_locally(self, tmp_path: Path) -> None:
        """Empty/missing jumphost takes the local subprocess path."""
        handler, script = self._handler(tmp_path)
        context = self._context()  # no jumphost

        with patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen:
            mock_popen.return_value = _make_fake_process(returncode=0)
            result = handler.execute(context)

        assert mock_popen.call_count == 1
        args, _ = mock_popen.call_args
        # Local path: first positional is [str(script_path)]
        assert args[0] == [str(script)]
        assert result.success

    def test_jumphost_set_triggers_reexec(self, tmp_path: Path) -> None:
        """jumphost variable causes ssh-based remote execution."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="ansible@jump", other="val")

        run_result = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen,
        ):
            mock_popen.return_value = _make_fake_process(returncode=0)
            result = handler.execute(context)

        assert result.success
        assert mock_popen.call_count == 1
        cmd = mock_popen.call_args[0][0]
        assert cmd[0] == "ssh"
        assert "StrictHostKeyChecking=yes" in cmd
        assert "ansible@jump" in cmd
        # The last arg is the remote bash command string
        assert "INFRAFOUNDRY_ON_JUMPHOST=1" in cmd[-1]
        assert "bash /tmp/infrafoundry-" in cmd[-1]

    def test_jumphost_stripped_from_forwarded_json(self, tmp_path: Path) -> None:
        """Package vars JSON piped to stdin excludes 'jumphost'."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh", foo="bar", num=7)

        run_result = MagicMock(returncode=0, stdout="", stderr="")
        fake_proc = _make_fake_process(returncode=0)
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=fake_proc,
            ),
        ):
            handler.execute(context)

        fake_proc.stdin.write.assert_called_once()
        written = fake_proc.stdin.write.call_args[0][0]
        parsed = json.loads(written)
        assert "jumphost" not in parsed
        assert parsed["foo"] == "bar"
        assert parsed["num"] == 7
        fake_proc.stdin.close.assert_called_once()

    def test_infrafoundry_on_jumphost_env_set_in_remote_command(self, tmp_path: Path) -> None:
        """Remote bash command sets INFRAFOUNDRY_ON_JUMPHOST=1 for recursion guard."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        run_result = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ) as mock_popen,
        ):
            handler.execute(context)

        remote_bash = mock_popen.call_args[0][0][-1]
        assert "INFRAFOUNDRY_ON_JUMPHOST=1" in remote_bash
        assert 'INFRAFOUNDRY_PACKAGE_VARS="$(cat)"' in remote_bash

    def test_remote_exit_code_propagated(self, tmp_path: Path) -> None:
        """Non-zero remote returncode surfaces as failure with abort."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        run_result = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=17),
            ),
        ):
            result = handler.execute(context)

        assert result.success is False
        assert result.abort is True
        assert result.data.get("returncode") == 17
        assert "17" in (result.reason or "")

    def test_rsync_failure(self, tmp_path: Path) -> None:
        """Rsync failure returns a clear reason and never launches the remote script."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        mkdir_ok = MagicMock(returncode=0, stdout="", stderr="")
        rsync_fail = MagicMock(returncode=23, stdout="", stderr="permission denied")
        cleanup_ok = MagicMock(returncode=0, stdout=b"", stderr=b"")

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> Any:
            if cmd[0] == "rsync":
                return rsync_fail
            if cmd[0] == "ssh" and cmd[-1].startswith("mkdir"):
                return mkdir_ok
            return cleanup_ok

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen,
        ):
            result = handler.execute(context)

        assert result.success is False
        assert "rsync" in (result.reason or "")
        assert mock_popen.call_count == 0

    def test_ssh_mkdir_failure(self, tmp_path: Path) -> None:
        """mkdir failure returns a clear reason and never runs rsync or remote."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        mkdir_fail = MagicMock(returncode=255, stdout="", stderr="host unreachable")

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> Any:
            if cmd[0] == "ssh" and cmd[-1].startswith("mkdir"):
                return mkdir_fail
            # rsync/cleanup should not be reached
            raise AssertionError(f"unexpected call: {cmd}")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen,
        ):
            result = handler.execute(context)

        assert result.success is False
        assert "mkdir" in (result.reason or "")
        assert mock_popen.call_count == 0

    def test_mkdir_host_key_failure_carries_the_hint(self, tmp_path: Path) -> None:
        """A strict host-key failure on the jumphost says how to record the key."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="ansible@jump.example.com")
        stderr = (
            "No ED25519 host key is known for jump.example.com and you have requested "
            "strict checking.\nHost key verification failed.\n"
        )
        calls: list[list[str]] = []

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> Any:
            calls.append(list(cmd))
            return MagicMock(returncode=255, stdout="", stderr=stderr)

        with patch(
            "infrafoundry.core.events.handlers.script.subprocess.run",
            side_effect=run_side_effect,
        ):
            result = handler.execute(context)

        assert result.success is False
        # Word-bounded regex rather than `in`, so CodeQL does not read it as URL
        # sanitization; it only checks the reason names the jumphost.
        assert re.search(r"\bjump\.example\.com\b", result.reason or "")
        assert "ssh-keyscan" in (result.reason or "")
        assert "StrictHostKeyChecking=yes" in calls[0]
        assert "UserKnownHostsFile=/dev/null" not in calls[0]

    def test_rsync_uses_strict_checking_and_carries_the_hint(self, tmp_path: Path) -> None:
        """rsync's ssh is strict, and a host-key failure there carries the hint."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh.example.com")
        stderr = "Host key verification failed.\n"
        rsync_calls: list[list[str]] = []

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> Any:
            if cmd[0] == "rsync":
                rsync_calls.append(list(cmd))
                return MagicMock(returncode=255, stdout="", stderr=stderr)
            return MagicMock(returncode=0, stdout="", stderr="")

        with patch(
            "infrafoundry.core.events.handlers.script.subprocess.run",
            side_effect=run_side_effect,
        ):
            result = handler.execute(context)

        assert result.success is False
        assert rsync_calls[0][rsync_calls[0].index("-e") + 1] == "ssh -o StrictHostKeyChecking=yes"
        assert re.search(r"\bjh\.example\.com\b", result.reason or "")
        assert "ssh-keyscan" in (result.reason or "")

    def test_cleanup_runs_on_success(self, tmp_path: Path) -> None:
        """Cleanup ssh rm -rf fires after a successful remote run."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        calls: list[list[str]] = []

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            calls.append(list(cmd))
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)

        assert result.success is True
        cleanup_calls = [c for c in calls if c[0] == "ssh" and "rm -rf" in c[-1]]
        assert len(cleanup_calls) == 1

    def test_cleanup_runs_on_failure(self, tmp_path: Path) -> None:
        """Cleanup ssh rm -rf fires even when remote script returns non-zero."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        calls: list[list[str]] = []

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            calls.append(list(cmd))
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=5),
            ),
        ):
            result = handler.execute(context)

        assert result.success is False
        cleanup_calls = [c for c in calls if c[0] == "ssh" and "rm -rf" in c[-1]]
        assert len(cleanup_calls) == 1

    def test_cleanup_error_ignored(self, tmp_path: Path) -> None:
        """Non-zero cleanup return code does not affect the main EventResult."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            if cmd[0] == "ssh" and "rm -rf" in cmd[-1]:
                return MagicMock(returncode=1, stdout=b"", stderr=b"cleanup failed")
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=3),
            ),
        ):
            result = handler.execute(context)

        # Reflects real remote exit code, not cleanup's rc
        assert result.data.get("returncode") == 3
        assert result.success is False

    def test_stream_output_from_remote(self, tmp_path: Path) -> None:
        """stdout/stderr from the remote Popen are captured in EventResult."""
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        run_result = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(
                    returncode=0,
                    stdout="out-line-1\nout-line-2\n",
                    stderr="err-line-1\n",
                ),
            ),
        ):
            result = handler.execute(context)

        assert "out-line-1" in result.stdout
        assert "out-line-2" in result.stdout
        assert "err-line-1" in result.stderr

    def test_timeout_kills_ssh_subprocess(self, tmp_path: Path) -> None:
        """Timeout on remote wait kills ssh process and still runs cleanup."""
        handler, _ = self._handler(tmp_path)
        handler.config["timeout"] = 1
        context = self._context(jumphost="jh")

        cleanup_seen: list[list[str]] = []

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            if cmd[0] == "ssh" and "rm -rf" in cmd[-1]:
                cleanup_seen.append(list(cmd))
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        fake_proc = _make_fake_process(
            returncode=0,
            wait_raises=subprocess.TimeoutExpired(cmd="ssh", timeout=1),
        )
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=fake_proc,
            ),
        ):
            result = handler.execute(context)

        fake_proc.kill.assert_called_once()
        assert result.success is False
        assert "Timeout" in (result.reason or "")
        assert len(cleanup_seen) == 1

    def test_infrafoundry_on_jumphost_already_set_skips_reexec(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """If INFRAFOUNDRY_ON_JUMPHOST is already set, local path is taken."""
        handler, script = self._handler(tmp_path)
        context = self._context(jumphost="jh")

        monkeypatch.setenv("INFRAFOUNDRY_ON_JUMPHOST", "1")
        with patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen:
            mock_popen.return_value = _make_fake_process(returncode=0)
            result = handler.execute(context)

        assert mock_popen.call_count == 1
        # Local path signature: first arg list is [str(script)]
        assert mock_popen.call_args[0][0] == [str(script)]
        assert result.success

    def test_remote_bash_contains_var_reexport(self, tmp_path: Path) -> None:
        """Remote wrapper re-exports each package var as INFRAFOUNDRY_VAR_<key>.

        Regression for #639: the jumphost path previously only forwarded
        INFRAFOUNDRY_PACKAGE_VARS (JSON), breaking scripts that consume the
        documented INFRAFOUNDRY_VAR_<key> contract under ``set -u``.
        """
        handler, _ = self._handler(tmp_path)
        context = self._context(jumphost="jh", server_ip="192.0.2.1", cluster_name="k3s")

        run_result = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ) as mock_popen,
        ):
            handler.execute(context)

        remote_bash = mock_popen.call_args[0][0][-1]
        assert "INFRAFOUNDRY_VAR_$k" in remote_bash
        assert "python3 -c '" in remote_bash
        assert "command -v python3" in remote_bash
        assert "\\0" in remote_bash
        # Regression for #641: must not silently depend on jq.
        assert "jq " not in remote_bash

    def test_remote_wrapper_sets_var_env_via_real_shell(self, tmp_path: Path) -> None:
        """End-to-end: the wrapper under bash+python3 populates INFRAFOUNDRY_VAR_<key>.

        Executes the generated remote bash string against a local bash+python3
        so the shell-level re-export loop is exercised for real, not merely
        asserted against the string.
        """
        if shutil.which("python3") is None or shutil.which("bash") is None:
            pytest.skip("requires python3 and bash")

        remote_dir = tmp_path
        script = remote_dir / "dump.sh"
        script.write_text(
            '#!/bin/bash\nset -u\necho "ip=${INFRAFOUNDRY_VAR_server_ip}"\n'
            'echo "name=${INFRAFOUNDRY_VAR_cluster_name}"\n'
            'echo "num=${INFRAFOUNDRY_VAR_count}"\n'
            'echo "pkg=${INFRAFOUNDRY_PACKAGE_VARS}"\n'
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)

        remote_bash = _build_remote_bash(str(remote_dir), "dump.sh")
        pkg_vars = {
            "server_ip": "192.0.2.1",
            "cluster_name": "k3s-test",
            "count": 3,
            "agents": [{"name": "a1"}],  # object/array — only in JSON blob
        }
        proc = subprocess.run(  # fixed test argv, no shell
            ["bash", "-c", remote_bash],
            input=json.dumps(pkg_vars),
            capture_output=True,
            text=True,
            timeout=10,
        )

        assert proc.returncode == 0, f"stderr: {proc.stderr}"
        assert "ip=192.0.2.1" in proc.stdout
        assert "name=k3s-test" in proc.stdout
        assert "num=3" in proc.stdout
        # Full JSON remains available (incl. the array value that scalars skip).
        assert '"agents"' in proc.stdout

    def test_remote_wrapper_fails_fast_without_python3(self, tmp_path: Path) -> None:
        """Regression for #641: wrapper fails fast with a clear error when python3 is absent.

        Previously (PR #640) the wrapper silently depended on ``jq`` — when
        missing, the subshell emitted ``jq: command not found`` but the outer
        bash kept going and the inner script surfaced an unbound-variable
        error that didn't point at the real cause.
        """
        bash_path = shutil.which("bash")
        if bash_path is None:
            pytest.skip("requires bash")

        script = tmp_path / "dump.sh"
        script.write_text("#!/bin/bash\necho unreachable\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)

        remote_bash = _build_remote_bash(str(tmp_path), "dump.sh")
        # Use absolute path to bash and point PATH at an empty directory so the
        # wrapper's `command -v python3` check cannot find python3. That reaches
        # no real binary either, so the suite stays hermetic (#1057).
        empty_bin = tmp_path / "empty-bin"
        empty_bin.mkdir()
        proc = subprocess.run(  # fixed test argv, no shell
            [bash_path, "-c", remote_bash],
            input="{}",
            capture_output=True,
            text=True,
            env={"PATH": str(empty_bin)},
            timeout=10,
        )

        assert proc.returncode == 127
        assert "python3 is required" in proc.stderr
        assert "unreachable" not in proc.stdout

    def test_remote_bash_exports_warnings_file(self, tmp_path: Path) -> None:
        """When a warnings_file is provided, the wrapper seeds and exports it.

        Regression for #661: the jumphost path must propagate
        INFRAFOUNDRY_WARNINGS_FILE to remote scripts so they can emit
        warnings the orchestrator can later scp back and summarize.
        """
        warnings_path = "/tmp/infrafoundry-abcd/warnings.jsonl"  # literal, not created here
        remote_bash = _build_remote_bash(str(tmp_path), "dump.sh", warnings_file=warnings_path)

        # Seed: `: > "<path>"` creates/truncates so scp-back always finds it.
        assert f': > "{warnings_path}"' in remote_bash
        # Export: downstream processes inherit the env var.
        assert f'export INFRAFOUNDRY_WARNINGS_FILE="{warnings_path}"' in remote_bash
        # Without the arg, the wrapper must not emit the warnings plumbing.
        plain = _build_remote_bash(str(tmp_path), "dump.sh")
        assert "INFRAFOUNDRY_WARNINGS_FILE" not in plain

    def test_remote_wrapper_appends_to_warnings_file_on_disk(self, tmp_path: Path) -> None:
        """End-to-end: inner script appends to $INFRAFOUNDRY_WARNINGS_FILE on disk.

        Runs the real bash+python3 wrapper and asserts that a warning
        appended inside the inner script lands on disk at the expected
        path, exercising the seed+export plumbing.
        """
        if shutil.which("python3") is None or shutil.which("bash") is None:
            pytest.skip("requires python3 and bash")

        remote_dir = tmp_path
        warnings_path = tmp_path / "warnings.jsonl"
        script = remote_dir / "emit.sh"
        script.write_text(
            "#!/bin/bash\nset -u\n"
            'echo \'{"source":"remote","message":"hello"}\' '
            '>> "$INFRAFOUNDRY_WARNINGS_FILE"\n'
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)

        remote_bash = _build_remote_bash(
            str(remote_dir), "emit.sh", warnings_file=str(warnings_path)
        )
        proc = subprocess.run(  # fixed test argv, no shell
            ["bash", "-c", remote_bash],
            input=json.dumps({}),  # no package vars
            capture_output=True,
            text=True,
            timeout=10,
        )

        assert proc.returncode == 0, f"stderr: {proc.stderr}"
        assert warnings_path.exists()
        content = warnings_path.read_text(encoding="utf-8")
        assert '"source":"remote"' in content
        assert '"message":"hello"' in content


@pytest.mark.unit
class TestScriptHandlerOutputs:
    """Tests for the ``outputs:`` pull-back affordance on ScriptHandler (#660).

    Declared ``outputs`` let blueprint authors tell the framework which
    artifact files a script produces and where the operator wants them
    to land. Local execution uses ``shutil.copy2``; jumphost execution
    uses ``scp``. All pull-back failures are non-fatal warnings.
    """

    def _handler(
        self,
        tmp_path: Path,
        outputs: list[dict[str, Any]] | None = None,
        script_content: str = "#!/bin/bash\necho hi\n",
    ) -> tuple[ScriptHandler, Path]:
        """Build a ScriptHandler with optional ``outputs`` config."""
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True, exist_ok=True)
        script = env_dir / "run.sh"
        script.write_text(script_content)
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        config: dict[str, Any] = {"script": "run.sh"}
        if outputs is not None:
            config["outputs"] = outputs
        handler = ScriptHandler(config, config_base_dir=tmp_path)
        return handler, script

    def _context(self, **vars: object) -> EventContext:
        return EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
            package_variables=dict(vars),
        )

    # -- Validation -----------------------------------------------------

    def test_validate_config_accepts_absent_outputs(self, tmp_path: Path) -> None:
        """Missing ``outputs`` field is valid (back-compat default)."""
        handler, _ = self._handler(tmp_path)
        assert handler.validate_config() == []

    def test_validate_config_accepts_empty_outputs_list(self, tmp_path: Path) -> None:
        """Empty ``outputs: []`` is valid."""
        handler, _ = self._handler(tmp_path, outputs=[])
        assert handler.validate_config() == []

    def test_validate_config_rejects_non_list_outputs(self, tmp_path: Path) -> None:
        """``outputs`` as a non-list produces a validation error."""
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True, exist_ok=True)
        script = env_dir / "run.sh"
        script.write_text("#!/bin/bash\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        handler = ScriptHandler(
            {"script": "run.sh", "outputs": "not-a-list"},
            config_base_dir=tmp_path,
        )
        errors = handler.validate_config()
        assert any("outputs must be a list" in e for e in errors)

    def test_validate_config_rejects_entry_missing_source(self, tmp_path: Path) -> None:
        """An entry without ``source`` is invalid."""
        handler, _ = self._handler(tmp_path, outputs=[{"dest": "/tmp/x"}])
        errors = handler.validate_config()
        assert any("source" in e for e in errors)

    def test_validate_config_rejects_entry_missing_dest(self, tmp_path: Path) -> None:
        """An entry without ``dest`` is invalid."""
        handler, _ = self._handler(tmp_path, outputs=[{"source": "/tmp/x"}])
        errors = handler.validate_config()
        assert any("dest" in e for e in errors)

    def test_validate_config_rejects_non_mapping_entry(self, tmp_path: Path) -> None:
        """A list entry that isn't a mapping is invalid."""
        handler, _ = self._handler(
            tmp_path,
            outputs=["just-a-string"],  # type: ignore[list-item]
        )
        errors = handler.validate_config()
        assert any("outputs[0]" in e and "mapping" in e for e in errors)

    # -- Absent / empty are no-ops --------------------------------------

    def test_outputs_absent_is_noop(self, tmp_path: Path) -> None:
        """With no ``outputs`` config, no copy/scp happens."""
        handler, _ = self._handler(tmp_path)
        context = self._context()
        with patch("infrafoundry.core.events.handlers.script.shutil.copy2") as mock_copy:
            result = handler.execute(context)
        assert result.success
        assert mock_copy.call_count == 0

    def test_outputs_empty_list_is_noop(self, tmp_path: Path) -> None:
        """``outputs: []`` behaves identically to absent."""
        handler, _ = self._handler(tmp_path, outputs=[])
        context = self._context()
        with patch("infrafoundry.core.events.handlers.script.shutil.copy2") as mock_copy:
            result = handler.execute(context)
        assert result.success
        assert mock_copy.call_count == 0

    # -- Local execution paths ------------------------------------------

    def test_local_copies_source_to_dest(self, tmp_path: Path) -> None:
        """On success, source is copied to dest with different paths."""
        src = tmp_path / "src.txt"
        src.write_text("hello world")
        dst = tmp_path / "out" / "dst.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": str(dst)}],
            script_content="#!/bin/bash\necho ok\n",
        )
        result = handler.execute(self._context())
        assert result.success
        assert dst.exists()
        assert dst.read_text() == "hello world"

    def test_local_same_path_is_noop(self, tmp_path: Path) -> None:
        """When source == dest, no copy is attempted."""
        both = tmp_path / "file.txt"
        both.write_text("unchanged")
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(both), "dest": str(both)}],
        )
        with patch("infrafoundry.core.events.handlers.script.shutil.copy2") as mock_copy:
            result = handler.execute(self._context())
        assert result.success
        assert mock_copy.call_count == 0
        # File is unmodified.
        assert both.read_text() == "unchanged"

    def test_local_missing_source_warns(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Missing source after success: warning emitted, handler still succeeds."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        missing = tmp_path / "does-not-exist.txt"
        dst = tmp_path / "dst.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(missing), "dest": str(dst)}],
        )
        result = handler.execute(self._context())
        assert result.success
        assert not dst.exists()
        assert warnings_file.exists()
        content = warnings_file.read_text()
        assert "output source not found" in content
        assert "script_handler_outputs" in content

    def test_local_relative_path_warns_and_skips(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Non-absolute rendered paths warn and skip the entry."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        # dest is a bare relative name; source is absolute.
        src = tmp_path / "src.txt"
        src.write_text("x")
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": "foo-relative"}],
        )
        with patch("infrafoundry.core.events.handlers.script.shutil.copy2") as mock_copy:
            result = handler.execute(self._context())
        assert result.success
        assert mock_copy.call_count == 0
        assert warnings_file.exists()
        assert "dest must be an absolute path" in warnings_file.read_text()

    def test_local_template_vars_rendered(self, tmp_path: Path) -> None:
        """Jinja2 templates in source/dest resolve against package vars."""
        src = tmp_path / "k3s-prod.yaml"
        src.write_text("# kubeconfig")
        dst = tmp_path / "prod.yaml"
        handler, _ = self._handler(
            tmp_path,
            outputs=[
                {
                    "source": str(tmp_path) + "/k3s-{{ cluster_name }}.yaml",
                    "dest": str(tmp_path) + "/{{ cluster_name }}.yaml",
                }
            ],
        )
        result = handler.execute(self._context(cluster_name="prod"))
        assert result.success
        assert dst.exists()
        assert dst.read_text() == "# kubeconfig"

    def test_local_creates_dest_parent_dir(self, tmp_path: Path) -> None:
        """Nonexistent dest parent dir is created automatically."""
        src = tmp_path / "src.txt"
        src.write_text("payload")
        dst = tmp_path / "nested" / "deeper" / "dst.txt"
        assert not dst.parent.exists()
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": str(dst)}],
        )
        result = handler.execute(self._context())
        assert result.success
        assert dst.exists()
        assert dst.read_text() == "payload"

    def test_local_outputs_skipped_on_script_failure(self, tmp_path: Path) -> None:
        """Non-zero script exit skips outputs processing entirely."""
        src = tmp_path / "src.txt"
        src.write_text("payload")
        dst = tmp_path / "dst.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": str(dst)}],
            script_content="#!/bin/bash\nexit 1\n",
        )
        result = handler.execute(self._context())
        assert result.success is False
        assert not dst.exists()

    # -- create_parent (#1960) ------------------------------------------

    @pytest.mark.parametrize("value", [True, False])
    def test_validate_config_accepts_bool_create_parent(self, tmp_path: Path, value: bool) -> None:
        """``create_parent`` accepts true and false."""
        handler, _ = self._handler(
            tmp_path, outputs=[{"source": "/a", "dest": "/b", "create_parent": value}]
        )
        assert handler.validate_config() == []

    @pytest.mark.parametrize("value", ["no", 0, None])
    def test_validate_config_rejects_non_bool_create_parent(
        self, tmp_path: Path, value: object
    ) -> None:
        """A non-boolean ``create_parent`` is a validation error."""
        handler, _ = self._handler(
            tmp_path, outputs=[{"source": "/a", "dest": "/b", "create_parent": value}]
        )
        assert any("outputs[0] 'create_parent'" in e for e in handler.validate_config())

    def test_local_no_create_parent_fails_before_script_runs(self, tmp_path: Path) -> None:
        """A missing parent fails before the script runs and nothing is created."""
        marker = tmp_path / "ran.marker"
        src = tmp_path / "src.txt"
        src.write_text("payload")
        dst = tmp_path / "missing" / "dst.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": str(dst), "create_parent": False}],
            script_content=f"#!/bin/bash\ntouch {marker}\n",
        )
        result = handler.execute(self._context())
        assert result.success is False
        assert result.abort is True
        assert str(dst) in (result.reason or "")
        assert str(dst.parent) in (result.reason or "")
        assert not marker.exists()
        assert not dst.parent.exists()

    def test_local_no_create_parent_continue_on_error_does_not_abort(self, tmp_path: Path) -> None:
        """``continue_on_error`` turns the failure into a non-aborting one."""
        dst = tmp_path / "missing" / "dst.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(tmp_path / "s"), "dest": str(dst), "create_parent": False}],
        )
        handler.config["continue_on_error"] = True
        result = handler.execute(self._context())
        assert result.success is False
        assert result.abort is False

    def test_local_no_create_parent_existing_parent_copies(self, tmp_path: Path) -> None:
        """With the parent present the file is copied as usual."""
        src = tmp_path / "src.txt"
        src.write_text("payload")
        dst = tmp_path / "there" / "dst.txt"
        dst.parent.mkdir()
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": str(dst), "create_parent": False}],
        )
        result = handler.execute(self._context())
        assert result.success
        assert dst.read_text() == "payload"

    def test_local_no_create_parent_parent_removed_by_script_fails(self, tmp_path: Path) -> None:
        """A parent removed during the run fails at copy-back and is not recreated."""
        src = tmp_path / "src.txt"
        src.write_text("payload")
        dst_dir = tmp_path / "there"
        dst_dir.mkdir()
        dst = dst_dir / "dst.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": str(dst), "create_parent": False}],
            script_content=f"#!/bin/bash\nrm -rf {dst_dir}\n",
        )
        result = handler.execute(self._context())
        assert result.success is False
        assert result.abort is True
        assert str(dst_dir) in (result.reason or "")
        assert not dst_dir.exists()

    def test_no_create_parent_empty_render_is_skipped(self, tmp_path: Path) -> None:
        """An unset optional output (both empty) is not checked."""
        handler, _ = self._handler(
            tmp_path,
            outputs=[
                {
                    "source": "{{ cert }}",
                    "dest": "{{ cert }}",
                    "create_parent": False,
                }
            ],
        )
        result = handler.execute(self._context(cert=""))
        assert result.success

    def test_remote_no_create_parent_fails_before_launch(self, tmp_path: Path) -> None:
        """On a jumphost run the missing parent fails before ssh/rsync starts."""
        dst = tmp_path / "missing" / "out.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(dst), "create_parent": False}],
        )
        scp_calls: list[list[str]] = []
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._jumphost_run_ok(scp_calls),
            ),
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as popen,
        ):
            result = handler.execute(self._context(jumphost="jump@host"))
        assert result.success is False
        assert result.abort is True
        popen.assert_not_called()
        assert scp_calls == []
        assert not dst.parent.exists()

    def test_remote_no_create_parent_parent_gone_at_copy_back(self, tmp_path: Path) -> None:
        """A parent that vanishes after the pre-check fails the run; cleanup still runs."""
        dst = tmp_path / "missing" / "out.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(dst), "create_parent": False}],
        )
        calls: list[list[str]] = []

        def run(cmd: Any, *_a: Any, **_k: Any) -> MagicMock:
            calls.append(list(cmd))
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch.object(ScriptHandler, "_check_output_parents", return_value=None),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(self._context(jumphost="jump@host"))
        assert result.success is False
        assert result.abort is True
        assert str(dst) in (result.reason or "")
        assert not any(c[0] == "scp" for c in calls)
        assert any(c[0] == "ssh" for c in calls)
        assert not dst.parent.exists()

    def test_remote_default_still_creates_parent(self, tmp_path: Path) -> None:
        """Without ``create_parent`` a jumphost run still makes the parent directory."""
        dst = tmp_path / "nested" / "out.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(dst)}],
        )
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._jumphost_run_ok([]),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(self._context(jumphost="jump@host"))
        assert result.success
        assert dst.parent.is_dir()

    # -- Jumphost (scp) paths -------------------------------------------

    def _jumphost_run_ok(self, scp_calls: list[list[str]] | None = None) -> Any:
        """Build a subprocess.run side effect that records scp invocations."""

        def side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            if cmd[0] == "scp" and scp_calls is not None:
                scp_calls.append(list(cmd))
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        return side_effect

    def test_remote_scp_invoked_on_success(self, tmp_path: Path) -> None:
        """A successful remote run triggers one scp per output."""
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(tmp_path / "out.txt")}],
        )
        context = self._context(jumphost="jump@host")
        scp_calls: list[list[str]] = []
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._jumphost_run_ok(scp_calls),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)
        assert result.success
        assert len(scp_calls) == 1
        scp_cmd = scp_calls[0]
        assert scp_cmd[0] == "scp"
        assert "jump@host:/tmp/remote/out.txt" in scp_cmd
        assert str(tmp_path / "out.txt") in scp_cmd

    def test_remote_scp_skipped_on_script_failure(self, tmp_path: Path) -> None:
        """A failed remote run skips scp entirely."""
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(tmp_path / "out.txt")}],
        )
        context = self._context(jumphost="jump@host")
        scp_calls: list[list[str]] = []
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._jumphost_run_ok(scp_calls),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=7),
            ),
        ):
            result = handler.execute(context)
        assert result.success is False
        assert scp_calls == []

    def test_remote_scp_failure_warns_but_handler_succeeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A non-zero scp returncode surfaces as a warning, not a handler failure."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(tmp_path / "out.txt")}],
        )
        context = self._context(jumphost="jump@host")

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            if cmd[0] == "scp":
                return MagicMock(returncode=1, stdout=b"", stderr=b"no such file")
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)

        assert result.success
        assert warnings_file.exists()
        content = warnings_file.read_text()
        assert "scp of output" in content
        assert "no such file" in content

    def test_remote_multiple_outputs_all_attempted(self, tmp_path: Path) -> None:
        """Multiple outputs: one failure does not skip subsequent entries."""
        handler, _ = self._handler(
            tmp_path,
            outputs=[
                {"source": "/tmp/remote/first.txt", "dest": str(tmp_path / "first.txt")},
                {"source": "/tmp/remote/second.txt", "dest": str(tmp_path / "second.txt")},
            ],
        )
        context = self._context(jumphost="jump@host")
        scp_calls: list[list[str]] = []

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            if cmd[0] == "scp":
                scp_calls.append(list(cmd))
                # First scp fails, second succeeds.
                if "first.txt" in cmd[-2]:
                    return MagicMock(returncode=1, stdout=b"", stderr=b"err")
                return MagicMock(returncode=0, stdout=b"", stderr=b"")
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)

        assert result.success
        # Filter out any scp from the unrelated warnings-collector plumbing
        # (only present when INFRAFOUNDRY_WARNINGS_FILE is set); the outputs
        # pull-back uses /tmp/remote/* sources.
        output_scps = [c for c in scp_calls if "/tmp/remote/" in c[-2]]
        assert len(output_scps) == 2
        assert any("first.txt" in c[-2] for c in output_scps)
        assert any("second.txt" in c[-2] for c in output_scps)

    def test_remote_cleanup_runs_after_outputs_processing(self, tmp_path: Path) -> None:
        """Remote cleanup (rm -rf) always fires after scp attempts."""
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(tmp_path / "out.txt")}],
        )
        context = self._context(jumphost="jump@host")
        order: list[str] = []

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            if cmd[0] == "scp":
                order.append("scp")
                # Make scp fail so we also verify cleanup still runs after a
                # non-fatal pull-back error.
                return MagicMock(returncode=1, stdout=b"", stderr=b"boom")
            if cmd[0] == "ssh" and "rm -rf" in cmd[-1]:
                order.append("cleanup")
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)

        assert result.success
        # scp must run before the remote cleanup so the remote tmp dir
        # still contains the artifact when scp executes.
        assert order == ["scp", "cleanup"]

    def test_remote_ssh_opts_forwarded_to_scp(self, tmp_path: Path) -> None:
        """scp inherits the same StrictHostKeyChecking=yes used by the handler."""
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(tmp_path / "out.txt")}],
        )
        context = self._context(jumphost="jump@host")
        scp_calls: list[list[str]] = []
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._jumphost_run_ok(scp_calls),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            handler.execute(context)
        assert len(scp_calls) == 1
        assert "-o" in scp_calls[0]
        assert "StrictHostKeyChecking=yes" in scp_calls[0]

    # -- Extra error-handling paths -------------------------------------

    def test_local_template_error_warns_and_skips(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A malformed Jinja2 template surfaces a warning and skips the entry."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        # Unclosed expression -> jinja2.TemplateSyntaxError.
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/{{ broken", "dest": str(tmp_path / "x.txt")}],
        )
        with patch("infrafoundry.core.events.handlers.script.shutil.copy2") as mock_copy:
            result = handler.execute(self._context())
        assert result.success
        assert mock_copy.call_count == 0
        assert warnings_file.exists()
        assert "failed to render output template" in warnings_file.read_text()

    def test_local_source_relative_warns_and_skips(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A non-absolute rendered source also triggers a warning."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "relative.txt", "dest": str(tmp_path / "x.txt")}],
        )
        with patch("infrafoundry.core.events.handlers.script.shutil.copy2") as mock_copy:
            result = handler.execute(self._context())
        assert result.success
        assert mock_copy.call_count == 0
        assert "source must be an absolute path" in warnings_file.read_text()

    def test_local_entry_rendering_empty_is_skipped_silently(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An optional output whose variable is unset renders empty: no copy, no warning."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "{{ cert_export }}", "dest": "{{ cert_export }}"}],
        )
        with patch("infrafoundry.core.events.handlers.script.shutil.copy2") as mock_copy:
            result = handler.execute(self._context(cert_export=""))
        assert result.success
        assert mock_copy.call_count == 0
        assert not warnings_file.exists() or warnings_file.read_text() == ""

    def test_remote_entry_rendering_empty_is_skipped_silently(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With a jumphost, an entry that renders empty runs no scp and warns nothing."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "{{ cert_export }}", "dest": "{{ cert_export }}"}],
        )
        context = self._context(jumphost="jump@host", cert_export="")
        scp_calls: list[list[str]] = []
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._jumphost_run_ok(scp_calls),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)
        assert result.success
        # The only scp is the framework's own warnings pull-back, never an output.
        assert all("warnings" in " ".join(call) for call in scp_calls)
        assert not warnings_file.exists() or warnings_file.read_text() == ""

    def test_local_set_path_equal_source_and_dest_is_left_alone(self, tmp_path: Path) -> None:
        """The aiqum shape: source == dest, set; the script's own file is the result."""
        target = tmp_path / "out" / "aiqum.pem"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "{{ cert_export }}", "dest": "{{ cert_export }}"}],
            script_content=f"#!/bin/bash\nmkdir -p {target.parent}\necho pem > {target}\n",
        )
        result = handler.execute(self._context(cert_export=str(target)))
        assert result.success
        assert target.read_text() == "pem\n"

    def test_local_copy_oserror_warns(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A raising ``shutil.copy2`` surfaces as a warning (not a failure)."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        src = tmp_path / "src.txt"
        src.write_text("hi")
        dst = tmp_path / "dst.txt"
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": str(src), "dest": str(dst)}],
        )
        with patch(
            "infrafoundry.core.events.handlers.script.shutil.copy2",
            side_effect=PermissionError("denied"),
        ):
            result = handler.execute(self._context())
        assert result.success
        content = warnings_file.read_text()
        assert "failed to copy" in content

    def test_remote_scp_oserror_warns(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An ``OSError`` from ``subprocess.run`` during scp is also a warning."""
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        handler, _ = self._handler(
            tmp_path,
            outputs=[{"source": "/tmp/remote/out.txt", "dest": str(tmp_path / "out.txt")}],
        )
        context = self._context(jumphost="jump@host")

        def run_side_effect(cmd: Any, *_args: Any, **_kwargs: Any) -> MagicMock:
            if cmd[0] == "scp":
                raise OSError("scp binary missing")
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)

        assert result.success
        content = warnings_file.read_text()
        assert "scp of output" in content
        assert "scp binary missing" in content


class TestScriptHandlerJumphostLayout:
    """Remote layout and environment of jumphost reexec (#1164)."""

    def _setup(
        self, tmp_path: Path, *, in_blueprint: bool = True, blueprint: bool = True
    ) -> tuple[ScriptHandler, Path]:
        """Build a handler whose script sits inside (or outside) a blueprint dir."""
        bp = tmp_path / "bp"
        (bp / "scripts").mkdir(parents=True)
        pkg = tmp_path / "pkg"
        pkg.mkdir()
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True)
        script = (bp / "scripts" / "x.sh") if in_blueprint else (env_dir / "x.sh")
        script.write_text("#!/bin/bash\necho hi\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        config: dict[str, Any] = {"script": str(script), "_package_dir": str(pkg)}
        if blueprint:
            config["_blueprint_dir"] = str(bp)
        return ScriptHandler(config, config_base_dir=tmp_path), bp

    def _run(
        self,
        handler: ScriptHandler,
        run_results: list[MagicMock] | None = None,
        **ctx_kwargs: Any,
    ) -> tuple[EventResult, MagicMock, list[list[str]]]:
        """Execute with mocked subprocess; return result, Popen mock and run() commands."""
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
            package_variables={"jumphost": "u@jh"},
            **ctx_kwargs,
        )
        ok = MagicMock(returncode=0, stdout="", stderr="")
        calls: list[list[str]] = []

        def fake_run(cmd: list[str], **_: Any) -> MagicMock:
            calls.append(cmd)
            if run_results and len(calls) <= len(run_results):
                return run_results[len(calls) - 1]
            return ok

        with (
            patch("infrafoundry.core.events.handlers.script.subprocess.run", side_effect=fake_run),
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as popen,
        ):
            popen.return_value = _make_fake_process(returncode=0)
            result = handler.execute(context)
        return result, popen, calls

    def test_blueprint_script_rsyncs_whole_blueprint(self, tmp_path: Path) -> None:
        """A script inside the blueprint ships the whole blueprint in one rsync."""
        handler, bp = self._setup(tmp_path)
        result, popen, calls = self._run(handler)

        assert result.success
        rsyncs = [c for c in calls if c[0] == "rsync"]
        assert len(rsyncs) == 1
        assert rsyncs[0][-2] == f"{bp}/"
        assert rsyncs[0][-1].split(":", 1)[1].endswith("/blueprint/")
        remote = popen.call_args[0][0][-1]
        root = rsyncs[0][-1].split(":", 1)[1].removesuffix("/blueprint/")
        assert f"bash {root}/blueprint/scripts/x.sh" in remote
        assert f"export INFRAFOUNDRY_BLUEPRINT_DIR={root}/blueprint;" in remote
        assert f"export INFRAFOUNDRY_PACKAGE_DIR={root}/package;" in remote
        mkdir = calls[0][-1]
        assert f"{root}/package" in mkdir

    def test_package_override_script_ships_both_dirs(self, tmp_path: Path) -> None:
        """A script outside the blueprint runs from src/; the blueprint is also copied."""
        handler, bp = self._setup(tmp_path, in_blueprint=False)
        result, popen, calls = self._run(handler)

        assert result.success
        rsyncs = [c for c in calls if c[0] == "rsync"]
        assert len(rsyncs) == 2
        assert rsyncs[0][-1].split(":", 1)[1].endswith("/src/")
        assert rsyncs[1][-2] == f"{bp}/"
        assert rsyncs[1][-1].split(":", 1)[1].endswith("/blueprint/")
        assert "/src/x.sh" in popen.call_args[0][0][-1]

    def test_no_blueprint_single_rsync_and_no_dir_exports(self, tmp_path: Path) -> None:
        """Without blueprint or package dir only the script dir ships, no dir exports."""
        handler, _ = self._setup(tmp_path, in_blueprint=False, blueprint=False)
        handler.config.pop("_package_dir")
        result, popen, calls = self._run(handler)

        assert result.success
        assert len([c for c in calls if c[0] == "rsync"]) == 1
        remote = popen.call_args[0][0][-1]
        assert "INFRAFOUNDRY_BLUEPRINT_DIR" not in remote
        assert "INFRAFOUNDRY_PACKAGE_DIR" not in remote

    def test_second_rsync_failure_cleans_up(self, tmp_path: Path) -> None:
        """A failing blueprint rsync aborts, reports rsync, and removes the remote dir."""
        handler, _ = self._setup(tmp_path, in_blueprint=False)
        ok = MagicMock(returncode=0, stdout="", stderr="")
        bad = MagicMock(returncode=23, stdout="", stderr="boom")
        # calls: mkdir, rsync src, rsync blueprint (fails), cleanup
        result, popen, calls = self._run(handler, run_results=[ok, ok, bad])

        assert not result.success
        assert result.reason is not None
        assert "rsync" in result.reason
        assert popen.call_count == 0
        assert calls[-1][-1].startswith("rm -rf /tmp/infrafoundry-")

    def test_forwarded_constant_matches_exports(self, tmp_path: Path, monkeypatch: Any) -> None:
        """Every name in JUMPHOST_FORWARDED_ENV is exported in the remote command."""
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(tmp_path / "w.jsonl"))
        handler, _ = self._setup(tmp_path)
        _, popen, _ = self._run(
            handler,
            provider="p",
            resource="r",
            runner="terraform",
            data={"phase": "apply"},
            deployment_id=7,
            target_resources=["a", "b"],
        )
        remote = popen.call_args[0][0][-1]
        missing = [n for n in sorted(JUMPHOST_FORWARDED_ENV) if n not in remote]
        assert missing == []

    def test_remote_wrapper_exports_env_via_real_shell(self, tmp_path: Path) -> None:
        """Quoted env values reach the script intact under set -u."""
        if shutil.which("python3") is None or shutil.which("bash") is None:
            pytest.skip("requires python3 and bash")
        script = tmp_path / "scripts" / "dump.sh"
        script.parent.mkdir()
        script.write_text(
            "#!/bin/bash\nset -u\n"
            'echo "env=${INFRAFOUNDRY_ENV}"\n'
            'echo "bp=${INFRAFOUNDRY_BLUEPRINT_DIR}"\n'
            'echo "pkg=${INFRAFOUNDRY_PACKAGE_DIR}"\n'
        )
        remote_bash = _build_remote_bash(
            str(tmp_path),
            "scripts/dump.sh",
            env={
                "INFRAFOUNDRY_ENV": 'my env\'s "x" $HOME',
                "INFRAFOUNDRY_BLUEPRINT_DIR": "/r/bp",
                "INFRAFOUNDRY_PACKAGE_DIR": "/r/pkg",
            },
        )
        proc = subprocess.run(  # fixed test argv, no shell
            ["bash", "-c", remote_bash],
            input="{}",
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert proc.returncode == 0, proc.stderr
        assert 'env=my env\'s "x" $HOME' in proc.stdout
        assert "bp=/r/bp" in proc.stdout
        assert "pkg=/r/pkg" in proc.stdout

    def test_invalid_env_key_rejected(self) -> None:
        """A malformed variable name raises ValueError."""
        with pytest.raises(ValueError, match="invalid environment variable name"):
            _build_remote_bash("/r", "x.sh", env={"bad key": "v"})

    def test_pid_file_prefix(self) -> None:
        """pid_file makes the wrapper write its pid before anything else."""
        cmd = _build_remote_bash("/r", "x.sh", pid_file="/r/run.pid")
        assert cmd.startswith("echo $$ > /r/run.pid; ")

    def test_pid_file_quoted(self) -> None:
        """A pid_file path with spaces is shell-quoted."""
        cmd = _build_remote_bash("/r", "x.sh", pid_file="/r d/run.pid")
        assert cmd.startswith("echo $$ > '/r d/run.pid'; ")

    def test_no_pid_file_by_default(self) -> None:
        """Without pid_file no pid plumbing is emitted."""
        assert "echo $$" not in _build_remote_bash("/r", "x.sh")


def _pid_gone(pid: int) -> bool:
    """Return True if ``pid`` no longer exists or is only a zombie."""
    try:
        stat_text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except (FileNotFoundError, ProcessLookupError):
        return True
    # State is the field after the ``)`` that closes the command name.
    return stat_text.rsplit(")", 1)[1].split()[0] == "Z"


def _wait_pid_gone(pid: int, seconds: float = 5.0) -> bool:
    """Poll until ``pid`` is gone (or zombie) or ``seconds`` elapse."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _pid_gone(pid):
            return True
        time.sleep(0.05)
    return _pid_gone(pid)


@pytest.mark.unit
class TestScriptTimeoutProcessGroup:
    """Timeouts and interrupts terminate the script's whole process group (#1173)."""

    def _handler(self, tmp_path: Path, timeout: int = 1) -> ScriptHandler:
        return ScriptHandler(
            {"script": "t.sh", "timeout": timeout},
            config_base_dir=tmp_path,
        )

    def _context(self) -> EventContext:
        return EventContext(event_type=EventType.AFTER_APPLY, environment="dev")

    def test_timeout_kills_grandchildren(self, tmp_path: Path) -> None:
        """A backgrounded child of the script dies on timeout."""
        pid_file = tmp_path / "child.pid"
        _make_script(
            tmp_path,
            "t.sh",
            f"#!/bin/bash\nsleep 300 &\necho $! > {pid_file}\necho partial_out\nwait\n",
        )
        result = self._handler(tmp_path).execute(self._context())

        assert result.success is False
        assert "Timeout" in (result.reason or "")
        assert "partial_out" in result.stdout
        child = int(pid_file.read_text().strip())
        assert _wait_pid_gone(child)

    def test_sigkill_escalation(self, tmp_path: Path) -> None:
        """A child that ignores SIGTERM is killed after the grace period."""
        pid_file = tmp_path / "child.pid"
        _make_script(
            tmp_path,
            "t.sh",
            "#!/bin/bash\n"
            "trap '' TERM\n"
            f"( trap '' TERM; exec sleep 300 ) &\n"
            f"echo $! > {pid_file}\n"
            "wait\n",
        )
        proc = subprocess.Popen(  # fixed test argv, no shell
            [str(tmp_path / "envs" / "dev" / "t.sh")],
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        child = int(pid_file.read_text().strip())
        _terminate_process_group(proc, grace=0.5)
        assert proc.returncode is not None
        assert _wait_pid_gone(child)

    def test_popen_uses_new_session(self, tmp_path: Path) -> None:
        """The local script is started in its own session."""
        _make_script(tmp_path, "t.sh", "#!/bin/bash\ntrue\n")
        with patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen:
            mock_popen.return_value = _make_fake_process(returncode=0)
            self._handler(tmp_path).execute(self._context())
        assert mock_popen.call_args.kwargs["start_new_session"] is True

    def test_terminate_tolerates_process_lookup_error(self) -> None:
        """An already-gone group is not an error."""
        proc = MagicMock()
        proc.pid = 4242
        with patch(
            "infrafoundry.core.events.handlers.script.os.killpg",
            side_effect=ProcessLookupError,
        ):
            _terminate_process_group(proc, grace=0)
        proc.wait.assert_called()

    def test_terminate_falls_back_on_permission_error(self) -> None:
        """PermissionError on killpg falls back to killing the script alone."""
        proc = MagicMock()
        proc.pid = 4242
        with patch(
            "infrafoundry.core.events.handlers.script.os.killpg",
            side_effect=PermissionError,
        ):
            _terminate_process_group(proc, grace=0)
        proc.kill.assert_called()
        proc.wait.assert_called()

    def test_terminate_sends_term_then_kill(self) -> None:
        """SIGTERM goes first, SIGKILL follows even if the script exited."""
        proc = MagicMock()
        proc.pid = 4242
        with patch("infrafoundry.core.events.handlers.script.os.killpg") as killpg:
            _terminate_process_group(proc, grace=0)
        assert [c.args for c in killpg.call_args_list] == [
            (4242, signal.SIGTERM),
            (4242, signal.SIGKILL),
        ]

    def test_local_keyboard_interrupt_terminates_group(self, tmp_path: Path) -> None:
        """Ctrl-C terminates the group and propagates."""
        _make_script(tmp_path, "t.sh", "#!/bin/bash\ntrue\n")
        fake = _make_fake_process(wait_raises=KeyboardInterrupt())
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=fake,
            ),
            patch("infrafoundry.core.events.handlers.script._terminate_process_group") as terminate,
            pytest.raises(KeyboardInterrupt),
        ):
            self._handler(tmp_path).execute(self._context())
        terminate.assert_called_once_with(fake)


@pytest.mark.unit
class TestScriptJumphostRemoteKill:
    """Jumphost timeouts and interrupts signal the remote process group (#1173)."""

    def _setup(self, tmp_path: Path) -> tuple[ScriptHandler, EventContext]:
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True, exist_ok=True)
        script = env_dir / "run.sh"
        script.write_text("#!/bin/bash\necho hi\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        handler = ScriptHandler({"script": "run.sh", "timeout": 1}, config_base_dir=tmp_path)
        context = EventContext(
            event_type=EventType.AFTER_APPLY,
            environment="dev",
            package_variables={"jumphost": "jh"},
        )
        return handler, context

    @staticmethod
    def _recorder(
        calls: list[str], fail_kill: bool = False
    ) -> Any:  # returns a subprocess.run side effect
        def run_side_effect(cmd: Any, *_a: Any, **_k: Any) -> MagicMock:
            remote = cmd[-1]
            if "rm -rf" in remote:
                calls.append("cleanup")
            elif "kill -TERM -- -" in remote:
                calls.append("kill")
                if fail_kill:
                    raise subprocess.TimeoutExpired(cmd="ssh", timeout=60)
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        return run_side_effect

    def test_timeout_kills_remote_group_before_cleanup(self, tmp_path: Path) -> None:
        handler, context = self._setup(tmp_path)
        calls: list[str] = []
        kill_cmds: list[str] = []
        base = self._recorder(calls)

        def run_side_effect(cmd: Any, *a: Any, **k: Any) -> MagicMock:
            if "kill -TERM -- -" in cmd[-1]:
                kill_cmds.append(cmd[-1])
            return base(cmd, *a, **k)  # type: ignore[no-any-return]

        fake = _make_fake_process(wait_raises=subprocess.TimeoutExpired(cmd="ssh", timeout=1))
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=run_side_effect,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=fake,
            ) as popen,
        ):
            result = handler.execute(context)

        assert "Timeout" in (result.reason or "")
        fake.kill.assert_called_once()
        assert calls == ["kill", "cleanup"]
        assert len(kill_cmds) == 1
        assert "run.pid" in kill_cmds[0]
        assert "rm -rf" not in kill_cmds[0]
        assert "echo $$ > " in popen.call_args[0][0][-1]
        assert "run.pid" in popen.call_args[0][0][-1]

    def test_success_does_not_kill_remote(self, tmp_path: Path) -> None:
        handler, context = self._setup(tmp_path)
        calls: list[str] = []
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._recorder(calls),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(context)
        assert result.success
        assert calls == ["cleanup"]

    def test_remote_kill_failure_still_times_out_and_cleans_up(self, tmp_path: Path) -> None:
        handler, context = self._setup(tmp_path)
        calls: list[str] = []
        fake = _make_fake_process(wait_raises=subprocess.TimeoutExpired(cmd="ssh", timeout=1))
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._recorder(calls, fail_kill=True),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=fake,
            ),
        ):
            result = handler.execute(context)
        assert "Timeout" in (result.reason or "")
        assert calls == ["kill", "cleanup"]

    def test_keyboard_interrupt_kills_remote_and_cleans_up(self, tmp_path: Path) -> None:
        handler, context = self._setup(tmp_path)
        calls: list[str] = []
        fake = _make_fake_process(wait_raises=KeyboardInterrupt())
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._recorder(calls),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=fake,
            ),
            pytest.raises(KeyboardInterrupt),
        ):
            handler.execute(context)
        fake.kill.assert_called_once()
        assert calls == ["kill", "cleanup"]


@pytest.mark.unit
class TestScriptHandlerSecretTemplateEnv:
    """{{ secrets.<path> }} values in a handler's env block resolve from the env secrets (#1835)."""

    def _ctx(self) -> EventContext:
        return EventContext(event_type=EventType.AFTER_APPLY, environment="dev")

    def _handler(
        self, tmp_path: Path, env: dict[str, Any], loader: Any = None, **config: Any
    ) -> ScriptHandler:
        return ScriptHandler(
            {"script": "run.sh", "env": env, **config},
            config_base_dir=tmp_path,
            env_config_loader=loader,
        )

    def test_template_resolves_from_env_secrets(self, tmp_path: Path) -> None:
        loader = _env_loader({"some": {"path": _FAKE_SECRET}})
        handler = self._handler(tmp_path, {"TOKEN": "{{ secrets.some.path }}"}, loader)

        env = handler._prepare_environment(self._ctx(), tmp_path)

        assert env["TOKEN"] == _FAKE_SECRET
        loader.assert_called_once_with("dev")

    def test_mixed_literal_and_template_values(self, tmp_path: Path) -> None:
        loader = _env_loader({"a": {"b": _FAKE_SECRET}, "c": "other-dummy"})
        env_block = {
            "PLAIN": "hello",
            "EMBEDDED": "Bearer {{ secrets.a.b }} on {{secrets.c}}",
            "URI": "secret://env_secrets/a/b",
            "OTHER": "{{ cluster_name }}",
        }
        handler = self._handler(tmp_path, env_block, loader)

        env = handler._prepare_environment(self._ctx(), tmp_path)

        assert env["PLAIN"] == "hello"
        assert env["EMBEDDED"] == f"Bearer {_FAKE_SECRET} on other-dummy"
        assert env["URI"] == _FAKE_SECRET
        assert env["OTHER"] == "{{ cluster_name }}"

    def test_loader_not_called_without_a_template(self, tmp_path: Path) -> None:
        loader = _env_loader()
        handler = self._handler(tmp_path, {"PLAIN": "hello {{ x }}"}, loader)

        handler._prepare_environment(self._ctx(), tmp_path)

        loader.assert_not_called()

    def test_supplied_secret_resolver_still_wins(self, tmp_path: Path) -> None:
        loader = _env_loader({"a": {"b": "from-loader"}})
        handler = ScriptHandler(
            {"script": "run.sh", "env": {"K": "{{ secrets.a.b }}"}},
            config_base_dir=tmp_path,
            secret_resolver=lambda env_name, path: f"resolved-{env_name}-{path}",
            env_config_loader=loader,
        )

        env = handler._prepare_environment(self._ctx(), tmp_path)

        assert env["K"] == "resolved-dev-a.b"
        loader.assert_not_called()

    def test_failing_secret_resolver_raises_without_the_detail(self, tmp_path: Path) -> None:
        def boom(env_name: str, path: str) -> str:
            raise RuntimeError(_FAKE_SECRET)

        handler = ScriptHandler(
            {"script": "run.sh", "env": {"K": "{{ secrets.a.b }}"}},
            config_base_dir=tmp_path,
            secret_resolver=boom,
        )

        with pytest.raises(_EnvSecretError) as excinfo:
            handler._prepare_environment(self._ctx(), tmp_path)

        assert "a.b" in str(excinfo.value)
        assert _FAKE_SECRET not in str(excinfo.value)

    @pytest.mark.parametrize(
        "loader_factory",
        [
            lambda: _env_loader({"a": {"b": _FAKE_SECRET}}),
            lambda: _env_loader({"a": {"b": _FAKE_SECRET}, "x": {}}),
            lambda: None,
            lambda: MagicMock(side_effect=RuntimeError(_FAKE_SECRET)),
        ],
        ids=["missing-path", "partial-path", "no-loader", "loader-raises"],
    )
    @pytest.mark.parametrize("continue_on_error", [False, True])
    def test_unresolvable_template_fails_the_handler(
        self,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
        loader_factory: Any,
        continue_on_error: bool,
    ) -> None:
        marker = tmp_path / "ran"
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True)
        script = env_dir / "run.sh"
        script.write_text(f"#!/bin/bash\ntouch {marker}\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        handler = self._handler(
            tmp_path,
            {"MY_KEY": "{{ secrets.x.missing }}"},
            loader_factory(),
            continue_on_error=continue_on_error,
        )

        with caplog.at_level("DEBUG"):
            result = handler.execute(self._ctx())

        assert result.success is False
        assert result.abort is (not continue_on_error)
        assert result.reason is not None
        assert "MY_KEY" in result.reason
        assert "x.missing" in result.reason or "{{ secrets" in result.reason
        assert _FAKE_SECRET not in result.reason
        assert not marker.exists()
        assert _FAKE_SECRET not in caplog.text

    def test_missing_path_error_names_the_path(self, tmp_path: Path) -> None:
        handler = self._handler(
            tmp_path,
            {"MY_KEY": "{{ secrets.x.missing }}"},
            _env_loader({"a": {"b": _FAKE_SECRET}}),
        )

        with pytest.raises(_EnvSecretError) as excinfo:
            handler._prepare_environment(self._ctx(), tmp_path)

        assert "MY_KEY" in str(excinfo.value)
        assert "x.missing" in str(excinfo.value)
        assert _FAKE_SECRET not in str(excinfo.value)

    def test_bus_built_handler_resolves_without_a_hand_supplied_resolver(
        self, tmp_path: Path
    ) -> None:
        """The production wiring (a bus with only env_config_loader) resolves the template."""
        script_rel, out_file = _make_dump_env_script(tmp_path, "dump.sh")
        bus = UnifiedEventBus(
            config_base_dir=tmp_path,
            env_config_loader=_env_loader({"some": {"path": _FAKE_SECRET}}),
        )
        handler = bus._create_handler(
            {
                "type": "script",
                "script": str(script_rel),
                "env": {"TOKEN": "{{ secrets.some.path }}"},
            }
        )
        assert isinstance(handler, ScriptHandler)
        assert handler.secret_resolver is None

        result = handler.execute(self._ctx())

        assert result.success, result.reason
        assert _parse_env_dump(out_file)["TOKEN"] == _FAKE_SECRET


@pytest.mark.unit
class TestScriptHandlerPackageVariableSecretUris:
    """Whole-URI package variables resolve when a script handler runs (#1852)."""

    _URI = "secret://env_secrets/a/b"

    def _handler(self, tmp_path: Path, loader: Any = None, **config: Any) -> ScriptHandler:
        env_dir = tmp_path / "envs" / "dev"
        env_dir.mkdir(parents=True, exist_ok=True)
        script = env_dir / "run.sh"
        script.write_text("#!/bin/bash\necho hi\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        return ScriptHandler(
            {"script": "run.sh", **config}, config_base_dir=tmp_path, env_config_loader=loader
        )

    def _ctx(self, variables: dict[str, Any]) -> EventContext:
        return EventContext(
            event_type=EventType.AFTER_APPLY, environment="dev", package_variables=variables
        )

    def _run_local(self, handler: ScriptHandler, ctx: EventContext) -> tuple[EventResult, Any]:
        with patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as mock_popen:
            mock_popen.return_value = _make_fake_process(returncode=0)
            result = handler.execute(ctx)
        return result, mock_popen

    def test_local_run_gets_resolved_value(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, _env_loader({"a": {"b": _FAKE_SECRET}}))
        variables = {"admin_password": self._URI, "plain": "x"}

        result, popen = self._run_local(handler, self._ctx(variables))

        assert result.success
        env = popen.call_args.kwargs["env"]
        assert env["INFRAFOUNDRY_VAR_admin_password"] == _FAKE_SECRET
        assert env["INFRAFOUNDRY_VAR_plain"] == "x"
        packed = json.loads(env["INFRAFOUNDRY_PACKAGE_VARS"])
        assert packed == {"admin_password": _FAKE_SECRET, "plain": "x"}

    def test_original_context_not_mutated(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, _env_loader({"a": {"b": _FAKE_SECRET}}))
        ctx = self._ctx({"pw": self._URI})

        self._run_local(handler, ctx)

        assert ctx.package_variables == {"pw": self._URI}

    def test_bitwarden_uri_resolves(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from infrafoundry.core.config.models import (
            BitwardenBackendConfig,
            SecretBackendsConfig,
        )
        from infrafoundry.secrets.backends.bitwarden import close_bitwarden_sessions
        from tests.unit.secrets.bw_stub import FIXTURE_VALUE, SERVER, install_stub

        close_bitwarden_sessions()
        install_stub(tmp_path, monkeypatch)
        loader = _env_loader(
            secret_backends=SecretBackendsConfig(bitwarden=BitwardenBackendConfig(server=SERVER))
        )
        handler = self._handler(tmp_path, loader)
        try:
            # Popen is patched module-wide in _run_local, which would break the bw stub
            resolved = handler._resolve_package_variable_uris(
                {"pw": "secret://bitwarden/Router Admin/password"}, "dev"
            )
        finally:
            close_bitwarden_sessions()

        assert resolved == {"pw": FIXTURE_VALUE}

    def test_jumphost_stdin_carries_resolved_value(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, _env_loader({"a": {"b": _FAKE_SECRET}}))
        fake_proc = _make_fake_process(returncode=0)
        run_result = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=run_result,
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=fake_proc,
            ),
        ):
            result = handler.execute(self._ctx({"jumphost": "ansible@jump", "pw": self._URI}))

        assert result.success
        written = fake_proc.stdin.write.call_args[0][0]
        assert json.loads(written)["pw"] == _FAKE_SECRET
        assert self._URI not in written

    def test_embedded_and_nested_uris_pass_through(self, tmp_path: Path) -> None:
        loader = _env_loader({"a": {"b": _FAKE_SECRET}})
        handler = self._handler(tmp_path, loader)
        variables = {
            "embedded": f"prefix {self._URI}",
            "listed": [self._URI],
            "nested": {"k": self._URI},
        }

        result, popen = self._run_local(handler, self._ctx(variables))

        assert result.success
        packed = json.loads(popen.call_args.kwargs["env"]["INFRAFOUNDRY_PACKAGE_VARS"])
        assert packed == variables
        loader.assert_not_called()

    def test_no_uri_variables_never_touch_the_loader(self, tmp_path: Path) -> None:
        loader = _env_loader()
        handler = self._handler(tmp_path, loader)
        variables = {"plain": "x"}

        assert handler._resolve_package_variable_uris(variables, "dev") is variables
        result, _ = self._run_local(handler, self._ctx(variables))

        assert result.success
        loader.assert_not_called()

    @pytest.mark.parametrize(
        ("uri", "loader_factory"),
        [
            ("secret://env_secrets/a/missing", lambda: _env_loader({"a": {"b": _FAKE_SECRET}})),
            ("secret://env/HOME", lambda: _env_loader({"a": {"b": _FAKE_SECRET}})),
            ("secret://bitwarden/item/field", lambda: _env_loader()),
            ("secret://env_secrets/a/b", lambda: None),
        ],
        ids=["missing-path", "env-backend", "bitwarden-unconfigured", "no-loader"],
    )
    @pytest.mark.parametrize("continue_on_error", [False, True])
    def test_unresolvable_uri_fails_the_handler(
        self,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
        uri: str,
        loader_factory: Any,
        continue_on_error: bool,
    ) -> None:
        handler = self._handler(tmp_path, loader_factory(), continue_on_error=continue_on_error)

        with caplog.at_level("DEBUG"):
            result, popen = self._run_local(handler, self._ctx({"admin_pw": uri}))

        assert not result.success
        assert result.abort is (not continue_on_error)
        assert result.reason is not None
        assert "admin_pw" in result.reason
        assert uri in result.reason
        assert _FAKE_SECRET not in result.reason
        assert _FAKE_SECRET not in caplog.text
        popen.assert_not_called()

    def test_value_never_logged(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        handler = self._handler(tmp_path, _env_loader({"a": {"b": _FAKE_SECRET}}))

        with caplog.at_level("DEBUG"):
            result, _ = self._run_local(handler, self._ctx({"pw": self._URI}))

        assert result.success
        assert _FAKE_SECRET not in caplog.text


@pytest.mark.unit
class TestScriptHandlerConfigRepoPaths:
    """``config_repo_paths`` resolves repo paths on the operator host before dispatch (#1957)."""

    def _handler(
        self,
        tmp_path: Path,
        outputs: list[dict[str, Any]] | None = None,
        names: list[str] | None = None,
        script_content: str = "#!/bin/bash\necho hi\n",
    ) -> ScriptHandler:
        repo = tmp_path / "repo"
        env_dir = repo / "envs" / "dev"
        env_dir.mkdir(parents=True, exist_ok=True)
        script = env_dir / "run.sh"
        script.write_text(script_content)
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        config: dict[str, Any] = {"script": "run.sh"}
        if names is not None:
            config["config_repo_paths"] = names
        if outputs is not None:
            config["outputs"] = outputs
        return ScriptHandler(config, config_base_dir=repo)

    def _context(self, **variables: object) -> EventContext:
        return EventContext(
            event_type=EventType.AFTER_APPLY, environment="dev", package_variables=dict(variables)
        )

    def _jumphost_run(self, calls: list[list[str]]) -> Any:
        def side_effect(cmd: Any, *_a: Any, **_k: Any) -> MagicMock:
            calls.append(list(cmd))
            return MagicMock(returncode=0, stdout=b"", stderr=b"")

        return side_effect

    def test_validate_config(self, tmp_path: Path) -> None:
        assert self._handler(tmp_path, names=["a"]).validate_config() == []
        bad = self._handler(tmp_path, names=["a"])
        bad.config["config_repo_paths"] = "a"
        assert any("config_repo_paths" in e for e in bad.validate_config())
        bad.config["config_repo_paths"] = [""]
        assert any("config_repo_paths" in e for e in bad.validate_config())

    def test_relative_path_resolves_under_repo(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, names=["cert"])
        resolved = handler._resolve_config_repo_paths({"cert": "envs/dev/certs/a.pem"})
        assert resolved is not None
        assert resolved["cert"] == str(
            (tmp_path / "repo").resolve() / "envs" / "dev" / "certs" / "a.pem"
        )

    def test_absolute_in_repo_is_kept(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, names=["cert"])
        inside = (tmp_path / "repo").resolve() / "envs" / "a.pem"
        resolved = handler._resolve_config_repo_paths({"cert": str(inside)})
        assert resolved is not None
        assert resolved["cert"] == str(inside)

    def test_empty_and_unnamed_variables_are_left_alone(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, names=["cert", "missing"])
        variables = {"cert": "", "other": "/elsewhere/x"}
        assert handler._resolve_config_repo_paths(variables) == variables
        no_key = self._handler(tmp_path)
        assert no_key._resolve_config_repo_paths({"cert": "/elsewhere/x"}) == {
            "cert": "/elsewhere/x"
        }

    @pytest.mark.parametrize(
        "value", ["../outside/a.pem", "envs/../../outside/a.pem", "~/outside/a.pem"]
    )
    def test_escape_fails_and_nothing_runs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
        handler = self._handler(tmp_path, names=["cert"])
        with patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as popen:
            result = handler.execute(self._context(cert=value))
        assert not result.success
        assert result.abort
        assert result.reason is not None
        assert "cert" in result.reason
        assert "outside the config repo" in result.reason
        popen.assert_not_called()

    def test_absolute_outside_with_continue_on_error_does_not_abort(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, names=["cert"])
        handler.config["continue_on_error"] = True
        outside = tmp_path / "other" / "a.pem"
        with patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as popen:
            result = handler.execute(self._context(cert=str(outside)))
        assert not result.success
        assert not result.abort
        popen.assert_not_called()

    @pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
    def test_symlinked_repo_counts_as_inside(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, names=["cert"])
        link = tmp_path / "link"
        link.symlink_to(tmp_path / "repo")
        handler.config_base_dir = link
        resolved = handler._resolve_config_repo_paths({"cert": str(link / "envs" / "a.pem")})
        assert resolved is not None
        assert resolved["cert"] == str((tmp_path / "repo").resolve() / "envs" / "a.pem")

    @pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script")
    def test_script_sees_resolved_path(self, tmp_path: Path) -> None:
        handler = self._handler(
            tmp_path,
            names=["cert"],
            script_content='#!/bin/bash\nprintf %s "$INFRAFOUNDRY_VAR_cert" > "$OUT_FILE"\n',
        )
        out_file = tmp_path / "seen.txt"
        handler.config["env"] = {"OUT_FILE": str(out_file)}
        result = handler.execute(self._context(cert="envs/dev/a.pem"))
        assert result.success
        assert out_file.read_text() == str((tmp_path / "repo").resolve() / "envs" / "dev" / "a.pem")

    def test_jumphost_outside_fails_before_any_subprocess(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, names=["cert"])
        context = self._context(cert=str(tmp_path / "other" / "a.pem"), jumphost="jump@host")
        with (
            patch("infrafoundry.core.events.handlers.script.subprocess.run") as run,
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen") as popen,
        ):
            result = handler.execute(context)
        assert not result.success
        run.assert_not_called()
        popen.assert_not_called()

    def test_jumphost_stdin_json_carries_resolved_path(self, tmp_path: Path) -> None:
        handler = self._handler(tmp_path, names=["cert"])
        context = self._context(cert="envs/dev/a.pem", jumphost="jump@host")
        fake = _make_fake_process(returncode=0)
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                return_value=MagicMock(returncode=0, stdout="", stderr=""),
            ),
            patch("infrafoundry.core.events.handlers.script.subprocess.Popen", return_value=fake),
        ):
            result = handler.execute(context)
        assert result.success
        parsed = json.loads(fake.stdin.write.call_args[0][0])
        assert parsed["cert"] == str((tmp_path / "repo").resolve() / "envs" / "dev" / "a.pem")

    # -- outputs ---------------------------------------------------------

    def test_relative_outputs_local_copy(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        (repo / "envs" / "dev").mkdir(parents=True)
        (repo / "envs" / "dev" / "src.txt").write_text("payload")
        handler = self._handler(
            tmp_path,
            names=["cert"],
            outputs=[{"source": "envs/dev/src.txt", "dest": "envs/dev/certs/{{ cert_name }}"}],
        )
        result = handler.execute(self._context(cert="", cert_name="dst.txt"))
        assert result.success
        assert (repo / "envs" / "dev" / "certs" / "dst.txt").read_text() == "payload"

    def test_relative_outputs_escape_warns_and_skips(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        src = tmp_path / "src.txt"
        src.write_text("x")
        handler = self._handler(
            tmp_path,
            names=["cert"],
            outputs=[{"source": str(src), "dest": "../../../outside.txt"}],
        )
        result = handler.execute(self._context())
        assert result.success
        assert not (tmp_path / "outside.txt").exists()
        assert "outside the config repo" in warnings_file.read_text()

    def test_relative_outputs_without_key_still_warn(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        warnings_file = tmp_path / "warnings.jsonl"
        monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
        src = tmp_path / "src.txt"
        src.write_text("x")
        handler = self._handler(tmp_path, outputs=[{"source": str(src), "dest": "envs/dev/o.txt"}])
        result = handler.execute(self._context())
        assert result.success
        assert "dest must be an absolute path" in warnings_file.read_text()

    def test_relative_no_create_parent_checks_repo_resolved_dest(self, tmp_path: Path) -> None:
        """A relative ``create_parent: false`` dest is checked against the repo root (#1960)."""
        repo = tmp_path / "repo"
        (repo / "envs" / "dev").mkdir(parents=True)
        (repo / "envs" / "dev" / "src.txt").write_text("payload")
        entry = {"source": "envs/dev/src.txt", "dest": "envs/dev/certs/dst.txt"}
        handler = self._handler(
            tmp_path, names=["cert"], outputs=[{**entry, "create_parent": False}]
        )
        failed = handler.execute(self._context(cert=""))
        assert failed.success is False
        assert failed.abort is True
        assert str(repo.resolve() / "envs" / "dev" / "certs") in (failed.reason or "")
        assert not (repo / "envs" / "dev" / "certs").exists()

        (repo / "envs" / "dev" / "certs").mkdir()
        ok = handler.execute(self._context(cert=""))
        assert ok.success
        assert (repo / "envs" / "dev" / "certs" / "dst.txt").read_text() == "payload"

    def test_relative_outputs_scp_uses_resolved_dest(self, tmp_path: Path) -> None:
        repo = (tmp_path / "repo").resolve()
        handler = self._handler(
            tmp_path,
            names=["cert"],
            outputs=[{"source": "/tmp/remote/out.txt", "dest": "envs/dev/certs/out.txt"}],
        )
        calls: list[list[str]] = []
        with (
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.run",
                side_effect=self._jumphost_run(calls),
            ),
            patch(
                "infrafoundry.core.events.handlers.script.subprocess.Popen",
                return_value=_make_fake_process(returncode=0),
            ),
        ):
            result = handler.execute(self._context(cert="", jumphost="jump@host"))
        assert result.success
        scp = next(c for c in calls if c[0] == "scp")
        assert scp[-1] == str(repo / "envs" / "dev" / "certs" / "out.txt")
