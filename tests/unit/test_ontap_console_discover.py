"""Tests for blueprints/ontap-cluster/scripts/ontap-console-discover.py (#1140).

No real network: HTTP calls go to an in-process fake Console through a patched
API_URL and TOKEN_URL.
"""

import importlib.util
import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT = ROOT / "blueprints" / "ontap-cluster"
SCRIPT = BLUEPRINT / "scripts" / "ontap-console-discover.py"
SECRET = "s3cr3t-value"
PASSWORD = "ontap-pa55"
TOKEN = "tok-abc-123"
AGENT = "agent1clients"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ontap_console_discover", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ontap_console_discover"] = mod
    spec.loader.exec_module(mod)
    return mod


disc: Any = _load()

FULL_VARS: dict[str, Any] = {
    "cluster_name": "lab",
    "cluster_mgmt_ip": "192.0.2.80",
    "ontap_password": PASSWORD,
    "console_client_id": "cid",
    "console_client_secret": SECRET,
    "console_agent_id": AGENT,
}


class FakeConsole:
    """Records requests and serves canned responses."""

    def __init__(self) -> None:
        self.systems: list[dict[str, Any]] = []
        self.accounts: list[dict[str, str]] = [{"accountPublicId": "acc-1", "accountName": "One"}]
        self.workspaces: list[dict[str, str]] = [
            {"workspacePublicId": "ws-1", "workspaceName": "Test"}
        ]
        self.post_status = 200
        self.connectors: Any = {"occms": []}
        self.requests: list[tuple[str, str, dict[str, str], dict[str, Any]]] = []


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeConsole]:
    state = FakeConsole()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, payload: Any) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            headers = {k.lower(): v for k, v in self.headers.items()}
            state.requests.append((method, self.path, headers, body))
            path = self.path.split("?")[0]
            if path == "/oauth/token":
                self._reply(200, {"access_token": TOKEN})
            elif path == "/tenancy/account":
                self._reply(200, state.accounts)
            elif path == "/agents-mgmt/list-connectors/acc-1":
                self._reply(200, state.connectors)
            elif path == "/tenancy/account/acc-1/workspace":
                self._reply(200, state.workspaces)
            elif path == "/occm/api/onprem/working-environments" and method == "GET":
                self._reply(200, state.systems)
            elif method == "DELETE" and path.startswith("/occm/api/onprem/working-environments/"):
                public_id = path.rsplit("/", 1)[1]
                state.systems = [s for s in state.systems if s.get("publicId") != public_id]
                self._reply(200, {})
            elif path == "/occm/api/onprem/working-environments":
                if state.post_status != 200:
                    self._reply(state.post_status, {"message": f"bad password {PASSWORD}"})
                    return
                system = {"publicId": "OnPrem-1", "name": body["name"]}
                state.systems.append(system)
                self._reply(200, system)
            else:
                self._reply(404, {})

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def do_DELETE(self) -> None:
            self._handle("DELETE")

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(disc, "TOKEN_URL", f"{base}/oauth/token")
    monkeypatch.setattr(disc, "API_URL", base)
    yield state
    server.shutdown()
    server.server_close()


def _posts(fake: FakeConsole) -> list[dict[str, Any]]:
    return [
        body
        for method, path, _, body in fake.requests
        if method == "POST" and path.startswith("/occm/api/onprem")
    ]


def test_load_config_skip_partial_full() -> None:
    assert disc.load_config({"cluster_mgmt_ip": "1.2.3.4"}) is None
    with pytest.raises(disc.DiscoveryError, match="console_client_secret, console_agent_id"):
        disc.load_config({"console_client_id": "x"})
    cfg = disc.load_config(FULL_VARS)
    assert cfg.system_name == "lab"
    assert cfg.cluster_user == "admin"
    assert cfg.agent_id == AGENT


def test_load_config_requires_cluster_password() -> None:
    with pytest.raises(disc.DiscoveryError, match="ontap_password"):
        disc.load_config({**FULL_VARS, "ontap_password": ""})


def test_choose_one() -> None:
    items = [{"id": "a", "n": "A"}, {"id": "b", "n": "B"}]
    assert disc.choose_one("x", items, "id", "n", "thing", "set_me") == "x"
    assert disc.choose_one("", items[:1], "id", "n", "thing", "set_me") == "a"
    with pytest.raises(disc.DiscoveryError, match=r"set set_me to one of: A \(a\), B \(b\)"):
        disc.choose_one("", items, "id", "n", "thing", "set_me")


def test_find_existing_matches_name_or_address() -> None:
    cfg = disc.load_config(FULL_VARS)
    by_name = {"name": "lab", "publicId": "p1"}
    by_ip = {"name": "other", "ontapClusterProperties": {"clusterAddress": "192.0.2.80"}}
    other = {"name": "other", "ontapClusterProperties": {"clusterAddress": "192.0.2.81"}}
    assert disc.find_existing([other, by_name], cfg) is by_name
    assert disc.find_existing([by_ip], cfg) is by_ip
    assert disc.find_existing([other, {"name": "x", "ontapClusterProperties": None}], cfg) is None


def test_build_discover_body() -> None:
    body = disc.build_discover_body(disc.load_config(FULL_VARS), "ws-1")
    assert body == {
        "name": "lab",
        "description": "ONTAP cluster lab (added by InfraFoundry)",
        "location": "ON_PREM",
        "clusterAddress": "192.0.2.80",
        "clusterUserName": "admin",
        "clusterPassword": PASSWORD,
        "tenantId": "ws-1",
    }


def test_discover_adds_cluster_through_the_agent(fake: FakeConsole) -> None:
    msg = disc.discover(disc.load_config(FULL_VARS))

    assert "added cluster 192.0.2.80" in msg
    assert "ws-1" in msg
    assert [b["tenantId"] for b in _posts(fake)] == ["ws-1"]
    onprem = [r for r in fake.requests if r[1].startswith("/occm/api/onprem")]
    assert onprem[0][1].endswith("?fields=ontapClusterProperties")
    for _, _, headers, _ in onprem:
        assert headers["x-agent-id"] == AGENT
        assert headers["authorization"] == f"Bearer {TOKEN}"


def test_discover_is_idempotent(fake: FakeConsole) -> None:
    fake.systems = [{"name": "lab", "publicId": "OnPrem-9"}]

    msg = disc.discover(disc.load_config(FULL_VARS))

    assert "already in the NetApp Console" in msg
    assert "OnPrem-9" in msg
    assert _posts(fake) == []


def test_configured_workspace_skips_lookup(fake: FakeConsole) -> None:
    disc.discover(disc.load_config({**FULL_VARS, "console_workspace_id": "ws-x"}))

    assert [b["tenantId"] for b in _posts(fake)] == ["ws-x"]
    assert not any(r[1].startswith("/tenancy") for r in fake.requests)


def test_ambiguous_workspace_fails_without_posting(fake: FakeConsole) -> None:
    fake.workspaces.append({"workspacePublicId": "ws-2", "workspaceName": "Prod"})

    with pytest.raises(disc.DiscoveryError, match="console_workspace_id"):
        disc.discover(disc.load_config(FULL_VARS))
    assert _posts(fake) == []


def _run_script(
    fake_base: str, package_vars: dict[str, Any], *args: str
) -> subprocess.CompletedProcess[str]:
    """Run the script as a subprocess against the fake Console."""
    wrapper = (
        "import runpy, sys; sys.argv = sys.argv[1:]; "
        "g = runpy.run_path(sys.argv[0], run_name='discover'); "
        f"g['TOKEN_URL'] = {fake_base + '/oauth/token'!r}; g['API_URL'] = {fake_base!r}; "
        "g['main'].__globals__.update(TOKEN_URL=g['TOKEN_URL'], API_URL=g['API_URL']); "
        "sys.exit(g['main'](sys.argv[1:]))"
    )
    env = {**os.environ, "INFRAFOUNDRY_PACKAGE_VARS": json.dumps(package_vars)}
    return subprocess.run(
        [sys.executable, "-c", wrapper, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_main_skips_without_inputs() -> None:
    result = _run_script("http://127.0.0.1:9", {"cluster_mgmt_ip": "192.0.2.80"})
    assert result.returncode == 0
    assert "skipping" in result.stdout


def test_main_redacts_secrets_on_error(fake: FakeConsole) -> None:
    fake.post_status = 400
    result = _run_script(disc.API_URL, FULL_VARS)

    assert result.returncode == 1
    assert "HTTP 400" in result.stderr
    assert PASSWORD not in result.stderr + result.stdout
    assert SECRET not in result.stderr + result.stdout


def _deletes(fake: FakeConsole) -> list[tuple[str, dict[str, str]]]:
    return [(path, h) for method, path, h, _ in fake.requests if method == "DELETE"]


def test_remove_deletes_matches_by_name_and_address(fake: FakeConsole) -> None:
    fake.systems = [
        {"name": "lab", "publicId": "OnPrem-1"},
        {
            "name": "renamed",
            "publicId": "OnPrem-2",
            "ontapClusterProperties": {"clusterAddress": "192.0.2.80"},
        },
        {"name": "other", "publicId": "OnPrem-3"},
    ]

    msg = disc.remove(disc.load_config(FULL_VARS))

    assert "OnPrem-1" in msg and "OnPrem-2" in msg
    deletes = _deletes(fake)
    assert [p for p, _ in deletes] == [
        "/occm/api/onprem/working-environments/OnPrem-1",
        "/occm/api/onprem/working-environments/OnPrem-2",
    ]
    for _, headers in deletes:
        assert headers["x-agent-id"] == AGENT
        assert headers["authorization"] == f"Bearer {TOKEN}"
    assert [s["publicId"] for s in fake.systems] == ["OnPrem-3"]


def test_remove_with_no_match_makes_no_delete(fake: FakeConsole) -> None:
    fake.systems = [{"name": "other", "publicId": "OnPrem-3"}]

    msg = disc.remove(disc.load_config(FULL_VARS))

    assert "nothing to do" in msg
    assert _deletes(fake) == []


def test_main_remove_skips_without_inputs() -> None:
    result = _run_script("http://127.0.0.1:9", {"cluster_mgmt_ip": "192.0.2.80"}, "--remove")
    assert result.returncode == 0
    assert "skipping" in result.stdout


def test_main_remove_deletes_through_cli(fake: FakeConsole) -> None:
    fake.systems = [{"name": "lab", "publicId": "OnPrem-1"}]
    result = _run_script(disc.API_URL, FULL_VARS, "--remove")

    assert result.returncode == 0, result.stderr
    assert "removed from the NetApp Console" in result.stdout
    assert fake.systems == []


def test_main_remove_reports_errors_redacted() -> None:
    bad = _run_script("http://127.0.0.1:9", FULL_VARS, "--remove")

    assert bad.returncode == 1
    assert "ERROR: NetApp Console removal" in bad.stderr
    assert PASSWORD not in bad.stderr + bad.stdout
    assert SECRET not in bad.stderr + bad.stdout


def test_script_is_executable_and_wired_into_post_terraform() -> None:
    assert os.access(SCRIPT, os.X_OK)
    post = (BLUEPRINT / "scripts" / "ontap-post-terraform.sh").read_text()
    assert 'python3 "${BLUEPRINT_DIR}/scripts/ontap-console-discover.py"' in post


def test_blueprint_declares_optional_console_inputs() -> None:
    inputs = {
        i["name"]: i for i in yaml.safe_load((BLUEPRINT / "blueprint.yaml").read_text())["inputs"]
    }
    for name in (
        "console_client_id",
        "console_client_secret",
        "console_agent_id",
        "console_agent_address",
        "console_account_id",
        "console_workspace_id",
        "console_system_name",
    ):
        assert inputs[name]["default"] == ""
        assert not inputs[name].get("required")
    assert inputs["console_cluster_user"]["default"] == "admin"


# --- agent lookup by address (#1629) ---

ADDRESS_VARS: dict[str, Any] = {
    **{k: v for k, v in FULL_VARS.items() if k != "console_agent_id"},
    "console_agent_address": "192.0.2.51",
}


def _occm(
    agent_id: str, uri: str, status: str = "active", agent_status: str | None = None
) -> dict[str, Any]:
    """One listing entry; ``agent_status`` is the nested real status (default: the outer one)."""
    return {
        "agent": {"agentId": agent_id, "status": agent_status or status},
        "status": status,
        "primaryCallbackUri": uri,
    }


def _listing_calls(fake: FakeConsole) -> list[str]:
    return [r[1] for r in fake.requests if r[1].startswith("/agents-mgmt")]


def test_load_config_address_only_is_valid() -> None:
    cfg = disc.load_config(ADDRESS_VARS)
    assert cfg.agent_id == ""
    assert cfg.agent_address == "192.0.2.51"


def test_load_config_needs_an_agent_key() -> None:
    no_agent = {k: v for k, v in FULL_VARS.items() if k != "console_agent_id"}
    with pytest.raises(disc.DiscoveryError, match="console_agent_id or console_agent_address"):
        disc.load_config(no_agent)


def test_load_config_address_alone_is_partial() -> None:
    with pytest.raises(disc.DiscoveryError, match="console_client_id, console_client_secret"):
        disc.load_config({"console_agent_address": "192.0.2.51"})


def test_resolve_agent_configured_id_makes_no_call(fake: FakeConsole) -> None:
    assert disc.resolve_agent(disc.load_config(FULL_VARS), TOKEN) == AGENT
    assert fake.requests == []


def test_resolve_agent_one_active_match(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-old1clients", "https://192.0.2.51", "inactive"),
            _occm("agent-new2clients", "https://192.0.2.51:443"),
            _occm("agent-other3clients", "https://192.0.2.510"),
        ]
    }
    cfg = disc.load_config(ADDRESS_VARS)
    assert disc.resolve_agent(cfg, TOKEN) == "agent-new2clients"
    assert _listing_calls(fake) == ["/agents-mgmt/list-connectors/acc-1"]


def test_resolve_agent_nested_inactive_is_not_the_active_agent(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-old1clients", "https://192.0.2.51", "active", "inactive"),
            _occm("agent-gone2clients", "https://192.0.2.51", "active", "pending"),
            _occm("agent-new3clients", "https://192.0.2.51", "active", "active"),
        ]
    }
    cfg = disc.load_config(ADDRESS_VARS)
    assert disc.resolve_agent(cfg, TOKEN) == "agent-new3clients"


def test_resolve_agent_only_nested_inactive_raises(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [_occm("agent-x1clients", "https://192.0.2.51", "active", "inactive")]
    }
    with pytest.raises(disc.DiscoveryError, match=r"agent-x1clients \(inactive\)"):
        disc.resolve_agent(disc.load_config(ADDRESS_VARS), TOKEN)


def test_resolve_agent_no_match_raises(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-x1clients", "https://192.0.2.99")]}
    with pytest.raises(disc.DiscoveryError, match=r"no Console agent registered at 192\.0\.2\.51"):
        disc.resolve_agent(disc.load_config(ADDRESS_VARS), TOKEN)


def test_resolve_agent_none_active_lists_statuses(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-x1clients", "https://192.0.2.51", "inactive")]}
    with pytest.raises(disc.DiscoveryError, match=r"agent-x1clients \(inactive\)"):
        disc.resolve_agent(disc.load_config(ADDRESS_VARS), TOKEN)


def test_resolve_agent_two_active_lists_ids(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-a1clients", "https://192.0.2.51"),
            _occm("agent-b2clients", "https://192.0.2.51"),
        ]
    }
    with pytest.raises(disc.DiscoveryError, match=r"agent-a1clients, agent-b2clients"):
        disc.resolve_agent(disc.load_config(ADDRESS_VARS), TOKEN)


def test_discover_with_address_uses_looked_up_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-new2clients", "https://192.0.2.51")]}
    msg = disc.discover(disc.load_config(ADDRESS_VARS))
    assert "added cluster 192.0.2.80" in msg
    onprem = [r for r in fake.requests if r[1].startswith("/occm/api/onprem")]
    assert [r[0] for r in onprem] == ["GET", "POST"]
    for _, _, headers, _ in onprem:
        assert headers["x-agent-id"] == "agent-new2clients"


def test_remove_with_address_uses_looked_up_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-new2clients", "https://192.0.2.51")]}
    fake.systems = [{"name": "lab", "publicId": "OnPrem-1"}]
    disc.remove(disc.load_config(ADDRESS_VARS))
    deletes = _deletes(fake)
    assert len(deletes) == 1
    assert deletes[0][1]["x-agent-id"] == "agent-new2clients"


# --- removal after a re-IP (#1954) ---

REIP_VARS: dict[str, Any] = {
    **ADDRESS_VARS,
    "cluster_mgmt_ip": "192.0.2.81",
    "deployed_inputs": {
        "console_agent_address": "192.0.2.50",
        "cluster_mgmt_ip": "192.0.2.80",
    },
}


def test_load_config_reads_deployed_inputs() -> None:
    cfg = disc.load_config(REIP_VARS)
    assert cfg.deployed_agent_address == "192.0.2.50"
    assert cfg.deployed_cluster_ip == "192.0.2.80"
    plain = disc.load_config(ADDRESS_VARS)
    assert plain.deployed_agent_address == ""
    assert plain.deployed_cluster_ip == ""


def test_find_all_matching_matches_deployed_cluster_address() -> None:
    cfg = disc.load_config(REIP_VARS)
    systems = [
        {
            "name": "other",
            "publicId": "a",
            "ontapClusterProperties": {"clusterAddress": "192.0.2.80"},
        },
        {
            "name": "other2",
            "publicId": "b",
            "ontapClusterProperties": {"clusterAddress": "192.0.2.99"},
        },
    ]
    assert [s["publicId"] for s in disc.find_all_matching(systems, cfg)] == ["a"]


def test_remove_falls_back_to_the_deployed_agent_address(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-old1clients", "https://192.0.2.50")]}
    fake.systems = [{"name": "lab", "publicId": "OnPrem-1"}]
    disc.remove(disc.load_config(REIP_VARS))
    deletes = _deletes(fake)
    assert len(deletes) == 1
    assert deletes[0][1]["x-agent-id"] == "agent-old1clients"


def test_remove_prefers_the_configured_agent_address(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-new1clients", "https://192.0.2.51"),
            _occm("agent-old1clients", "https://192.0.2.50"),
        ]
    }
    fake.systems = [{"name": "lab", "publicId": "OnPrem-1"}]
    disc.remove(disc.load_config(REIP_VARS))
    assert _deletes(fake)[0][1]["x-agent-id"] == "agent-new1clients"


def test_resolve_agent_without_removing_never_falls_back(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-old1clients", "https://192.0.2.50")]}
    with pytest.raises(disc.DiscoveryError, match=r"no Console agent registered at 192\.0\.2\.51"):
        disc.resolve_agent(disc.load_config(REIP_VARS), TOKEN)


def test_discover_never_uses_the_deployed_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-old1clients", "https://192.0.2.50")]}
    with pytest.raises(disc.DiscoveryError):
        disc.discover(disc.load_config(REIP_VARS))
    assert _posts(fake) == []


def test_remove_fallback_error_names_both_addresses(fake: FakeConsole) -> None:
    with pytest.raises(disc.DiscoveryError, match=r"192\.0\.2\.51 or 192\.0\.2\.50"):
        disc.remove(disc.load_config(REIP_VARS))


def test_remove_fallback_still_needs_an_active_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-old1clients", "https://192.0.2.50", "inactive")]}
    with pytest.raises(disc.DiscoveryError, match=r"no active Console agent at 192\.0\.2\.50"):
        disc.remove(disc.load_config(REIP_VARS))


def test_remove_with_configured_agent_id_makes_no_listing_call(fake: FakeConsole) -> None:
    fake.systems = [{"name": "lab", "publicId": "OnPrem-1"}]
    disc.remove(disc.load_config({**REIP_VARS, "console_agent_id": AGENT}))
    assert _listing_calls(fake) == []


def test_blueprint_records_the_console_agent_address() -> None:
    """The agent address is recorded at deploy time for the destroy-time fallback (#1954)."""
    inputs = {
        i["name"]: i for i in yaml.safe_load((BLUEPRINT / "blueprint.yaml").read_text())["inputs"]
    }
    assert inputs["console_agent_address"]["recorded"] is True
    assert inputs["cluster_mgmt_ip"]["guest_address"] == "ontap"
