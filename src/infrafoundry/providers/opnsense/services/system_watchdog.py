"""The FreeBSD software watchdog of an OPNsense firewall, installed over SSH (#2123, ADR-0061).

A firewall can hang so that its kernel keeps running while every program that touches the
disk is stuck. FreeBSD's ``watchdogd`` can arm a kernel software timer that panics the
machine, so it reboots, when no health check succeeded in time. OPNsense has no GUI or API
setting for it, so two root-owned files are written over SSH:

- ``/usr/local/sbin/infrafoundry-watchdog-check`` (0755): overwrites a probe file in place and
  syncs it. A stalled disk makes it hang, a failing drive makes it exit 1.
- ``/etc/rc.conf.d/watchdogd`` (0644): enables the service and sets its flags.

Unlike ``kea_lease_subnets``, every failure raises ``RuntimeError``: a plan that cannot read the
firewall is a failed plan, never "no changes". Findings of the feasibility test (both timer
actions must be set, the check must fsync) are in ADR-0061.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess  # nosec B404  # only the TimeoutExpired exception type is used
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.connect_address import connect_address_for
from infrafoundry.core.exceptions import InvalidConfigurationError

from ..components._kea_leases import sanitize
from ..extensions.interface_assignments import build_ssh_target, installer
from ..firewalls import allows_env_override, firewall_settings
from ..plan_details import Delta, compare
from ._credentials import resolve_ssh_settings

logger = logging.getLogger(__name__)

#: First lines of both installed files; deletion only touches files that carry it.
MARKER = "Managed by InfraFoundry (system.watchdog)"

CHECK_PATH = "/usr/local/sbin/infrafoundry-watchdog-check"
RC_PATH = "/etc/rc.conf.d/watchdogd"
PROBE_PATH = "/var/db/infrafoundry-watchdog.probe"

#: Start of the probe file's content, so removal never deletes a file of someone else.
PROBE_PREFIX = "infrafoundry watchdog probe"

ALLOWED_KEYS: tuple[str, ...] = ("enabled", "timeout", "interval")
DEFAULT_ENABLED = True
DEFAULT_TIMEOUT = 120
DEFAULT_INTERVAL = 10
MIN_TIMEOUT, MAX_TIMEOUT = 60, 900
MIN_INTERVAL, MAX_INTERVAL = 1, 60
#: The timeout must cover this many intervals, so one slow check does not fire the timer.
MIN_TIMEOUT_INTERVALS = 4

#: Both actions are needed: FreeBSD ignores ``--softtimeout-action`` and runs the
#: pre-timeout action when the soft timer expires (the default is ``log`` only).
TIMER_ACTION = "log,printf,panic"

#: Seconds each SSH call may take.
_READ_TIMEOUT = 60.0
_WRITE_TIMEOUT = 60.0
_CHECK_TIMEOUT = 90.0
_RESTART_TIMEOUT = 120.0
_REMOVE_TIMEOUT = 180.0

#: Ends the quoted heredoc that carries a remote program; lengthened until it is not in it.
_DELIMITER = "INFRAFOUNDRY_WATCHDOG_EOF_2123"

_PATH_LINE = "PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin"


@dataclass(frozen=True)
class WatchdogConfig:
    """The desired watchdog settings.

    Attributes:
        enabled: Install and run the watchdog (False removes it).
        timeout: Seconds without a successful check before the kernel panics.
        interval: Seconds between two checks.
    """

    enabled: bool = DEFAULT_ENABLED
    timeout: int = DEFAULT_TIMEOUT
    interval: int = DEFAULT_INTERVAL

    @classmethod
    def from_mapping(cls, raw: Any) -> WatchdogConfig:
        """Build the config from a resource's ``config``.

        Args:
            raw: The ``system.watchdog`` mapping.

        Returns:
            The validated config, defaults filled in.

        Raises:
            InvalidConfigurationError: If ``config_errors`` finds a problem.
        """
        errors = config_errors(raw)
        if errors:
            raise InvalidConfigurationError("system.watchdog: " + "; ".join(errors))
        return cls(
            enabled=raw.get("enabled", DEFAULT_ENABLED),
            timeout=raw.get("timeout", DEFAULT_TIMEOUT),
            interval=raw.get("interval", DEFAULT_INTERVAL),
        )


def _is_int(value: Any) -> bool:
    """True for an integer that is not a bool (``True`` is an ``int`` in Python)."""
    return isinstance(value, int) and not isinstance(value, bool)


def config_errors(raw: Any) -> list[str]:
    """List what is wrong with a ``system.watchdog`` mapping.

    Shared by the offline validator and the manager.

    Args:
        raw: The mapping from the YAML.

    Returns:
        One message per problem; empty when the mapping is valid.
    """
    if not isinstance(raw, Mapping):
        return [f"must be a mapping, got {type(raw).__name__}"]
    errors: list[str] = []
    unknown = sorted(str(key) for key in raw if key not in ALLOWED_KEYS)
    if unknown:
        errors.append(f"unknown key(s) {', '.join(unknown)}; allowed: {', '.join(ALLOWED_KEYS)}")
    if "enabled" in raw and not isinstance(raw["enabled"], bool):
        errors.append(f"enabled must be a boolean, got {raw['enabled']!r}")
    timeout = raw.get("timeout", DEFAULT_TIMEOUT)
    interval = raw.get("interval", DEFAULT_INTERVAL)
    timeout_ok = _is_int(timeout) and MIN_TIMEOUT <= timeout <= MAX_TIMEOUT
    interval_ok = _is_int(interval) and MIN_INTERVAL <= interval <= MAX_INTERVAL
    if not timeout_ok:
        errors.append(
            f"timeout must be an integer from {MIN_TIMEOUT} to {MAX_TIMEOUT} seconds, "
            f"got {timeout!r}"
        )
    if not interval_ok:
        errors.append(
            f"interval must be an integer from {MIN_INTERVAL} to {MAX_INTERVAL} seconds, "
            f"got {interval!r}"
        )
    if timeout_ok and interval_ok and timeout < MIN_TIMEOUT_INTERVALS * interval:
        errors.append(
            f"timeout ({timeout}) must be at least {MIN_TIMEOUT_INTERVALS} times the "
            f"interval ({interval})"
        )
    return errors


def watchdog_flags(config: WatchdogConfig) -> tuple[str, ...]:
    """Return the ``watchdogd`` arguments as tokens, in the order they are written.

    Args:
        config: The desired settings.

    Returns:
        The tokens of ``watchdogd_flags``.
    """
    return (
        "--softtimeout",
        "--softtimeout-action",
        TIMER_ACTION,
        "--pretimeout-action",
        TIMER_ACTION,
        "-s",
        str(config.interval),
        "-t",
        str(config.timeout),
        "-e",
        CHECK_PATH,
    )


def render_check_script() -> str:
    """Return the health check run by ``watchdogd -e``.

    It overwrites the probe in place (``1<>`` opens without truncating) and syncs it, so a
    stalled disk makes it hang and a failing drive makes it exit 1. A full disk, an exceeded
    quota and a read-only filesystem exit 0: a reboot does not fix them.

    Returns:
        The script text.
    """
    return f"""#!/bin/sh
# {MARKER}
# Run by watchdogd (-e). Exit 0 = healthy. A hang or a nonzero exit lets the timer run out.
PATH=/sbin:/bin:/usr/sbin:/usr/bin
LC_ALL=C
export PATH LC_ALL
PROBE={PROBE_PATH}
FSYNC=/usr/bin/fsync

# Failures a reboot cannot fix count as healthy.
benign() {{
\tcase "$1" in
\t*"No space left on device"* | *"Disc quota exceeded"* | *"Read-only file system"*) return 0 ;;
\tesac
\treturn 1
}}

stamp=$(date +%s)
if ! err=$( {{ printf '{PROBE_PREFIX} %s\\n' "$stamp" 1<>"$PROBE"; }} 2>&1 ); then
\tif benign "$err"; then exit 0; fi
\techo "infrafoundry-watchdog-check: write failed: $err" >&2
\texit 1
fi
if ! err=$("$FSYNC" "$PROBE" 2>&1); then
\tif benign "$err"; then exit 0; fi
\techo "infrafoundry-watchdog-check: fsync failed: $err" >&2
\texit 1
fi
exit 0
"""


def render_rc_conf(config: WatchdogConfig) -> str:
    """Return ``/etc/rc.conf.d/watchdogd``.

    It sets only ``watchdogd_*`` variables. The guard turns the service off when the check
    script is gone (an update removed it), so the firewall does not reboot in a loop. The
    empty ``watchdogd_timeout`` and ``watchdogd_shutdown_timeout`` keep other settings from
    adding a second ``-t`` or leaving the timer armed after a stop.

    Args:
        config: The desired settings.

    Returns:
        The file text.
    """
    flags = " ".join(watchdog_flags(config))
    return f"""# {MARKER}
watchdogd_enable="YES"
if [ ! -x {CHECK_PATH} ]; then
\twatchdogd_enable="NO"
fi
watchdogd_flags="{flags}"
watchdogd_timeout=""
watchdogd_shutdown_timeout=""
"""


@dataclass(frozen=True)
class FileState:
    """What one file on the firewall looks like.

    Attributes:
        kind: ``missing``, ``file`` (regular) or ``other`` (symlink, directory, ...).
        mode: Permission bits of a regular file.
        uid: Owner of a regular file.
        gid: Group of a regular file.
        content: Content of a regular file (the first 64 KiB).
    """

    kind: str = "missing"
    mode: int = 0
    uid: int = -1
    gid: int = -1
    content: str = ""

    @property
    def marked(self) -> bool:
        """True for a regular file that carries the InfraFoundry marker."""
        return self.kind == "file" and any(MARKER in line for line in self.content.splitlines()[:3])

    def word(self, content: str, mode: int) -> str:
        """Compare with the expected file: ``ok``, ``missing`` or ``differs``."""
        if self.kind == "missing":
            return "missing"
        same = (
            self.kind == "file"
            and self.content == content
            and self.mode == mode
            and self.uid == 0
            and self.gid == 0
        )
        return "ok" if same else "differs"


@dataclass(frozen=True)
class WatchdogState:
    """What the firewall has now.

    Attributes:
        uid: User id the SSH session runs as.
        check: The check script.
        rc: The rc configuration file.
        probe: The probe file.
        processes: Arguments (after the program) of each running ``watchdogd``.
    """

    uid: int
    check: FileState
    rc: FileState
    probe: FileState
    processes: tuple[tuple[str, ...], ...]

    @property
    def installed(self) -> bool:
        """True when either file is one of ours."""
        return self.check.marked or self.rc.marked


@dataclass(frozen=True)
class RemoveResult:
    """What a removal did.

    Attributes:
        removed: Paths deleted.
        kept: Paths left because they do not carry the marker.
        stopped: True when the service was stopped.
    """

    removed: tuple[str, ...]
    kept: tuple[str, ...]
    stopped: bool


def _contiguous(arguments: tuple[str, ...], expected: tuple[str, ...]) -> bool:
    """True when ``expected`` appears in ``arguments`` as one unbroken run."""
    size = len(expected)
    return any(arguments[i : i + size] == expected for i in range(len(arguments) - size + 1))


def _flag_int(tokens: list[str], flag: str) -> int | None:
    """Return the integer after ``flag`` in ``tokens``, or ``None``."""
    for index, token in enumerate(tokens[:-1]):
        if token == flag and tokens[index + 1].isdigit():
            return int(tokens[index + 1])
    return None


_FLAGS_LINE = re.compile(r'^watchdogd_flags="([^"]*)"', re.MULTILINE)


def installed_settings(state: WatchdogState) -> tuple[int | None, int | None]:
    """Return the ``(timeout, interval)`` the installed rc file sets, ``None`` if unknown."""
    if not state.rc.marked:
        return None, None
    match = _FLAGS_LINE.search(state.rc.content)
    tokens = match.group(1).split() if match else []
    return _flag_int(tokens, "-t"), _flag_int(tokens, "-s")


def service_word(config: WatchdogConfig, state: WatchdogState) -> str:
    """Compare the running service with the settings: ``ok``, ``stopped`` or ``other flags``.

    The rc script may add its own arguments, so the expected flags only have to appear as
    one contiguous run.
    """
    if not state.processes:
        return "stopped"
    if len(state.processes) == 1 and _contiguous(state.processes[0], watchdog_flags(config)):
        return "ok"
    return "running with other flags"


def drift(config: WatchdogConfig, state: WatchdogState) -> list[Delta]:
    """List what differs between the settings and the firewall.

    Args:
        config: The desired settings.
        state: What the firewall has now.

    Returns:
        The changed fields. ``enabled``, ``timeout`` and ``interval`` carry old and new
        values; file and service deltas carry only words, never file content. Empty for a
        firewall that is in sync, and for a disabled one that is not installed.
    """
    deltas: list[Delta] = []
    if not config.enabled:
        compare(deltas, "enabled", state.installed, False)
        return deltas
    timeout, interval = installed_settings(state)
    compare(deltas, "enabled", state.installed, True)
    compare(deltas, "timeout", timeout, config.timeout)
    compare(deltas, "interval", interval, config.interval)
    for name, found in (
        ("check_script", state.check.word(render_check_script(), 0o755)),
        ("rc_config", state.rc.word(render_rc_conf(config), 0o644)),
        ("service", service_word(config, state)),
    ):
        if found != "ok":
            deltas.append(Delta(name, found, "installed" if name != "service" else "running"))
    return deltas


def install_warnings(state: WatchdogState) -> list[str]:
    """Warn about files an install replaces that InfraFoundry did not write."""
    return [
        f"{path} is not managed by InfraFoundry and will be replaced"
        for path, file in ((RC_PATH, state.rc), (CHECK_PATH, state.check))
        if file.kind != "missing" and not file.marked
    ]


def kept_warnings(paths: tuple[str, ...] | list[str]) -> list[str]:
    """Warn about files a removal leaves because they carry no marker."""
    return [f"{path} is not managed by InfraFoundry and was kept" for path in paths]


def unmarked_paths(state: WatchdogState) -> list[str]:
    """Return the paths a removal would keep: present but not carrying the marker."""
    return [
        path
        for path, file in ((RC_PATH, state.rc), (CHECK_PATH, state.check))
        if file.kind != "missing" and not file.marked
    ]


# --- remote programs -------------------------------------------------------------------

_COMMON = f"""\
import json
import os
import stat
import subprocess
import sys

MARKER = {MARKER!r}
CHECK = {CHECK_PATH!r}
RC = {RC_PATH!r}
PROBE = {PROBE_PATH!r}
PROBE_PREFIX = {PROBE_PREFIX!r}
LIMIT = 65536


def describe(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {{"kind": "missing"}}
    if not stat.S_ISREG(st.st_mode):
        return {{"kind": "other"}}
    with open(path, "rb") as handle:
        content = handle.read(LIMIT).decode("utf-8", "replace")
    return {{
        "kind": "file",
        "mode": stat.S_IMODE(st.st_mode),
        "uid": st.st_uid,
        "gid": st.st_gid,
        "content": content,
    }}


def ours(info):
    return info["kind"] == "file" and any(
        MARKER in line for line in info["content"].splitlines()[:3]
    )


def processes():
    out = subprocess.run(
        ["ps", "-axww", "-o", "command="],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    found = []
    for line in out.splitlines():
        words = line.split()
        if words and os.path.basename(words[0]) == "watchdogd":
            found.append(words[1:])
    return found
"""

_READ_PROGRAM = (
    _COMMON
    + """
print(json.dumps({
    "uid": os.getuid(),
    "check": describe(CHECK),
    "rc": describe(RC),
    "probe": describe(PROBE),
    "processes": processes(),
}))
"""
)

_REMOVE_PROGRAM = (
    _COMMON
    + """
rc = describe(RC)
check = describe(CHECK)
rc_ours = ours(rc)
check_ours = ours(check)
removed = []
kept = []
stopped = False
if rc_ours or check_ours:
    subprocess.run(
        ["service", "watchdogd", "onestop"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )
    stopped = True
    if processes():
        sys.exit("watchdogd is still running after 'service watchdogd onestop'; nothing deleted")
for path, info, is_ours in ((RC, rc, rc_ours), (CHECK, check, check_ours)):
    if is_ours:
        os.unlink(path)
        removed.append(path)
    elif info["kind"] != "missing":
        kept.append(path)
probe = describe(PROBE)
is_probe = probe["kind"] == "file" and probe["content"].startswith(PROBE_PREFIX)
if (rc_ours or check_ours) and is_probe:
    os.unlink(PROBE)
    removed.append(PROBE)
print(json.dumps({"removed": removed, "kept": kept, "stopped": stopped}))
"""
)


def _write_program(files: list[tuple[str, str, int]]) -> str:
    """Build the program that writes ``files`` (path, content, mode) through a rename.

    The payload is a Python string literal of its own JSON (ASCII only), so file content
    never reaches the source unescaped. The temporary file has a dot-prefixed name, because
    rc sources everything in ``/etc/rc.conf.d``.
    """
    payload = repr(json.dumps([{"path": p, "content": c, "mode": m} for p, c, m in files]))
    return f"""\
import json
import os

FILES = json.loads({payload})


def write(path, content, mode):
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o755, exist_ok=True)
    tmp = os.path.join(directory, "." + os.path.basename(path) + ".infrafoundry-tmp")
    try:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(content.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
            os.fchown(handle.fileno(), 0, 0)
            os.fchmod(handle.fileno(), mode)
        os.rename(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


for item in FILES:
    write(item["path"], item["content"], item["mode"])
print(json.dumps({{"written": [item["path"] for item in FILES]}}))
"""


def _python_script(program: str) -> str:
    """Wrap ``program`` in a ``sh`` script that feeds it to ``python3`` on stdin."""
    delimiter = _DELIMITER
    while delimiter in program:
        delimiter += "_X"
    return f"{_PATH_LINE}\nexport PATH\nexec python3 - <<'{delimiter}'\n{program}{delimiter}\n"


#: Runs the check once, the way watchdogd does; stdin is the ssh pipe, so it is closed.
_CHECK_SCRIPT = f"{_PATH_LINE}\nexport PATH\nexec {CHECK_PATH} </dev/null\n"

#: Restarts the service. The output of ``start`` goes to /dev/null, not a pipe: a daemon that
#: keeps the pipe open would hang the ssh call.
_RESTART_SCRIPT = f"""{_PATH_LINE}
export PATH
service watchdogd onestop </dev/null >/dev/null 2>&1
service watchdogd start </dev/null >/dev/null 2>&1
i=0
while [ "$i" -lt 10 ]; do
\tif pgrep -x watchdogd >/dev/null 2>&1; then break; fi
\tsleep 1
\ti=$((i + 1))
done
exit 0
"""


# --- ssh -----------------------------------------------------------------------------------


def resolve_target(env_name: str, provider_name: str, config_dir: Path) -> Any:
    """Return the SSH target of the firewall.

    Args:
        env_name: Active environment name.
        provider_name: ``opnsense`` or ``opnsense@<name>``.
        config_dir: The config repository root.

    Returns:
        The SSH target. A renumbering run's connect address wins over ``ssh_host``.

    Raises:
        RuntimeError: If no host resolves, the settings cannot be read or the key is missing.
    """
    from infrafoundry.secrets.environment import resolve_secret_settings

    hint = "set ssh_host, ssh_user and ssh_key in provider_settings.opnsense"
    try:
        env_config = ConfigManager(config_dir).load_environment(env_name)
        settings = resolve_secret_settings(env_config, firewall_settings(env_config, provider_name))
        ssh = resolve_ssh_settings(
            settings or {}, allow_env_override=allows_env_override(provider_name)
        )
    except Exception as exc:
        raise RuntimeError(
            f"system.watchdog needs SSH, and the settings could not be read "
            f"({sanitize(exc, 200, escape_markup=False)}); {hint}"
        ) from exc
    host = connect_address_for(provider_name) or ssh.host
    if not host:
        raise RuntimeError(f"system.watchdog needs SSH to the firewall; {hint}")
    return build_ssh_target(host, user=ssh.user, port=ssh.port, key=ssh.key)


def _run(
    target: Any, script: str, *, timeout: float, what: str
) -> subprocess.CompletedProcess[str]:
    """Run ``script`` on the firewall; raise ``RuntimeError`` unless ssh itself worked.

    ``TimeoutExpired`` and ``OSError`` become ``RuntimeError``: the runner reads an
    ``OSError`` as "the firewall is down" and holds back every other reload, but a failed
    SSH login does not mean the API is down.
    """
    try:
        done = installer.run_remote_script(target, script, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{what}: the ssh call timed out after {timeout:.0f} s") from exc
    except OSError as exc:
        raise RuntimeError(
            f"{what}: ssh could not run ({sanitize(exc, 200, escape_markup=False)})"
        ) from exc
    if done.returncode == 255:
        detail = sanitize(done.stderr, 200, escape_markup=False)
        raise RuntimeError(
            f"{what}: ssh could not connect or log in ({detail}); "
            "check ssh_host, ssh_user and ssh_key"
        )
    return done


def _json(target: Any, program: str, *, timeout: float, what: str) -> Any:
    """Run a remote Python program and return its parsed JSON output."""
    done = _run(target, _python_script(program), timeout=timeout, what=what)
    if done.returncode != 0:
        detail = sanitize(done.stderr, 300, escape_markup=False)
        raise RuntimeError(f"{what}: the remote command exited {done.returncode}: {detail}")
    try:
        return json.loads(done.stdout)
    except ValueError as exc:
        raise RuntimeError(f"{what}: the output could not be parsed") from exc


def _file_state(raw: Any) -> FileState:
    """Build a ``FileState`` from the program's JSON."""
    kind = raw["kind"]
    if kind not in ("missing", "file", "other"):
        raise ValueError(kind)
    if kind != "file":
        return FileState(kind=kind)
    return FileState(
        kind=kind,
        mode=int(raw["mode"]),
        uid=int(raw["uid"]),
        gid=int(raw["gid"]),
        content=str(raw["content"]),
    )


def read_state(target: Any) -> WatchdogState:
    """Read the files and the running service. Read-only.

    Args:
        target: SSH target from :func:`resolve_target`.

    Returns:
        The state of the firewall.

    Raises:
        RuntimeError: On any SSH failure, unreadable output, or a session that is not root.
    """
    what = "system.watchdog read"
    data = _json(target, _READ_PROGRAM, timeout=_READ_TIMEOUT, what=what)
    try:
        state = WatchdogState(
            uid=int(data["uid"]),
            check=_file_state(data["check"]),
            rc=_file_state(data["rc"]),
            probe=_file_state(data["probe"]),
            processes=tuple(tuple(str(word) for word in row) for row in data["processes"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"{what}: the output could not be parsed") from exc
    if state.uid != 0:
        raise RuntimeError(
            f"{what}: the ssh session runs as uid {state.uid}, not root; set ssh_user to root"
        )
    return state


def _write(target: Any, files: list[tuple[str, str, int]]) -> None:
    """Write files on the firewall (temporary file, then rename)."""
    _json(target, _write_program(files), timeout=_WRITE_TIMEOUT, what="system.watchdog write")


def install(target: Any, config: WatchdogConfig) -> None:
    """Install the check script, prove it passes, then write the rc file and restart.

    The check runs once before the rc file is written or the service is touched: a script
    that fails would otherwise reboot the firewall in a loop.

    Args:
        target: SSH target.
        config: The desired settings (``enabled`` is True).

    Raises:
        RuntimeError: If any step fails; later steps are not run.
    """
    _write(target, [(CHECK_PATH, render_check_script(), 0o755)])
    done = _run(target, _CHECK_SCRIPT, timeout=_CHECK_TIMEOUT, what="system.watchdog check")
    if done.returncode != 0:
        detail = sanitize(done.stderr, 200, escape_markup=False)
        raise RuntimeError(
            f"system.watchdog: the check script exited {done.returncode} ({detail}); "
            "the rc file was not written and the service was not touched"
        )
    _write(target, [(RC_PATH, render_rc_conf(config), 0o644)])
    done = _run(target, _RESTART_SCRIPT, timeout=_RESTART_TIMEOUT, what="system.watchdog restart")
    if done.returncode != 0:
        detail = sanitize(done.stderr, 200, escape_markup=False)
        raise RuntimeError(f"system.watchdog restart: exited {done.returncode}: {detail}")


def remove(target: Any) -> RemoveResult:
    """Stop the service, then delete the rc file, the check script and the probe.

    Only files with the marker are deleted; others are kept. When neither file is ours a
    running ``watchdogd`` is left alone.

    Args:
        target: SSH target.

    Returns:
        What was removed and kept.

    Raises:
        RuntimeError: On an SSH failure, or when the service does not stop (nothing is
            deleted then).
    """
    data = _json(target, _REMOVE_PROGRAM, timeout=_REMOVE_TIMEOUT, what="system.watchdog remove")
    try:
        return RemoveResult(
            removed=tuple(str(p) for p in data["removed"]),
            kept=tuple(str(p) for p in data["kept"]),
            stopped=bool(data["stopped"]),
        )
    except (KeyError, TypeError) as exc:
        raise RuntimeError("system.watchdog remove: the output could not be parsed") from exc
