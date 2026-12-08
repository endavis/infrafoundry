"""The ``glinet.tailscale`` resource: pin the Tailscale version and SSH of a GL.iNet router.

Component layer of ADR-0044. The resource declares a ``version`` (``X.Y.Z``) and optionally
the ``sha256`` of the build, and/or ``ssh`` (Tailscale SSH on or off, #1746). At least one of
``version`` and ``ssh`` is required. ``plan`` reads the installed version over SSH and reports the
change; ``apply`` downloads the published tiny build on the controller, verifies it, streams
it to the router and runs a detached install script that swaps the binary, restarts
Tailscale, verifies the result and rolls back on any failure. The node's state, identity and
tags (``/etc/tailscale``, ``/etc/config/tailscale``) are never touched and ``tailscale up``
never runs. ``ssh`` is read from ``tailscale debug prefs`` and set with ``tailscale set
--ssh=<bool>``; turning it off on a router managed over the tailnet is refused unless
``confirm_management_change: true`` is set.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import shlex
import subprocess  # nosec B404  # required for ssh
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_instances import SELECTOR_KEYS
from infrafoundry.core.validation import ValidationLevel
from infrafoundry.providers.openwrt.components.management import resolve_ipv4
from infrafoundry.providers.openwrt.glinet.tailscale_release import (
    ReleaseAsset,
    TailscaleReleaseError,
)
from infrafoundry.providers.openwrt.host_keys import (
    is_host_key_failure,
    pinned_failure_hint,
    pinned_known_hosts,
)
from infrafoundry.providers.openwrt.schema import SchemaFinding
from infrafoundry.providers.openwrt.settings import OpenWrtSettings

logger = logging.getLogger(__name__)

TAILSCALE_TYPE = "glinet.tailscale"
TAILSCALE_ADDRESS_PREFIX = "openwrt_glinet_tailscale"

STAGE_DIR = "/tmp/infrafoundry-tailscale"  # nosec B108  # the router's RAM disk, not this host
BIN_DIR = "/usr/sbin"
PREV_SUFFIX = ".infrafoundry-prev"
HEADROOM_KB = 1024
"""Free flash kept beyond the build's size (1 MB)."""

_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_LEADING_VERSION_RE = re.compile(r"^(\d+\.\d+\.\d+)")
_IGNORED_CONFIG_KEYS = (
    frozenset({"name", "provider", "type", "events", "import_id"}) | SELECTOR_KEYS
)
FLAG_CONFIRM = "confirm_management_change"
_FIELDS = frozenset({"version", "sha256", "ssh", FLAG_CONFIRM})
_TAILNET_V4 = ipaddress.IPv4Network("100.64.0.0/10")
_TAILNET_V6 = ipaddress.IPv6Network("fd7a:115c:a1e0::/48")

ARCH_ASSETS = {
    "aarch64": "tailscaled-linux-arm64",
    "arm64": "tailscaled-linux-arm64",
    "armv7l": "tailscaled-linux-arm",
    "armv7": "tailscaled-linux-arm",
    "armv6l": "tailscaled-linux-arm",
    "x86_64": "tailscaled-linux-amd64",
    "mips-big": "tailscaled-linux-mips",
    "mips-little": "tailscaled-linux-mipsle",
    "mips64-big": "tailscaled-linux-mips64",
    "mips64-little": "tailscaled-linux-mips64le",
}

FAILURES = {
    30: "the staged build was missing on the router; the previous binary was kept",
    31: "the build failed its checksum on the router; the previous binary was kept",
    32: "the router has too little free flash; the previous binary was kept",
    33: "the staged build does not report the declared version; the previous binary was kept",
    34: "the new binary could not be put in place; the previous binary was kept",
    35: "the new build failed verification after the restart; the previous binary was restored",
    36: (
        "the new build failed verification and the previous binary could not be restored; "
        f"the backup is {BIN_DIR}/tailscaled{PREV_SUFFIX}"
    ),
}


class TailscaleError(InfraFoundryError):
    """The Tailscale version could not be read or installed."""


@dataclass(frozen=True)
class SshOutput:
    """The result of one SSH call."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


class SshTransport(Protocol):
    """Runs one fixed command on the router."""

    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
        """Run ``command``; ``stdin`` is streamed to it. ``returncode`` 255 means no session."""
        ...


class SubprocessSsh:
    """SSH transport over the system ``ssh`` with strict host-key checking."""

    def __init__(self, settings: OpenWrtSettings) -> None:
        """Initialize the transport.

        Args:
            settings: Device settings; the host key is checked under the settings address.
        """
        self._settings = settings

    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
        """Run one command; a missing session or timeout reads as exit 255.

        Raises:
            TailscaleError: If the ``ssh`` program is missing.
        """
        from infrafoundry.providers.openwrt.validator import ssh_argv  # avoids an import cycle

        settings = self._settings
        try:
            with pinned_known_hosts(settings) as known_hosts:
                argv = ssh_argv(settings, command, settings.address, known_hosts=known_hosts)
                done = subprocess.run(  # list argv, no shell (B603 is skipped project-wide)
                    argv, input=stdin or b"", capture_output=True, check=False, timeout=timeout
                )
        except FileNotFoundError:
            raise TailscaleError("the ssh program was not found on this host") from None
        except (subprocess.TimeoutExpired, OSError):
            return SshOutput(255, "", "ssh did not complete")
        stderr = done.stderr.decode("utf-8", errors="replace")
        if settings.ssh_host_key and is_host_key_failure(stderr):
            stderr = f"{stderr.rstrip()}\n{pinned_failure_hint(settings)}"
        return SshOutput(done.returncode, done.stdout.decode("utf-8", errors="replace"), stderr)


class ReleaseLookup(Protocol):
    """What the installer needs from the release source."""

    def resolve(self, version: str, asset_name: str) -> ReleaseAsset:
        """Return the asset of a release."""
        ...

    def download(self, asset: ReleaseAsset, expected_sha256: str | None = None) -> bytes:
        """Download and verify the asset."""
        ...


@dataclass(frozen=True)
class TailscaleSpec:
    """The declared version and optional pinned checksum."""

    name: str
    version: str | None
    sha256: str | None
    ssh: bool | None = None
    confirm: bool = False


@dataclass(frozen=True)
class Probe:
    """What the read-only probe found on the router."""

    machine: str
    endian: str
    version: str | None
    layout_ok: bool
    free_kb: int | None


@dataclass(frozen=True)
class PlanEntry:
    """The plan for one resource."""

    line: str
    changes: int
    extra: tuple[str, ...] = ()


def check_tailscale_resources(resources: list[ResourceConfig]) -> list[SchemaFinding]:
    """Check the ``glinet.tailscale`` resources of one device.

    Args:
        resources: Resources of any type; only ``glinet.tailscale`` is checked.

    Returns:
        Error findings: a bad name, neither ``version`` nor ``ssh``, a malformed
        ``version`` or ``sha256``, a ``sha256`` without ``version``, a non-boolean ``ssh`` or
        ``confirm_management_change``, an unknown field, or more than one per device.
    """
    findings: list[SchemaFinding] = []
    seen = 0
    for resource in resources:
        if resource.type != TAILSCALE_TYPE:
            continue
        seen += 1

        def error(message: str, resource: ResourceConfig = resource) -> None:
            findings.append(
                SchemaFinding(
                    resource.name,
                    ValidationLevel.ERROR,
                    f"{TAILSCALE_TYPE} '{resource.name}': {message}",
                )
            )

        config = {k: v for k, v in (resource.config or {}).items() if k not in _IGNORED_CONFIG_KEYS}
        if not _NAME_RE.match(resource.name):
            error("the resource name may use only letters, digits, '_', '.' and '-'")
        extra = sorted(set(config) - _FIELDS)
        if extra:
            error("unknown field(s): " + ", ".join(extra))
        version = config.get("version")
        if version is None and "version" not in config and "ssh" not in config:
            error("'version' is required unless 'ssh' is set (at least one of them)")
        elif "version" in config and (
            not isinstance(version, str) or not _VERSION_RE.match(version)
        ):
            error("'version' is required and must be a version such as \"1.106.3\"")
        sha = config.get("sha256")
        if sha is not None and (not isinstance(sha, str) or not _SHA256_RE.match(sha)):
            error("'sha256' must be 64 hexadecimal characters")
        elif sha is not None and "version" not in config:
            error("'sha256' requires 'version'")
        for flag in ("ssh", FLAG_CONFIRM):
            if flag in config and not isinstance(config[flag], bool):
                error(f"'{flag}' must be true or false")
        if seen == 2:
            error("only one glinet.tailscale resource is allowed per device")
    return findings


def spec_of(resource: ResourceConfig) -> TailscaleSpec:
    """Read a checked resource.

    Raises:
        TailscaleError: If the resource is invalid (the schema check reports why).
    """
    config = resource.config or {}
    version = config.get("version")
    sha = config.get("sha256")
    ssh = config.get("ssh")
    confirm = config.get(FLAG_CONFIRM, False)
    if version is None and ssh is None:
        raise TailscaleError(f"{TAILSCALE_TYPE} '{resource.name}': 'version' or 'ssh' is required")
    if version is not None and (not isinstance(version, str) or not _VERSION_RE.match(version)):
        raise TailscaleError(f"{TAILSCALE_TYPE} '{resource.name}': 'version' is not valid")
    if sha is not None and (not isinstance(sha, str) or not _SHA256_RE.match(sha)):
        raise TailscaleError(f"{TAILSCALE_TYPE} '{resource.name}': 'sha256' is not valid")
    if sha is not None and version is None:
        raise TailscaleError(f"{TAILSCALE_TYPE} '{resource.name}': 'sha256' requires 'version'")
    if (ssh is not None and not isinstance(ssh, bool)) or not isinstance(confirm, bool):
        raise TailscaleError(f"{TAILSCALE_TYPE} '{resource.name}': 'ssh' must be true or false")
    return TailscaleSpec(
        resource.name,
        version,
        sha.lower() if isinstance(sha, str) else None,
        ssh,
        confirm,
    )


def arch_asset(machine: str, endian: str) -> str:
    """Return the build asset for a router's ``uname -m`` (and byte order for MIPS).

    Raises:
        TailscaleError: If the architecture has no published build.
    """
    key = f"{machine}-{endian}" if machine.startswith("mips") else machine
    asset = ARCH_ASSETS.get(key)
    if asset is None:
        shown = machine + (f" ({endian or 'unknown'} endian)" if machine.startswith("mips") else "")
        raise TailscaleError(f"no Tailscale build is published for the architecture {shown}")
    return asset


PROBE_COMMAND = (
    "echo MACHINE=$(uname -m); "
    "echo ENDIAN=$(dd if=/bin/sh bs=1 skip=5 count=1 2>/dev/null | od -An -tu1 | tr -d ' '); "
    f"echo VERSION=$({BIN_DIR}/tailscale version 2>/dev/null | head -n 1); "
    f"echo FREE_KB=$(df -k {BIN_DIR} 2>/dev/null | tail -n 1 | awk '{{print $4}}'); "
    f"if test -x {BIN_DIR}/tailscaled && test -e {BIN_DIR}/tailscale; then echo LAYOUT=ok; fi"
)
"""Read-only: architecture, byte order (ELF header of the shell), client version, free flash
under the binary's directory and whether the two-binary layout exists."""


def parse_probe(stdout: str) -> Probe:
    """Interpret the probe's output.

    Raises:
        TailscaleError: If Tailscale is not installed in the expected layout or the
            architecture is missing.
    """
    values: dict[str, str] = {}
    for line in stdout.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    if values.get("LAYOUT") != "ok":
        raise TailscaleError(
            f"Tailscale is not installed on the router ({BIN_DIR}/tailscaled and "
            f"{BIN_DIR}/tailscale are expected)"
        )
    machine = values.get("MACHINE", "")
    if not machine:
        raise TailscaleError("the router did not report its architecture")
    endian = {"1": "little", "2": "big"}.get(values.get("ENDIAN", ""), "")
    match = _LEADING_VERSION_RE.match(values.get("VERSION", ""))
    free = values.get("FREE_KB", "")
    return Probe(
        machine=machine,
        endian=endian,
        version=match.group(1) if match else None,
        layout_ok=True,
        free_kb=int(free) if free.isdigit() else None,
    )


PREFS_COMMAND = f"{BIN_DIR}/tailscale debug prefs 2>/dev/null"
"""Read-only: the node's preferences as JSON; ``RunSSH`` is Tailscale SSH."""


def parse_run_ssh(stdout: str) -> bool:
    """Read ``RunSSH`` from the output of ``tailscale debug prefs``.

    Raises:
        TailscaleError: If the output is not JSON or ``RunSSH`` is missing or not a boolean.
    """
    try:
        prefs = json.loads(stdout)
    except ValueError:
        raise TailscaleError("the router's Tailscale preferences are not readable JSON") from None
    value = prefs.get("RunSSH") if isinstance(prefs, dict) else None
    if not isinstance(value, bool):
        raise TailscaleError("the router's Tailscale preferences do not report RunSSH")
    return value


def is_tailnet_address(address: str, resolve: Callable[[str], str | None] = resolve_ipv4) -> bool:
    """Return whether a management address is reached over the tailnet.

    True for a ``.ts.net`` name (case-insensitive, trailing dot ignored), an address in
    ``100.64.0.0/10`` (shared CGNAT space, so a false match is possible), an IPv6 literal in
    ``fd7a:115c:a1e0::/48``, a name resolving into ``100.64.0.0/10``, and a name that does not
    resolve (the safe default).
    """
    host = address.strip().rstrip(".").lower()
    if host.endswith(".ts.net"):
        return True
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if isinstance(literal, ipaddress.IPv6Address):
            return literal in _TAILNET_V6
        return literal in _TAILNET_V4
    resolved = resolve(host)
    if resolved is None:
        return True
    try:
        return ipaddress.IPv4Address(resolved) in _TAILNET_V4
    except ValueError:
        return True


def ssh_refusals(
    resources: list[ResourceConfig],
    address: str,
    resolve: Callable[[str], str | None] = resolve_ipv4,
) -> list[str]:
    """Return the refusals for turning Tailscale SSH off over the tailnet.

    Args:
        resources: Resources of any type; only ``glinet.tailscale`` is checked.
        address: The settings address of the device.
        resolve: Resolves a name to IPv4; replaced in tests.

    Returns:
        One message per resource with ``ssh: false`` and no ``confirm_management_change``
        whose device is managed over the tailnet.
    """
    refusals: list[str] = []
    for resource in resources:
        if resource.type != TAILSCALE_TYPE:
            continue
        spec = spec_of(resource)
        if spec.ssh is False and not spec.confirm and is_tailnet_address(address, resolve):
            refusals.append(
                f"{TAILSCALE_TYPE} '{spec.name}' turns Tailscale SSH off on a router managed "
                f"over the tailnet (address {address}); set {FLAG_CONFIRM}: true to allow it"
            )
    return refusals


def ssh_plan_line(name: str, current: bool, desired: bool) -> str:
    """Return the plan line for the Tailscale SSH setting."""
    word = {True: "on", False: "off"}
    if current == desired:
        return f"{TAILSCALE_TYPE} '{name}': ssh up to date ({word[desired]})"
    return f"{TAILSCALE_TYPE} '{name}': ssh {word[current]} → {word[desired]}"


def plan_line(name: str, current: str | None, spec: TailscaleSpec, sha256: str | None) -> str:
    """Return the one-line plan report for a ``glinet.tailscale`` resource."""
    if current == spec.version:
        return f"{TAILSCALE_TYPE} '{name}': up to date ({spec.version})"
    shown = current or "unknown"
    return f"{TAILSCALE_TYPE} '{name}': {shown} → {spec.version} (sha256 {sha256})"


_SCRIPT = r"""#!/bin/sh
# Installs a staged tailscaled build; runs detached on the router (InfraFoundry, #1742).
# Arguments: VERSION SHA256 SIZE. Writes ok or fail:<code> to $STAGE/status.
VERSION=$1
SHA=$2
SIZE=$3
STAGE=${IF_STAGE:-/tmp/infrafoundry-tailscale}
BIN_DIR=${IF_BIN_DIR:-/usr/sbin}
NEW=$STAGE/tailscaled
STATUS=$STAGE/status
BIN=$BIN_DIR/tailscaled
TS=$BIN_DIR/tailscale
PREV=$BIN.infrafoundry-prev
TSPREV=$TS.infrafoundry-prev
WAIT=${IF_VERIFY_WAIT:-30}
LINK=""

finish() {
    echo "$1" > "$STATUS.tmp" && mv -f "$STATUS.tmp" "$STATUS"
}

fail() {
    finish "fail:$1"
    exit "$1"
}

# The script itself reports that it runs: a launch that never starts leaves no
# status, which the host reports within its start grace period (#1742).
finish running

has_version() {
    case "$1" in
        "$VERSION"|"$VERSION"[!0-9.]*) return 0 ;;
    esac
    return 1
}

restart() {
    if [ -n "$IF_RESTART" ]; then
        $IF_RESTART
    elif [ -x /usr/bin/gl_tailscale ]; then
        /usr/bin/gl_tailscale restart
    elif [ -x /etc/init.d/tailscale ]; then
        /etc/init.d/tailscale restart
    else
        return 1
    fi
}

running() {
    if [ -n "$IF_RUNNING" ]; then
        $IF_RUNNING
    else
        pidof tailscaled > /dev/null 2>&1
    fi
}

relink() {
    ln -s "$1" "$TS.infrafoundry-tmp" && mv -f "$TS.infrafoundry-tmp" "$TS"
}

restore() {
    mv -f "$PREV" "$BIN" || return 1
    if [ -n "$LINK" ]; then
        relink "$LINK" || return 1
    elif [ -e "$TSPREV" ]; then
        mv -f "$TSPREV" "$TS" || return 1
    fi
    restart
    return 0
}

[ -f "$NEW" ] || fail 30
chmod 755 "$NEW"

if [ "$(wc -c < "$NEW" | tr -d ' ')" != "$SIZE" ]; then
    fail 31
fi
if command -v sha256sum > /dev/null 2>&1; then
    actual=$(sha256sum "$NEW" | cut -d ' ' -f 1)
    [ "$actual" = "$SHA" ] || fail 31
fi

reported=$("$NEW" --version 2> /dev/null | head -n 1)
has_version "$reported" || fail 33

free=$(df -k "$BIN_DIR" | tail -n 1 | awk '{print $4}')
need=$(( SIZE / 1024 + 1024 ))
[ "${free:-0}" -ge "$need" ] 2> /dev/null || fail 32

cp "$NEW" "$BIN.infrafoundry-new" || { rm -f "$BIN.infrafoundry-new"; fail 34; }
chmod 755 "$BIN.infrafoundry-new"
rm -f "$PREV" "$TSPREV"
if [ -L "$TS" ]; then
    LINK=$(readlink "$TS")
elif [ -e "$TS" ]; then
    ln "$TS" "$TSPREV" 2> /dev/null || cp -p "$TS" "$TSPREV" || fail 34
fi
if ! ln "$BIN" "$PREV" 2> /dev/null; then
    cp -p "$BIN" "$PREV" || { rm -f "$BIN.infrafoundry-new" "$PREV"; fail 34; }
fi
if ! mv -f "$BIN.infrafoundry-new" "$BIN"; then
    rm -f "$BIN.infrafoundry-new" "$PREV" "$TSPREV"
    fail 34
fi
relink "${LINK:-$BIN}" || { restore || fail 36; fail 35; }

restart
ok=1
waited=0
while [ "$waited" -le "$WAIT" ]; do
    shown=$("$TS" version 2> /dev/null | head -n 1)
    if has_version "$shown" && running; then
        ok=0
        break
    fi
    sleep 1
    waited=$(( waited + 1 ))
done

if [ "$ok" -ne 0 ]; then
    if restore; then
        fail 35
    fi
    fail 36
fi

rm -f "$PREV" "$TSPREV" "$NEW"
finish ok
exit 0
"""


def install_script() -> str:
    """Return the router-side install script (POSIX ``sh``, BusyBox-safe)."""
    return _SCRIPT


class TailscaleInstaller:
    """Reads, plans and installs the Tailscale version of one router."""

    _lock = threading.Lock()
    """Held across an install: ``apply_parallel`` may run several devices at once."""

    def __init__(
        self,
        ssh: SshTransport,
        releases: ReleaseLookup,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        poll_interval: float = 3.0,
        timeout: float = 300.0,
    ) -> None:
        """Initialize the installer.

        Args:
            ssh: SSH transport for the router.
            releases: Source of the published builds.
            sleep: Sleeps between polls; replaced in tests.
            clock: Monotonic clock; replaced in tests.
            poll_interval: Seconds between status polls.
            timeout: Seconds from launching the script until it must report.
        """
        self._ssh = ssh
        self._releases = releases
        self._sleep = sleep
        self._clock = clock
        self._poll = poll_interval
        self._timeout = timeout

    def probe(self) -> Probe:
        """Read the router's Tailscale layout, version, architecture and free flash.

        Raises:
            TailscaleError: If the probe fails or Tailscale is not installed.
        """
        result = self._ssh.run(PROBE_COMMAND)
        if result.returncode != 0:
            raise TailscaleError(
                f"ssh probe exited {result.returncode}: {result.stderr.strip()[:200]}"
            )
        return parse_probe(result.stdout)

    def read_ssh(self, name: str) -> bool:
        """Read whether Tailscale SSH is on.

        Raises:
            TailscaleError: If the preferences cannot be read.
        """
        result = self._ssh.run(PREFS_COMMAND)
        if result.returncode != 0:
            raise TailscaleError(
                f"{TAILSCALE_TYPE} '{name}': reading the Tailscale preferences exited "
                f"{result.returncode}: {result.stderr.strip()[:200]}"
            )
        return parse_run_ssh(result.stdout)

    def _asset(self, spec: TailscaleSpec, probe: Probe) -> ReleaseAsset:
        assert spec.version is not None  # callers check
        name = arch_asset(probe.machine, probe.endian)
        try:
            asset = self._releases.resolve(spec.version, name)
        except TailscaleReleaseError as exc:
            raise TailscaleError(f"{TAILSCALE_TYPE} '{spec.name}': {exc}") from None
        if spec.sha256 is not None and spec.sha256 != asset.sha256:
            raise TailscaleError(
                f"{TAILSCALE_TYPE} '{spec.name}': the declared sha256 differs from the "
                f"release's checksum for {name} (sha256 {asset.sha256})"
            )
        if probe.free_kb is not None and probe.free_kb < asset.size // 1024 + HEADROOM_KB:
            raise TailscaleError(
                f"{TAILSCALE_TYPE} '{spec.name}': the router has {probe.free_kb} KB of free "
                f"flash; {asset.size // 1024 + HEADROOM_KB} KB are needed"
            )
        return asset

    def plan(self, resource: ResourceConfig) -> PlanEntry:
        """Report the change one resource would make; reads only.

        GitHub is queried only when a change is pending.

        Raises:
            TailscaleError: On a probe failure, a missing release or asset, an unsupported
                architecture, too little flash or Tailscale missing on the router.
        """
        spec = spec_of(resource)
        probe = self.probe()
        lines: list[str] = []
        changes = 0
        if spec.version is not None:
            if probe.version == spec.version:
                lines.append(plan_line(spec.name, probe.version, spec, None))
            else:
                asset = self._asset(spec, probe)
                lines.append(plan_line(spec.name, probe.version, spec, asset.sha256))
                changes += 1
        if spec.ssh is not None:
            current = self.read_ssh(spec.name)
            lines.append(ssh_plan_line(spec.name, current, spec.ssh))
            changes += int(current != spec.ssh)
        return PlanEntry(lines[0], changes, tuple(lines[1:]))

    def install(self, resource: ResourceConfig, *, over_tailnet: bool = False) -> bool:
        """Bring the router to the declared version and Tailscale SSH setting.

        The version is installed first, then ``ssh`` is set (the preferences live in the
        node state, which the install does not touch).

        Args:
            resource: The ``glinet.tailscale`` resource.
            over_tailnet: The router is managed over the tailnet, so turning SSH off cuts
                this session; the change then runs detached and is not read back.

        Returns:
            True when anything was changed, False when the router already matched
            (no download, no write).

        Raises:
            TailscaleError: On any failure; the message says whether the previous binary
                was kept or restored.
        """
        spec = spec_of(resource)
        with self._lock:
            probe = self.probe()
            changed = False
            if spec.version is not None and probe.version != spec.version:
                asset = self._asset(spec, probe)
                try:
                    data = self._releases.download(asset, spec.sha256)
                except TailscaleReleaseError as exc:
                    raise TailscaleError(f"{TAILSCALE_TYPE} '{spec.name}': {exc}") from None
                self._stage(data, asset)
                self._wait(spec)
                changed = True
            if spec.ssh is not None and self._set_ssh(spec, spec.ssh, over_tailnet):
                changed = True
            return changed

    def _set_ssh(self, spec: TailscaleSpec, desired: bool, over_tailnet: bool) -> bool:
        """Set Tailscale SSH when it differs; return whether it was changed."""
        if self.read_ssh(spec.name) == desired:
            return False
        command = f"{BIN_DIR}/tailscale set --ssh={'true' if desired else 'false'}"
        if over_tailnet and not desired:
            # Turning SSH off cuts the session this runs over: launch it detached, as the
            # install is, and do not read it back.
            launch = (
                f"( trap '' HUP PIPE; exec {command} ) > /dev/null 2>&1 < /dev/null & echo started"
            )
            self._must(launch, f"{TAILSCALE_TYPE} '{spec.name}': could not turn ssh off")
            logger.warning(
                "%s '%s': Tailscale SSH was turned off over the tailnet and not read back; "
                "check the router over its LAN address",
                TAILSCALE_TYPE,
                spec.name,
            )
            return True
        result = self._ssh.run(command)
        if result.returncode != 0:
            raise TailscaleError(
                f"{TAILSCALE_TYPE} '{spec.name}': 'tailscale set --ssh' exited "
                f"{result.returncode}: {result.stderr.strip()[:200]}"
            )
        if self.read_ssh(spec.name) != desired:
            raise TailscaleError(
                f"{TAILSCALE_TYPE} '{spec.name}': 'tailscale set --ssh' had no effect; "
                "the router still reports the previous setting"
            )
        return True

    def _stage(self, data: bytes, asset: ReleaseAsset) -> None:
        stage = shlex.quote(STAGE_DIR)
        prepare = f"rm -rf {stage} && mkdir -p {stage}"
        self._must(prepare, "could not prepare the staging directory")
        self._must(f"cat > {stage}/tailscaled", "could not upload the build", data)
        self._must(
            f"cat > {stage}/install.sh",
            "could not upload the install script",
            install_script().encode(),
        )
        args = " ".join(shlex.quote(a) for a in (asset.version, asset.sha256, str(asset.size)))
        # No nohup: GL.iNet's busybox may lack it. The subshell ignores the SIGHUP
        # and SIGPIPE a closing SSH session sends, so a Tailscale restart that cuts
        # the session cannot stop the script.
        launch = (
            f"( trap '' HUP PIPE; exec sh {stage}/install.sh {args} ) "
            f"> {stage}/install.log 2>&1 < /dev/null & echo started"
        )
        self._must(launch, "could not start the install script")

    def _must(self, command: str, what: str, stdin: bytes | None = None) -> None:
        result = self._ssh.run(command, stdin, 300.0)
        if result.returncode != 0:
            raise TailscaleError(f"{what} (ssh exited {result.returncode})")

    def _wait(self, spec: TailscaleSpec) -> None:
        """Poll the status file over fresh connections until it reads ``ok`` or ``fail``."""
        started = self._clock()
        deadline = started + self._timeout
        stage = shlex.quote(STAGE_DIR)
        while True:
            result = self._ssh.run(f"cat {stage}/status")
            if result.returncode == 1 and self._clock() - started >= START_GRACE:
                # The status file is still missing: the script never started.
                log = self._ssh.run(f"tail -n 5 {stage}/install.log").stdout.strip()
                raise TailscaleError(
                    f"{TAILSCALE_TYPE} '{spec.name}': the install script did not start; "
                    f"the router's Tailscale was not changed (install.log: {log or 'empty'})"
                )
            if result.returncode == 0:
                status = result.stdout.strip()
                if status == "ok":
                    self._ssh.run(f"rm -rf {shlex.quote(STAGE_DIR)}")
                    return
                if status.startswith("fail:"):
                    raise TailscaleError(f"{TAILSCALE_TYPE} '{spec.name}': {_failure(status)}")
            if self._clock() >= deadline:
                raise TailscaleError(
                    f"{TAILSCALE_TYPE} '{spec.name}': timed out waiting for the install to "
                    "report; the router may still be installing, run a plan to check"
                )
            self._sleep(self._poll)


START_GRACE = 20.0
"""Seconds the install script has to write its first status before the launch counts as failed."""


def _failure(status: str) -> str:
    code = status.partition(":")[2]
    if code.isdigit() and int(code) in FAILURES:
        return FAILURES[int(code)]
    return f"the install script failed ({status})"


__all__ = [
    "ARCH_ASSETS",
    "FAILURES",
    "FLAG_CONFIRM",
    "PREFS_COMMAND",
    "PROBE_COMMAND",
    "TAILSCALE_ADDRESS_PREFIX",
    "TAILSCALE_TYPE",
    "PlanEntry",
    "Probe",
    "SshOutput",
    "SshTransport",
    "SubprocessSsh",
    "TailscaleError",
    "TailscaleInstaller",
    "TailscaleSpec",
    "arch_asset",
    "check_tailscale_resources",
    "install_script",
    "is_tailnet_address",
    "parse_probe",
    "parse_run_ssh",
    "plan_line",
    "spec_of",
    "ssh_plan_line",
    "ssh_refusals",
]
