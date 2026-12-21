"""Unit tests for CorosyncManager and NodeSsh with fakes (#1830)."""

from __future__ import annotations

import hashlib
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.corosync import conf
from infrafoundry.providers.proxmox.corosync.manager import (
    BACKUP_NAME,
    CHANGED_EXIT,
    TRUNCATED_EXIT,
    CorosyncManager,
    build_remote_script,
)
from infrafoundry.providers.proxmox.corosync.spec import spec_from_resource
from infrafoundry.providers.proxmox.corosync.ssh import NodeSsh

pytestmark = pytest.mark.unit

SAMPLE = """\
logging {
  debug: off
  to_syslog: yes
}

nodelist {
  node {
    name: pve1
    nodeid: 1
    quorum_votes: 1
    ring0_addr: 192.0.2.11
  }
  node {
    name: pve2
    nodeid: 2
    quorum_votes: 1
    ring0_addr: 192.0.2.12
  }
  node {
    name: pve3
    nodeid: 3
    quorum_votes: 1
    ring0_addr: 192.0.2.13
  }
}

quorum {
  provider: corosync_votequorum
}

totem {
  cluster_name: lab
  config_version: 3
  interface {
    linknumber: 0
  }
  ip_version: ipv4-6
  version: 2
}
"""

CFGTOOL_OK = "\n".join(
    f"LINK ID {link} udp\n\tstatus:\n"
    + "\n".join(f"\t\tnodeid: {n}:\tconnected" for n in (1, 2, 3))
    for link in (0, 1)
)


def _spec() -> Any:
    return spec_from_resource(
        ResourceConfig(
            name="cluster",
            type="corosync",
            provider="proxmox",
            config={
                "links": [{"link": 0}, {"link": 1}],
                "nodes": {
                    f"pve{i}": {"ring0_addr": f"192.0.2.1{i}", "ring1_addr": f"198.51.100.1{i}"}
                    for i in (1, 2, 3)
                },
            },
        )
    )


class FakeClient:
    """API fake; ``applied`` flips the nodes endpoint to the post-change state."""

    def __init__(self, quorate: bool = True) -> None:
        self.quorate = quorate
        self.applied = False

    def get_json(self, endpoint: str, **_: Any) -> dict[str, Any]:
        if endpoint == "cluster/status":
            return {"data": [{"type": "cluster", "quorate": 1 if self.quorate else 0}]}
        if endpoint == "cluster/config/nodes":
            return {
                "data": [
                    {
                        "node": f"pve{i}",
                        "ring0_addr": f"192.0.2.1{i}",
                        **({"ring1_addr": f"198.51.100.1{i}"} if self.applied else {}),
                    }
                    for i in (1, 2, 3)
                ]
            }
        if endpoint == "cluster/config/totem":
            if not self.applied:
                return {"data": {}}
            return {"data": {"interface": {"0": {"linknumber": "0"}, "1": {"linknumber": "1"}}}}
        node = endpoint.split("/")[1]
        i = node[-1]
        return {"data": [{"address": f"192.0.2.1{i}"}, {"address": f"198.51.100.1{i}"}]}


class FakeSsh:
    """Records calls; serves the conf, the write and cfgtool."""

    def __init__(self, client: FakeClient, write_error: Exception | None = None) -> None:
        self.client = client
        self.calls: list[tuple[str, str, str | None]] = []
        self.write_error = write_error
        self.cfgtool = CFGTOOL_OK

    def run(self, host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        self.calls.append((host, script, stdin))
        if script.startswith("cat /etc/pve"):
            return SAMPLE
        if "corosync-cfgtool" in script:
            return self.cfgtool
        if self.write_error:
            raise self.write_error
        self.client.applied = True
        return ""


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _manager(client: FakeClient, ssh: FakeSsh, clock: Clock) -> CorosyncManager:
    return CorosyncManager(client, ssh, sleep=clock.sleep, clock=clock)  # type: ignore[arg-type]


def test_happy_path_writes_then_verifies() -> None:
    client = FakeClient()
    ssh = FakeSsh(client)
    result = _manager(client, ssh, Clock()).apply(_spec())
    assert result.success and result.counts["create"] == 1
    write = [c for c in ssh.calls if "sha256sum" in c[1]]
    assert len(write) == 1
    host, script, stdin = write[0]
    assert host == "pve1"
    assert hashlib.sha256(SAMPLE.encode()).hexdigest() in script
    assert stdin == conf.add_links(SAMPLE, _spec().link_map, _spec().address_map)
    assert hashlib.sha256(stdin.encode()).hexdigest() in script
    assert sum("corosync-cfgtool" in c[1] for c in ssh.calls) == 3


def test_no_changes_makes_no_ssh_call() -> None:
    client = FakeClient()
    client.applied = True
    ssh = FakeSsh(client)
    result = _manager(client, ssh, Clock()).apply(_spec())
    assert result.success and not result.completed
    assert ssh.calls == []


def test_not_quorate_is_refused_before_ssh() -> None:
    client = FakeClient(quorate=False)
    ssh = FakeSsh(client)
    result = _manager(client, ssh, Clock()).apply(_spec())
    assert result.refusals and not result.success
    assert ssh.calls == []


def test_concurrent_change_exit_code() -> None:
    from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError

    client = FakeClient()
    ssh = FakeSsh(client, write_error=CorosyncSshError("x", 13))
    result = _manager(client, ssh, Clock()).apply(_spec())
    assert result.error is not None and "changed concurrently" in result.error


def test_incomplete_arrival_exit_code() -> None:
    from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError

    client = FakeClient()
    ssh = FakeSsh(client, write_error=CorosyncSshError("x", TRUNCATED_EXIT))
    result = _manager(client, ssh, Clock()).apply(_spec())
    assert result.error is not None and "did not arrive intact" in result.error
    assert "corosync.conf was not changed" in result.error
    assert not result.completed


def test_verify_timeout_names_the_backup() -> None:
    client = FakeClient()
    ssh = FakeSsh(client)
    ssh.cfgtool = "LINK ID 0 udp\n\t\tnodeid: 1:\tlocalhost\n"
    clock = Clock()
    result = _manager(client, ssh, clock).apply(_spec())
    assert result.error is not None and BACKUP_NAME in result.error
    assert clock.now >= 120


def test_remote_script_has_guard_backup_and_swap() -> None:
    script = build_remote_script("abc123", "def456")
    assert "'abc123'" not in script and "abc123" in script
    assert "exit 13" in script
    assert f"cp corosync.conf {BACKUP_NAME}" in script
    assert "cat > corosync.conf.new" in script
    assert "mv corosync.conf.new corosync.conf" in script
    assert build_remote_script("a b", "c d").count("'a b'") == 1
    assert build_remote_script("a b", "c d").count("'c d'") == 1


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _run_script(
    tmp_path: Path, old: str, new_sha: str, stdin: str, old_sha: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the real remote script in tmp_path, which stands in for /etc/pve."""
    (tmp_path / "corosync.conf").write_text(old)
    script = build_remote_script(old_sha or _sha(old), new_sha)
    assert script.count("cd /etc/pve") == 1
    script = script.replace("cd /etc/pve", f"cd {shlex.quote(str(tmp_path))}")
    return subprocess.run(
        ["/bin/sh", "-c", script], input=stdin, capture_output=True, text=True, check=False
    )


@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script with sha256sum")
class TestRemoteScriptExecution:
    OLD = "totem {\n  config_version: 1\n}\n"
    NEW = "totem {\n  config_version: 2\n  link: 1\n}\n"

    def test_complete_input_replaces_the_file(self, tmp_path: Path) -> None:
        result = _run_script(tmp_path, self.OLD, _sha(self.NEW), self.NEW)
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "corosync.conf").read_text() == self.NEW
        assert (tmp_path / BACKUP_NAME).read_text() == self.OLD
        assert not (tmp_path / "corosync.conf.new").exists()

    def test_truncated_input_leaves_the_file_alone(self, tmp_path: Path) -> None:
        result = _run_script(tmp_path, self.OLD, _sha(self.NEW), self.NEW[:20])
        assert result.returncode == TRUNCATED_EXIT
        assert "incomplete or altered" in result.stderr
        assert (tmp_path / "corosync.conf").read_text() == self.OLD
        assert not (tmp_path / "corosync.conf.new").exists()

    def test_empty_input_leaves_the_file_alone(self, tmp_path: Path) -> None:
        result = _run_script(tmp_path, self.OLD, _sha(self.NEW), "")
        assert result.returncode == TRUNCATED_EXIT
        assert (tmp_path / "corosync.conf").read_text() == self.OLD
        assert not (tmp_path / "corosync.conf.new").exists()

    def test_changed_old_file_still_exits_13(self, tmp_path: Path) -> None:
        result = _run_script(tmp_path, self.OLD, _sha(self.NEW), self.NEW, old_sha=_sha("x"))
        assert result.returncode == CHANGED_EXIT
        assert (tmp_path / "corosync.conf").read_text() == self.OLD
        assert not (tmp_path / "corosync.conf.new").exists()


def _run_recorder(returncode: int = 0, stderr: str = "") -> tuple[Any, list[Any]]:
    seen: list[Any] = []

    def run(argv: list[str], **kwargs: Any) -> Any:
        seen.append((argv, kwargs))
        return SimpleNamespace(returncode=returncode, stdout="out", stderr=stderr)

    return run, seen


def test_ssh_argv_is_strict_batch_and_list_based() -> None:
    run, seen = _run_recorder()
    NodeSsh("root", "/keys/id", 2222, run=run).run("pve1", "echo hi", stdin="data")
    argv, kwargs = seen[0]
    assert isinstance(argv, list) and "shell" not in kwargs
    assert "StrictHostKeyChecking=yes" in argv and "BatchMode=yes" in argv
    assert argv[argv.index("-p") + 1] == "2222"
    assert "root@pve1" in argv and "sudo" not in argv[-1]
    assert kwargs["input"] == "data"


def test_non_root_user_gets_sudo() -> None:
    run, seen = _run_recorder()
    NodeSsh("admin", run=run).run("pve1", "echo hi")
    assert seen[0][0][-1].startswith("sudo -n sh -c ")
    assert "admin@pve1" in seen[0][0]


def test_host_key_failure_gives_hint() -> None:
    from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError

    run, _ = _run_recorder(255, "Host key verification failed.\n")
    with pytest.raises(CorosyncSshError, match="known_hosts"):
        NodeSsh("root", run=run).run("pve1", "true")


def test_timeout_and_oserror_are_wrapped() -> None:
    from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError

    def timeout(*_: Any, **__: Any) -> Any:
        raise subprocess.TimeoutExpired("ssh", 1)

    with pytest.raises(CorosyncSshError, match="timed out"):
        NodeSsh("root", run=timeout).run("pve1", "true")
