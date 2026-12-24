"""Reconcile the ``subnet-id`` of active Kea DHCPv4 leases over SSH (#2105, ADR-0058).

Older OPNsense firmware numbers Kea subnets by position, so deleting or adding a subnet
shifts the IDs of the others and leaves leases pointing at the wrong subnet; the
reservation of a host on another subnet then stops matching. OPNsense 26.7.2 stores the
subnet IDs in the model (opnsense/core#10659, PR #10664), while 26.1.x and 26.7.0 to
26.7.1 still number by position. This module finds the leases whose ``subnet-id`` is not
the ID of the subnet holding their address in Kea's *running* config and corrects them.

The OPNsense API has no endpoint for lease commands, so they go to Kea's control socket
on the firewall over SSH, with the host key checked. Nothing here raises: every failure is
a warning, shown once per process per provider, and the run goes on.
"""

from __future__ import annotations

import json
import logging
import subprocess  # nosec B404  # only the TimeoutExpired exception type is used
import threading
import time
from pathlib import Path
from typing import Any

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.connect_address import connect_address_for

from ..components._kea_leases import LeaseSubnetFix, describe_fix, sanitize, subnet_id_fixes
from ..extensions.interface_assignments import build_ssh_target, installer
from ..firewalls import allows_env_override, firewall_settings
from ._credentials import resolve_ssh_settings

logger = logging.getLogger(__name__)

#: Kea's DHCPv4 control socket on the firewall.
SOCKET_PATH = "/var/run/kea/kea4-ctrl-socket"

#: Seconds the whole SSH call may take.
_TIMEOUT = 60.0

#: Ends the quoted heredoc that carries the remote program; ``_script`` lengthens it until
#: it appears nowhere in the program.
_DELIMITER = "INFRAFOUNDRY_KEA_EOF_2105"

#: Shared by both programs: send one command over a fresh connection to the control socket.
_COMMON = f"""\
import json
import socket

SOCKET_PATH = {SOCKET_PATH!r}


def send(command):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(30)
    sock.connect(SOCKET_PATH)
    try:
        sock.sendall(json.dumps(command).encode())
        data = b""
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
            try:
                answer = json.loads(data.decode())
            except ValueError:
                continue
            break
    finally:
        sock.close()
    if isinstance(answer, list):
        answer = answer[0] if answer else {{}}
    return answer
"""

#: Reads the running subnets and the leases; prints only ``{id, subnet}`` of each subnet,
#: so nothing secret in the config leaves the firewall.
_READ_PROGRAM = (
    _COMMON
    + """
config = send({"command": "config-get"})
leases = send({"command": "lease4-get-all"})
dhcp4 = (config.get("arguments") or {}).get("Dhcp4") or {}
subnets = list(dhcp4.get("subnet4") or [])
for network in dhcp4.get("shared-networks") or []:
    subnets.extend(network.get("subnet4") or [])
print(json.dumps({
    "config_result": config.get("result"),
    "leases_result": leases.get("result"),
    "subnets": [{"id": s.get("id"), "subnet": s.get("subnet")} for s in subnets],
    "leases": (leases.get("arguments") or {}).get("leases") or [],
}))
"""
)


def _write_program(commands: list[dict[str, Any]]) -> str:
    """Build the program that sends ``commands``, one per connection, and prints the results.

    The payload is a Python string literal of its own JSON (``repr`` of ``json.dumps``, ASCII
    only), so client-chosen text never reaches the source unescaped.
    """
    payload = repr(json.dumps(commands))
    return (
        _COMMON
        + f"""
COMMANDS = json.loads({payload})
results = []
for command in COMMANDS:
    try:
        answer = send(command)
        results.append({{"result": answer.get("result"), "text": answer.get("text")}})
    except Exception as exc:
        results.append({{"result": -1, "text": str(exc)}})
print(json.dumps(results))
"""
    )


def _script(program: str) -> str:
    """Wrap ``program`` in a ``sh`` script: the root shell is csh, so it arrives on stdin."""
    delimiter = _DELIMITER
    while delimiter in program:  # a client-chosen hostname could carry the delimiter text
        delimiter += "_X"
    return f"exec python3 - <<'{delimiter}'\n{program}{delimiter}\n"


_warned: set[str] = set()
_warned_lock = threading.Lock()


def reset_warning_state_for_tests() -> None:
    """Forget which skips were already warned about."""
    with _warned_lock:
        _warned.clear()


def _skip(provider_name: str, reason: str, warnings: list[str]) -> None:
    """Add ``reason`` to ``warnings`` the first time this process hits it for the provider."""
    key = f"{provider_name}|{reason}"
    with _warned_lock:
        if key in _warned:
            return
        _warned.add(key)
    warnings.append(f"dhcp lease subnet ids not checked: {reason}")


def _resolve_target(env_name: str, provider_name: str, config_dir: Path) -> Any | None:
    """Return the SSH target, or ``None`` when no host resolves."""
    from infrafoundry.secrets.environment import resolve_secret_settings

    env_config = ConfigManager(config_dir).load_environment(env_name)
    settings = resolve_secret_settings(env_config, firewall_settings(env_config, provider_name))
    ssh = resolve_ssh_settings(
        settings or {}, allow_env_override=allows_env_override(provider_name)
    )
    host = connect_address_for(provider_name) or ssh.host
    if not host:
        return None
    return build_ssh_target(host, user=ssh.user, port=ssh.port, key=ssh.key)


def _call(target: Any, program: str) -> tuple[Any, str | None]:
    """Run ``program`` remotely; return its parsed JSON output, or ``(None, reason)``."""
    try:
        done = installer.run_remote_script(target, _script(program), timeout=_TIMEOUT)
    except RuntimeError as exc:
        return None, sanitize(exc, 200, escape_markup=False)
    except subprocess.TimeoutExpired:
        return None, f"the ssh call timed out after {_TIMEOUT:.0f} s"
    except OSError as exc:
        return None, f"ssh could not run ({sanitize(exc, 200, escape_markup=False)})"
    if done.returncode != 0:
        detail = sanitize(done.stderr, 200, escape_markup=False)
        return None, f"ssh exited {done.returncode}: {detail}"
    try:
        return json.loads(done.stdout), None
    except ValueError:
        return None, "the output could not be parsed"


def reconcile(
    env_name: str,
    provider_name: str,
    config_dir: Path,
    *,
    fix: bool,
    now: float | None = None,
) -> dict[str, list[str]]:
    """List, and with ``fix`` correct, the leases whose subnet ID is wrong.

    Never raises. With ``fix=False`` it is read-only: one SSH call. With ``fix=True`` and
    mismatches found, a second call sends the Kea commands.

    Args:
        env_name: Active environment name.
        provider_name: ``opnsense`` or ``opnsense@<name>``.
        config_dir: The config repository root.
        fix: Send the correcting commands instead of only listing them.
        now: Current epoch seconds (tests); defaults to the clock.

    Returns:
        ``{"report": [...], "warnings": [...]}``, plain text for the runner to print.
    """
    report: list[str] = []
    warnings: list[str] = []
    try:
        target = _resolve_target(env_name, provider_name, config_dir)
    except Exception as exc:
        logger.warning("dhcp lease subnet check: no ssh settings: %s", exc)
        _skip(provider_name, "the ssh settings could not be resolved", warnings)
        return {"report": report, "warnings": warnings}
    if target is None:
        _skip(provider_name, "no ssh_host is configured", warnings)
        return {"report": report, "warnings": warnings}

    data, reason = _call(target, _READ_PROGRAM)
    if reason is not None:
        _skip(provider_name, reason, warnings)
        return {"report": report, "warnings": warnings}
    if (
        not isinstance(data, dict)
        or data.get("config_result") != 0
        or data.get("leases_result") not in (0, 3)
        or not isinstance(data.get("subnets"), list)
        or not isinstance(data.get("leases"), list)
    ):
        _skip(provider_name, "kea did not answer config-get and lease4-get-all", warnings)
        return {"report": report, "warnings": warnings}

    fixes = subnet_id_fixes(data["subnets"], data["leases"], time.time() if now is None else now)
    if not fix or not fixes:
        report.extend(describe_fix(item, done=False) for item in fixes)
        return {"report": report, "warnings": warnings}

    results, reason = _call(target, _write_program([item.command for item in fixes]))
    if reason is not None:
        _skip(provider_name, reason, warnings)
        return {"report": report, "warnings": warnings}
    if not isinstance(results, list) or len(results) != len(fixes):
        _skip(provider_name, "the kea answers could not be matched to the commands", warnings)
        return {"report": report, "warnings": warnings}
    for item, result in zip(fixes, results, strict=True):
        _record(item, result, report, warnings)
    return {"report": report, "warnings": warnings}


def _record(item: LeaseSubnetFix, result: Any, report: list[str], warnings: list[str]) -> None:
    """Add one command's outcome to the report or the warnings."""
    code = result.get("result") if isinstance(result, dict) else None
    if code == 0:
        report.append(describe_fix(item, done=True))
        return
    raw = result.get("text") if isinstance(result, dict) else ""
    text = sanitize(raw, 120, escape_markup=False)
    command = str(item.command.get("command"))
    address = sanitize(item.address, escape_markup=False)
    warnings.append(f"kea {command} for {address} returned {code}: {text}")
