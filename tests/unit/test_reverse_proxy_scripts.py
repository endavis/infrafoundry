"""Shell tests for the reverse-proxy scripts (#1689), with stubbed ssh and caddy tools."""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "blueprints" / "reverse-proxy" / "scripts"
CONFIG = SCRIPTS / "reverse-proxy-config.sh"
NODE = SCRIPTS / "reverse-proxy-node.sh"

KNOWN_HOSTS = "reverse-proxy,192.0.2.70 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGJ1bmRsZWRrZXk"
ROUTES = '[{"name": "nas", "backend": "https://192.0.2.20", "insecure": true}]'

_SSH_STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "$RECORD/ssh_calls"
case "$*" in
*IdentityAgent*)
    if [ -n "$FAKE_DENY_AUTOMATION" ] && [ ! -e "$RECORD/denied_once" ]; then
        : > "$RECORD/denied_once"
        echo "ansible@192.0.2.70: Permission denied (publickey)." >&2
        exit 255
    fi
    if [ -n "$FAKE_BOOTING" ] && [ ! -e "$RECORD/booting_once" ]; then
        : > "$RECORD/booting_once"
        echo "System is booting up. Unprivileged users are not permitted to log in yet." >&2
        echo "ansible@192.0.2.70: Permission denied (publickey)." >&2
        exit 255
    fi ;;
esac
case "$*" in
*"grep -qxF"*) if [ -n "$FAKE_LEGACY_FAIL" ]; then echo "Permission denied" >&2; exit 255; fi ;;
esac
case "$*" in
*mktemp*) cat > "$RECORD/staged"; echo /tmp/staged-hk; exit 0 ;;
*"bash -c"*) cat > "$RECORD/payload"; exit "${FAKE_NODE_RC:-0}" ;;
esac
exit 0
"""

# A private-agent stand-in: creates the socket path, records its pid and stays alive.
_SSH_AGENT_STUB = """#!/bin/sh
while [ $# -gt 0 ]; do
    case "$1" in -a) sock="$2"; shift ;; esac
    shift
done
: > "$sock"
echo "$$" > "$RECORD/agent_pid"
echo "$sock" > "$RECORD/agent_sock"
exec /bin/sleep 300
"""
_SSH_ADD_STUB = """#!/bin/sh
printf '%s\\n' "$*" > "$RECORD/ssh_add_args"
cat > "$RECORD/added_key"
exit "${FAKE_SSH_ADD_RC:-0}"
"""
_SLEEP_STUB = "#!/bin/sh\nexec /bin/sleep 0.02\n"


def _stubs(directory: Path, tools: dict[str, str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, body in tools.items():
        stub = directory / name
        stub.write_text(body)
        stub.chmod(0o755)


def _run_config(
    tmp_path: Path, env_extra: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], Path]:
    record = tmp_path / "record"
    record.mkdir()
    _stubs(
        tmp_path / "bin",
        {
            "ssh": _SSH_STUB,
            "ssh-agent": _SSH_AGENT_STUB,
            "ssh-add": _SSH_ADD_STUB,
            "sleep": _SLEEP_STUB,
        },
    )
    env = {
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "RECORD": str(record),
        "TMPDIR": str(tmp_path),
        "INFRAFOUNDRY_WARNINGS_FILE": str(tmp_path / "warnings"),
        "RP_VM_NAME": "reverse-proxy",
        "RP_IP": "192.0.2.70",
        "RP_JUMPHOST": "",
        "RP_SSH_USER": "ansible",
        "RP_KNOWN_HOSTS": KNOWN_HOSTS,
        "RP_DOMAIN": "example.com",
        "RP_CERT_DIR": "/etc/ssl/infrafoundry",
        "RP_ROUTES": ROUTES,
        "RP_ALLOWED": "[]",
        **env_extra,
    }
    result = subprocess.run(
        ["bash", str(CONFIG)], env=env, capture_output=True, text=True, check=False, timeout=60
    )
    return result, record


def _calls(record: Path) -> list[str]:
    path = record / "ssh_calls"
    return path.read_text().splitlines() if path.exists() else []


@pytest.mark.parametrize("script", sorted(SCRIPTS.glob("*.sh")), ids=lambda p: p.name)
def test_scripts_do_not_disable_host_key_checking(script: Path) -> None:
    text = script.read_text(encoding="utf-8")
    assert "StrictHostKeyChecking=no" not in text
    assert "accept-new" not in text
    assert "UserKnownHostsFile=/dev/null" not in text
    assert "ANSIBLE_HOST_KEY_CHECKING=False" not in text


def test_every_ssh_call_is_strict_and_pinned(tmp_path: Path) -> None:
    result, record = _run_config(tmp_path, {})

    assert result.returncode == 0, result.stderr
    calls = _calls(record)
    assert calls
    for call in calls:
        assert "StrictHostKeyChecking=yes" in call
    assert all("GlobalKnownHostsFile=/dev/null" in c for c in calls)


@pytest.mark.parametrize("known_hosts", ["", "not a known hosts line"])
def test_missing_or_malformed_known_hosts_exit_before_any_ssh(
    tmp_path: Path, known_hosts: str
) -> None:
    result, record = _run_config(tmp_path, {"RP_KNOWN_HOSTS": known_hosts})

    assert result.returncode != 0
    assert _calls(record) == []


@pytest.mark.parametrize(
    "override",
    [
        {"RP_IP": "1.2.3.4;id"},
        {"RP_JUMPHOST": "ansible@jump.example.com;id"},
        {"RP_SSH_USER": "a b"},
        {"RP_CERT_DIR": "/etc/ssl/x;id"},
    ],
)
def test_injected_values_are_rejected_before_any_ssh(
    tmp_path: Path, override: dict[str, str]
) -> None:
    result, record = _run_config(tmp_path, override)

    assert result.returncode != 0
    assert _calls(record) == []
    assert "invalid" in result.stderr


def test_jumphost_stages_the_known_hosts_and_cleans_up(tmp_path: Path) -> None:
    result, record = _run_config(tmp_path, {"RP_JUMPHOST": "ansible@jump.example.com"})

    assert result.returncode == 0, result.stderr
    assert (record / "staged").read_text().strip() == KNOWN_HOSTS
    calls = _calls(record)
    assert any("rm -f '/tmp/staged-hk'" in c for c in calls)
    assert all("ansible@jump.example.com" in c for c in calls)


def test_payload_holds_the_caddyfile_and_the_node_script(tmp_path: Path) -> None:
    result, record = _run_config(tmp_path, {})

    assert result.returncode == 0, result.stderr
    payload = (record / "payload").read_text()
    match = re.search(r"^RP_CADDYFILE_B64=(\S+)$", payload, re.MULTILINE)
    assert match is not None
    assert "https://nas.example.com {" in base64.b64decode(match.group(1)).decode()
    assert "RP_CERT_DIR=/etc/ssl/infrafoundry" in payload
    assert NODE.read_text() in payload


def test_no_routes_send_an_empty_caddyfile(tmp_path: Path) -> None:
    result, record = _run_config(tmp_path, {"RP_ROUTES": "[]"})

    assert result.returncode == 0, result.stderr
    assert "RP_CADDYFILE_B64=\n" in (record / "payload").read_text()


def test_invalid_routes_warn_and_fail_before_ssh(tmp_path: Path) -> None:
    result, record = _run_config(tmp_path, {"RP_ROUTES": '[{"name": "a", "backend": "ftp://x"}]'})

    assert result.returncode == 1
    assert _calls(record) == []
    assert (tmp_path / "warnings").exists()


def test_node_exit_three_warns_about_certs_issue(tmp_path: Path) -> None:
    result, _record = _run_config(tmp_path, {"FAKE_NODE_RC": "3"})

    assert result.returncode == 3
    assert "foundry certs issue" in (tmp_path / "warnings").read_text()


def test_other_node_failure_warns_and_propagates(tmp_path: Path) -> None:
    result, _record = _run_config(tmp_path, {"FAKE_NODE_RC": "7"})

    assert result.returncode == 7
    assert "exit 7" in (tmp_path / "warnings").read_text()


@pytest.mark.parametrize("script", [CONFIG, NODE])
def test_scripts_are_executable_in_the_tree(script: Path) -> None:
    out = subprocess.run(
        ["git", "ls-files", "-s", str(script)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.startswith("100755"), out


# --- node script, run locally against stub tools -------------------------------------


_CADDY = """#!/bin/sh
echo "caddy $*" >> "$RECORD/node_calls"
if [ -n "$FAKE_VALIDATE_FAIL" ]; then exit 1; fi
"""
_SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "$RECORD/node_calls"
case "$1" in is-active) exit "${FAKE_INACTIVE:-0}" ;; esac
"""
_INSTALL = """#!/bin/sh
# install [-d] [-o u] [-g g] [-m m] SRC DEST | -d DIR : copy, ignoring ownership.
dir=""
while [ "${1#-}" != "$1" ]; do
    case "$1" in
    -d) dir=1; shift ;;
    -o|-g|-m) shift 2 ;;
    *) shift ;;
    esac
done
if [ -n "$dir" ]; then mkdir -p "$1"; echo "install -d $1" >> "$RECORD/node_calls"; exit 0; fi
cp "$1" "$2"
echo "install $2" >> "$RECORD/node_calls"
"""


def _run_node(
    tmp_path: Path, caddyfile: str, live: str | None, certs: bool = True, **extra: str
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    record = tmp_path / "record"
    record.mkdir()
    _stubs(
        tmp_path / "bin",
        {"caddy": _CADDY, "systemctl": _SYSTEMCTL, "install": _INSTALL},
    )
    cert_dir = tmp_path / "certs"
    cert_dir.mkdir()
    if certs:
        (cert_dir / "proxy.fullchain.pem").write_text("cert")
        (cert_dir / "proxy.key").write_text("key")
    live_path = tmp_path / "Caddyfile"
    if live is not None:
        live_path.write_text(live)
    env = {
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
        "RECORD": str(record),
        "RP_CADDYFILE_B64": base64.b64encode(caddyfile.encode()).decode(),
        "RP_CERT_DIR": str(cert_dir),
        "RP_CADDYFILE_PATH": str(live_path),
        **extra,
    }
    result = subprocess.run(
        ["bash", str(NODE)], env=env, capture_output=True, text=True, check=False, timeout=60
    )
    return result, record, live_path


def _node_calls(record: Path) -> list[str]:
    path = record / "node_calls"
    return path.read_text().splitlines() if path.exists() else []


def test_node_unchanged_caddyfile_does_not_reload(tmp_path: Path) -> None:
    result, record, _live = _run_node(tmp_path, "site\n", live="site\n")

    assert result.returncode == 0, result.stderr
    assert "unchanged" in result.stdout
    assert not any(c.startswith("systemctl reload") for c in _node_calls(record))


def test_node_changed_caddyfile_validates_installs_then_reloads(tmp_path: Path) -> None:
    result, record, live = _run_node(tmp_path, "new\n", live="old\n")

    assert result.returncode == 0, result.stderr
    assert live.read_text() == "new\n"
    calls = _node_calls(record)
    validate = next(i for i, c in enumerate(calls) if c.startswith("caddy validate"))
    installed = next(i for i, c in enumerate(calls) if c.startswith("install ") and "new" in c)
    reload = next(i for i, c in enumerate(calls) if c == "systemctl reload caddy")
    assert validate < installed < reload


def test_node_failed_validate_leaves_the_live_file_alone(tmp_path: Path) -> None:
    result, record, live = _run_node(tmp_path, "bad\n", live="old\n", FAKE_VALIDATE_FAIL="1")

    assert result.returncode != 0
    assert live.read_text() == "old\n"
    assert not any("reload" in c or "restart" in c for c in _node_calls(record))


def test_node_missing_certificate_files_exit_three(tmp_path: Path) -> None:
    result, _record, live = _run_node(tmp_path, "new\n", live="old\n", certs=False)

    assert result.returncode == 3
    assert "foundry certs issue" in result.stderr
    assert live.read_text() == "old\n"


def test_node_inactive_caddy_is_restarted(tmp_path: Path) -> None:
    _result, record, _live = _run_node(tmp_path, "new\n", live=None, FAKE_INACTIVE="1")

    assert "systemctl restart caddy" in _node_calls(record)


def test_node_rejects_a_malformed_payload(tmp_path: Path) -> None:
    result, _record, _live = _run_node(tmp_path, "x\n", live=None, RP_CADDYFILE_B64="a;b")

    assert result.returncode == 1
    assert "malformed" in result.stderr


# --- trusted CA files (#1698) ---------------------------------------------------------

_CA_PEM = "-----BEGIN CERTIFICATE-----\nMIIBexample\n-----END CERTIFICATE-----\n"
_CA_B64 = base64.b64encode(_CA_PEM.encode()).decode()
_CA_NEW_B64 = base64.b64encode(
    b"-----BEGIN CERTIFICATE-----\nNEW\n-----END CERTIFICATE-----\n"
).decode()


def test_payload_carries_the_trusted_cas(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "pve-root-ca.pem").write_text(_CA_PEM)
    routes = '[{"name": "pve", "backend": "https://192.0.2.20", "trusted_ca": "pve-root-ca.pem"}]'
    result, record = _run_config(
        tmp_path, {"RP_ROUTES": routes, "INFRAFOUNDRY_PACKAGE_DIR": str(package)}
    )

    assert result.returncode == 0, result.stderr
    assert f"RP_CAS=pve:{_CA_B64}\n" in (record / "payload").read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="runs the POSIX shell handler")
def test_payload_cas_is_sorted_name_base64_pairs(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "ca.pem").write_text(_CA_PEM)
    routes = (
        '[{"name": "zz", "backend": "https://192.0.2.21", "trusted_ca": "ca.pem"},'
        ' {"name": "mm", "backend": "http://192.0.2.22"},'
        ' {"name": "aa-1", "backend": "https://192.0.2.20", "trusted_ca": "ca.pem"}]'
    )
    result, record = _run_config(
        tmp_path, {"RP_ROUTES": routes, "INFRAFOUNDRY_PACKAGE_DIR": str(package)}
    )

    assert result.returncode == 0, result.stderr
    assert f"RP_CAS=aa-1:{_CA_B64},zz:{_CA_B64}\n" in (record / "payload").read_text()
    assert _CA_B64 not in result.stdout + result.stderr


def test_payload_cas_is_empty_without_trusted_cas(tmp_path: Path) -> None:
    result, record = _run_config(tmp_path, {})

    assert result.returncode == 0, result.stderr
    assert "RP_CAS=\n" in (record / "payload").read_text()


def test_missing_trusted_ca_warns_and_fails_before_ssh(tmp_path: Path) -> None:
    routes = '[{"name": "pve", "backend": "https://192.0.2.20", "trusted_ca": "gone.pem"}]'
    result, record = _run_config(
        tmp_path, {"RP_ROUTES": routes, "INFRAFOUNDRY_PACKAGE_DIR": str(tmp_path)}
    )

    assert result.returncode == 1
    assert _calls(record) == []
    assert (tmp_path / "warnings").exists()


def _ca_file(tmp_path: Path, name: str) -> Path:
    return tmp_path / "certs" / f"backend-ca-{name}.pem"


def _rerun_node(
    tmp_path: Path, caddyfile: str, cas: str, live: Path, **extra: str
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the node script again over the state a first _run_node left behind."""
    record = tmp_path / f"record-{len(list(tmp_path.glob('record*')))}"
    record.mkdir()
    env = {
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
        "RECORD": str(record),
        "RP_CADDYFILE_B64": base64.b64encode(caddyfile.encode()).decode(),
        "RP_CERT_DIR": str(tmp_path / "certs"),
        "RP_CADDYFILE_PATH": str(live),
        "RP_CAS": cas,
        **extra,
    }
    result = subprocess.run(
        ["bash", str(NODE)], env=env, capture_output=True, text=True, check=False, timeout=60
    )
    return result, record


def test_node_installs_the_ca_before_validate_and_reloads(tmp_path: Path) -> None:
    result, record, _live = _run_node(tmp_path, "same\n", live="same\n", RP_CAS=f"pve:{_CA_B64}")

    assert result.returncode == 0, result.stderr
    assert _ca_file(tmp_path, "pve").read_text() == _CA_PEM
    calls = _node_calls(record)
    installed = next(i for i, c in enumerate(calls) if c.endswith("backend-ca-pve.pem"))
    validate = next(i for i, c in enumerate(calls) if c.startswith("caddy validate"))
    assert installed < validate
    assert "systemctl reload caddy" in calls
    assert not list((tmp_path / "certs").glob("*.bak"))


def test_node_ca_change_alone_reloads(tmp_path: Path) -> None:
    first, _record, live = _run_node(tmp_path, "same\n", live="same\n", RP_CAS=f"pve:{_CA_B64}")
    assert first.returncode == 0, first.stderr

    result, record = _rerun_node(tmp_path, "same\n", f"pve:{_CA_NEW_B64}", live)

    assert result.returncode == 0, result.stderr
    assert "NEW" in _ca_file(tmp_path, "pve").read_text()
    assert "systemctl reload caddy" in _node_calls(record)


def test_node_nothing_changed_does_nothing(tmp_path: Path) -> None:
    first, _record, live = _run_node(tmp_path, "same\n", live="same\n", RP_CAS=f"pve:{_CA_B64}")
    assert first.returncode == 0, first.stderr

    result, record = _rerun_node(tmp_path, "same\n", f"pve:{_CA_B64}", live)

    assert result.returncode == 0, result.stderr
    assert "unchanged" in result.stdout
    assert not any("reload" in c or "validate" in c for c in _node_calls(record))


def test_node_failed_validate_restores_the_previous_ca(tmp_path: Path) -> None:
    first, _record, live = _run_node(tmp_path, "same\n", live="same\n", RP_CAS=f"pve:{_CA_B64}")
    assert first.returncode == 0, first.stderr

    result, record = _rerun_node(
        tmp_path,
        "same\n",
        f"new:{_CA_NEW_B64},pve:{_CA_NEW_B64}",
        live,
        FAKE_VALIDATE_FAIL="1",
    )

    assert result.returncode != 0
    assert _ca_file(tmp_path, "pve").read_text() == _CA_PEM
    assert not _ca_file(tmp_path, "new").exists()
    assert not list((tmp_path / "certs").glob("*.bak"))
    assert not any("reload" in c or "restart" in c for c in _node_calls(record))


def test_node_removes_the_ca_of_a_removed_route(tmp_path: Path) -> None:
    first, _record, live = _run_node(tmp_path, "one\n", live="old\n", RP_CAS=f"pve:{_CA_B64}")
    assert first.returncode == 0, first.stderr
    assert _ca_file(tmp_path, "pve").exists()

    result, _record2 = _rerun_node(tmp_path, "two\n", "", live)

    assert result.returncode == 0, result.stderr
    assert not _ca_file(tmp_path, "pve").exists()
    assert (tmp_path / "certs" / "proxy.key").exists()


@pytest.mark.parametrize("cas", ["pve", "PVE:abc", "pve:a;b", "pve:abc,", "pve:abc,,x:y"])
def test_node_rejects_a_malformed_ca_payload(tmp_path: Path, cas: str) -> None:
    result, _record, _live = _run_node(tmp_path, "x\n", live=None, RP_CAS=cas)

    assert result.returncode == 1
    assert "malformed CA payload" in result.stderr


# --- automation key (#1833) -----------------------------------------------------------

# A made-up PEM-shaped string, not a real key. The header is assembled so the literal never
# appears in the source (the pre-commit private-key detector matches it).
_PEM_LABEL = "OPENSSH " + "PRIVATE KEY"
_FAKE_KEY = (
    f"-----BEGIN {_PEM_LABEL}-----\n"
    "ZHVtbXlkdW1teWR1bW15ZHVtbXlkdW1teWR1bW15ZHVtbXk\n"
    f"-----END {_PEM_LABEL}-----"
)
_KEY_BODY = "ZHVtbXlkdW1teWR1bW15ZHVtbXlkdW1teWR1bW15ZHVtbXk"
_PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGR1bW15ZHVtbXk auto@example.com"
_JUMP = "ansible@jump.example.com"

posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="runs the POSIX shell scripts with ssh stubs"
)


def _auto(
    tmp_path: Path, extra: dict[str, str] | None = None, public: bool = False
) -> tuple[subprocess.CompletedProcess[str], Path]:
    env = {"RP_AUTOMATION_KEY": _FAKE_KEY, **(extra or {})}
    if public:
        env["RP_AUTOMATION_PUBLIC_KEY"] = _PUB
    return _run_config(tmp_path, env)


def _assert_agent_gone(record: Path) -> None:
    sock = Path((record / "agent_sock").read_text().strip())
    assert not sock.exists()
    assert not sock.parent.exists()
    pid = int((record / "agent_pid").read_text().strip())
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.02)
    pytest.fail("the private ssh-agent is still running")


@posix_only
def test_automation_with_jumphost_is_strict_pinned_and_stages_nothing(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"RP_JUMPHOST": _JUMP})

    assert result.returncode == 0, result.stderr
    assert "Auth: automation key" in result.stdout
    calls = _calls(record)
    assert calls
    for call in calls:
        assert "StrictHostKeyChecking=yes" in call
        assert "GlobalKnownHostsFile=/dev/null" in call
        assert "UserKnownHostsFile=" in call
        assert "IdentityAgent=" in call
        proxy = (
            f"ProxyCommand=ssh -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -W %h:%p {_JUMP}"
        )
        assert proxy in call
    assert not any("mktemp" in c for c in calls)
    assert not (record / "staged").exists()
    assert (record / "payload").exists()


@posix_only
def test_automation_key_reaches_only_ssh_add_stdin(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"RP_JUMPHOST": _JUMP})

    assert result.returncode == 0, result.stderr
    assert (record / "added_key").read_text() == _FAKE_KEY + "\n"
    assert "-t 3600" in (record / "ssh_add_args").read_text()
    assert _KEY_BODY not in (record / "ssh_add_args").read_text()
    assert _KEY_BODY not in "\n".join(_calls(record))
    assert _KEY_BODY not in (record / "payload").read_text()
    assert _KEY_BODY not in result.stdout + result.stderr
    for path in tmp_path.rglob("*"):
        if path.is_file() and path.name != "added_key":
            assert _KEY_BODY not in path.read_text(errors="ignore"), path


@posix_only
def test_automation_key_is_not_inherited_by_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dump = '#!/bin/sh\nenv >> "$RECORD/ssh_env"\ncat >/dev/null\nexit 0\n'
    monkeypatch.setattr(sys.modules[__name__], "_SSH_STUB", env_dump)
    result, record = _auto(tmp_path)

    assert result.returncode == 0, result.stderr
    dumped = (record / "ssh_env").read_text()
    assert "PATH=" in dumped
    assert "RP_AUTOMATION_KEY" not in dumped
    assert _KEY_BODY not in dumped


@posix_only
def test_automation_without_jumphost_has_no_proxy_command(tmp_path: Path) -> None:
    result, record = _auto(tmp_path)

    assert result.returncode == 0, result.stderr
    calls = _calls(record)
    assert calls
    assert all("IdentityAgent=" in c for c in calls)
    assert not any("ProxyCommand" in c for c in calls)


@posix_only
def test_automation_agent_and_directory_are_removed_after_success(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"RP_JUMPHOST": _JUMP})

    assert result.returncode == 0, result.stderr
    _assert_agent_gone(record)


@posix_only
def test_automation_cleanup_after_a_node_failure(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"FAKE_NODE_RC": "1"})

    assert result.returncode != 0
    _assert_agent_gone(record)


@posix_only
def test_automation_cleanup_when_ssh_add_fails(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"FAKE_SSH_ADD_RC": "1"})

    assert result.returncode != 0
    assert _calls(record) == []
    assert "could not load" in result.stderr
    assert _KEY_BODY not in result.stdout + result.stderr
    _assert_agent_gone(record)


@posix_only
def test_self_install_runs_once_then_retries_with_the_key(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"FAKE_DENY_AUTOMATION": "1"}, public=True)

    assert result.returncode == 0, result.stderr
    calls = _calls(record)
    legacy = [c for c in calls if "grep -qxF" in c]
    assert len(legacy) == 1
    assert _PUB in legacy[0]
    assert "IdentityAgent" not in legacy[0]
    assert "chmod 600" in legacy[0]
    assert sum("IdentityAgent" in c for c in calls) >= 3  # refused, retried ready, then work
    assert (record / "payload").exists()
    assert _KEY_BODY not in "\n".join(calls)


@posix_only
def test_booting_vm_is_waited_on_not_given_the_key_install(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"FAKE_BOOTING": "1"}, public=True)

    assert result.returncode == 0, result.stderr
    assert "Waiting for SSH" in result.stdout
    assert "automation key is refused" not in result.stdout
    assert not any("grep -qxF" in c for c in _calls(record))
    assert (record / "payload").exists()


@posix_only
def test_self_install_failure_names_both_paths(tmp_path: Path) -> None:
    extra = {"FAKE_DENY_AUTOMATION": "1", "FAKE_LEGACY_FAIL": "1"}
    result, record = _auto(tmp_path, extra, public=True)

    assert result.returncode != 0
    assert len([c for c in _calls(record) if "grep -qxF" in c]) == 1
    assert "automation key is refused" in result.stderr
    assert "ssh agent" in result.stderr
    _assert_agent_gone(record)


@posix_only
def test_no_self_install_without_a_public_key(tmp_path: Path) -> None:
    result, record = _auto(tmp_path, {"FAKE_DENY_AUTOMATION": "1"})

    assert result.returncode == 0, result.stderr
    assert not any("grep -qxF" in c for c in _calls(record))


@posix_only
@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"RP_AUTOMATION_KEY": "secret://bitwarden/x/y"}, "unresolved"),
        ({"RP_AUTOMATION_PUBLIC_KEY": "secret://bitwarden/x/public_key"}, "unresolved"),
        ({"RP_AUTOMATION_KEY": "not a key"}, "not a private key"),
        ({"RP_AUTOMATION_PUBLIC_KEY": "ssh-ed25519 AAAA;id"}, "invalid RP_AUTOMATION_PUBLIC_KEY"),
        ({"RP_AUTOMATION_PUBLIC_KEY": "ssh-ed25519 AAAA 'x"}, "invalid RP_AUTOMATION_PUBLIC_KEY"),
    ],
)
def test_bad_automation_values_are_rejected_before_any_ssh(
    tmp_path: Path, override: dict[str, str], message: str
) -> None:
    extra = {"RP_AUTOMATION_KEY": _FAKE_KEY, **override}
    result, record = _run_config(tmp_path, extra)

    assert result.returncode != 0
    assert _calls(record) == []
    assert not (record / "ssh_add_args").exists()
    assert message in result.stderr
    assert _KEY_BODY not in result.stdout + result.stderr


@posix_only
def test_agent_mode_prints_its_auth_and_starts_no_agent(tmp_path: Path) -> None:
    result, record = _run_config(tmp_path, {})

    assert result.returncode == 0, result.stderr
    assert "Auth: ssh agent" in result.stdout
    assert not (record / "agent_pid").exists()
    assert not any("IdentityAgent" in c for c in _calls(record))


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck is not installed")
@pytest.mark.parametrize("script", sorted(SCRIPTS.glob("*.sh")), ids=lambda p: p.name)
def test_scripts_are_shellcheck_clean(script: Path) -> None:
    result = subprocess.run(
        ["shellcheck", "--severity=warning", str(script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout
