"""Tests for the Proxmox k3s-cluster pod DNS step (#1994).

Covers the ``k3s_pod_dns_search`` input, the ``k3s-dns`` after_apply handler wiring, the
``k3s-dns.sh`` handler (run against a stub ``ssh``) and the node-side ``k3s-dns-node.sh``
(run against a stub ``systemctl`` and temporary paths). Addresses use RFC 5737 ranges and
``example.com``.
"""

import os
import subprocess
import sys
from pathlib import Path

import jinja2
import pytest
import yaml

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.filters import create_jinja2_env
from infrafoundry.core.config.package_loader import PackageLoader

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_ENVS = REPO_ROOT / "example-config" / "envs"
PACKAGE_DIR = EXAMPLE_ENVS / "dev" / "proxmox" / "k3s-cluster"
BLUEPRINT = REPO_ROOT / "blueprints" / "k3s-cluster"
PVE_DIR = BLUEPRINT / "scripts" / "proxmox"
HANDLER = PVE_DIR / "k3s-dns.sh"
NODE = PVE_DIR / "k3s-dns-node.sh"

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="runs POSIX bash scripts")

_FAKE_SSH = """#!/bin/sh
printf '%s\\n' "$*" >> "$RECORD_DIR/ssh_calls"
n=$(wc -l < "$RECORD_DIR/ssh_calls")
cat > "$RECORD_DIR/stdin.$n"
case "$*" in *mktemp*) echo /tmp/staged-known-hosts ;; esac
case "$*" in *"bash -s k3s"*) [ -n "$FAKE_SSH_STDOUT" ] && echo "$FAKE_SSH_STDOUT" ;; esac
exit "${FAKE_SSH_RC:-0}"
"""

_FAKE_SYSTEMCTL = """#!/bin/sh
printf '%s\\n' "$*" >> "$RECORD_DIR/systemctl_calls"
"""

_KNOWN_HOSTS = "k3s-server,192.0.2.80 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSentinelKey0"
_ENV = {
    "K3S_SERVER_IP": "192.0.2.80",
    "K3S_SERVER_NAME": "k3s-server",
    "K3S_JUMPHOST": "",
    "K3S_KNOWN_HOSTS": _KNOWN_HOSTS,
    "K3S_AGENT_NAMES": "k3s-agent-1,k3s-agent-2",
    "K3S_AGENT_IPS": "192.0.2.81,192.0.2.82",
    "K3S_POD_DNS_SEARCH": "none",
    "K3S_DNS_POLL_SECONDS": "0",
}


@pytest.fixture
def loader() -> PackageLoader:
    """PackageLoader pointed at the real example-config envs/ directory."""
    return PackageLoader(EXAMPLE_ENVS, blueprint_resolver=BlueprintResolver(EXAMPLE_ENVS))


def _stub_env(tmp_path: Path, extra: dict[str, str]) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    record = tmp_path / "record"
    record.mkdir(exist_ok=True)
    for name, body in (("ssh", _FAKE_SSH), ("systemctl", _FAKE_SYSTEMCTL)):
        stub = bin_dir / name
        stub.write_text(body)
        stub.chmod(0o755)
    return {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "RECORD_DIR": str(record),
        "INFRAFOUNDRY_BLUEPRINT_DIR": str(BLUEPRINT),
        "INFRAFOUNDRY_WARNINGS_FILE": str(tmp_path / "warnings.jsonl"),
        **extra,
    }


def _run_handler(
    tmp_path: Path, extra: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], Path]:
    env = _stub_env(tmp_path, extra)
    result = subprocess.run(
        ["bash", str(HANDLER)], env=env, capture_output=True, text=True, check=False
    )
    return result, Path(env["RECORD_DIR"])


def _calls(record: Path) -> list[str]:
    path = record / "ssh_calls"
    return path.read_text().splitlines() if path.exists() else []


# --- Blueprint wiring ---


def test_pod_dns_search_input_defaults_to_default(loader: PackageLoader) -> None:
    """The top-level input exists and the example package resolves to its default."""
    blueprint = yaml.safe_load((BLUEPRINT / "blueprint.yaml").read_text())
    inputs = {i["name"]: i for i in blueprint["inputs"]}
    assert inputs["k3s_pod_dns_search"]["default"] == "default"

    _r, _events, variables = loader.load_package(PACKAGE_DIR, provider="proxmox", env_name="dev")
    assert variables["k3s_pod_dns_search"] == "default"


def test_proxmox_after_apply_wires_the_dns_handler(loader: PackageLoader) -> None:
    """k3s-dns follows k3s-kubeconfig-mode with the script, timeout and continue_on_error."""
    _r, events, _v = loader.load_package(PACKAGE_DIR, provider="proxmox", env_name="dev")

    assert [h["name"] for h in events["after_apply"]] == ["k3s-kubeconfig-mode", "k3s-dns"]
    handler = events["after_apply"][1]
    assert Path(handler["script"]) == HANDLER
    assert handler["continue_on_error"] is True
    assert handler["timeout"] == 900


def test_dns_handler_env_renders_for_the_example(loader: PackageLoader) -> None:
    """The env renders under StrictUndefined to the example's values."""
    _r, events, variables = loader.load_package(PACKAGE_DIR, provider="proxmox", env_name="dev")
    handler = next(h for h in events["after_apply"] if h["name"] == "k3s-dns")
    env = create_jinja2_env(undefined=jinja2.StrictUndefined)

    rendered = {k: env.from_string(v).render(**variables) for k, v in handler["env"].items()}

    assert rendered == {
        "K3S_SERVER_NAME": "k3s-dev-server",
        "K3S_SERVER_IP": "192.0.2.80",
        "K3S_JUMPHOST": "ansible@ansible.example.com",
        "K3S_KNOWN_HOSTS": "",
        "K3S_AGENT_NAMES": "k3s-dev-agent-1,k3s-dev-agent-2",
        "K3S_AGENT_IPS": "192.0.2.81,192.0.2.82",
        "K3S_POD_DNS_SEARCH": "default",
    }


@posix_only
def test_dns_scripts_are_executable() -> None:
    """Both new scripts carry the executable bit in the tree."""
    assert os.access(HANDLER, os.X_OK)
    assert os.access(NODE, os.X_OK)


# --- Handler ---


@posix_only
def test_handler_default_does_nothing(tmp_path: Path) -> None:
    """default: exit 0, no ssh, and no pinned keys needed."""
    result, record = _run_handler(
        tmp_path, {**_ENV, "K3S_POD_DNS_SEARCH": "default", "K3S_KNOWN_HOSTS": ""}
    )

    assert result.returncode == 0, result.stderr
    assert "disabled" in result.stdout
    assert _calls(record) == []


@posix_only
@pytest.mark.parametrize("value", ["inherit", "none;rm"])
def test_handler_rejects_an_invalid_mode(tmp_path: Path, value: str) -> None:
    """Anything but default or none fails before ssh."""
    result, record = _run_handler(tmp_path, {**_ENV, "K3S_POD_DNS_SEARCH": value})

    assert result.returncode != 0
    assert _calls(record) == []


@posix_only
@pytest.mark.parametrize(
    "extra",
    [
        {"K3S_AGENT_IPS": "192.0.2.81;id,192.0.2.82"},
        {"K3S_AGENT_IPS": "192.0.2.81,192.0.2.8'2"},
        {"K3S_AGENT_NAMES": "k3s-agent-1,k3s-agent-2;id"},
        {"K3S_AGENT_IPS": "192.0.2.81"},
        {"K3S_SERVER_IP": "192.0.2.80; id"},
        {"K3S_JUMPHOST": "jump.example $(id)"},
    ],
)
def test_handler_rejects_invalid_nodes(tmp_path: Path, extra: dict[str, str]) -> None:
    """Spliced values are validated, and the name and IP counts must match, before ssh."""
    result, record = _run_handler(tmp_path, {**_ENV, **extra})

    assert result.returncode != 0
    assert _calls(record) == []


@posix_only
def test_handler_direct_mode_pipes_the_node_script_in_order(tmp_path: Path) -> None:
    """One strict ssh call to the server, then one per agent, each piped the node script."""
    result, record = _run_handler(tmp_path, _ENV)

    assert result.returncode == 0, result.stderr + result.stdout
    server, agent1, agent2 = _calls(record)
    assert "ansible@192.0.2.80" in server
    assert "bash -s k3s" in server
    assert "bash -s k3s-agent" not in server
    assert "ansible@192.0.2.81" in agent1
    assert "bash -s k3s-agent" in agent1
    assert "ansible@192.0.2.82" in agent2
    assert "bash -s k3s-agent" in agent2
    for call in (server, agent1, agent2):
        assert "StrictHostKeyChecking=yes" in call
    for n in (1, 2, 3):
        assert (record / f"stdin.{n}").read_text() == NODE.read_text()


@posix_only
def test_handler_jumphost_mode_stages_and_cleans_up_known_hosts(tmp_path: Path) -> None:
    """Jumphost mode stages the pinned keys, then removes the staged file at the end."""
    result, record = _run_handler(tmp_path, {**_ENV, "K3S_JUMPHOST": "jump.example"})

    assert result.returncode == 0, result.stderr + result.stdout
    calls = _calls(record)
    assert "mktemp" in calls[0]
    assert (record / "stdin.1").read_text() == _KNOWN_HOSTS + "\n"
    assert all("UserKnownHostsFile=/tmp/staged-known-hosts" in c for c in calls[1:4])
    assert "rm -f '/tmp/staged-known-hosts'" in calls[-1]


@posix_only
def test_handler_changed_nodes_wait_then_restart_coredns(tmp_path: Path) -> None:
    """Changed nodes: readyz, a Ready wait per agent, then a CoreDNS rollout restart."""
    result, record = _run_handler(tmp_path, {**_ENV, "FAKE_SSH_STDOUT": "k3s-dns: changed"})

    assert result.returncode == 0, result.stderr + result.stdout
    calls = _calls(record)
    assert any("kubectl get --raw=/readyz" in c for c in calls)
    waits = [c for c in calls if "kubectl wait --for=condition=Ready" in c]
    assert len(waits) == 2
    assert "node/k3s-agent-1" in waits[0]
    assert "node/k3s-agent-2" in waits[1]
    assert any("rollout restart deployment/coredns" in c for c in calls)
    assert any("rollout status deployment/coredns" in c for c in calls)
    assert "recreated" in result.stdout


@posix_only
def test_handler_unchanged_nodes_skip_waits_and_coredns(tmp_path: Path) -> None:
    """No change on any node: only the three node calls are made."""
    result, record = _run_handler(tmp_path, {**_ENV, "FAKE_SSH_STDOUT": "k3s-dns: no change"})

    assert result.returncode == 0, result.stderr + result.stdout
    assert len(_calls(record)) == 3
    assert not any("kubectl" in c for c in _calls(record))


@posix_only
def test_handler_ssh_failure_warns_and_fails(tmp_path: Path) -> None:
    """An ssh failure returns non-zero and records a k3s-dns warning."""
    result, _record = _run_handler(tmp_path, {**_ENV, "FAKE_SSH_RC": "1"})

    assert result.returncode != 0
    assert '"source": "k3s-dns"' in (tmp_path / "warnings.jsonl").read_text()


# --- Node script ---


def _run_node(
    tmp_path: Path,
    *,
    node_resolv: str = "search example.com\nnameserver 192.0.2.53\nnameserver 192.0.2.54\n",
    fallback: str | None = None,
    service: str = "k3s-agent",
    marker: bool = True,
    unit: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    env = _stub_env(tmp_path, {})
    conf = tmp_path / "rancher"
    node = tmp_path / "node-resolv.conf"
    node.write_text(node_resolv)
    fb = tmp_path / "fallback-resolv.conf"
    if fallback is not None:
        fb.write_text(fallback)
    mark = tmp_path / "k3s-bin"
    if marker:
        mark.write_text("")
    unit_file = tmp_path / "unit.service"
    if unit is not None:
        unit_file.write_text(unit)
    result = subprocess.run(
        ["bash", str(NODE), service, str(conf), str(node), str(fb), str(mark), str(unit_file)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result, conf, Path(env["RECORD_DIR"])


def _restarts(record: Path) -> list[str]:
    path = record / "systemctl_calls"
    return path.read_text().splitlines() if path.exists() else []


@posix_only
def test_node_writes_resolv_without_search_and_restarts(tmp_path: Path) -> None:
    """The node's nameservers are kept, the search line is dropped, the unit restarts once."""
    result, conf, record = _run_node(tmp_path)

    assert result.returncode == 0, result.stderr
    resolv = (conf / "resolv.conf").read_text()
    assert "nameserver 192.0.2.53" in resolv
    assert "nameserver 192.0.2.54" in resolv
    assert "search" not in resolv
    assert "example.com" not in resolv
    dropin = (conf / "config.yaml.d" / "50-infrafoundry-dns.yaml").read_text()
    assert f"resolv-conf: {conf / 'resolv.conf'}" in dropin
    assert _restarts(record) == ["restart k3s-agent"]
    assert result.stdout.strip().endswith("k3s-dns: changed")


@posix_only
def test_node_second_run_is_idempotent(tmp_path: Path) -> None:
    """A repeat run changes nothing and restarts nothing."""
    _run_node(tmp_path)
    conf = tmp_path / "rancher"
    before = {p: p.read_bytes() for p in (conf / "resolv.conf", *conf.glob("config.yaml.d/*"))}
    (tmp_path / "record" / "systemctl_calls").unlink()

    result, _conf, record = _run_node(tmp_path)

    assert result.returncode == 0, result.stderr
    assert "k3s-dns: no change" in result.stdout
    assert _restarts(record) == []
    assert {p: p.read_bytes() for p in before} == before


@posix_only
def test_node_falls_back_when_only_loopback(tmp_path: Path) -> None:
    """A loopback-only node file uses the systemd-resolved upstream list."""
    result, conf, _record = _run_node(
        tmp_path,
        node_resolv="nameserver 127.0.0.53\n",
        fallback="nameserver 192.0.2.60\n",
    )

    assert result.returncode == 0, result.stderr
    assert "nameserver 192.0.2.60" in (conf / "resolv.conf").read_text()


@posix_only
def test_node_keeps_at_most_three_valid_nameservers(tmp_path: Path) -> None:
    """Loopback and garbage entries are dropped; only the first three servers stay."""
    lines = (
        "nameserver 127.0.0.1\nnameserver bad;host\nnameserver 192.0.2.1\n"
        "nameserver 192.0.2.2\nnameserver 192.0.2.3\nnameserver 192.0.2.4\n"
    )
    result, conf, _record = _run_node(tmp_path, node_resolv=lines)

    assert result.returncode == 0, result.stderr
    resolv = (conf / "resolv.conf").read_text()
    assert resolv.count("nameserver ") == 3
    assert "192.0.2.4" not in resolv
    assert "127.0.0.1" not in resolv
    assert "bad" not in resolv


@posix_only
def test_node_without_a_usable_nameserver_writes_nothing(tmp_path: Path) -> None:
    """No usable server anywhere: fail with no files and no restart."""
    result, conf, record = _run_node(tmp_path, node_resolv="nameserver 127.0.0.53\n")

    assert result.returncode != 0
    assert not conf.exists()
    assert _restarts(record) == []


@posix_only
def test_node_without_the_install_marker_writes_nothing(tmp_path: Path) -> None:
    """The step never installs k3s."""
    result, conf, record = _run_node(tmp_path, marker=False)

    assert result.returncode != 0
    assert not conf.exists()
    assert _restarts(record) == []


@posix_only
def test_node_refuses_a_unit_with_a_resolv_conf_flag(tmp_path: Path) -> None:
    """A --resolv-conf flag would override the drop-in, so the script fails clearly."""
    result, conf, record = _run_node(
        tmp_path, unit="ExecStart=/usr/local/bin/k3s agent --resolv-conf /x\n"
    )

    assert result.returncode != 0
    assert "--resolv-conf" in result.stderr
    assert not conf.exists()
    assert _restarts(record) == []


@posix_only
def test_node_rejects_an_invalid_service(tmp_path: Path) -> None:
    """Only k3s and k3s-agent are valid units."""
    result, _conf, record = _run_node(tmp_path, service="sshd")

    assert result.returncode != 0
    assert _restarts(record) == []


@posix_only
def test_node_leaves_other_dropins_alone(tmp_path: Path) -> None:
    """An unrelated file in config.yaml.d is untouched."""
    other = tmp_path / "rancher" / "config.yaml.d" / "10-other.yaml"
    other.parent.mkdir(parents=True)
    other.write_text("node-label: x\n")

    result, _conf, _record = _run_node(tmp_path)

    assert result.returncode == 0, result.stderr
    assert other.read_text() == "node-label: x\n"
