"""Tests for the k3s-kubeconfig-fetch handlers (#1848). ssh is always a stub on PATH."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="bash handlers, POSIX file modes and a stub ssh on PATH"
)

BLUEPRINT = Path(__file__).resolve().parents[2] / "blueprints" / "k3s-cluster"
SCRIPTS = BLUEPRINT / "scripts"
PVE_HANDLER = SCRIPTS / "proxmox" / "k3s-kubeconfig-fetch.sh"
OCI_HANDLER = SCRIPTS / "oci" / "k3s-kubeconfig-fetch.sh"
LIB = SCRIPTS / "k3s-kubeconfig-lib.sh"

_FAKE_SSH = """#!/bin/sh
printf '%s\\n' "$*" >> "$RECORD_DIR/ssh_calls"
n=$(wc -l < "$RECORD_DIR/ssh_calls")
cat > "$RECORD_DIR/stdin.$n"
case "$*" in
*mktemp*) echo /tmp/staged-known-hosts; exit 0 ;;
*"rm -f"*) exit 0 ;;
esac
if [ -n "${FAKE_SSH_STDERR:-}" ]; then echo "$FAKE_SSH_STDERR" >&2; fi
if [ "${FAKE_SSH_RC:-0}" -ne 0 ]; then exit "$FAKE_SSH_RC"; fi
cat "$FAKE_KUBECONFIG"
"""

_GOOD = (
    "apiVersion: v1\nkind: Config\nclusters:\n- cluster:\n"
    "    server: https://127.0.0.1:6443\n    certificate-authority-data: SENTINELCA\n"
    "  name: default\nusers:\n- name: default\n  user:\n    token: SENTINELTOKEN\n"
)
_KNOWN = "k3s-server,192.0.2.80 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSentinelKey0"
_OCI_KNOWN = "ctl,ctl.example.net ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSentinelKey0"

_PVE_ENV = {
    "K3S_SERVER_IP": "192.0.2.80",
    "K3S_SERVER_NAME": "k3s-server",
    "K3S_JUMPHOST": "",
    "K3S_KNOWN_HOSTS": _KNOWN,
}
_OCI_ENV = {
    "K3S_CONTROL_NAME": "ctl",
    "K3S_TAILNET": "example.net",
    "K3S_KNOWN_HOSTS": _OCI_KNOWN,
}


def _run(
    handler: Path,
    tmp_path: Path,
    base: dict[str, str],
    extra: dict[str, str] | None = None,
    *,
    kubeconfig: str | None = None,
    content: str = _GOOD,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    """Run a handler with a stub ssh. Returns the result, the record dir and the dest path."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    record = tmp_path / "record"
    record.mkdir(exist_ok=True)
    stub = bin_dir / "ssh"
    stub.write_text(_FAKE_SSH)
    stub.chmod(0o755)
    served = tmp_path / "served.yaml"
    served.write_text(content)
    dest = tmp_path / "kube" / "cluster.yaml"
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "RECORD_DIR": str(record),
        "FAKE_KUBECONFIG": str(served),
        "INFRAFOUNDRY_BLUEPRINT_DIR": str(BLUEPRINT),
        "INFRAFOUNDRY_WARNINGS_FILE": str(tmp_path / "warnings.jsonl"),
        "K3S_KUBECONFIG": kubeconfig if kubeconfig is not None else str(dest),
        **base,
        **(extra or {}),
    }
    result = subprocess.run(
        ["bash", str(handler)], env=env, capture_output=True, text=True, check=False
    )
    return result, record, dest


def _calls(record: Path) -> list[str]:
    log = record / "ssh_calls"
    return log.read_text().splitlines() if log.exists() else []


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def _leftovers(dest: Path) -> list[str]:
    return [p.name for p in dest.parent.iterdir() if p.name.startswith(".k3s-kubeconfig")]


def _assert_no_secret_output(result: subprocess.CompletedProcess[str]) -> None:
    assert "SENTINELTOKEN" not in result.stdout + result.stderr
    assert "SENTINELCA" not in result.stdout + result.stderr


def test_script_modes() -> None:
    """Handlers are executable; the sourced library is not."""
    assert os.access(PVE_HANDLER, os.X_OK)
    assert os.access(OCI_HANDLER, os.X_OK)
    assert not os.access(LIB, os.X_OK)


# --- Proxmox ---


def test_pve_missing_file_is_fetched_over_one_pinned_ssh_call(tmp_path: Path) -> None:
    """A missing kubeconfig is read with one strict ssh call, rewritten and installed 0600."""
    result, record, dest = _run(PVE_HANDLER, tmp_path, _PVE_ENV)

    assert result.returncode == 0, result.stderr + result.stdout
    (call,) = _calls(record)
    assert "ansible@192.0.2.80" in call
    assert "sudo" in call
    assert "cat /etc/rancher/k3s/k3s.yaml" in call
    assert "StrictHostKeyChecking=yes" in call
    text = dest.read_text()
    assert "server: https://192.0.2.80:6443" in text
    assert "127.0.0.1" not in text
    assert _mode(dest) == 0o600
    assert _leftovers(dest) == []
    _assert_no_secret_output(result)


def test_pve_jumphost_stages_fetches_and_cleans_up(tmp_path: Path) -> None:
    """Through a jumphost: stage the pinned keys, fetch, remove the staged file."""
    result, record, dest = _run(
        PVE_HANDLER, tmp_path, {**_PVE_ENV, "K3S_JUMPHOST": "jump.example.com"}
    )

    assert result.returncode == 0, result.stderr + result.stdout
    stage, fetch, cleanup = _calls(record)
    assert "mktemp" in stage
    args = fetch.split()
    assert args[args.index("ssh") - 1] == "jump.example.com"  # the hop runs the inner ssh
    assert "UserKnownHostsFile=/tmp/staged-known-hosts" in fetch
    assert "rm -f '/tmp/staged-known-hosts'" in cleanup
    assert _mode(dest) == 0o600
    assert "192.0.2.80:6443" in dest.read_text()


def test_pve_present_file_without_refresh_makes_no_ssh_call(tmp_path: Path) -> None:
    """A present kubeconfig exits 0 before any ssh call, even through a jumphost."""
    dest = tmp_path / "kube" / "cluster.yaml"
    dest.parent.mkdir()
    dest.write_text("keep\n")
    result, record, _ = _run(
        PVE_HANDLER, tmp_path, {**_PVE_ENV, "K3S_JUMPHOST": "jump.example.com"}
    )

    assert result.returncode == 0
    assert _calls(record) == []
    assert dest.read_text() == "keep\n"


@pytest.mark.parametrize("flag", ["true", "True", "1", "yes"])
def test_pve_refresh_replaces_the_file_and_keeps_0600(tmp_path: Path, flag: str) -> None:
    """A true refresh replaces an existing file, which ends up 0600."""
    dest = tmp_path / "kube" / "cluster.yaml"
    dest.parent.mkdir()
    dest.write_text("old\n")
    dest.chmod(0o644)
    result, record, _ = _run(PVE_HANDLER, tmp_path, _PVE_ENV, {"K3S_KUBECONFIG_REFRESH": flag})

    assert result.returncode == 0, result.stderr
    assert len(_calls(record)) == 1
    assert "192.0.2.80:6443" in dest.read_text()
    assert _mode(dest) == 0o600


@pytest.mark.parametrize("flag", ["false", "", "0", "no"])
def test_pve_refresh_off_values_keep_the_file(tmp_path: Path, flag: str) -> None:
    """Anything but true/1/yes is no refresh."""
    dest = tmp_path / "kube" / "cluster.yaml"
    dest.parent.mkdir()
    dest.write_text("old\n")
    _, record, _ = _run(PVE_HANDLER, tmp_path, _PVE_ENV, {"K3S_KUBECONFIG_REFRESH": flag})

    assert _calls(record) == []
    assert dest.read_text() == "old\n"


def test_pve_unreachable_node_reports_and_leaves_nothing(tmp_path: Path) -> None:
    """ssh exit 255: clear error, JSONL warning, exit code kept, no dest or temp file."""
    result, _, dest = _run(
        PVE_HANDLER,
        tmp_path,
        _PVE_ENV,
        {"FAKE_SSH_RC": "255", "FAKE_SSH_STDERR": "ssh: connect to host 192.0.2.80: timed out"},
    )

    assert result.returncode == 255
    assert "cannot fetch the kubeconfig from k3s-server (192.0.2.80) (ssh exit 255)" in (
        result.stderr
    )
    assert "timed out" in result.stderr
    assert not dest.exists()
    assert _leftovers(dest) == []
    (line,) = (tmp_path / "warnings.jsonl").read_text().splitlines()
    assert json.loads(line)["source"] == "k3s-kubeconfig-fetch"


def test_pve_failed_refresh_leaves_the_old_file_untouched(tmp_path: Path) -> None:
    """A refresh against an unreachable node keeps the existing kubeconfig as it was."""
    dest = tmp_path / "kube" / "cluster.yaml"
    dest.parent.mkdir()
    dest.write_text("old\n")
    result, _, _ = _run(
        PVE_HANDLER, tmp_path, _PVE_ENV, {"K3S_KUBECONFIG_REFRESH": "true", "FAKE_SSH_RC": "255"}
    )

    assert result.returncode == 255
    assert dest.read_text() == "old\n"
    assert _leftovers(dest) == []


def test_pve_invalid_content_is_rejected_without_echo(tmp_path: Path) -> None:
    """Content that is not a kubeconfig fails, installs nothing and is not echoed."""
    result, _, dest = _run(PVE_HANDLER, tmp_path, _PVE_ENV, content="token: SENTINELTOKEN\n")

    assert result.returncode != 0
    assert "does not look like a kubeconfig" in result.stderr
    assert not dest.exists()
    assert _leftovers(dest) == []
    _assert_no_secret_output(result)


def test_pve_host_key_mismatch_gets_a_hint(tmp_path: Path) -> None:
    """A host key error adds the foundry secrets host-keys hint."""
    result, _, _ = _run(
        PVE_HANDLER,
        tmp_path,
        _PVE_ENV,
        {"FAKE_SSH_RC": "255", "FAKE_SSH_STDERR": "Host key verification failed."},
    )

    assert result.returncode == 255
    assert "foundry secrets host-keys" in result.stderr


def test_pve_empty_pinned_keys_warn_and_make_no_ssh_call(tmp_path: Path) -> None:
    """Without pinned host keys the handler warns and never calls ssh."""
    result, record, dest = _run(PVE_HANDLER, tmp_path, {**_PVE_ENV, "K3S_KNOWN_HOSTS": ""})

    assert result.returncode != 0
    assert "foundry secrets host-keys" in result.stderr
    assert _calls(record) == []
    assert not dest.exists()
    assert (tmp_path / "warnings.jsonl").exists()


@pytest.mark.parametrize(
    "extra",
    [{"K3S_SERVER_IP": "192.0.2.80; id"}, {"K3S_JUMPHOST": "jump.example.com $(id)"}],
)
def test_pve_rejects_injection(tmp_path: Path, extra: dict[str, str]) -> None:
    """Values spliced into ssh and sed are validated before any ssh call."""
    result, record, _ = _run(PVE_HANDLER, tmp_path, {**_PVE_ENV, **extra})

    assert result.returncode != 0
    assert "invalid" in result.stderr
    assert _calls(record) == []


def test_pve_tilde_path_expands_to_home(tmp_path: Path) -> None:
    """A leading ~ in K3S_KUBECONFIG is expanded to HOME."""
    result, _, _ = _run(PVE_HANDLER, tmp_path, _PVE_ENV, kubeconfig="~/.kube/c.yaml")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / ".kube" / "c.yaml").is_file()
    assert _mode(tmp_path / ".kube" / "c.yaml") == 0o600


def test_pve_relative_path_is_rejected(tmp_path: Path) -> None:
    """A relative K3S_KUBECONFIG is refused before any ssh call."""
    result, record, _ = _run(PVE_HANDLER, tmp_path, _PVE_ENV, kubeconfig="kube/c.yaml")

    assert result.returncode != 0
    assert "absolute path" in result.stderr
    assert _calls(record) == []


# --- OCI ---


def test_oci_missing_file_is_fetched_over_one_pinned_ssh_call(tmp_path: Path) -> None:
    """A missing kubeconfig is read as ansible over BatchMode ssh and installed 0600."""
    result, record, dest = _run(OCI_HANDLER, tmp_path, _OCI_ENV)

    assert result.returncode == 0, result.stderr + result.stdout
    (call,) = _calls(record)
    assert "ansible@ctl.example.net" in call
    assert "BatchMode=yes" in call
    assert "StrictHostKeyChecking=yes" in call
    assert "sudo cat /etc/rancher/k3s/k3s.yaml" in call
    text = dest.read_text()
    assert "server: https://ctl.example.net:6443" in text
    assert "127.0.0.1" not in text
    assert _mode(dest) == 0o600
    assert _leftovers(dest) == []
    _assert_no_secret_output(result)


def test_oci_present_file_without_refresh_makes_no_ssh_call(tmp_path: Path) -> None:
    """A present kubeconfig exits 0 before any ssh call."""
    dest = tmp_path / "kube" / "cluster.yaml"
    dest.parent.mkdir()
    dest.write_text("keep\n")
    result, record, _ = _run(OCI_HANDLER, tmp_path, _OCI_ENV)

    assert result.returncode == 0
    assert _calls(record) == []
    assert dest.read_text() == "keep\n"


def test_oci_refresh_replaces_the_file(tmp_path: Path) -> None:
    """A true refresh replaces an existing file with a 0600 one."""
    dest = tmp_path / "kube" / "cluster.yaml"
    dest.parent.mkdir()
    dest.write_text("old\n")
    result, record, _ = _run(OCI_HANDLER, tmp_path, _OCI_ENV, {"K3S_KUBECONFIG_REFRESH": "True"})

    assert result.returncode == 0, result.stderr
    assert len(_calls(record)) == 1
    kubeconfig = yaml.safe_load(dest.read_text())
    assert kubeconfig["clusters"][0]["cluster"]["server"] == "https://ctl.example.net:6443"
    assert _mode(dest) == 0o600


def test_oci_unreachable_node_reports_and_failed_refresh_keeps_the_file(tmp_path: Path) -> None:
    """Exit 255: error naming the node, warning, old file untouched, no temp files."""
    dest = tmp_path / "kube" / "cluster.yaml"
    dest.parent.mkdir()
    dest.write_text("old\n")
    result, _, _ = _run(
        OCI_HANDLER, tmp_path, _OCI_ENV, {"K3S_KUBECONFIG_REFRESH": "true", "FAKE_SSH_RC": "255"}
    )

    assert result.returncode == 255
    assert "cannot fetch the kubeconfig from ctl (ctl.example.net) (ssh exit 255)" in result.stderr
    assert dest.read_text() == "old\n"
    assert _leftovers(dest) == []
    (line,) = (tmp_path / "warnings.jsonl").read_text().splitlines()
    assert json.loads(line)["source"] == "k3s-kubeconfig-fetch"


def test_oci_unreachable_node_with_no_file_leaves_nothing(tmp_path: Path) -> None:
    """No kubeconfig is created when the fetch fails."""
    result, _, dest = _run(OCI_HANDLER, tmp_path, _OCI_ENV, {"FAKE_SSH_RC": "255"})

    assert result.returncode == 255
    assert not dest.exists()
    assert _leftovers(dest) == []


def test_oci_invalid_content_is_rejected_without_echo(tmp_path: Path) -> None:
    """Content without an https server is refused and not echoed."""
    result, _, dest = _run(OCI_HANDLER, tmp_path, _OCI_ENV, content="token: SENTINELTOKEN\n")

    assert result.returncode != 0
    assert "does not look like a kubeconfig" in result.stderr
    assert not dest.exists()
    _assert_no_secret_output(result)


def test_oci_host_key_mismatch_gets_a_hint(tmp_path: Path) -> None:
    """A host key error adds the foundry secrets host-keys hint."""
    result, _, _ = _run(
        OCI_HANDLER,
        tmp_path,
        _OCI_ENV,
        {"FAKE_SSH_RC": "255", "FAKE_SSH_STDERR": "Host key verification failed."},
    )

    assert "foundry secrets host-keys" in result.stderr


def test_oci_empty_pinned_keys_warn_and_make_no_ssh_call(tmp_path: Path) -> None:
    """Without pinned host keys the handler warns and never calls ssh."""
    result, record, dest = _run(OCI_HANDLER, tmp_path, {**_OCI_ENV, "K3S_KNOWN_HOSTS": ""})

    assert result.returncode != 0
    assert _calls(record) == []
    assert not dest.exists()
    assert (tmp_path / "warnings.jsonl").exists()


@pytest.mark.parametrize(
    "extra", [{"K3S_CONTROL_NAME": "ctl; id"}, {"K3S_TAILNET": "example.net $(id)"}]
)
def test_oci_rejects_injection(tmp_path: Path, extra: dict[str, str]) -> None:
    """Control name and tailnet are validated before any ssh call."""
    result, record, _ = _run(OCI_HANDLER, tmp_path, {**_OCI_ENV, **extra})

    assert result.returncode != 0
    assert "invalid" in result.stderr
    assert _calls(record) == []


def test_oci_tilde_path_expands_to_home(tmp_path: Path) -> None:
    """A leading ~ expands to HOME."""
    result, _, _ = _run(OCI_HANDLER, tmp_path, _OCI_ENV, kubeconfig="~/.kube/c.yaml")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / ".kube" / "c.yaml").is_file()


def test_oci_relative_path_is_rejected(tmp_path: Path) -> None:
    """A relative K3S_KUBECONFIG is refused before any ssh call."""
    result, record, _ = _run(OCI_HANDLER, tmp_path, _OCI_ENV, kubeconfig="rel.yaml")

    assert result.returncode != 0
    assert "absolute path" in result.stderr
    assert _calls(record) == []


# --- Blueprint wiring ---


def _providers() -> dict[str, dict[str, object]]:
    blueprint = yaml.safe_load((BLUEPRINT / "blueprint.yaml").read_text())
    return blueprint["providers"]  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("provider", "script", "env_keys"),
    [
        (
            "proxmox",
            "scripts/proxmox/k3s-kubeconfig-fetch.sh",
            {
                "K3S_SERVER_NAME",
                "K3S_SERVER_IP",
                "K3S_JUMPHOST",
                "K3S_KNOWN_HOSTS",
                "K3S_KUBECONFIG",
                "K3S_KUBECONFIG_REFRESH",
            },
        ),
        (
            "oci",
            "scripts/oci/k3s-kubeconfig-fetch.sh",
            {
                "K3S_CONTROL_NAME",
                "K3S_TAILNET",
                "K3S_KNOWN_HOSTS",
                "K3S_KUBECONFIG",
                "K3S_KUBECONFIG_REFRESH",
            },
        ),
    ],
)
def test_handler_is_wired_on_before_plan_and_before_apply(
    provider: str, script: str, env_keys: set[str]
) -> None:
    """Both events carry the same non-fatal fetch handler, and the files exist."""
    events = _providers()[provider]["events"]
    plan = [h for h in events["before_plan"] if h["name"] == "k3s-kubeconfig-fetch"]  # type: ignore[index]
    apply_ = [h for h in events["before_apply"] if h["name"] == "k3s-kubeconfig-fetch"]  # type: ignore[index]

    assert len(plan) == len(apply_) == 1
    assert plan == apply_
    handler = plan[0]
    assert handler["script"] == script
    assert (BLUEPRINT / script).is_file()
    assert handler["continue_on_error"] is True
    assert handler["timeout"] == 120
    assert set(handler["env"]) == env_keys


def test_kubeconfig_refresh_input_is_a_boolean_defaulting_to_false() -> None:
    """The top-level kubeconfig_refresh input is a boolean, false by default."""
    blueprint = yaml.safe_load((BLUEPRINT / "blueprint.yaml").read_text())
    (refresh,) = [i for i in blueprint["inputs"] if i["name"] == "kubeconfig_refresh"]

    assert refresh["type"] == "boolean"
    assert refresh["default"] is False
