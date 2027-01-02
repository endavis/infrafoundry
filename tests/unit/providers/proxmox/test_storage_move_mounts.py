"""Mounts of a storage on a node (#2189)."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError
from infrafoundry.providers.proxmox.storage_move.mounts import NodeMounts, parse_mounts

pytestmark = pytest.mark.unit

LINE = (
    "192.0.2.10:/export/my\\040data /mnt/pve/data-share nfs4 "
    "rw,clientaddr=192.0.2.99,mountaddr=192.0.2.98,addr=192.0.2.11 0 0\n"
)


def test_parse_unescapes_and_reads_addr_only() -> None:
    (mount,) = parse_mounts(LINE)
    assert mount.source == "192.0.2.10:/export/my data"
    assert mount.target == "/mnt/pve/data-share"
    assert mount.address == "192.0.2.11"


def test_values_are_quoted_and_nothing_is_forced() -> None:
    ssh = MagicMock()
    ssh.run.return_value = "192.0.2.10 STREAM x\n"
    mounts = NodeMounts(ssh)
    mounts.unmount("pve1", "/mnt/pve/a b;x")
    mounts.holders("pve1", "/mnt/pve/a b;x")
    mounts.resolve("pve1", "nas;x")
    scripts: list[Any] = [c.args[1] for c in ssh.run.call_args_list]
    assert scripts == [
        "umount -- '/mnt/pve/a b;x'",
        "fuser -vm '/mnt/pve/a b;x' 2>&1 || true",
        "getent ahosts 'nas;x'",
    ]


def test_an_empty_mount_table_is_an_error() -> None:
    ssh = MagicMock()
    ssh.run.return_value = ""
    with pytest.raises(CorosyncSshError):
        NodeMounts(ssh).read("pve1")


def test_resolve_normalizes_ipv6() -> None:
    ssh = MagicMock()
    ssh.run.return_value = "2001:DB8:0:0::1 STREAM nas.example.com\n"
    assert NodeMounts(ssh).resolve("pve1", "nas.example.com") == {"2001:db8::1"}


def _trial_script(options: str = "") -> str:
    ssh = MagicMock()
    NodeMounts(ssh).trial("pve1", "192.0.2.10:/a b", options)
    return str(ssh.run.call_args.args[1])


def test_the_trial_mount_is_read_only_quoted_and_bounded() -> None:
    script = _trial_script("rw,vers=3;x")
    assert (
        "timeout 20 mount -t nfs -o 'rw,vers=3;x,ro,soft,timeo=50,retrans=1,retry=0' "
        "'192.0.2.10:/a b' \"$d\""
    ) in script
    assert " -f" not in script
    assert " -l" not in script


@pytest.mark.skipif(sys.platform == "win32", reason="runs the POSIX shell script")
@pytest.mark.parametrize(
    ("mount", "umount", "code", "left"), [(0, 0, 0, 0), (32, 0, 32, 0), (0, 16, 75, 1)]
)
def test_the_trial_directory_is_removed_unless_it_stays_mounted(
    tmp_path: Path, mount: int, umount: int, code: int, left: int
) -> None:
    tools = tmp_path / "bin"
    scratch = tmp_path / "scratch"
    tools.mkdir()
    scratch.mkdir()
    for name, status in (("mount", mount), ("umount", umount)):
        (tools / name).write_text(f"#!/bin/sh\nexit {status}\n")
        (tools / name).chmod(0o755)
    env = {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "TMPDIR": str(scratch)}

    result = subprocess.run(["sh", "-c", _trial_script()], env=env, check=False)

    assert result.returncode == code
    assert len(list(scratch.iterdir())) == left
