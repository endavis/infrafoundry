"""Guest references to a storage (#2189)."""

from typing import Any

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.proxmox.storage_move.guests import read_storage_users

pytestmark = pytest.mark.unit

PATHS = {"data-share": "/mnt/pve/data-share"}


class _Client:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    def get_json(self, endpoint: str) -> dict[str, Any]:
        if endpoint not in self.data:
            raise APIError("Proxmox API request failed: 500", provider="proxmox")
        return {"data": self.data[endpoint]}


def _cluster(config: dict[str, Any], kind: str = "qemu", **snapshots: dict[str, Any]) -> Any:
    base = f"nodes/pve1/{kind}/101"
    data: dict[str, Any] = {
        "cluster/resources?type=vm": [
            {"type": kind, "node": "pve1", "vmid": 101, "name": "guest-a", "template": 1}
        ],
        f"{base}/config": config,
        f"{base}/snapshot": [{"name": n} for n in (*snapshots, "current")],
    }
    for name, snapshot in snapshots.items():
        data[f"{base}/snapshot/{name}/config"] = snapshot
    return _Client(data)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("scsi0", "data-share:101/vm-101-disk-0.qcow2,size=8G"),
        ("unused0", "data-share:101/vm-101-disk-1.qcow2"),
        ("ide2", "data-share:iso/a.iso,media=cdrom"),
        ("cicustom", "user=data-share:snippets/u.yaml"),
        ("virtio0", "file=data-share:101/d.raw"),
        ("scsi1", "/mnt/pve/data-share/images/d.raw,size=8G"),
    ],
)
def test_references_are_found(key: str, value: str) -> None:
    users = read_storage_users(_cluster({key: value}), PATHS)
    assert users.references["data-share"][0].label == f"vm 101 (guest-a) on pve1: {key}"


def test_a_snapshot_only_reference_is_found() -> None:
    client = _cluster({}, snap1={"scsi0": "data-share:101/d.qcow2"})
    users = read_storage_users(client, PATHS)
    assert users.references["data-share"][0].keys == ("scsi0 (snapshot snap1)",)


def test_other_names_and_descriptions_do_not_match() -> None:
    config = {
        "scsi0": "data-share2:101/d.qcow2",
        "scsi1": "old-data-share:101/d.qcow2",
        "description": "was on data-share:101/d.qcow2",
    }
    users = read_storage_users(_cluster(config), PATHS)
    assert users.references == {}


def test_a_container_bind_mount_is_only_a_bind() -> None:
    config = {"mp0": "/mnt/pve/data-share/media,mp=/media", "rootfs": "local:101/d.raw"}
    users = read_storage_users(_cluster(config, "lxc"), PATHS)
    assert users.references == {}
    assert users.binds["data-share"][0].label == "container 101 (guest-a) on pve1: mp0"


def test_an_unreadable_guest_is_reported() -> None:
    client = _cluster({})
    del client.data["nodes/pve1/qemu/101/config"]
    assert read_storage_users(client, PATHS).unreadable == [
        "guest 101 on pve1 (Proxmox API request failed: 500)"
    ]
