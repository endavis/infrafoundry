"""Read and remove the mounts of a storage on a node, over SSH."""

from __future__ import annotations

import ipaddress
import re
import shlex
from dataclasses import dataclass

from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError, NodeSsh

_OCTAL = re.compile(r"\\([0-7]{3})")

TRIAL_CLEANUP_EXIT = 75
"""Exit code of a trial mount whose directory could not be unmounted or removed."""


@dataclass(frozen=True)
class Mount:
    """One line of ``/proc/mounts``."""

    source: str
    target: str
    options: str

    @property
    def address(self) -> str | None:
        """The server address in use: ``addr=``, not ``clientaddr=`` or ``mountaddr=``."""
        for option in self.options.split(","):
            key, _, value = option.partition("=")
            if key == "addr":
                return normalize_address(value)
        return None


def normalize_address(value: str) -> str:
    """Return the canonical form of an IP address, or the value unchanged."""
    text = value.strip().strip("[]")
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return text


def same_source(first: str, second: str) -> bool:
    """Compare two mount sources, ignoring trailing slashes."""
    return first.rstrip("/") == second.rstrip("/")


def _unescape(text: str) -> str:
    return _OCTAL.sub(lambda m: chr(int(m.group(1), 8)), text)


def parse_mounts(text: str) -> list[Mount]:
    """Parse the text of ``/proc/mounts``."""
    mounts: list[Mount] = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 4:
            mounts.append(Mount(_unescape(fields[0]), _unescape(fields[1]), fields[3]))
    return mounts


class NodeMounts:
    """The mounts of the cluster nodes, reached by node name.

    No method ever forces an unmount or detaches it lazily.
    """

    def __init__(self, ssh: NodeSsh) -> None:
        """Use *ssh* for every node."""
        self._ssh = ssh

    def read(self, node: str) -> list[Mount]:
        """Return all mounts of *node*.

        Raises:
            CorosyncSshError: If they cannot be read.
        """
        mounts = parse_mounts(self._ssh.run(node, "cat /proc/mounts", what="reading mounts"))
        if not mounts:
            raise CorosyncSshError(f"reading mounts on '{node}' returned nothing")
        return mounts

    def unmount(self, node: str, path: str) -> None:
        """Unmount *path* on *node*.

        Raises:
            CorosyncSshError: If ``umount`` fails, for example on a busy mount.
        """
        self._ssh.run(node, f"umount -- {shlex.quote(path)}", what="umount")

    def trial(self, node: str, source: str, options: str) -> None:
        """Mount NFS *source* read-only on a fresh directory of *node* and unmount it again.

        The declared *options* come first, so that they cannot override ``ro`` and ``soft``.

        Raises:
            CorosyncSshError: If the mount fails, or (with ``TRIAL_CLEANUP_EXIT``) the
                directory cannot be unmounted or removed.
        """
        forced = "ro,soft,timeo=50,retrans=1,retry=0"
        opts = f"{options},{forced}" if options else forced
        script = "\n".join(
            [
                "d=$(mktemp -d) || exit 1",
                "rc=0",
                f"timeout 20 mount -t nfs -o {shlex.quote(opts)} {shlex.quote(source)} "
                '"$d" || rc=$?',
                'if [ "$rc" -eq 0 ]; then',
                '  umount -- "$d" || { echo "the trial mount on $d could not be unmounted" >&2; '
                f"exit {TRIAL_CLEANUP_EXIT}; }}",
                "fi",
                'rmdir -- "$d" || { echo "the trial directory $d could not be removed" >&2; '
                f"exit {TRIAL_CLEANUP_EXIT}; }}",
                'exit "$rc"',
            ]
        )
        self._ssh.run(node, script, what="trial mount")

    def holders(self, node: str, path: str) -> str:
        """Return what ``fuser -vm`` says about *path*, or why it could not be asked."""
        script = f"fuser -vm {shlex.quote(path)} 2>&1 || true"
        try:
            return self._ssh.run(node, script, what="fuser").strip()
        except CorosyncSshError as exc:
            return str(exc)

    def resolve(self, node: str, server: str) -> set[str]:
        """Return the addresses *node* resolves *server* to.

        Raises:
            CorosyncSshError: If the name does not resolve.
        """
        output = self._ssh.run(node, f"getent ahosts {shlex.quote(server)}", what="getent")
        return {normalize_address(line.split()[0]) for line in output.splitlines() if line.split()}
