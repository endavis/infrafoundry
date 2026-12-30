"""The ucode module probe and installer (#2143, ADR-0062)."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from infrafoundry.providers.openwrt.glinet.tailscale import SshOutput
from infrafoundry.providers.openwrt.ucode_modules import (
    MISSING_PREFIX,
    MODULE_PROBE,
    OPKG,
    PACKAGES,
    PROBED,
    ModuleState,
    UcodeModulesError,
    install_packages,
    parse_modules,
    probe_modules,
)


class ScriptedSsh:
    """Answers each command in order and records it."""

    def __init__(self, *answers: SshOutput) -> None:
        self.answers = list(answers)
        self.commands: list[str] = []

    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
        self.commands.append(command)
        return self.answers.pop(0)


def _probe_output(*missing: str, opkg: bool = True) -> SshOutput:
    lines = [PROBED, *(f"{MISSING_PREFIX}{m}" for m in missing)]
    if opkg:
        lines.append(OPKG)
    return SshOutput(0, "\n".join(lines) + "\n")


def test_parser_reads_none_some_and_all_missing() -> None:
    assert parse_modules(f"{PROBED}\n{OPKG}\n") == ModuleState((), True)
    some = parse_modules(f"{PROBED}\n{MISSING_PREFIX}uci\n")
    assert some == ModuleState(("ucode-mod-uci",), False)
    everything = parse_modules(
        f"{PROBED}\n{MISSING_PREFIX}ubus\n{MISSING_PREFIX}fs\n{MISSING_PREFIX}uci\n{OPKG}\n"
    )
    assert everything == ModuleState(PACKAGES, True)  # fixed order, not the output's


def test_parser_reports_nothing_without_ucode() -> None:
    assert parse_modules(OPKG + "\n") is None
    assert parse_modules("") is None


def test_probe_is_inconclusive_on_a_failed_ssh_call() -> None:
    assert probe_modules(ScriptedSsh(SshOutput(255, "", "ssh did not complete"))) is None


def test_probe_contains_no_write_command() -> None:
    for word in ("install", "update", "remove", "uci set", "uci commit", "mv ", "tee "):
        assert word not in MODULE_PROBE
    assert MODULE_PROBE.endswith("true")


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.mark.skipif(sys.platform == "win32", reason="runs the fragment under a POSIX /bin/sh")
def test_probe_runs_under_sh_with_a_stub_ucode(tmp_path: Path) -> None:
    _stub(tmp_path / "ucode", 'case "$2" in *"from \'uci\'"*) exit 255;; esac\nexit 0')
    _stub(tmp_path / "opkg", "exit 0")
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(
        ["/bin/sh", "-c", MODULE_PROBE], capture_output=True, text=True, env=env, check=False
    )
    assert done.returncode == 0
    assert parse_modules(done.stdout) == ModuleState(("ucode-mod-uci",), True)
    assert re.search(rf"^{PROBED}$", done.stdout, re.MULTILINE)


@pytest.mark.skipif(sys.platform == "win32", reason="runs the fragment under a POSIX /bin/sh")
def test_probe_exits_zero_and_reports_nothing_without_ucode(tmp_path: Path) -> None:
    env = {**os.environ, "PATH": str(tmp_path)}
    done = subprocess.run(
        ["/bin/sh", "-c", MODULE_PROBE], capture_output=True, text=True, env=env, check=False
    )
    assert done.returncode == 0
    assert parse_modules(done.stdout) is None


def test_install_sends_only_the_missing_packages_in_order() -> None:
    ssh = ScriptedSsh(SshOutput(0, "busybox - 1.36\n"), SshOutput(0), SshOutput(0), _probe_output())
    install_packages(ssh, ["ucode-mod-uci", "ucode-mod-fs"])
    assert ssh.commands == [
        "opkg list-installed",
        "opkg update",
        "opkg install --nodeps ucode-mod-fs ucode-mod-uci",
        MODULE_PROBE,
    ]


def test_install_refuses_names_outside_the_list() -> None:
    ssh = ScriptedSsh()
    with pytest.raises(UcodeModulesError, match="outside the list"):
        install_packages(ssh, ["ucode-mod-fs", "dropbear"])
    assert ssh.commands == []


def test_an_installed_but_broken_package_stops_before_any_write() -> None:
    ssh = ScriptedSsh(SshOutput(0, "ucode-mod-fs - 2024.1\n"))
    with pytest.raises(UcodeModulesError, match="ucode-mod-fs is installed"):
        install_packages(ssh, ["ucode-mod-fs"])
    assert ssh.commands == ["opkg list-installed"]


def test_a_failed_update_stops_before_install() -> None:
    ssh = ScriptedSsh(SshOutput(0), SshOutput(1, "", "no route to the feed"))
    with pytest.raises(UcodeModulesError, match="opkg update exited 1: no route"):
        install_packages(ssh, ["ucode-mod-fs"])
    assert len(ssh.commands) == 2


def test_a_failed_install_names_the_tail_of_the_error() -> None:
    ssh = ScriptedSsh(SshOutput(0), SshOutput(0), SshOutput(1, "", "unknown package"))
    with pytest.raises(UcodeModulesError, match="opkg install exited 1: unknown package"):
        install_packages(ssh, ["ucode-mod-fs"])


def test_an_install_that_lost_the_session_says_the_result_is_unknown() -> None:
    ssh = ScriptedSsh(SshOutput(0), SshOutput(0), SshOutput(255, "", "ssh did not complete"))
    with pytest.raises(UcodeModulesError, match="result is unknown; run the command again"):
        install_packages(ssh, ["ucode-mod-fs"])


def test_a_module_that_still_does_not_load_is_an_error() -> None:
    ssh = ScriptedSsh(SshOutput(0), SshOutput(0), SshOutput(0), _probe_output("fs"))
    with pytest.raises(UcodeModulesError, match="ucode-mod-fs still does not load"):
        install_packages(ssh, ["ucode-mod-fs"])


def test_an_inconclusive_second_probe_is_an_error() -> None:
    ssh = ScriptedSsh(SshOutput(0), SshOutput(0), SshOutput(0), SshOutput(255))
    with pytest.raises(UcodeModulesError, match="could not be checked after the install"):
        install_packages(ssh, ["ucode-mod-fs"])


def test_nothing_to_install_runs_nothing() -> None:
    ssh = ScriptedSsh()
    install_packages(ssh, [])
    assert ssh.commands == []
