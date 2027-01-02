"""Release, verify and destroy of moved storages (#2189)."""

from typing import Any

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError
from infrafoundry.providers.proxmox.storage_move.manager import (
    StorageMoveManager,
    StorageMoveResult,
)
from infrafoundry.providers.proxmox.storage_move.plan import StorageMove

pytestmark = pytest.mark.unit

OLD = "192.0.2.10:/export/data"
NEW = "198.51.100.10:/export/data"
PATH = "/mnt/pve/data-share"


class _Cluster:
    """A fake API and SSH; ``log`` records the order of reads and writes."""

    def __init__(self, names: tuple[str, ...] = ("data-share",)) -> None:
        self.storages: dict[str, dict[str, Any]] = {
            n: {"storage": n, "type": "nfs", "server": "192.0.2.10", "export": "/export/data"}
            for n in names
        }
        self.online = {"pve1": "online", "pve2": "online"}
        self.mounts = {
            node: [(OLD, f"/mnt/pve/{n}", "192.0.2.10") for n in names] for node in self.online
        }
        self.guests: list[dict[str, Any]] = []
        self.configs: dict[int, dict[str, Any]] = {}
        self.content: list[dict[str, Any]] | None = []
        self.log: list[str] = []
        self.busy: set[str] = set()
        self.dead: set[str] = set()
        self.remount: list[str] = []
        self.fail_enable = False
        self.now = 0.0
        self.late: dict[str, tuple[str, str, str]] = {}
        self.untryable: dict[str, CorosyncSshError] = {}

    # API
    def get_json(self, endpoint: str) -> dict[str, Any]:
        if endpoint == "storage":
            return {"data": list(self.storages.values())}
        if endpoint == "nodes":
            return {"data": [{"node": n, "status": s} for n, s in self.online.items()]}
        if endpoint == "cluster/resources?type=vm":
            return {"data": self.guests}
        if endpoint.endswith("/content"):
            if self.content is None:
                raise APIError("no content", provider="proxmox")
            return {"data": self.content}
        if endpoint.endswith("/snapshot"):
            return {"data": []}
        return {"data": self.configs[int(endpoint.split("/")[3])]}

    def put_json(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        name = endpoint.split("/")[1]
        self.log.append(f"put {name} disable={data['disable']}")
        if data["disable"] == 0 and self.fail_enable:
            raise APIError("Proxmox API request failed: 500", provider="proxmox")
        self.storages[name]["disable"] = data["disable"]
        return {}

    # SSH
    def run(self, host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        if host in self.dead:
            raise CorosyncSshError(f"{what} on '{host}' timed out")
        if script == "cat /proc/mounts":
            self.log.append(f"read {host}")
            rows = self.mounts[host]
            return "x / ext4 rw 0 0\n" + "".join(
                f"{s} {t} nfs4 rw,addr={a} 0 0\n" for s, t, a in rows
            )
        if script.startswith("d=$(mktemp"):
            self.log.append(f"trial {host}")
            if host in self.untryable:
                raise self.untryable[host]
            return ""
        self.log.append(f"{host}: {script}")
        if script.startswith("umount"):
            path = script.split()[-1]
            if host in self.busy:
                raise CorosyncSshError(f"umount on '{host}' failed (exit 16): busy", 16)
            row = next(r for r in self.mounts[host] if r[1] == path)
            self.mounts[host].remove(row)
            if host in self.remount:
                self.remount.remove(host)
                self.late[host] = row
            return ""
        if script.startswith("fuser"):
            return "nfsd 42"
        return f"{script.split()[-1]} STREAM x\n"

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        for host, row in list(self.late.items()):
            self.mounts[host].append(row)
            del self.late[host]

    def manager(self) -> StorageMoveManager:
        return StorageMoveManager(self, self, sleep=self.sleep, clock=lambda: self.now)  # type: ignore[arg-type]

    @property
    def writes(self) -> list[str]:
        return [line for line in self.log if line.startswith("put") or "umount" in line]


def _storage(name: str = "data-share", **config: Any) -> ResourceConfig:
    base = {"name": name, "backend": "nfs", "server": "198.51.100.10", "export": "/export/data"}
    return ResourceConfig(name=name, type="storage", provider="proxmox", config={**base, **config})


def _rows(*names: str) -> dict[str, list[ResourceConfig]]:
    return {"storage": [_storage(n, server="192.0.2.10") for n in names or ("data-share",)]}


def _release(cluster: _Cluster) -> StorageMoveResult:
    return cluster.manager().release([_storage()], None, _rows())


def _guest(cluster: _Cluster, vmid: int, config: dict[str, Any], kind: str = "qemu") -> None:
    cluster.guests.append({"type": kind, "node": "pve1", "vmid": vmid, "name": f"g{vmid}"})
    cluster.configs[vmid] = config


def test_release_checks_disables_unmounts_and_reads_again() -> None:
    cluster = _Cluster(("data-share", "media-share"))
    result = cluster.manager().release(
        [_storage(), _storage("media-share")], None, _rows("data-share", "media-share")
    )
    assert result.success, result
    assert cluster.writes == [
        "put data-share disable=1",
        "put media-share disable=1",
        f"pve1: umount -- {PATH}",
        f"pve2: umount -- {PATH}",
        "pve1: umount -- /mnt/pve/media-share",
        "pve2: umount -- /mnt/pve/media-share",
    ]
    assert cluster.log.index("read pve2") < cluster.log.index("put data-share disable=1")
    assert [m.name for m in result.moved] == ["data-share", "media-share"]
    assert not any(" -f" in c or " -l" in c for c in cluster.writes)
    assert "pvesm set data-share --disable 0" in result.warnings[0]


def test_release_honours_the_storage_nodes_scope() -> None:
    cluster = _Cluster()
    cluster.storages["data-share"]["nodes"] = "pve2"
    assert _release(cluster).success
    assert cluster.writes == ["put data-share disable=1", f"pve2: umount -- {PATH}"]


def test_a_foreign_source_stops_before_the_first_write() -> None:
    cluster = _Cluster()
    cluster.mounts["pve2"] = [("192.0.2.50:/other", PATH, "192.0.2.50")]
    result = _release(cluster)
    assert "nothing was changed" in str(result.error)
    assert cluster.writes == []


def test_an_ssh_failure_stops_before_the_first_write() -> None:
    cluster = _Cluster()
    cluster.dead.add("pve2")
    assert "nothing was changed" in str(_release(cluster).error)
    assert cluster.writes == []


def test_a_busy_mount_enables_every_storage_again() -> None:
    cluster = _Cluster(("data-share", "media-share"))
    cluster.busy.add("pve2")
    result = cluster.manager().release(
        [_storage(), _storage("media-share")], None, _rows("data-share", "media-share")
    )
    assert "pve2" in str(result.error)
    assert "nfsd 42" in str(result.error)
    assert cluster.writes[-2:] == ["put data-share disable=0", "put media-share disable=0"]
    assert result.moved == []


def test_a_failed_enable_is_reported() -> None:
    cluster = _Cluster()
    cluster.busy.add("pve1")
    cluster.fail_enable = True
    assert "could not be enabled again" in str(_release(cluster).error)


def test_an_interrupt_still_enables_the_storage() -> None:
    cluster = _Cluster()

    def interrupt(seconds: float) -> None:
        raise KeyboardInterrupt

    manager = StorageMoveManager(cluster, cluster, sleep=interrupt)  # type: ignore[arg-type]
    with pytest.raises(KeyboardInterrupt):
        manager.release([_storage()], None, _rows())
    assert cluster.writes[-1] == "put data-share disable=0"


def test_an_already_disabled_storage_is_processed_and_stays_disabled() -> None:
    cluster = _Cluster()
    cluster.storages["data-share"]["disable"] = 1
    cluster.busy.add("pve1")
    result = _release(cluster)
    assert "already disabled" in str(result.error)
    assert not any(w.startswith("put") for w in cluster.writes)
    assert f"pve1: umount -- {PATH}" in cluster.writes


def test_a_mount_that_returns_is_unmounted_once_more() -> None:
    cluster = _Cluster()
    cluster.remount.append("pve1")
    assert _release(cluster).success
    assert cluster.writes.count(f"pve1: umount -- {PATH}") == 2


@pytest.mark.parametrize(
    ("kind", "config"),
    [("qemu", {"scsi0": "data-share:101/d.qcow2"}), ("lxc", {"rootfs": "data-share:101/d.raw"})],
)
def test_a_used_storage_is_refused(kind: str, config: dict[str, Any]) -> None:
    cluster = _Cluster()
    _guest(cluster, 101, config, kind)
    result = _release(cluster)
    assert "101 (g101)" in result.refusals[0]
    assert cluster.writes == []


def test_leftover_images_are_refused_and_a_failing_listing_warns() -> None:
    cluster = _Cluster()
    cluster.content = [{"content": "images", "vmid": 105}, {"content": "iso"}]
    assert "105" in _release(cluster).refusals[0]
    cluster.content = None
    assert "could not be listed" in _release(cluster).warnings[0]
    cluster = _Cluster()
    cluster.storages["data-share"]["disable"] = 1
    cluster.content = [{"content": "images", "vmid": 105}]
    assert _release(cluster).success


def test_an_offline_node_is_refused() -> None:
    cluster = _Cluster()
    cluster.online["pve2"] = "offline"
    assert "not online" in _release(cluster).refusals[0]
    assert cluster.writes == []


def test_a_bind_mount_only_warns() -> None:
    cluster = _Cluster()
    _guest(cluster, 102, {"mp0": f"{PATH}/m,mp=/m"}, "lxc")
    result = _release(cluster)
    assert result.success
    assert "bind-mounts" in result.warnings[0]


def _moved(new: str | None = NEW) -> StorageMove:
    return StorageMove("data-share", "nfs", OLD, new, ("pve1", "pve2"), PATH, False)


def _verify(cluster: _Cluster, moved: list[StorageMove] | None = None) -> StorageMoveResult:
    return cluster.manager().verify([_storage()], None, _rows(), moved or [])


def _replaced(mounts: list[tuple[str, str, str]]) -> _Cluster:
    cluster = _Cluster()
    cluster.storages["data-share"]["server"] = "198.51.100.10"
    cluster.mounts = {node: list(mounts) for node in cluster.online}
    return cluster


GOOD = (NEW, PATH, "198.51.100.10")


def test_a_late_mount_passes() -> None:
    cluster = _replaced([])
    cluster.late = {"pve1": GOOD, "pve2": GOOD}
    assert _verify(cluster, [_moved()]).success
    assert cluster.now > 0


@pytest.mark.parametrize(
    "mounts",
    [
        [GOOD, GOOD],
        [(OLD, PATH, "198.51.100.10")],
        [(NEW, PATH, "192.0.2.10")],
        [],
    ],
)
def test_wrong_mounts_fail_after_the_timeout(mounts: list[tuple[str, str, str]]) -> None:
    cluster = _replaced(mounts)
    assert not _verify(cluster, [_moved()]).success
    assert cluster.now >= 60


def test_an_old_address_names_containers_and_other_mounts() -> None:
    cluster = _replaced([(NEW, PATH, "192.0.2.10"), ("192.0.2.10:/x", "/mnt/x", "192.0.2.10")])
    _guest(cluster, 102, {"mp0": f"{PATH}/m,mp=/m"}, "lxc")
    error = str(_verify(cluster, [_moved()]).error)
    assert "container 102" in error
    assert "/mnt/x" in error
    assert f"umount {PATH}" in error


def test_a_shared_nfsv4_connection_that_shows_the_old_source_gets_the_same_help() -> None:
    cluster = _replaced([(OLD, PATH, "192.0.2.10")])
    _guest(cluster, 101, {"mp0": f"{PATH}/x,mp=/data"}, kind="lxc")
    error = _verify(cluster).error or ""
    assert f"'pve1' mounts '{OLD}', not '{NEW}'" in error
    assert "'pve1' keeps the connection to 192.0.2.10" in error
    assert "container 101" in error


def test_a_wrong_export_of_the_right_server_is_no_stale_connection() -> None:
    error = _verify(_replaced([("198.51.100.10:/other", PATH, "198.51.100.10")])).error or ""
    assert "mounts '198.51.100.10:/other'" in error
    assert "keeps the connection" not in error


def test_nodes_are_listed_in_a_stable_order() -> None:
    cluster = _Cluster()
    cluster.online = {"pve2": "online", "pve1": "online"}
    assert cluster.manager().plan([_storage()], None, _rows()).moves[0].nodes == ("pve1", "pve2")
    cluster.storages["data-share"]["nodes"] = "pve2,pve1"
    assert cluster.manager().plan([_storage()], None, _rows()).moves[0].nodes == ("pve1", "pve2")


def test_host_names_and_ipv6_servers_compare() -> None:
    cluster = _replaced([("[2001:db8::1]:/export/data", PATH, "2001:db8::1")])
    cluster.storages["data-share"]["server"] = "2001:db8::1"
    wanted = [_storage(server="2001:db8::1")]
    assert cluster.manager().verify(wanted, None, _rows(), [_moved()]).success


def test_a_failed_verification_is_repeated_on_the_next_apply() -> None:
    assert not _verify(_replaced([])).success
    assert _verify(_replaced([GOOD])).success
    # the live entry still holds the old server: Terraform's job, not a failure here
    assert _verify(_Cluster()).success


def test_a_disabled_storage_is_skipped() -> None:
    cluster = _replaced([])
    cluster.storages["data-share"]["disable"] = 1
    assert _verify(cluster, [_moved()]).success


def test_a_storage_that_was_not_replaced_or_removed_is_an_error() -> None:
    assert "was not replaced" in str(_verify(_Cluster(), [_moved()]).error)
    error = str(_verify(_Cluster(), [_moved(None)]).error)
    assert "still exists" in error
    assert "pvesm set data-share --disable 0" in error


def test_destroy_allows_guests_in_scope_and_refuses_others() -> None:
    cluster = _Cluster()
    _guest(cluster, 101, {"scsi0": "data-share:101/d.qcow2"})
    cluster.content = [{"content": "images", "vmid": 101}]
    vm = ResourceConfig(name="a", type="vm", provider="proxmox", config={"vmid": 101})
    manager = cluster.manager()
    assert manager.check_destroy([_storage(), vm], None).success
    assert manager.check_destroy([_storage()], None).refusals
    assert manager.check_destroy([_storage(), vm], ["data-share"]).refusals
    named = ResourceConfig(name="g101", type="vm", provider="proxmox", config={})
    assert manager.check_destroy([_storage(), named], None).success
    assert cluster.writes == []


def test_destroy_unmounts_only_a_gone_entry_with_a_matching_source() -> None:
    cluster = _Cluster()
    storage = _storage(server="192.0.2.10")
    assert cluster.manager().unmount_destroyed([storage], None).warnings
    assert cluster.writes == []
    cluster.storages.clear()
    cluster.mounts["pve2"] = [("192.0.2.50:/other", PATH, "192.0.2.50")]
    result = cluster.manager().unmount_destroyed([storage], None)
    assert "not unmounted" in str(result.error)
    assert cluster.writes == [f"pve1: umount -- {PATH}"]


def test_a_second_destroy_retries_a_busy_node() -> None:
    cluster = _Cluster()
    cluster.storages.clear()
    cluster.busy.add("pve2")
    storage = _storage(server="192.0.2.10")
    assert "pve2" in str(cluster.manager().unmount_destroyed([storage], None).error)
    cluster.busy.clear()
    assert cluster.manager().unmount_destroyed([storage], None).success
    assert cluster.mounts == {"pve1": [], "pve2": []}


def test_every_new_node_is_tried_before_the_first_write() -> None:
    cluster = _Cluster()
    cluster.storages["data-share"]["nodes"] = "pve1"
    assert _release(cluster).success
    first_write = cluster.log.index("put data-share disable=1")
    assert cluster.log.index("read pve1") < cluster.log.index("trial pve1")
    assert cluster.log.index("trial pve2") < first_write


def test_one_node_that_cannot_mount_stops_everything() -> None:
    cluster = _Cluster(("data-share", "media-share"))
    cluster.untryable["pve2"] = CorosyncSshError("x", 32, "mount.nfs: access denied")
    result = cluster.manager().release(
        [_storage(), _storage("media-share")], None, _rows("data-share", "media-share")
    )
    assert result.error == (
        f"nothing was changed: node 'pve2' cannot mount '{NEW}': mount.nfs: access denied"
    )
    assert cluster.writes == []


def test_a_trial_directory_left_behind_is_named() -> None:
    cluster = _Cluster()
    detail = "the trial mount on /tmp/tmp.x could not be unmounted"
    cluster.untryable["pve1"] = CorosyncSshError("x", 75, detail)
    assert _release(cluster).error == f"nothing was changed: node 'pve1': {detail}"
    assert cluster.writes == []


def test_a_removal_and_a_cifs_move_are_not_tried() -> None:
    cluster = _Cluster()
    assert cluster.manager().release([], None, _rows()).success
    assert not any(line.startswith("trial") for line in cluster.log)
    config = {"backend": "cifs", "share": "s"}
    cluster = _Cluster()
    cluster.storages["data-share"] = {
        "storage": "data-share",
        "type": "cifs",
        "server": "192.0.2.10",
        "share": "s",
    }
    cluster.mounts = {node: [("//192.0.2.10/s", PATH, "192.0.2.10")] for node in cluster.online}
    rows = {"storage": [_storage(server="192.0.2.10", **config)]}
    assert cluster.manager().release([_storage(**config)], None, rows).success
    assert not any(line.startswith("trial") for line in cluster.log)


def test_an_offline_node_of_the_new_scope_only_is_refused() -> None:
    cluster = _Cluster()
    cluster.storages["data-share"]["nodes"] = "pve1"
    cluster.online["pve2"] = "offline"
    result = _release(cluster)
    assert "node 'pve2' is not online" in result.refusals[0]
    assert cluster.writes == []


def test_lost_settings_are_warned_about_when_a_storage_is_replaced() -> None:
    cluster = _Cluster()
    cluster.storages["data-share"].update(
        {
            "prune-backups": "keep-last=3",
            "options": "vers=3",
            "create-base-path": 1,
            "create-subdirs": 0,
            "content": "iso",
        }
    )
    warnings = cluster.manager().plan([_storage()], None, _rows()).warnings
    assert warnings == [
        "storage 'data-share' is added again without these settings of the live entry: "
        "prune-backups=keep-last=3, create-subdirs=0, options=vers=3. "
        "Set them again after the apply"
    ]
    cluster.storages["data-share"].update({"prune-backups": "keep-all=1", "create-subdirs": 1})
    assert cluster.manager().plan([_storage(options="vers=3")], None, _rows()).warnings == []
    assert cluster.manager().plan([], None, _rows()).warnings == []
