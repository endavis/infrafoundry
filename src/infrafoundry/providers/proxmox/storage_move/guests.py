"""Which VMs and containers use a storage: volumes in their configs and bind mounts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.proxmox.api_client import ProxmoxClient

_DISK_KEY = re.compile(r"^(?:(?:scsi|ide|sata|virtio|efidisk|tpmstate|unused)\d+|rootfs)$")
_BIND_KEY = re.compile(r"^mp\d+$")


@dataclass(frozen=True)
class GuestUse:
    """One guest that refers to a storage."""

    kind: str
    vmid: int
    name: str
    node: str
    keys: tuple[str, ...]

    @property
    def label(self) -> str:
        """Text such as ``vm 101 (web-01) on pve1: scsi0``."""
        kind = "container" if self.kind == "lxc" else "vm"
        return f"{kind} {self.vmid} ({self.name}) on {self.node}: {', '.join(self.keys)}"


@dataclass
class StorageUsers:
    """The guests that use each storage."""

    references: dict[str, list[GuestUse]] = field(default_factory=dict)
    binds: dict[str, list[GuestUse]] = field(default_factory=dict)
    unreadable: list[str] = field(default_factory=list)


def _volume(value: str) -> str:
    first = value.split(",", 1)[0]
    return first.removeprefix("file=").removeprefix("volume=")


def _scan(
    config: Mapping[str, Any], storage: str, path: str, suffix: str
) -> tuple[list[str], list[str]]:
    """Return the keys of one config that refer to the storage, and those that bind-mount it."""
    volume = re.compile(rf"(?:^|[,=;\s]){re.escape(storage)}:")
    references: list[str] = []
    binds: list[str] = []
    for key, value in config.items():
        if key == "description" or not isinstance(value, str):
            continue
        below = _volume(value) == path or _volume(value).startswith(f"{path}/")
        if volume.search(value) or (below and _DISK_KEY.match(key)):
            references.append(f"{key}{suffix}")
        elif below and _BIND_KEY.match(key):
            binds.append(f"{key}{suffix}")
    return references, binds


def _data(client: ProxmoxClient, endpoint: str, expected: type) -> Any:
    data = client.get_json(endpoint).get("data")
    if not isinstance(data, expected):
        raise APIError(f"unexpected answer from {endpoint}", provider="proxmox")
    return data


def _configs(client: ProxmoxClient, base: str) -> list[tuple[str, Mapping[str, Any]]]:
    """Return the current config and each snapshot's config, with a suffix naming it."""
    found: list[tuple[str, Mapping[str, Any]]] = [("", _data(client, f"{base}/config", dict))]
    for snapshot in _data(client, f"{base}/snapshot", list):
        name = str(snapshot["name"])
        if name != "current":
            config = _data(client, f"{base}/snapshot/{name}/config", dict)
            found.append((f" (snapshot {name})", config))
    return found


def read_storage_users(client: ProxmoxClient, storages: Mapping[str, str]) -> StorageUsers:
    """Read every guest config, including templates and snapshots.

    A guest that cannot be read is listed in ``unreadable``: the caller must not treat it as
    unused.

    Args:
        client: An authenticated Proxmox API client.
        storages: Storage ID to mount path.

    Raises:
        APIError: If the guest list cannot be read.
    """
    users = StorageUsers()
    for entry in _data(client, "cluster/resources?type=vm", list):
        kind, node, vmid = entry.get("type"), entry.get("node"), entry.get("vmid")
        if kind not in ("qemu", "lxc") or not node or vmid is None:
            users.unreadable.append(f"guest {vmid} (incomplete entry in the cluster resources)")
            continue
        try:
            configs = _configs(client, f"nodes/{node}/{kind}/{vmid}")
        except APIError as exc:
            users.unreadable.append(f"guest {vmid} on {node} ({exc.message})")
            continue
        name = str(entry.get("name") or vmid)
        for storage, path in storages.items():
            references: list[str] = []
            binds: list[str] = []
            for suffix, config in configs:
                found_references, found_binds = _scan(config, storage, path, suffix)
                references += found_references
                binds += found_binds
            for keys, target in ((references, users.references), (binds, users.binds)):
                if keys:
                    target.setdefault(storage, []).append(
                        GuestUse(kind, int(vmid), name, str(node), tuple(keys))
                    )
    return users
