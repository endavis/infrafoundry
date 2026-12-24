"""Tests for the lease subnet ID reconcile over SSH (#2105). SSH and the socket are mocked."""

from __future__ import annotations

import ast
import json
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.providers.opnsense.services import kea_lease_subnets as mod

NOW = 1_000_000.0
MAC = "02:00:00:00:00:01"
_TARGET = MagicMock(name="target")


def _lease(address: str, subnet_id: int, hostname: str = "host-a") -> dict[str, Any]:
    return {
        "ip-address": address,
        "hw-address": MAC,
        "valid-lft": 4000,
        "cltt": int(NOW),
        "subnet-id": subnet_id,
        "state": 0,
        "hostname": hostname,
    }


def _read(leases: list[dict[str, Any]], **over: Any) -> subprocess.CompletedProcess[str]:
    data: dict[str, Any] = {
        "config_result": 0,
        "leases_result": 0,
        "subnets": [
            {"id": 1, "subnet": "192.0.2.0/24"},
            {"id": 2, "subnet": "198.51.100.0/24"},
        ],
        "leases": leases,
    }
    data.update(over)
    return subprocess.CompletedProcess([], 0, stdout=json.dumps(data), stderr="")


def _done(out: str = "", code: int = 0, err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


@pytest.fixture(autouse=True)
def _fresh() -> Any:
    mod.reset_warning_state_for_tests()
    yield
    mod.reset_warning_state_for_tests()


def _run(fix: bool, *responses: Any, target: Any = _TARGET) -> tuple[dict[str, list[str]], Any]:
    with (
        patch.object(mod, "_resolve_target", return_value=target),
        patch.object(mod.installer, "run_remote_script", side_effect=list(responses)) as run,
    ):
        return mod.reconcile("env", "opnsense", Path("."), fix=fix, now=NOW), run


def test_plan_reads_once_and_only_lists() -> None:
    out, run = _run(False, _read([_lease("192.0.2.10", 2)]))
    assert run.call_count == 1
    assert out["warnings"] == []
    assert len(out["report"]) == 1
    assert "will move" in out["report"][0]


def test_apply_sends_exact_payload() -> None:
    answers = _done(json.dumps([{"result": 0, "text": "ok"}, {"result": 0, "text": "ok"}]))
    out, run = _run(True, _read([_lease("192.0.2.10", 2), _lease("203.0.113.9", 1)]), answers)
    assert run.call_count == 2
    script = run.call_args_list[1].args[1]
    assert script.startswith("exec python3 - <<'")
    tree = ast.parse(script.split("\n", 1)[1].rsplit(mod._DELIMITER, 1)[0])  # no-clash case
    assert tree
    payload = next(
        ast.literal_eval(node.value.args[0])
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and getattr(node.targets[0], "id", "") == "COMMANDS"
        and isinstance(node.value, ast.Call)
    )
    commands = json.loads(payload)
    assert [c["command"] for c in commands] == ["lease4-update", "lease4-del"]
    assert commands[0]["arguments"]["subnet-id"] == 1
    assert commands[1]["arguments"] == {"ip-address": "203.0.113.9"}
    assert out["warnings"] == []
    assert len(out["report"]) == 2
    assert "moved" in out["report"][0]


def test_per_lease_kea_error_is_a_warning() -> None:
    answers = _done(json.dumps([{"result": 1, "text": "boom\x1b"}]))
    out, _ = _run(True, _read([_lease("192.0.2.10", 2)]), answers)
    assert out["report"] == []
    assert out["warnings"] == ["kea lease4-update for 192.0.2.10 returned 1: boom"]


def test_no_mismatch_only_reads() -> None:
    out, run = _run(True, _read([_lease("192.0.2.10", 1)]))
    assert run.call_count == 1
    assert out == {"report": [], "warnings": []}


@pytest.mark.parametrize(
    "hostname",
    ["a\"b'c", "x\ny", mod._DELIMITER, "$(id)", "`id`", "\\n\\", "\u00e9\u2028"],
)
def test_hostname_never_breaks_the_program(hostname: str) -> None:
    out, run = _run(
        True,
        _read([_lease("192.0.2.10", 2, hostname=hostname)]),
        _done(json.dumps([{"result": 0}])),
    )
    script = run.call_args_list[1].args[1]
    lines = script.split("\n")
    delimiter = lines[0].split("<<'")[1].rstrip("'")
    assert lines.count(delimiter) == 1
    assert lines[-2] == delimiter
    program = script.split("\n", 1)[1].rsplit(delimiter, 1)[0]
    ast.parse(program)
    commands = _commands(program)
    assert commands[0]["arguments"]["hostname"] == hostname
    assert out["warnings"] == []


def _commands(program: str) -> list[dict[str, Any]]:
    tree = ast.parse(program)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "COMMANDS":
            value = node.value
            assert isinstance(value, ast.Call)
            loaded: list[dict[str, Any]] = json.loads(ast.literal_eval(value.args[0]))
            return loaded
    raise AssertionError("no COMMANDS")


@pytest.mark.parametrize(
    "response",
    [
        _done("", 255, "ssh: connect to host failed"),
        _done("not json"),
        _read([], config_result=1),
        _read([], leases_result=2),
        _read([], subnets="x"),
        RuntimeError("Required SSH tool(s) not on PATH: ssh"),
        subprocess.TimeoutExpired("ssh", 60),
        OSError("boom"),
    ],
)
def test_every_skip_warns_once_and_never_raises(response: Any) -> None:
    out, _ = _run(False, response, response)
    assert len(out["warnings"]) == 1
    assert out["warnings"][0].startswith("dhcp lease subnet ids not checked")
    again, _ = _run(False, response)
    assert again["warnings"] == []


def test_no_ssh_host_warns_once() -> None:
    with patch.object(mod, "_resolve_target", return_value=None):
        first = mod.reconcile("env", "opnsense", Path("."), fix=True)
        second = mod.reconcile("env", "opnsense", Path("."), fix=True)
    assert "no ssh_host" in first["warnings"][0]
    assert second["warnings"] == []


def test_unresolvable_settings_warn_without_raising() -> None:
    with patch.object(mod, "_resolve_target", side_effect=ValueError("bad")):
        out = mod.reconcile("env", "opnsense", Path("."), fix=False)
    assert len(out["warnings"]) == 1


def test_write_failure_and_mismatched_answers_are_skips() -> None:
    out, _ = _run(True, _read([_lease("192.0.2.10", 2)]), _done("", 1, "denied"))
    assert "ssh exited 1" in out["warnings"][0]
    mod.reset_warning_state_for_tests()
    out, _ = _run(True, _read([_lease("192.0.2.10", 2)]), _done("[]"))
    assert "could not be matched" in out["warnings"][0]


def test_programs_parse_and_ssh_options_keep_host_key_checking() -> None:
    ast.parse(mod._READ_PROGRAM)
    ast.parse(mod._write_program([{"command": "x", "arguments": {"a": "q'\"\\"}}]))
    assert "StrictHostKeyChecking=no" not in mod._script(mod._READ_PROGRAM)


def test_resolve_target_uses_connect_address_and_ssh_settings(tmp_path: Path) -> None:
    ssh = MagicMock(host="192.0.2.1", user="root", port="22", key="")
    with (
        patch.object(mod, "ConfigManager"),
        patch("infrafoundry.secrets.environment.resolve_secret_settings", return_value={}),
        patch.object(mod, "firewall_settings", return_value={}),
        patch.object(mod, "resolve_ssh_settings", return_value=ssh),
        patch.object(mod, "connect_address_for", return_value="198.51.100.7"),
    ):
        target = mod._resolve_target("env", "opnsense", tmp_path)
    assert target is not None
    assert target.host == "198.51.100.7"
    ssh.host = ""
    with (
        patch.object(mod, "ConfigManager"),
        patch("infrafoundry.secrets.environment.resolve_secret_settings", return_value={}),
        patch.object(mod, "firewall_settings", return_value={}),
        patch.object(mod, "resolve_ssh_settings", return_value=ssh),
        patch.object(mod, "connect_address_for", return_value=None),
    ):
        assert mod._resolve_target("env", "opnsense", tmp_path) is None


# ---------------------------------------------------------------------------
# The remote programs against a fake Kea socket
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="needs AF_UNIX sockets and a POSIX path")
def test_remote_programs_against_a_fake_kea_socket(tmp_path: Path) -> None:
    path = str(tmp_path / "k.sock")
    if len(path) > 100:
        pytest.skip("socket path too long for AF_UNIX")
    seen: list[str] = []
    answers = {
        "config-get": {
            "result": 0,
            "arguments": {
                "Dhcp4": {
                    "subnet4": [{"id": 1, "subnet": "192.0.2.0/24", "secret": "x"}],
                    "shared-networks": [{"subnet4": [{"id": 2, "subnet": "198.51.100.0/24"}]}],
                    "password": "hidden",
                }
            },
        },
        "lease4-get-all": {"result": 0, "arguments": {"leases": [_lease("192.0.2.10", 2)]}},
        "lease4-update": {"result": 0, "text": "updated"},
        "lease4-del": {"result": 1, "text": "nope"},
    }
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(8)
    server.settimeout(20)

    def serve() -> None:
        try:
            while True:
                conn, _ = server.accept()
                with conn:
                    data = b""
                    while True:
                        data += conn.recv(65536)
                        try:
                            command = json.loads(data.decode())
                            break
                        except ValueError:
                            continue
                    seen.append(command["command"])
                    conn.sendall(json.dumps(answers[command["command"]]).encode())
        except OSError:
            return

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()

    def execute(program: str) -> Any:
        patched = program.replace(mod.SOCKET_PATH, path)
        done = subprocess.run(
            [sys.executable, "-I", "-"],
            input=patched,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    read = execute(mod._READ_PROGRAM)
    assert read["subnets"] == [
        {"id": 1, "subnet": "192.0.2.0/24"},
        {"id": 2, "subnet": "198.51.100.0/24"},
    ]
    assert "hidden" not in json.dumps(read)
    assert read["leases"][0]["ip-address"] == "192.0.2.10"
    written = execute(
        mod._write_program(
            [
                {"command": "lease4-update", "arguments": {"hostname": "q'\"\n"}},
                {"command": "lease4-del", "arguments": {"ip-address": "203.0.113.9"}},
            ]
        )
    )
    assert [w["result"] for w in written] == [0, 1]
    assert seen == ["config-get", "lease4-get-all", "lease4-update", "lease4-del"]
    server.close()
