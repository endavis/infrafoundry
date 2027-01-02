"""Run one command on a Proxmox node over SSH with strict host key checking."""

from __future__ import annotations

import shlex
import subprocess  # nosec B404  # runs ssh with list args
from collections.abc import Callable
from typing import Any

from infrafoundry.core.ssh_options import STRICT_HOST_KEY_ARGS, host_key_hint

_TIMEOUT_SECONDS = 60


class CorosyncSshError(RuntimeError):
    """An SSH command failed; the message holds at most the last line of stderr."""

    def __init__(self, message: str, returncode: int | None = None, detail: str = "") -> None:
        """Store the message, the remote exit code and the last line of stderr, if any."""
        super().__init__(message)
        self.returncode = returncode
        self.detail = detail


class NodeSsh:
    """Runs ``sh -c <script>`` on a node, through ``sudo -n`` unless the user is root."""

    def __init__(
        self,
        user: str,
        key_file: str | None = None,
        port: int = 22,
        run: Callable[..., Any] = subprocess.run,
    ) -> None:
        """Configure the connection.

        Args:
            user: SSH user.
            key_file: Identity file, or None for the agent and defaults.
            port: SSH port.
            run: ``subprocess.run`` stand-in for tests.
        """
        self._user = user
        self._key_file = key_file
        self._port = port
        self._run = run

    def argv(self, host: str, script: str) -> list[str]:
        """Build the ssh argv for *script* on *host*."""
        remote = f"{'' if self._user == 'root' else 'sudo -n '}sh -c {shlex.quote(script)}"
        argv = ["ssh", "-o", "BatchMode=yes", *STRICT_HOST_KEY_ARGS, "-o", "ConnectTimeout=10"]
        argv += ["-p", str(self._port)]
        if self._key_file:
            argv += ["-i", self._key_file, "-o", "IdentitiesOnly=yes"]
        return [*argv, f"{self._user}@{host}", remote]

    def run(self, host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        """Run *script* and return its stdout.

        Raises:
            CorosyncSshError: On a timeout, a missing ssh, or a non-zero exit.
        """
        try:
            result = self._run(
                self.argv(host, script),
                input=stdin,
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise CorosyncSshError(f"{what} on '{host}' timed out") from None
        except OSError as exc:
            raise CorosyncSshError(
                f"{what} on '{host}': could not run ssh: {exc.strerror or exc}"
            ) from None
        if result.returncode == 0:
            return str(result.stdout or "")
        stderr = str(result.stderr or "")
        lines = stderr.strip().splitlines()
        detail = host_key_hint(stderr, host) or (lines[-1] if lines else "")
        raise CorosyncSshError(
            f"{what} on '{host}' failed (exit {result.returncode})"
            + (f": {detail}" if detail else ""),
            result.returncode,
            detail,
        )
