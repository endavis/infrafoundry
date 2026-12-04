"""The glinet.tailscale component: schema, probe, plan, install flow and script (#1742)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from infrafoundry.providers.openwrt.glinet.tailscale import (
    FAILURES,
    PREFS_COMMAND,
    PROBE_COMMAND,
    STAGE_DIR,
    SshOutput,
    SubprocessSsh,
    TailscaleError,
    TailscaleInstaller,
    arch_asset,
    check_tailscale_resources,
    install_script,
    is_tailnet_address,
    parse_probe,
    parse_run_ssh,
    plan_line,
    spec_of,
    ssh_plan_line,
    ssh_refusals,
)
from infrafoundry.providers.openwrt.glinet.tailscale_release import (
    ReleaseAsset,
    TailscaleReleaseError,
)
from infrafoundry.providers.openwrt.settings import OpenWrtSettings

from .conftest import res

pytestmark = pytest.mark.unit

TYPE = "glinet.tailscale"
SHA = "ab" * 32
BUILD = b"fake-build"


def ts(name: str = "ts", **config: object):  # type: ignore[no-untyped-def]
    return res(TYPE, name, **config)


def _messages(*resources: object) -> str:
    return "\n".join(f.message for f in check_tailscale_resources(list(resources)))  # type: ignore[arg-type]


# ----- schema -----


def test_valid_resource_has_no_findings() -> None:
    assert check_tailscale_resources([ts(version="1.106.3"), res("dhcp.host", "x")]) == []
    assert check_tailscale_resources([ts(version="1.106.3", sha256=SHA.upper())]) == []


def test_entry_without_config_key_ignores_selectors() -> None:
    resource = res(TYPE, "ts", version="1.106.3", device="router-a", provider="openwrt")
    assert check_tailscale_resources([resource]) == []


@pytest.mark.parametrize("version", ["1.106", "v1.106.3", "1.106.3-tiny", 5, ""])
def test_bad_version(version: object) -> None:
    assert "'version' is required" in _messages(ts(version=version))


def test_missing_version_unknown_field_bad_sha_and_name() -> None:
    assert "'version' is required" in _messages(ts())
    assert "unknown field(s): channel" in _messages(ts(version="1.2.3", channel="x"))
    assert "'sha256' must be 64 hexadecimal" in _messages(ts(version="1.2.3", sha256="abc"))
    assert "resource name may use only" in _messages(ts("bad name", version="1.2.3"))


def test_two_resources_on_one_device() -> None:
    text = _messages(ts("a", version="1.2.3"), ts("b", version="1.2.3"))
    assert "only one glinet.tailscale resource is allowed per device" in text


def test_spec_of_normalizes_sha_and_rejects_invalid() -> None:
    spec = spec_of(ts(version="1.2.3", sha256=SHA.upper()))
    assert spec.sha256 == SHA and spec.version == "1.2.3"
    with pytest.raises(TailscaleError):
        spec_of(ts())


# ----- arch and probe -----


@pytest.mark.parametrize(
    ("machine", "endian", "asset"),
    [
        ("aarch64", "", "tailscaled-linux-arm64"),
        ("armv7l", "", "tailscaled-linux-arm"),
        ("x86_64", "", "tailscaled-linux-amd64"),
        ("mips", "big", "tailscaled-linux-mips"),
        ("mips", "little", "tailscaled-linux-mipsle"),
        ("mips64", "little", "tailscaled-linux-mips64le"),
    ],
)
def test_arch_asset(machine: str, endian: str, asset: str) -> None:
    assert arch_asset(machine, endian) == asset


@pytest.mark.parametrize(("machine", "endian"), [("riscv64", ""), ("mips", ""), ("sparc", "big")])
def test_arch_asset_unsupported(machine: str, endian: str) -> None:
    with pytest.raises(TailscaleError, match="no Tailscale build is published"):
        arch_asset(machine, endian)


def probe_out(version: str = "1.102.3-tiny-t1a2b3", machine: str = "aarch64") -> str:
    return f"MACHINE={machine}\nENDIAN=1\nVERSION={version}\nFREE_KB=20000\nLAYOUT=ok\n"


def test_parse_probe_ignores_a_tiny_suffix() -> None:
    probe = parse_probe(probe_out())
    assert probe.version == "1.102.3" and probe.machine == "aarch64"
    assert probe.endian == "little" and probe.free_kb == 20000


def test_parse_probe_missing_layout_or_version() -> None:
    with pytest.raises(TailscaleError, match="not installed"):
        parse_probe("MACHINE=aarch64\nFREE_KB=1\n")
    assert parse_probe(probe_out(version="")).version is None


# ----- installer -----


class FakeSsh:
    """Answers the probe and the staging calls; the status polls come from a script."""

    def __init__(self, probe: SshOutput, polls: list[SshOutput] | None = None) -> None:
        self.probe = probe
        self.polls = list(polls or [])
        self.calls: list[tuple[str, bytes | None]] = []

    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
        self.calls.append((command, stdin))
        if command == PROBE_COMMAND:
            return self.probe
        if command == f"cat {STAGE_DIR}/status":
            return self.polls.pop(0) if self.polls else SshOutput(0, "running\n")
        return SshOutput(0)


class FakeReleases:
    def __init__(self, *, sha: str = SHA, size: int = 6_000_000, fail: str | None = None) -> None:
        self.asset = ReleaseAsset("1.106.3", "tailscaled-linux-arm64", "https://x", size, sha)
        self.fail = fail
        self.resolved = 0
        self.downloaded: list[str | None] = []

    def resolve(self, version: str, asset_name: str) -> ReleaseAsset:
        self.resolved += 1
        if self.fail == "resolve":
            raise TailscaleReleaseError("no release v1.106.3 in x")
        assert asset_name == "tailscaled-linux-arm64"
        return self.asset

    def download(self, asset: ReleaseAsset, expected_sha256: str | None = None) -> bytes:
        self.downloaded.append(expected_sha256)
        if self.fail == "download":
            raise TailscaleReleaseError("the download does not match the release checksum")
        return BUILD


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def installer(ssh: FakeSsh, releases: FakeReleases, clock: Clock | None = None):  # type: ignore[no-untyped-def]
    clock = clock or Clock()
    return TailscaleInstaller(
        ssh, releases, sleep=clock.sleep, clock=clock, poll_interval=3.0, timeout=30.0
    )


def test_plan_reports_the_change_and_sha() -> None:
    entry = installer(FakeSsh(SshOutput(0, probe_out())), FakeReleases()).plan(
        ts(version="1.106.3")
    )
    assert entry.changes == 1
    assert entry.line == f"glinet.tailscale 'ts': 1.102.3 → 1.106.3 (sha256 {SHA})"


def test_plan_up_to_date_makes_no_github_call() -> None:
    releases = FakeReleases()
    entry = installer(FakeSsh(SshOutput(0, probe_out("1.106.3-tiny"))), releases).plan(
        ts(version="1.106.3")
    )
    assert entry.changes == 0 and entry.line == "glinet.tailscale 'ts': up to date (1.106.3)"
    assert releases.resolved == 0


def test_plan_failures() -> None:
    ok = SshOutput(0, probe_out())
    with pytest.raises(TailscaleError, match="no release"):
        installer(FakeSsh(ok), FakeReleases(fail="resolve")).plan(ts(version="1.106.3"))
    with pytest.raises(TailscaleError, match="ssh probe exited 255"):
        installer(FakeSsh(SshOutput(255, "", "refused")), FakeReleases()).plan(
            ts(version="1.106.3")
        )
    with pytest.raises(TailscaleError, match="architecture riscv64"):
        installer(FakeSsh(SshOutput(0, probe_out(machine="riscv64"))), FakeReleases()).plan(
            ts(version="1.106.3")
        )
    with pytest.raises(TailscaleError, match="free flash"):
        installer(FakeSsh(ok), FakeReleases(size=40_000_000)).plan(ts(version="1.106.3"))
    with pytest.raises(TailscaleError, match="declared sha256 differs"):
        installer(FakeSsh(ok), FakeReleases()).plan(ts(version="1.106.3", sha256="cd" * 32))


def test_install_noop_downloads_and_writes_nothing() -> None:
    ssh, releases = FakeSsh(SshOutput(0, probe_out("1.106.3"))), FakeReleases()
    assert installer(ssh, releases).install(ts(version="1.106.3")) is False
    assert releases.downloaded == [] and [c for c, _ in ssh.calls] == [PROBE_COMMAND]


def test_install_streams_launches_detached_and_polls_until_ok() -> None:
    ssh = FakeSsh(SshOutput(0, probe_out()), [SshOutput(0, "running\n"), SshOutput(0, "ok\n")])
    releases = FakeReleases()
    assert installer(ssh, releases).install(ts(version="1.106.3", sha256=SHA)) is True
    assert releases.downloaded == [SHA]
    streamed = [s for _, s in ssh.calls if s]
    assert BUILD in streamed and install_script().encode() in streamed
    launch = next(c for c, _ in ssh.calls if c.startswith("( trap"))
    assert f"1.106.3 {SHA} 6000000" in launch and launch.endswith("echo started")
    assert launch.count("&") >= 1 and "< /dev/null" in launch
    # busybox on GL.iNet may lack nohup; the launch must not need it (#1742 live test).
    assert "nohup" not in launch
    # The script writes its own first status, so a failed launch leaves none.
    assert not any("status" in c for c, _ in ssh.calls if c.startswith("rm -rf") and "mkdir" in c)
    assert ssh.calls[-1][0].startswith("rm -rf")


def test_install_reports_a_script_that_never_started() -> None:
    """No status after the start grace: the launch failed, and the log tail is reported."""

    class NeverStarted(FakeSsh):
        def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
            if command.startswith("tail -n 5"):
                self.calls.append((command, stdin))
                return SshOutput(0, "/bin/sh: something: not found\n")
            return super().run(command, stdin, timeout)

    missing = SshOutput(1, "", "No such file or directory")
    ssh = NeverStarted(SshOutput(0, probe_out()), [missing] * 20)
    with pytest.raises(TailscaleError) as raised:
        installer(ssh, FakeReleases()).install(ts(version="1.106.3"))
    assert raised.match("did not start")
    assert raised.match("not changed")
    assert raised.match("something: not found")


def test_install_tolerates_a_disconnect_then_ok() -> None:
    ssh = FakeSsh(
        SshOutput(0, probe_out()),
        [SshOutput(255, "", "closed"), SshOutput(255), SshOutput(0, "ok\n")],
    )
    assert installer(ssh, FakeReleases()).install(ts(version="1.106.3")) is True


def test_install_times_out_without_a_status() -> None:
    ssh = FakeSsh(SshOutput(0, probe_out()), [SshOutput(255)] * 100)
    with pytest.raises(TailscaleError, match="timed out"):
        installer(ssh, FakeReleases()).install(ts(version="1.106.3"))


def test_install_host_checksum_failure_only_probed() -> None:
    ssh = FakeSsh(SshOutput(0, probe_out()))
    with pytest.raises(TailscaleError, match="does not match"):
        installer(ssh, FakeReleases(fail="download")).install(ts(version="1.106.3"))
    assert [c for c, _ in ssh.calls] == [PROBE_COMMAND]


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (31, "previous binary was kept"),
        (35, "rolled back|restored"),
        (36, "tailscaled.infrafoundry-prev"),
    ],
)
def test_router_failures(code: int, text: str) -> None:
    ssh = FakeSsh(SshOutput(0, probe_out()), [SshOutput(0, f"fail:{code}\n")])
    with pytest.raises(TailscaleError) as caught:
        installer(ssh, FakeReleases()).install(ts(version="1.106.3"))
    import re

    assert re.search(text, str(caught.value))
    assert FAILURES[code] in str(caught.value)


def test_unknown_failure_code() -> None:
    ssh = FakeSsh(SshOutput(0, probe_out()), [SshOutput(0, "fail:99\n")])
    with pytest.raises(TailscaleError, match="fail:99"):
        installer(ssh, FakeReleases()).install(ts(version="1.106.3"))


def test_staging_error_is_reported() -> None:
    class Broken(FakeSsh):
        def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0):  # type: ignore[no-untyped-def]
            if command.startswith("rm -rf") and "mkdir" in command:
                return SshOutput(1)
            return super().run(command, stdin, timeout)

    with pytest.raises(TailscaleError, match="staging directory"):
        installer(Broken(SshOutput(0, probe_out())), FakeReleases()).install(ts(version="1.106.3"))


def test_two_installs_do_not_overlap() -> None:
    active = 0
    peak = 0
    guard = threading.Lock()

    class Slow(FakeSsh):
        def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0):  # type: ignore[no-untyped-def]
            nonlocal active, peak
            if command.startswith("( trap"):
                with guard:
                    active += 1
                    peak = max(peak, active)
                time.sleep(0.05)
                with guard:
                    active -= 1
            return super().run(command, stdin, timeout)

    def go() -> None:
        ssh = Slow(SshOutput(0, probe_out()), [SshOutput(0, "ok\n")])
        installer(ssh, FakeReleases()).install(ts(version="1.106.3"))

    threads = [threading.Thread(target=go) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 1


def test_plan_line_unknown_current() -> None:
    spec = spec_of(ts(version="1.2.3"))
    assert (
        plan_line("ts", None, spec, SHA) == f"glinet.tailscale 'ts': unknown → 1.2.3 (sha256 {SHA})"
    )


def test_subprocess_ssh_uses_strict_host_key_checking(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        seen["argv"], seen["input"] = argv, kwargs["input"]
        return subprocess.CompletedProcess(argv, 0, b"out", b"")

    monkeypatch.setattr("infrafoundry.providers.openwrt.glinet.tailscale.subprocess.run", fake_run)
    result = SubprocessSsh(OpenWrtSettings(address="192.0.2.7")).run("true", b"data")
    argv = seen["argv"]
    assert isinstance(argv, list)
    assert "StrictHostKeyChecking=yes" in argv and "HostKeyAlias=192.0.2.7" in argv
    assert argv[-3:] == ["--", "192.0.2.7", "true"] and seen["input"] == b"data"
    assert result.stdout == "out"


def test_subprocess_ssh_timeout_reads_as_no_session(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv: list[str], **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr("infrafoundry.providers.openwrt.glinet.tailscale.subprocess.run", fake_run)
    assert SubprocessSsh(OpenWrtSettings(address="192.0.2.7")).run("true").returncode == 255


# ----- the install script, run for real -----

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="runs the POSIX /bin/sh script")
OLD = "#!/bin/sh\necho 1.0.0\n"


def _fake(version: str) -> bytes:
    return f"#!/bin/sh\necho {version}-tiny\necho extra\n".encode()


class Router:
    """A directory tree standing in for the router's filesystem."""

    def __init__(self, root: Path, staged: bytes) -> None:
        self.stage = root / "stage"
        self.bin = root / "usr-sbin"
        self.etc = root / "etc-tailscale"
        for d in (self.stage, self.bin, self.etc):
            d.mkdir()
        (self.stage / "tailscaled").write_bytes(staged)
        (self.bin / "tailscaled").write_text(OLD)
        (self.bin / "tailscaled").chmod(0o755)
        (self.bin / "tailscale").symlink_to(self.bin / "tailscaled")
        (self.etc / "state").write_text("node-identity")
        self.script = root / "install.sh"
        self.script.write_text(install_script())
        self.staged = staged

    def run(
        self, *, version: str = "1.2.3", sha: str | None = None, size: int | None = None, **env: str
    ) -> subprocess.CompletedProcess[str]:
        sha = sha or hashlib.sha256(self.staged).hexdigest()
        size = len(self.staged) if size is None else size
        environment = {
            "PATH": os.environ["PATH"],
            "IF_STAGE": str(self.stage),
            "IF_BIN_DIR": str(self.bin),
            "IF_RESTART": "true",
            "IF_RUNNING": "true",
            "IF_VERIFY_WAIT": "1",
            **env,
        }
        return subprocess.run(
            ["/bin/sh", str(self.script), version, sha, str(size)],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def status(self) -> str:
        return (self.stage / "status").read_text().strip()

    def identity_untouched(self) -> bool:
        return (self.etc / "state").read_text() == "node-identity" and [
            p.name for p in self.etc.iterdir()
        ] == ["state"]

    def original_kept(self) -> bool:
        return (
            (self.bin / "tailscaled").read_text() == OLD
            and (self.bin / "tailscale").is_symlink()
            and not (self.bin / "tailscaled.infrafoundry-prev").exists()
        )


@posix_only
def test_script_installs_and_cleans_up(tmp_path: Path) -> None:
    router = Router(tmp_path, _fake("1.2.3"))
    done = router.run()
    assert done.returncode == 0, done.stderr
    assert router.status() == "ok"
    assert (router.bin / "tailscaled").read_bytes() == router.staged
    assert (router.bin / "tailscale").is_symlink()
    assert (
        not list(router.bin.glob("*.infrafoundry-*")) and not (router.stage / "tailscaled").exists()
    )
    assert router.identity_untouched()


@posix_only
def test_script_size_mismatch_exits_31_and_keeps_the_original(tmp_path: Path) -> None:
    router = Router(tmp_path, _fake("1.2.3"))
    assert router.run(size=3).returncode == 31
    assert router.status() == "fail:31" and router.original_kept() and router.identity_untouched()


@posix_only
@pytest.mark.skipif(shutil.which("sha256sum") is None, reason="needs sha256sum")
def test_script_bad_checksum_exits_31(tmp_path: Path) -> None:
    router = Router(tmp_path, _fake("1.2.3"))
    assert router.run(sha="0" * 64).returncode == 31
    assert router.original_kept()


@posix_only
def test_script_wrong_staged_version_exits_33(tmp_path: Path) -> None:
    router = Router(tmp_path, _fake("1.2.30"))
    assert router.run(version="1.2.3").returncode == 33
    assert router.status() == "fail:33" and router.original_kept()


@posix_only
def test_script_missing_stage_exits_30(tmp_path: Path) -> None:
    router = Router(tmp_path, _fake("1.2.3"))
    (router.stage / "tailscaled").unlink()
    assert router.run().returncode == 30


@posix_only
def test_script_failed_verify_exits_35_and_restores(tmp_path: Path) -> None:
    router = Router(tmp_path, _fake("1.2.3"))
    done = router.run(IF_RUNNING="false")
    assert done.returncode == 35
    assert router.status() == "fail:35"
    assert router.original_kept() and router.identity_untouched()


@posix_only
def test_script_restore_failure_exits_36(tmp_path: Path) -> None:
    router = Router(tmp_path, _fake("1.2.3"))
    # The restart hook removes the backup, so the rollback cannot put it back.
    hook = tmp_path / "restart.sh"
    hook.write_text(f"#!/bin/sh\nrm -f {router.bin}/tailscaled.infrafoundry-prev\n")
    hook.chmod(0o755)
    done = router.run(IF_RESTART=str(hook), IF_RUNNING="false")
    assert done.returncode == 36 and router.status() == "fail:36"


# ----- ssh (#1746) -----


def _prefs(on: bool) -> str:
    return json.dumps({"RunSSH": on, "ControlURL": "https://controlplane.example.com"})


class SshFake(FakeSsh):
    """Serves the prefs read and the ``set`` command; ``works=False`` ignores the set."""

    def __init__(self, probe: SshOutput, *, ssh: bool, works: bool = True, set_rc: int = 0) -> None:
        super().__init__(probe)
        self.ssh = ssh
        self.works = works
        self.set_rc = set_rc

    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
        if command == PREFS_COMMAND:
            self.calls.append((command, stdin))
            return SshOutput(0, _prefs(self.ssh))
        if "tailscale set --ssh=" in command:
            self.calls.append((command, stdin))
            if self.set_rc == 0 and self.works and "trap" not in command:
                self.ssh = command.endswith("=true")
            return SshOutput(self.set_rc, "", "denied")
        return super().run(command, stdin, timeout)


def test_ssh_schema() -> None:
    assert check_tailscale_resources([ts(ssh=True)]) == []
    assert check_tailscale_resources([ts(ssh=False, confirm_management_change=True)]) == []
    assert check_tailscale_resources([ts(version="1.2.3", ssh=True)]) == []
    assert "'ssh' must be true or false" in _messages(ts(ssh="yes"))
    assert "'confirm_management_change' must be true or false" in _messages(
        ts(ssh=False, confirm_management_change="yes")
    )
    assert "'sha256' requires 'version'" in _messages(ts(ssh=True, sha256=SHA))
    assert "unknown field(s): channel" in _messages(ts(ssh=True, channel="x"))


def test_spec_of_reads_ssh_and_allows_no_version() -> None:
    spec = spec_of(ts(ssh=False, confirm_management_change=True))
    assert spec.version is None and spec.ssh is False and spec.confirm is True
    assert spec_of(ts(version="1.2.3")).ssh is None
    with pytest.raises(TailscaleError):
        spec_of(ts(ssh="yes"))
    with pytest.raises(TailscaleError, match="requires 'version'"):
        spec_of(ts(ssh=True, sha256=SHA))


def test_parse_run_ssh() -> None:
    assert parse_run_ssh('{"RunSSH": true}') is True
    assert parse_run_ssh('{"RunSSH": false}') is False
    for bad in ("{}", '{"RunSSH": "true"}', "not json", "[]"):
        with pytest.raises(TailscaleError):
            parse_run_ssh(bad)


@pytest.mark.parametrize(
    "address",
    [
        "router.example.ts.net",
        "Router.Example.TS.NET.",
        "100.64.0.1",
        "100.127.255.254",
        "fd7a:115c:a1e0::1",
    ],
)
def test_tailnet_addresses(address: str) -> None:
    assert is_tailnet_address(address, lambda _h: None)


def test_non_tailnet_addresses() -> None:
    assert not is_tailnet_address("192.0.2.1", lambda _h: None)
    assert not is_tailnet_address("100.128.0.1", lambda _h: None)
    assert not is_tailnet_address("2001:db8::1", lambda _h: None)
    assert not is_tailnet_address("router.example.com", lambda _h: "192.0.2.1")


def test_names_resolving_into_the_tailnet_and_unresolvable_names() -> None:
    assert is_tailnet_address("router.example.com", lambda _h: "100.64.0.9")
    assert is_tailnet_address("router.example.com", lambda _h: None)


def test_ssh_refusals_only_for_off_on_the_tailnet_without_confirm() -> None:
    off = ts(ssh=False)
    assert "confirm_management_change" in ssh_refusals([off], "100.64.0.1")[0]
    assert ssh_refusals([ts(ssh=True)], "100.64.0.1") == []
    assert ssh_refusals([ts(version="1.2.3")], "100.64.0.1") == []
    assert ssh_refusals([ts(ssh=False, confirm_management_change=True)], "100.64.0.1") == []
    assert ssh_refusals([off], "192.0.2.1", lambda _h: None) == []
    assert ssh_refusals([res("dhcp.host", "x")], "100.64.0.1") == []


def test_ssh_plan_line() -> None:
    assert ssh_plan_line("ts", False, True) == "glinet.tailscale 'ts': ssh off → on"
    assert ssh_plan_line("ts", True, False) == "glinet.tailscale 'ts': ssh on → off"
    assert "ssh up to date (on)" in ssh_plan_line("ts", True, True)


def test_ssh_only_plan_makes_no_release_lookup() -> None:
    releases = FakeReleases()
    entry = installer(SshFake(SshOutput(0, probe_out()), ssh=False), releases).plan(ts(ssh=True))
    assert entry.changes == 1 and entry.line.endswith("ssh off → on") and entry.extra == ()
    assert releases.resolved == 0
    same = installer(SshFake(SshOutput(0, probe_out()), ssh=True), releases).plan(ts(ssh=True))
    assert same.changes == 0


def test_plan_version_and_ssh_both_pending() -> None:
    entry = installer(SshFake(SshOutput(0, probe_out()), ssh=False), FakeReleases()).plan(
        ts(version="1.106.3", ssh=True)
    )
    assert entry.changes == 2
    assert "1.102.3 → 1.106.3" in entry.line and entry.extra[0].endswith("ssh off → on")


def test_plan_prefs_failure_raises() -> None:
    class Broken(SshFake):
        def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
            if command == PREFS_COMMAND:
                return SshOutput(1, "", "no such command")
            return super().run(command, stdin, timeout)

    with pytest.raises(TailscaleError, match="preferences exited 1"):
        installer(Broken(SshOutput(0, probe_out()), ssh=False), FakeReleases()).plan(ts(ssh=True))


def test_install_ssh_noop_when_matching() -> None:
    ssh = SshFake(SshOutput(0, probe_out()), ssh=True)
    assert installer(ssh, FakeReleases()).install(ts(ssh=True)) is False
    assert not any("tailscale set" in c for c, _ in ssh.calls)


def test_install_ssh_sets_and_reads_back() -> None:
    ssh = SshFake(SshOutput(0, probe_out()), ssh=False)
    releases = FakeReleases()
    assert installer(ssh, releases).install(ts(ssh=True)) is True
    commands = [c for c, _ in ssh.calls]
    assert "/usr/sbin/tailscale set --ssh=true" in commands
    assert commands[-1] == PREFS_COMMAND
    # ssh-only: nothing staged, nothing downloaded
    assert releases.downloaded == [] and not any(c.startswith("rm -rf") for c in commands)


def test_install_ssh_set_failure_and_no_effect_raise() -> None:
    with pytest.raises(TailscaleError, match="exited 1"):
        installer(SshFake(SshOutput(0, probe_out()), ssh=False, set_rc=1), FakeReleases()).install(
            ts(ssh=True)
        )
    with pytest.raises(TailscaleError, match="had no effect"):
        installer(
            SshFake(SshOutput(0, probe_out()), ssh=False, works=False), FakeReleases()
        ).install(ts(ssh=True))


def test_install_version_then_ssh() -> None:
    ssh = SshFake(SshOutput(0, probe_out()), ssh=False)
    ssh.polls = [SshOutput(0, "ok\n")]
    assert installer(ssh, FakeReleases()).install(ts(version="1.106.3", ssh=True)) is True
    commands = [c for c, _ in ssh.calls]
    launch = next(i for i, c in enumerate(commands) if c.startswith("( trap"))
    setting = commands.index("/usr/sbin/tailscale set --ssh=true")
    assert launch < setting


def test_install_ssh_off_over_the_tailnet_runs_detached_without_read_back() -> None:
    ssh = SshFake(SshOutput(0, probe_out()), ssh=True)
    assert installer(ssh, FakeReleases()).install(ts(ssh=False), over_tailnet=True) is True
    commands = [c for c, _ in ssh.calls]
    detached = [c for c in commands if "tailscale set --ssh=false" in c]
    assert len(detached) == 1 and detached[0].startswith("( trap") and "&" in detached[0]
    assert commands[-1] == detached[0]  # no read back after the cut
