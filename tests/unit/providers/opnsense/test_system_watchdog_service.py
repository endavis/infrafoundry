"""Tests for the software watchdog service (#2123). SSH is mocked; no firewall is contacted."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.providers.opnsense.services import system_watchdog as mod

TARGET = MagicMock(name="target")
RUN = "infrafoundry.providers.opnsense.extensions.interface_assignments.installer.run_remote_script"


def _done(out: str = "", code: int = 0, err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


def _file(content: str, mode: int = 0o644) -> dict[str, Any]:
    return {"kind": "file", "mode": mode, "uid": 0, "gid": 0, "content": content}


def _read_json(**over: Any) -> str:
    data: dict[str, Any] = {
        "uid": 0,
        "check": {"kind": "missing"},
        "rc": {"kind": "missing"},
        "probe": {"kind": "missing"},
        "processes": [],
    }
    data.update(over)
    return json.dumps(data)


def _programs(run: MagicMock) -> list[str]:
    return [call.args[1] for call in run.call_args_list]


class TestConfig:
    def test_defaults(self) -> None:
        assert mod.WatchdogConfig.from_mapping({}) == mod.WatchdogConfig(True, 120, 10)

    def test_invalid_raises(self) -> None:
        with pytest.raises(InvalidConfigurationError, match="timeout"):
            mod.WatchdogConfig.from_mapping({"timeout": 5})

    def test_flags_set_both_timer_actions(self) -> None:
        """FreeBSD ignores --softtimeout-action, so --pretimeout-action must be set as well."""
        flags = mod.watchdog_flags(mod.WatchdogConfig())
        assert "--softtimeout" in flags
        for option in ("--softtimeout-action", "--pretimeout-action"):
            assert flags[flags.index(option) + 1] == "log,printf,panic"
        assert flags[flags.index("-t") + 1] == "120"
        assert flags[flags.index("-s") + 1] == "10"
        assert flags[flags.index("-e") + 1] == mod.CHECK_PATH


class TestRenderedFiles:
    def test_rc_conf_assigns_only_watchdogd_variables(self) -> None:
        text = mod.render_rc_conf(mod.WatchdogConfig(timeout=90, interval=5))
        lines = text.splitlines()
        assert mod.MARKER in lines[0]
        for line in lines[1:]:
            stripped = line.strip()
            assert stripped.startswith(("watchdogd_", "if [ ! -x", "fi")) or stripped == "", line
        assert "-t 90" in text
        assert f"if [ ! -x {mod.CHECK_PATH} ]" in text
        assert 'watchdogd_timeout=""' in text
        assert 'watchdogd_shutdown_timeout=""' in text
        assert text.count("--pretimeout-action log,printf,panic") == 1
        assert text.count("--softtimeout-action log,printf,panic") == 1

    def test_files_carry_the_marker(self) -> None:
        assert mod.FileState("file", content=mod.render_check_script()).marked
        assert mod.FileState("file", content=mod.render_rc_conf(mod.WatchdogConfig())).marked
        assert not mod.FileState("file", content="watchdogd_enable=YES\n").marked
        assert not mod.FileState("other", content=mod.MARKER).marked

    def test_programs_parse(self) -> None:
        for program in (
            mod._READ_PROGRAM,
            mod._REMOVE_PROGRAM,
            mod._write_program([("/etc/x", "a\nb'\"\\é", 0o644)]),
        ):
            ast.parse(program)

    def test_write_program_round_trips_the_payload(self) -> None:
        content = mod.render_rc_conf(mod.WatchdogConfig())
        program = mod._write_program([(mod.RC_PATH, content, 0o644)])
        match = re.search(r"json\.loads\((.*)\)\n", program)
        assert match is not None
        payload = json.loads(ast.literal_eval(match.group(1)))
        assert payload == [{"path": mod.RC_PATH, "content": content, "mode": 0o644}]

    def test_script_delimiter_cannot_be_forged(self) -> None:
        script = mod._python_script(f"x = '{mod._DELIMITER}'\n")
        assert script.splitlines()[-1] == mod._DELIMITER + "_X"


@pytest.mark.skipif(sys.platform == "win32", reason="runs the check under a POSIX sh")
class TestCheckScript:
    def _run(self, tmp_path: Path, fsync_body: str) -> int:
        fsync = tmp_path / "fsync"
        fsync.write_text(f"#!/bin/sh\n{fsync_body}\n")
        fsync.chmod(0o755)
        script = mod.render_check_script()
        script = script.replace(mod.PROBE_PATH, str(tmp_path / "probe"))
        script = script.replace("/usr/bin/fsync", str(fsync))
        path = tmp_path / "check.sh"
        path.write_text(script)
        done = subprocess.run(["sh", str(path)], capture_output=True, text=True, check=False)
        return done.returncode

    def test_success_exits_zero_and_overwrites_in_place(self, tmp_path: Path) -> None:
        assert self._run(tmp_path, "exit 0") == 0
        assert (tmp_path / "probe").read_text().startswith(mod.PROBE_PREFIX)

    def test_full_disk_exits_zero(self, tmp_path: Path) -> None:
        body = 'echo "fsync: x: No space left on device" >&2; exit 1'
        assert self._run(tmp_path, body) == 0

    def test_read_only_filesystem_exits_zero(self, tmp_path: Path) -> None:
        assert self._run(tmp_path, 'echo "Read-only file system" >&2; exit 1') == 0

    def test_io_error_exits_one(self, tmp_path: Path) -> None:
        assert self._run(tmp_path, 'echo "fsync: x: Input/output error" >&2; exit 1') == 1

    def test_failed_write_exits_one(self, tmp_path: Path) -> None:
        script = mod.render_check_script().replace(
            mod.PROBE_PATH, str(tmp_path / "missing-dir" / "probe")
        )
        path = tmp_path / "check.sh"
        path.write_text(script)
        done = subprocess.run(["sh", str(path)], capture_output=True, text=True, check=False)
        assert done.returncode == 1


class TestReadState:
    def test_parses_the_state(self) -> None:
        rc = _file(mod.render_rc_conf(mod.WatchdogConfig()))
        out = _read_json(rc=rc, processes=[["--softtimeout", "-t", "120"]])
        with patch(RUN, return_value=_done(out)):
            state = mod.read_state(TARGET)
        assert state.rc.marked
        assert state.installed
        assert state.processes == (("--softtimeout", "-t", "120"),)

    def test_sends_the_program_on_stdin_of_python(self) -> None:
        with patch(RUN, return_value=_done(_read_json())) as run:
            mod.read_state(TARGET)
        assert "python3 -" in run.call_args.args[1]

    @pytest.mark.parametrize(
        ("done", "message"),
        [
            (_done(code=255, err="Permission denied"), "ssh could not connect"),
            (_done(code=1, err="Traceback"), "exited 1"),
            (_done("not json"), "could not be parsed"),
            (_done("[]"), "could not be parsed"),
            (_done(_read_json(uid=1001)), "not root"),
        ],
    )
    def test_failures_raise_runtime_error(self, done: Any, message: str) -> None:
        with patch(RUN, return_value=done), pytest.raises(RuntimeError, match=message):
            mod.read_state(TARGET)

    def test_timeout_raises_runtime_error(self) -> None:
        with (
            patch(RUN, side_effect=subprocess.TimeoutExpired("ssh", 60)),
            pytest.raises(RuntimeError, match="timed out"),
        ):
            mod.read_state(TARGET)

    def test_oserror_is_not_leaked(self) -> None:
        """An OSError would read as "the firewall is down" in the runner."""
        with (
            patch(RUN, side_effect=OSError("boom")),
            pytest.raises(RuntimeError, match="ssh could not run"),
        ):
            mod.read_state(TARGET)


class TestResolveTarget:
    @staticmethod
    def _patched(host: str, address: str | None = None) -> Any:
        ssh = MagicMock(host=host, user="root", port="22", key="")
        stack = [
            patch.object(mod, "ConfigManager"),
            patch("infrafoundry.secrets.environment.resolve_secret_settings", return_value={}),
            patch.object(mod, "firewall_settings", return_value={}),
            patch.object(mod, "resolve_ssh_settings", return_value=ssh),
            patch.object(mod, "build_ssh_target", side_effect=lambda host, **_: host),
            patch.object(mod, "connect_address_for", return_value=address),
        ]
        return stack

    def test_no_host_raises_naming_the_settings(self, tmp_path: Path) -> None:
        patches = self._patched("")
        for item in patches:
            item.start()
        try:
            with pytest.raises(RuntimeError, match="ssh_host, ssh_user and ssh_key"):
                mod.resolve_target("env", "opnsense", tmp_path)
        finally:
            patch.stopall()

    def test_connect_address_wins_over_ssh_host(self, tmp_path: Path) -> None:
        patches = self._patched("192.0.2.10", "192.0.2.99")
        for item in patches:
            item.start()
        try:
            assert mod.resolve_target("env", "opnsense@fw-b", tmp_path) == "192.0.2.99"
            lookup = cast(MagicMock, mod.connect_address_for)
            lookup.assert_called_once_with("opnsense@fw-b")
        finally:
            patch.stopall()

    def test_ssh_host_is_used_without_an_override(self, tmp_path: Path) -> None:
        patches = self._patched("192.0.2.10")
        for item in patches:
            item.start()
        try:
            assert mod.resolve_target("env", "opnsense", tmp_path) == "192.0.2.10"
        finally:
            patch.stopall()

    def test_unreadable_settings_raise_runtime_error(self, tmp_path: Path) -> None:
        with (
            patch.object(mod, "ConfigManager", side_effect=ValueError("bad")),
            pytest.raises(RuntimeError, match="settings could not be read"),
        ):
            mod.resolve_target("env", "opnsense", tmp_path)


class TestInstall:
    def test_order(self) -> None:
        with patch(RUN, return_value=_done("{}")) as run:
            mod.install(TARGET, mod.WatchdogConfig())
        programs = _programs(run)
        assert len(programs) == 4
        assert mod.CHECK_PATH in programs[0]
        assert programs[1] == mod._CHECK_SCRIPT
        assert mod.RC_PATH in programs[2]
        assert programs[3] == mod._RESTART_SCRIPT
        assert "start </dev/null >/dev/null" in mod._RESTART_SCRIPT

    def test_failing_check_stops_before_the_rc_file(self) -> None:
        answers = [_done("{}"), _done(code=1, err="fsync failed")]
        with (
            patch(RUN, side_effect=answers) as run,
            pytest.raises(RuntimeError, match="rc file was not written"),
        ):
            mod.install(TARGET, mod.WatchdogConfig())
        assert run.call_count == 2

    def test_check_timeout_stops_too(self) -> None:
        answers: list[Any] = [_done("{}"), subprocess.TimeoutExpired("ssh", 90)]
        with patch(RUN, side_effect=answers) as run, pytest.raises(RuntimeError, match="timed out"):
            mod.install(TARGET, mod.WatchdogConfig())
        assert run.call_count == 2


class TestRemove:
    def test_parses_the_result(self) -> None:
        out = json.dumps({"removed": [mod.RC_PATH], "kept": [mod.CHECK_PATH], "stopped": True})
        with patch(RUN, return_value=_done(out)):
            result = mod.remove(TARGET)
        assert result == mod.RemoveResult((mod.RC_PATH,), (mod.CHECK_PATH,), True)

    def test_service_that_does_not_stop_raises(self) -> None:
        with (
            patch(RUN, return_value=_done(code=1, err="still running")),
            pytest.raises(RuntimeError, match="still running"),
        ):
            mod.remove(TARGET)

    def test_bad_output_raises(self) -> None:
        with patch(RUN, return_value=_done("{}")), pytest.raises(RuntimeError, match="parsed"):
            mod.remove(TARGET)


def _in_sync(config: mod.WatchdogConfig) -> mod.WatchdogState:
    return mod.WatchdogState(
        uid=0,
        check=mod.FileState("file", 0o755, 0, 0, mod.render_check_script()),
        rc=mod.FileState("file", 0o644, 0, 0, mod.render_rc_conf(config)),
        probe=mod.FileState(),
        processes=(("-P", "/var/run/watchdogd.pid", *mod.watchdog_flags(config)),),
    )


def _clean() -> mod.WatchdogState:
    return mod.WatchdogState(0, mod.FileState(), mod.FileState(), mod.FileState(), ())


def _check(mode: int = 0o755, uid: int = 0, content: str | None = None) -> mod.FileState:
    return mod.FileState("file", mode, uid, 0, content or mod.render_check_script())


class TestDrift:
    def test_in_sync_has_no_deltas(self) -> None:
        config = mod.WatchdogConfig()
        assert mod.drift(config, _in_sync(config)) == []

    def test_extra_process_arguments_are_not_drift(self) -> None:
        config = mod.WatchdogConfig()
        assert mod.service_word(config, _in_sync(config)) == "ok"

    def test_clean_firewall_shows_the_settings(self) -> None:
        names = {d.field: (d.old, d.new) for d in mod.drift(mod.WatchdogConfig(), _clean())}
        assert names["enabled"] == (False, True)
        assert names["timeout"] == (None, 120)
        assert names["check_script"] == ("missing", "installed")
        assert names["service"] == ("stopped", "running")

    def test_changed_timeout_shows_old_and_new(self) -> None:
        state = _in_sync(mod.WatchdogConfig(timeout=120))
        deltas = mod.drift(mod.WatchdogConfig(timeout=240), state)
        assert {d.field: (d.old, d.new) for d in deltas}["timeout"] == (120, 240)

    @pytest.mark.parametrize(
        ("change", "field"),
        [
            ({"check": _check(mode=0o644)}, "check_script"),
            ({"check": _check(uid=1001)}, "check_script"),
            ({"check": _check(content=mod.MARKER + "\nedited")}, "check_script"),
            ({"check": mod.FileState("other")}, "check_script"),
            ({"processes": ()}, "service"),
            ({"processes": (("-t", "30"),)}, "service"),
            ({"processes": (("-t", "30"), ("-t", "30"))}, "service"),
        ],
    )
    def test_each_difference_is_a_change(self, change: dict[str, Any], field: str) -> None:
        config = mod.WatchdogConfig()
        state = mod.WatchdogState(**{**_in_sync(config).__dict__, **change})
        assert field in {d.field for d in mod.drift(config, state)}

    def test_old_flags_in_the_running_service(self) -> None:
        config = mod.WatchdogConfig()
        old = mod.watchdog_flags(mod.WatchdogConfig(timeout=90))
        state = mod.WatchdogState(**{**_in_sync(config).__dict__, "processes": (old,)})
        assert mod.service_word(config, state) == "running with other flags"

    def test_disabled_is_a_change_only_when_installed(self) -> None:
        off = mod.WatchdogConfig(enabled=False)
        assert [d.field for d in mod.drift(off, _in_sync(mod.WatchdogConfig()))] == ["enabled"]
        assert mod.drift(off, _clean()) == []

    def test_unmarked_files_warn_on_install(self) -> None:
        unmarked = mod.FileState("file", 0o644, 0, 0, "watchdogd_enable=YES\n")
        state = mod.WatchdogState(0, mod.FileState(), unmarked, mod.FileState(), ())
        warnings = mod.install_warnings(state)
        assert len(warnings) == 1
        assert mod.RC_PATH in warnings[0]
        assert "replaced" in warnings[0]
