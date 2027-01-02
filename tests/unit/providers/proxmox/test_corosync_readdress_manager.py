"""CorosyncManager re-address and link removal against a fake running cluster (#2187)."""

from __future__ import annotations

import hashlib
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.corosync import conf
from infrafoundry.providers.proxmox.corosync.manager import (
    BACKUP_NAME,
    CHANGED_EXIT,
    TRUNCATED_EXIT,
    CorosyncApplyResult,
    CorosyncManager,
    build_remote_script,
)
from infrafoundry.providers.proxmox.corosync.spec import CorosyncSpec, spec_from_resource
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError

pytestmark = pytest.mark.unit

NODES = ("pve1", "pve2", "pve3")
NETS = {0: "192.0.2", 1: "198.51.100", 2: "203.0.113"}
MOVED = {n: f"203.0.113.1{n[-1]}" for n in NODES}
UNMOVED = {n: f"192.0.2.1{n[-1]}" for n in NODES}
BLOCK_0 = "  interface {\n    # keep me\n    linknumber: 0\n    mcastport: 5405\n  }\n"


def _file(*links: int) -> str:
    nodelist = "".join(
        f"  node {{\n    name: {n}\n    nodeid: {n[-1]}\n"
        + "".join(f"    ring{k}_addr: {NETS[k]}.1{n[-1]}\n" for k in links)
        + "  }\n"
        for n in NODES
    )
    blocks = "".join(
        BLOCK_0 if k == 0 else f"  interface {{\n    linknumber: {k}\n  }}\n" for k in links
    )
    return (
        f"nodelist {{\n{nodelist}}}\n\n"
        f"totem {{\n  cluster_name: lab\n  config_version: 3\n{blocks}  version: 2\n}}\n"
    )


def _spec(
    link0: dict[str, str] | None = None, link1: bool = True, **overrides: Any
) -> CorosyncSpec:
    link0 = link0 or MOVED
    links: list[dict[str, Any]] = [{"link": 0, "allow_readdress": True}]
    if link1:
        links.append({"link": 1})
    config: dict[str, Any] = {
        "links": links,
        "nodes": {
            n: {"ring0_addr": link0[n], **({"ring1_addr": f"198.51.100.1{n[-1]}"} if link1 else {})}
            for n in NODES
        },
    }
    config.update(overrides)
    return spec_from_resource(
        ResourceConfig(name="cluster", type="corosync", provider="proxmox", config=config)
    )


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class FakeCluster:
    """API and SSH fake of a running cluster.

    Each node takes over a written file unless it is ``deaf``. As corosync does, it adds and
    removes links, but ignores a file that changes an address in place, version included.
    """

    def __init__(self, text: str) -> None:
        self.file = text
        self.version = dict.fromkeys(NODES, self._file_version())
        self.running = {n: dict(self._rings()[n]) for n in NODES}
        self.deaf: set[str] = set()
        self.down: set[int] = set()
        self.unreachable: set[str] = set()
        self.writes: list[tuple[str, str]] = []
        self.write_errors: dict[int, Exception] = {}
        self.probe_override: dict[str, str] = {}
        self.ha: Any = []

    def _file_version(self) -> int:
        return conf.config_version(conf.parse(self.file))

    def _rings(self) -> dict[str, dict[int, str]]:
        return conf.node_addresses(conf.parse(self.file))

    def restart(self, node: str) -> None:
        self.deaf.discard(node)
        self.version[node] = self._file_version()
        self.running[node] = dict(self._rings()[node])

    def get_json(self, endpoint: str, **_: Any) -> dict[str, Any]:
        if endpoint == "cluster/status":
            nodes = [{"type": "node", "name": n, "online": 1} for n in NODES]
            return {"data": [{"type": "cluster", "quorate": 1}, *nodes]}
        if endpoint == "cluster/config/nodes":
            return {
                "data": [
                    {"node": n, **{f"ring{k}_addr": a for k, a in rings.items()}}
                    for n, rings in self._rings().items()
                ]
            }
        if endpoint == "cluster/config/totem":
            numbers = conf.interface_numbers(conf.parse(self.file))
            return {"data": {"interface": {str(k): {"linknumber": str(k)} for k in numbers}}}
        if endpoint == "cluster/ha/resources":
            if isinstance(self.ha, Exception):
                raise self.ha
            return {"data": self.ha}
        i = endpoint.split("/")[1][-1]
        # 203.0.113.9x is on the node but in the "wrong network".
        return {
            "data": [{"address": f"{net}.1{i}"} for net in NETS.values()]
            + [{"address": f"203.0.113.9{i}"}]
        }

    def probe(self, node: str, with_version: bool) -> str:
        if node in self.probe_override:
            return self.probe_override[node]
        lines = [f"totem.config_version (u64) = {self.version[node]}"] if with_version else []
        for link, address in sorted(self.running[node].items()):
            lines += [f"LINK ID {link} udp", f"\taddr\t= {address}", "\tstatus:"]
            for number, peer in enumerate(NODES, start=1):
                other = self.running[peer].get(link)
                if peer == node:
                    state = "localhost"
                elif other is None or link in self.down or {address, other} & self.unreachable:
                    state = "disconnected"
                else:
                    state = "connected"
                lines.append(f"\t\tnodeid:          {number}:\t{state}")
        return "\n".join(lines) + "\n"

    def run(self, host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        if script.startswith("cat /etc/pve"):
            return self.file
        if "corosync-cfgtool" in script:
            return self.probe(host, "cmapctl" in script)
        assert stdin is not None
        index = len(self.writes)
        self.writes.append((script, stdin))
        if index in self.write_errors:
            raise self.write_errors.pop(index)
        assert _sha(self.file) in script
        self.load(stdin)
        return ""

    def load(self, text: str) -> None:
        self.file = text
        rings = self._rings()
        for node in set(NODES) - self.deaf:
            kept = self.running[node]
            if any(kept.get(k, a) != a for k, a in rings[node].items()):
                continue
            self.version[node] = self._file_version()
            self.running[node] = dict(rings[node])


def _apply(cluster: FakeCluster, spec: CorosyncSpec) -> CorosyncApplyResult:
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    manager = CorosyncManager(
        cluster,  # type: ignore[arg-type]
        cluster,  # type: ignore[arg-type]
        sleep=sleep,
        clock=lambda: now[0],
    )
    return manager.apply(spec)


def _running(cluster: FakeCluster, link: int) -> dict[str, str | None]:
    return {n: cluster.running[n].get(link) for n in NODES}


def test_readdress_writes_twice_with_one_backup() -> None:
    cluster = FakeCluster(_file(0, 1))
    result = _apply(cluster, _spec())
    assert result.success, (result.error, result.refusals)
    assert result.counts == {"create": 0, "update": 1, "delete": 0}
    (first, removed), (second, added) = cluster.writes
    assert f"cp corosync.conf {BACKUP_NAME}" in first and "cp corosync.conf" not in second
    assert conf.link_numbers(conf.parse(removed)) == {1}
    assert _sha(removed) in second
    assert BLOCK_0 in added
    assert conf.config_version(conf.parse(added)) == conf.config_version(conf.parse(removed)) + 1
    assert _running(cluster, 0) == MOVED


def test_removal_writes_once() -> None:
    cluster = FakeCluster(_file(0, 1, 2))
    result = _apply(cluster, _spec(UNMOVED, remove_links=[2]))
    assert result.success, (result.error, result.refusals)
    assert result.counts == {"create": 0, "update": 0, "delete": 1}
    assert len(cluster.writes) == 1
    assert _running(cluster, 2) == dict.fromkeys(NODES)


def test_missed_removal_of_a_removed_link_says_to_restart() -> None:
    cluster = FakeCluster(_file(0, 1, 2))
    cluster.deaf.add("pve2")
    result = _apply(cluster, _spec(UNMOVED, remove_links=[2]))
    assert result.error is not None and "removal of link 2 was not verified" in result.error
    assert "Restart corosync" in result.error and BACKUP_NAME in result.error


def _link_down(cluster: FakeCluster) -> None:
    cluster.down.add(1)


def _stale_version(cluster: FakeCluster) -> None:
    cluster.version["pve2"] -= 1


def _other_address(cluster: FakeCluster) -> None:
    cluster.running["pve2"][1] = "198.51.100.99"


def _unreadable(cluster: FakeCluster) -> None:
    cluster.probe_override["pve3"] = "something else\n"


@pytest.mark.parametrize("break_it", [_link_down, _stale_version, _other_address, _unreadable])
def test_guard_refuses_before_any_write(break_it: Any) -> None:
    cluster = FakeCluster(_file(0, 1))
    break_it(cluster)
    result = _apply(cluster, _spec())
    assert result.refusals and "refusing to change link 0" in result.refusals[0]
    assert cluster.writes == []


def test_an_address_edited_in_place_is_refused_until_it_is_put_back() -> None:
    cluster = FakeCluster(_file(0, 1))
    old = _running(cluster, 0)
    removed, block = conf.remove_link(cluster.file, 0)
    links: dict[int, int | None] = {0: None, 1: None}
    blocks = {0: block} if block else None
    moved = {n: {0: a} for n, a in MOVED.items()}
    cluster.load(conf.add_links(removed, links, moved, blocks=blocks))
    assert _running(cluster, 0) == old

    result = _apply(cluster, _spec(link0={n: str(a) for n, a in old.items()}))

    assert "ignores an address changed in place" in result.refusals[0]
    assert cluster.writes == []

    back = {n: {0: str(a)} for n, a in old.items()}
    removed, block = conf.remove_link(cluster.file, 0)
    cluster.load(conf.add_links(removed, links, back, blocks=blocks))
    assert _apply(cluster, _spec()).success
    assert _running(cluster, 0) == MOVED


def test_changed_link_may_be_down() -> None:
    cluster = FakeCluster(_file(0, 1))
    cluster.down.add(0)
    result = _apply(cluster, _spec())
    assert len(cluster.writes) == 2
    assert result.error is not None and "not verified" in result.error


def test_missed_removal_stops_before_the_second_write() -> None:
    cluster = FakeCluster(_file(0, 1))
    cluster.deaf.add("pve3")
    spec = _spec()
    result = _apply(cluster, spec)
    assert len(cluster.writes) == 1
    assert result.error is not None
    for part in ("removal of link 0", "allow_readdress: true", "# keep me", BACKUP_NAME, "pve3"):
        assert part in result.error
    assert result.counts["update"] == 0

    # The rerun adds the link again, but not while pve3 has not taken over the removal.
    again = _apply(cluster, spec)
    assert again.refusals and "pve3" in again.refusals[0]
    assert len(cluster.writes) == 1

    cluster.restart("pve3")
    done = _apply(cluster, spec)
    assert done.success, (done.error, done.refusals)
    assert done.counts == {"create": 1, "update": 0, "delete": 0}
    assert _running(cluster, 0) == MOVED


def test_resume_refuses_while_a_node_still_runs_the_link() -> None:
    cluster = FakeCluster(conf.remove_link(_file(0, 1), 0)[0])
    cluster.running["pve3"][0] = "192.0.2.13"
    result = _apply(cluster, _spec())
    assert result.refusals and "'pve3' still runs link 0" in result.refusals[0]
    assert cluster.writes == []


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (CHANGED_EXIT, "changed concurrently"),
        (TRUNCATED_EXIT, "did not arrive intact"),
        (None, "may have happened"),
    ],
)
def test_failed_second_write_can_be_rerun(code: int | None, message: str) -> None:
    cluster = FakeCluster(_file(0, 1))
    cluster.write_errors[1] = CorosyncSshError("writing timed out", code)
    spec = _spec()
    result = _apply(cluster, spec)
    assert result.error is not None and message in result.error
    assert "link 0 was removed" in result.error and "Restart corosync" not in result.error
    assert "allow_readdress: true" in result.error and BACKUP_NAME in result.error

    done = _apply(cluster, spec)
    assert done.success, (done.error, done.refusals)
    assert _running(cluster, 0) == MOVED


def test_wrong_address_times_out_and_can_be_repaired() -> None:
    cluster = FakeCluster(_file(0, 1))
    cluster.unreachable.add("203.0.113.93")
    result = _apply(cluster, _spec({**MOVED, "pve3": "203.0.113.93"}))
    assert result.error is not None and "Do not copy the backup back" in result.error
    assert BACKUP_NAME in result.error

    done = _apply(cluster, _spec())
    assert done.success, (done.error, done.refusals)
    assert _running(cluster, 0) == MOVED


def test_added_link_running_another_address_is_not_verified() -> None:
    cluster = FakeCluster(_file(0))
    peers = "".join(f"\t\tnodeid: {n}:\tconnected\n" for n in (1, 2, 3))
    cluster.probe_override["pve1"] = (
        f"LINK ID 0 udp\n\taddr\t= 192.0.2.11\n{peers}"
        f"LINK ID 1 udp\n\taddr\t= 198.51.100.99\n{peers}"
    )
    result = _apply(cluster, _spec(UNMOVED))
    assert result.error is not None and "runs 198.51.100.99" in result.error


@pytest.mark.parametrize(
    ("ha", "message"),
    [
        ([{"sid": "ct:100", "state": "started"}], "ct:100"),
        (APIError("no"), "could not be read"),
    ],
)
def test_ha_warning(ha: Any, message: str) -> None:
    cluster = FakeCluster(_file(0, 1))
    cluster.ha = ha
    result = _apply(cluster, _spec())
    assert result.success
    assert any(message in w and "fences itself" in w for w in result.warnings)


def test_ha_is_not_read_for_a_plain_addition() -> None:
    cluster = FakeCluster(_file(0))
    cluster.ha = AssertionError("HA must not be read")
    assert _apply(cluster, _spec(UNMOVED)).success


@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script with sha256sum")
def test_remote_script_without_backup_keeps_an_existing_backup(tmp_path: Path) -> None:
    (tmp_path / "corosync.conf").write_text("old\n")
    (tmp_path / BACKUP_NAME).write_text("earlier\n")
    script = build_remote_script(_sha("old\n"), _sha("new\n"), backup=False)
    script = script.replace("cd /etc/pve", f"cd {shlex.quote(str(tmp_path))}")
    result = subprocess.run(
        ["/bin/sh", "-c", script], input="new\n", capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "corosync.conf").read_text() == "new\n"
    assert (tmp_path / BACKUP_NAME).read_text() == "earlier\n"
