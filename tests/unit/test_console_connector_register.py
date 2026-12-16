"""Tests for blueprints/console-connector/scripts/console-connector-register.py (#1140).

No real network: HTTP calls go to an in-process fake server through patched
module constants.
"""

import copy
import hashlib
import importlib.util
import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import tarfile
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "blueprints"
    / "console-connector"
    / "scripts"
    / "console-connector-register.py"
)
SECRET = "s3cr3t-value"
TOKEN = "tok-abc-123"
PIN = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("console_connector_register", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["console_connector_register"] = mod
    spec.loader.exec_module(mod)
    return mod


reg: Any = _load()

FULL_VARS: dict[str, Any] = {
    "ip_address": "192.0.2.5",
    "vm_name": "agent1",
    "console_client_id": "cid",
    "console_client_secret": SECRET,
    "console_admin_email": "a@example.com",
}


class FakeConsole:
    """Records requests and serves canned responses."""

    def __init__(self) -> None:
        self.is_setup = False
        self.account = ""
        self.accounts: list[dict[str, str]] = [{"accountPublicId": "acc-1", "accountName": "One"}]
        self.init_status = 200
        self.client_id = ""
        self.register_status = 200
        self.register_sets_client_id = True
        self.requests: list[tuple[str, str, str, dict[str, Any]]] = []
        self.connectors: Any = {"occms": []}
        self.delete_status = 204
        self.delete_fail_ids: set[str] = set()
        self.list_count = 0
        # From this listing on, agents reported active are reported inactive (None: never).
        self.inactive_from_list: int | None = 2
        # From this listing on, the agents in ``vanish_ids`` are no longer listed.
        self.vanish_from_list: int | None = None
        self.vanish_ids: set[str] = set()
        self.releases: Any = {"items": []}
        self.sign_response: Any = {}
        self.bundle = b""
        self.headers: list[dict[str, str]] = []
        self.download_auth: list[str] = []
        self.download_status = 200


def _listing_for(state: FakeConsole) -> Any:
    """Return the connector listing as the Console serves it at this poll."""
    listing = copy.deepcopy(state.connectors)
    if not isinstance(listing, dict):
        return listing
    kept: list[dict[str, Any]] = []
    for occm in listing.get("occms", []):
        agent_id = str(occm.get("agent", {}).get("agentId", ""))
        vanished = state.vanish_from_list is not None and state.list_count >= state.vanish_from_list
        if vanished and agent_id in state.vanish_ids:
            continue
        flips = (
            state.inactive_from_list is not None and state.list_count >= state.inactive_from_list
        )
        if flips:
            # The agent's own status is the real one; the outer status is flipped too.
            for holder in (occm, occm.get("agent", {})):
                if holder.get("status") == "active":
                    holder["status"] = "inactive"
        kept.append(occm)
    listing["occms"] = kept
    return listing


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
            auth = self.headers.get("Authorization", "")
            state.requests.append((method, self.path, auth, body))
            state.headers.append({k.lower(): v for k, v in self.headers.items()})
            if self.path.startswith("/download/"):
                state.download_auth.append(auth)
                if state.download_status != 200:
                    self._reply(state.download_status, {"message": "expired"})
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(state.bundle)))
                self.end_headers()
                self.wfile.write(state.bundle)
            elif self.path.startswith("/gradual/agent/releases?"):
                self._reply(200, state.releases)
            elif method == "PATCH" and self.path.startswith("/gradual/agent/releases/"):
                self._reply(200, state.sign_response)
            elif self.path == "/oauth/token":
                self._reply(200, {"access_token": TOKEN})
            elif self.path == "/tenancy/account":
                self._reply(200, state.accounts)
            elif method == "GET" and self.path.startswith("/agents-mgmt/list-connectors/"):
                if self.path == "/agents-mgmt/list-connectors/acc-1":
                    state.list_count += 1
                    self._reply(200, _listing_for(state))
                else:
                    self._reply(404, {})
            elif method == "DELETE" and self.path.startswith("/agents-mgmt/agent/"):
                if self.headers.get("X-Tenancy-Account-Id") != "acc-1":
                    self._reply(
                        400,
                        {
                            "message": "Request is missing required HTTP header "
                            "'X-Tenancy-Account-Id'"
                        },
                    )
                elif self.path.rsplit("/", 1)[-1] in state.delete_fail_ids:
                    self._reply(403, {"message": "forbidden for this token"})
                elif state.delete_status == 204:
                    self.send_response(204)
                    self.end_headers()
                else:
                    self._reply(state.delete_status, {"message": "forbidden for this token"})
            elif self.path == "/occm/api/occm/system/support-services":
                self._reply(
                    200,
                    {
                        "setupInfo": {"isSetup": state.is_setup},
                        "tenancyServiceInformation": {"accountId": state.account},
                        "portalService": {"auth0Information": {"clientId": state.client_id}},
                    },
                )
            elif self.path == "/occm/api/occm/setup-portal/register":
                if state.register_status == 200 and state.register_sets_client_id:
                    state.client_id = "portal-client"
                self._reply(state.register_status, {})
            elif self.path == "/occm/api/occm/setup-portal/init":
                if state.init_status != 200:
                    self._reply(
                        state.init_status,
                        {
                            "error": "Bad Request",
                            "message": "User is not associated as admin to the tenancy "
                            "account acc-1",
                        },
                    )
                    return
                state.is_setup = True
                state.account = body["tenancyAccountId"]
                self._reply(200, {})
            else:
                self._reply(404, {})

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def do_DELETE(self) -> None:
            self._handle("DELETE")

        def do_PATCH(self) -> None:
            self._handle("PATCH")

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    monkeypatch.setattr(reg, "TOKEN_URL", f"{base}/oauth/token")
    monkeypatch.setattr(reg, "ACCOUNTS_URL", f"{base}/tenancy/account")
    monkeypatch.setattr(reg, "AGENT_URL_TEMPLATE", base + "/occm/api/occm")
    monkeypatch.setattr(reg, "CONNECTORS_URL", f"{base}/agents-mgmt/list-connectors")
    monkeypatch.setattr(reg, "AGENT_MGMT_URL", f"{base}/agents-mgmt/agent")
    monkeypatch.setattr(reg, "RELEASES_URL", f"{base}/gradual/agent/releases")
    monkeypatch.setattr(reg, "SIGNED_URL_SCHEME", "http")
    monkeypatch.setattr(reg, "pinned_context", lambda pem: None)
    state.base = base  # type: ignore[attr-defined]
    clock = [0.0]
    monkeypatch.setattr(reg, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(reg, "_sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    yield state
    server.shutdown()
    server.server_close()


def test_load_config_skip_partial_full() -> None:
    assert reg.load_config({"ip_address": "1.2.3.4"}) is None
    with pytest.raises(reg.RegistrationError, match="console_client_secret"):
        reg.load_config({"ip_address": "1.2.3.4", "console_client_id": "x"})
    cfg = reg.load_config(FULL_VARS)
    assert cfg.company == "agent1"
    assert cfg.site == "agent1"


def test_parse_setup_status() -> None:
    assert reg.parse_setup_status({}) == (False, "")
    payload = {"setupInfo": {"isSetup": True}, "tenancyServiceInformation": {"accountId": "a"}}
    assert reg.parse_setup_status(payload) == (True, "a")


def test_choose_account() -> None:
    assert reg.choose_account("given", []) == "given"
    assert reg.choose_account("", [{"accountPublicId": "x"}]) == "x"
    two = [
        {"accountPublicId": "x", "accountName": "X"},
        {"accountPublicId": "y", "accountName": "Y"},
    ]
    with pytest.raises(reg.RegistrationError, match=r"x.*y"):
        reg.choose_account("", two)


def test_body_hint_and_redact() -> None:
    cfg = reg.load_config(FULL_VARS)
    assert reg.build_register_body(cfg, "acc") == {
        "adminUser": {"email": "a@example.com"},
        "company": "agent1",
        "site": "agent1",
        "tenancyAccountId": "acc",
    }
    assert "admin role" in reg.explain_error("User is not associated as admin to x")
    assert reg.explain_error("other") == "other"
    assert SECRET not in reg.redact(f"x {SECRET} y", [SECRET])


def test_happy_path(fake: FakeConsole) -> None:
    cfg = reg.load_config(FULL_VARS)
    assert reg.register(cfg, PIN) == "registered"
    init = next(r for r in fake.requests if r[1].endswith("/setup-portal/init"))
    assert init[2] == f"Bearer {TOKEN}"
    assert init[3]["tenancyAccountId"] == "acc-1"
    assert fake.account == "acc-1"


def test_already_registered_fetches_no_token(fake: FakeConsole) -> None:
    fake.is_setup = True
    assert reg.register(reg.load_config(FULL_VARS), PIN) == "already-registered"
    assert [r[1] for r in fake.requests] == ["/occm/api/occm/system/support-services"]


def _paths(fake: FakeConsole) -> list[str]:
    return [r[1].rsplit("/", 1)[-1] for r in fake.requests if r[0] == "POST"]


def test_needs_portal_register() -> None:
    assert reg.needs_portal_register({})
    assert reg.needs_portal_register({"portalService": {"auth0Information": {"clientId": ""}}})
    assert not reg.needs_portal_register({"portalService": {"auth0Information": {"clientId": "x"}}})


def test_register_step_runs_before_init(fake: FakeConsole) -> None:
    assert reg.register(reg.load_config(FULL_VARS), PIN) == "registered"
    posts = [p for p in _paths(fake) if p in ("register", "init")]
    assert posts == ["register", "init"]
    register = next(r for r in fake.requests if r[1].endswith("/setup-portal/register"))
    assert register[2] == "" and register[3] == {}


def test_register_step_skipped_when_client_id_present(fake: FakeConsole) -> None:
    fake.client_id = "existing"
    assert reg.register(reg.load_config(FULL_VARS), PIN) == "registered"
    assert "register" not in _paths(fake)
    assert "init" in _paths(fake)


def test_register_step_409_continues(fake: FakeConsole, monkeypatch: pytest.MonkeyPatch) -> None:
    fake.register_status = 409
    fake.register_sets_client_id = False
    monkeypatch.setattr(reg, "PORTAL_POLL_INTERVAL", 0.0)
    calls = {"n": 0}
    orig = reg.get_support_services

    def late(cfg: Any, pin: str) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] >= 3:
            fake.client_id = "portal-client"
        result: dict[str, Any] = orig(cfg, pin)
        return result

    monkeypatch.setattr(reg, "get_support_services", late)
    assert reg.register(reg.load_config(FULL_VARS), PIN) == "registered"
    assert [p for p in _paths(fake) if p in ("register", "init")] == ["register", "init"]


def test_register_step_client_id_never_appears(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake.register_sets_client_id = False
    monkeypatch.setattr(reg, "PORTAL_POLL_INTERVAL", 0.0)
    monkeypatch.setattr(reg, "PORTAL_POLL_TIMEOUT", 0.0)
    with pytest.raises(reg.RegistrationError, match="client ID"):
        reg.register(reg.load_config(FULL_VARS), PIN)
    assert "init" not in _paths(fake)


def test_register_step_failure_other_than_409_raises(fake: FakeConsole) -> None:
    fake.register_status = 500
    with pytest.raises(reg.RegistrationError, match="HTTP 500"):
        reg.register(reg.load_config(FULL_VARS), PIN)


def test_admin_error_gets_hint(fake: FakeConsole) -> None:
    fake.init_status = 400
    with pytest.raises(reg.RegistrationError, match="admin role"):
        reg.register(reg.load_config(FULL_VARS), PIN)


def test_main_skip_makes_no_call(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps({"ip_address": "1.2.3.4"}))
    assert reg.main() == 0
    assert fake.requests == []
    assert "skipped" in capsys.readouterr().out


def test_main_never_prints_secret_or_token(
    tmp_path: Path,
    fake: FakeConsole,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(FULL_VARS))
    pin_file = tmp_path / "pin.pem"
    pin_file.write_text(PIN)
    assert reg.main(["--agent-cert", str(pin_file)]) == 0
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err
    assert TOKEN not in out.out + out.err


def test_subprocess_without_vars_fails() -> None:
    env = {k: v for k, v in os.environ.items() if k != "INFRAFOUNDRY_PACKAGE_VARS"}
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 1
    assert "INFRAFOUNDRY_PACKAGE_VARS" in result.stderr


def test_subprocess_skip() -> None:
    env = {**os.environ, "INFRAFOUNDRY_PACKAGE_VARS": json.dumps({"ip_address": "1.2.3.4"})}
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0


def _gen_cert(tmp_path: Path, name: str, subj: str = "") -> tuple[Path, Path]:
    cert, key = tmp_path / f"{name}.pem", tmp_path / f"{name}.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            subj or f"/CN={name}",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    return cert, key


@pytest.fixture
def tls_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Path]]:
    if shutil.which("openssl") is None:
        pytest.skip("openssl CLI not available to generate test certificates")
    served, served_key = _gen_cert(tmp_path, "served")
    other, _ = _gen_cert(tmp_path, "other")
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            hits.append(f"{self.command} {self.path} {self.headers.get('Authorization', '')}")
            data = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._reply()

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._reply()

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(served), str(served_key))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    yield {"served": served, "other": other, "port": Path(str(port)), "hits": Path()}
    server.shutdown()
    server.server_close()


def test_pinned_call_matches_and_mismatch_is_refused(
    tls_agent: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"https://127.0.0.1:{tls_agent['port']}/x"
    good = tls_agent["served"].read_text()
    bad = tls_agent["other"].read_text()
    assert reg._request(url, method="POST", body={}, token="t", pin=good) == {}
    with pytest.raises(reg.RegistrationError, match="cannot reach"):
        reg._request(url, method="POST", body={}, token="t", pin=bad)
    # The status GET is pinned too: a different certificate is refused.
    cfg = reg.load_config(FULL_VARS)
    assert cfg is not None
    monkeypatch.setattr(reg, "AGENT_URL_TEMPLATE", f"https://127.0.0.1:{tls_agent['port']}")
    with pytest.raises(reg.RegistrationError, match="cannot reach"):
        reg.get_status(cfg, bad)


def test_pin_must_be_a_certificate(tmp_path: Path) -> None:
    with pytest.raises(reg.RegistrationError):
        reg.load_pin("")
    with pytest.raises(reg.RegistrationError, match="cannot read"):
        reg.load_pin(str(tmp_path / "missing.pem"))
    empty = tmp_path / "empty.pem"
    empty.write_text("")
    with pytest.raises(reg.RegistrationError, match="not a PEM"):
        reg.load_pin(str(empty))


def test_main_without_pin_fails_closed(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(FULL_VARS))
    assert reg.main([]) == 1
    assert "--agent-cert" in capsys.readouterr().err
    assert fake.requests == []


def test_post_script_fetches_cert_over_ssh_and_passes_path() -> None:
    text = (SCRIPT.parent / "console-connector-post-terraform.sh").read_text()
    assert 'remote_cmd "${ip_address}" "openssl s_client' in text
    assert '--agent-cert "$AGENT_CERT"' in text
    assert "mktemp" in text and 'rm -f "$WAIT_ERR" "$CURL_ERR" "$AGENT_CERT"' in text


# --- deregistration on destroy (#1629) ---


def _occm(
    agent_id: str, uri: str, status: str = "active", agent_status: str | None = None
) -> dict[str, Any]:
    """One listing entry. ``agent_status`` is the nested real status (default: same as outer).

    Live, the outer ``status`` reads "active" for every agent and ``agent.status`` is the real one.
    """
    return {
        "agent": {"agentId": agent_id, "name": "default", "status": agent_status or status},
        "status": status,
        "primaryCallbackUri": uri,
    }


def test_agents_at_address_matching() -> None:
    listing = {
        "occms": [
            _occm("agent-a1clients", "https://192.0.2.5:443/occm"),
            _occm("agent-b2clients", "192.0.2.50"),
            _occm("agent-c3clients", "http://192.0.2.5"),
            {"agent": {}, "primaryCallbackUri": "https://192.0.2.5"},
        ]
    }
    assert reg.agents_at_address(listing, "192.0.2.5") == [
        ("agent-a1clients", "active"),
        ("agent-c3clients", "active"),
    ]
    assert reg.agents_at_address(listing, "192.0.2.50") == [("agent-b2clients", "active")]
    assert reg.agents_at_address(listing, "") == []


def test_agents_at_address_tolerates_shapes() -> None:
    occm = _occm("agent-a1clients", "https://192.0.2.5")
    expected = [("agent-a1clients", "active")]
    assert reg.agents_at_address([{"occms": [occm]}], "192.0.2.5") == expected
    assert reg.agents_at_address([occm], "192.0.2.5") == expected
    assert reg.agents_at_address("junk", "192.0.2.5") == []


def test_deregister_happy_path(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5:443")]}
    msg = reg.deregister(reg.load_config(FULL_VARS))
    assert "agent-a1clients" in msg
    assert [(r[0], r[1]) for r in fake.requests] == [
        ("POST", "/oauth/token"),
        ("GET", "/tenancy/account"),
        ("GET", "/agents-mgmt/list-connectors/acc-1"),
        ("GET", "/agents-mgmt/list-connectors/acc-1"),
        ("DELETE", "/agents-mgmt/agent/agent-a1clients"),
    ]
    assert fake.requests[-1][2] == f"Bearer {TOKEN}"


def test_deregister_delete_sends_tenancy_header(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5:443")]}
    reg.deregister(reg.load_config(FULL_VARS))
    assert fake.headers[-1]["x-tenancy-account-id"] == "acc-1"


def test_deregister_removes_all_at_address_only(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-a1clients", "https://192.0.2.5", "inactive"),
            _occm("agent-b2clients", "https://192.0.2.5", "active"),
            _occm("agent-c3clients", "https://192.0.2.50"),
        ]
    }
    reg.deregister(reg.load_config(FULL_VARS))
    deleted = [r[1] for r in fake.requests if r[0] == "DELETE"]
    assert deleted == [
        "/agents-mgmt/agent/agent-a1clients",
        "/agents-mgmt/agent/agent-b2clients",
    ]


def test_deregister_no_match_deletes_nothing(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-c3clients", "https://192.0.2.50")]}
    assert "nothing to do" in reg.deregister(reg.load_config(FULL_VARS))
    assert not [r for r in fake.requests if r[0] == "DELETE"]


def test_deregister_configured_account_skips_account_lookup(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5")]}
    cfg = reg.load_config({**FULL_VARS, "console_account_id": "acc-1"})
    reg.deregister(cfg)
    assert "/tenancy/account" not in [r[1] for r in fake.requests]
    assert "/agents-mgmt/list-connectors/acc-1" in [r[1] for r in fake.requests]


def test_deregister_refused_names_agent(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5")]}
    fake.delete_status = 403
    with pytest.raises(reg.RegistrationError, match=r"agent-a1clients.*Agents > Manage agents"):
        reg.deregister(reg.load_config(FULL_VARS))
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(FULL_VARS))
    assert reg.main(["--remove"]) == 1
    out = capsys.readouterr()
    assert "agent-a1clients" in out.err
    for secret in (SECRET, "cid", TOKEN):
        assert secret not in out.out + out.err.replace("agent-a1clients", "")


def _list_count(fake: FakeConsole) -> int:
    return len([r for r in fake.requests if r[0] == "GET" and "list-connectors" in r[1]])


def test_deregister_waits_for_active_agent_to_go_inactive(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "active")]}
    fake.inactive_from_list = 4
    msg = reg.deregister(reg.load_config(FULL_VARS))
    assert "agent-a1clients" in msg
    assert _list_count(fake) == 4
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-a1clients"]
    # The delete comes after the last list.
    assert fake.requests[-1][0] == "DELETE"


def test_deregister_deletes_nested_inactive_agent_without_waiting(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [_occm("agent-a1clients", "https://192.0.2.5", "active", "inactive")]
    }
    reg.deregister(reg.load_config(FULL_VARS))
    assert _list_count(fake) == 1
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-a1clients"]


def test_deregister_deletes_nested_pending_agent_without_waiting(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [_occm("agent-a1clients", "https://192.0.2.5", "active", "pending")]
    }
    reg.deregister(reg.load_config(FULL_VARS))
    assert _list_count(fake) == 1
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-a1clients"]


def test_deregister_waits_on_nested_active_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "active", "active")]}
    fake.inactive_from_list = 3
    reg.deregister(reg.load_config(FULL_VARS))
    assert _list_count(fake) == 3
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-a1clients"]


def test_deregister_fallback_deletes_nested_pending_agent(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [_occm("agent-a1clients", "https://192.0.2.5", "active", "pending")]
    }
    reg.deregister(reg.load_config(REIP_VARS))
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-a1clients"]


def test_deregister_does_not_wait_for_inactive_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "inactive")]}
    reg.deregister(reg.load_config(FULL_VARS))
    assert _list_count(fake) == 1


def test_deregister_wait_timeout_names_agent_and_tries_the_rest(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-a1clients", "https://192.0.2.5", "active"),
            _occm("agent-b2clients", "https://192.0.2.5", "inactive"),
        ]
    }
    fake.inactive_from_list = None
    with pytest.raises(reg.RegistrationError) as err:
        reg.deregister(reg.load_config(FULL_VARS))
    text = str(err.value)
    assert "agent-a1clients" in text
    assert "still active" in text
    assert "Agents > Manage agents" in text
    assert "agent-b2clients" in text  # reported as removed
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-b2clients"]
    assert _list_count(fake) <= 1 + int(
        reg.AGENT_INACTIVE_TIMEOUT / reg.AGENT_INACTIVE_POLL_INTERVAL
    )
    for secret in (SECRET, TOKEN):
        assert secret not in text


def test_deregister_handler_timeout_outlasts_the_inactive_wait() -> None:
    """The on_destroy handler must outlast the script's wait, or it is killed unreported (#1966)."""
    manifest = yaml.safe_load((SCRIPT.parents[1] / "blueprint.yaml").read_text())
    handlers = {h["name"]: h for h in manifest["events"]["on_destroy"]}
    timeout = handlers["console-connector-deregister"]["timeout"]
    assert timeout >= reg.AGENT_INACTIVE_TIMEOUT + 120


def test_deregister_one_failed_delete_does_not_stop_the_others(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-a1clients", "https://192.0.2.5", "inactive"),
            _occm("agent-b2clients", "https://192.0.2.5", "inactive"),
            _occm("agent-c3clients", "https://192.0.2.5", "inactive"),
        ]
    }
    fake.delete_fail_ids = {"agent-a1clients", "agent-b2clients"}
    with pytest.raises(reg.RegistrationError) as err:
        reg.deregister(reg.load_config(FULL_VARS))
    text = str(err.value)
    assert text.count("Agents > Manage agents") == 2
    assert "Remove agent agent-a1clients" in text
    assert "Remove agent agent-b2clients" in text
    assert len(_delete_paths(fake)) == 3
    assert "removed Console agent(s): agent-c3clients" in text


def test_deregister_agent_vanishing_while_waiting_counts_as_removed(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "active")]}
    fake.inactive_from_list = None
    fake.vanish_from_list = 2
    fake.vanish_ids = {"agent-a1clients"}
    msg = reg.deregister(reg.load_config(FULL_VARS))
    assert "agent-a1clients" in msg
    assert "already gone" in msg
    assert _delete_paths(fake) == []


def test_deregister_fallback_never_waits_on_an_active_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "active")]}
    reg.deregister(reg.load_config(REIP_VARS))
    assert _list_count(fake) == 1
    assert _delete_paths(fake) == []


def test_main_remove_skips_without_inputs(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps({"ip_address": "192.0.2.5"}))
    assert reg.main(["--remove"]) == 0
    assert fake.requests == []
    assert "Deregistration skipped" in capsys.readouterr().out


def test_main_remove_partial_inputs_fail(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    partial = {"ip_address": "192.0.2.5", "console_client_id": "cid"}
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(partial))
    assert reg.main(["--remove"]) == 1
    assert fake.requests == []
    assert "console_client_secret" in capsys.readouterr().err


def test_main_remove_needs_no_agent_cert(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5")]}
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(FULL_VARS))
    assert reg.main(["--remove"]) == 0
    assert "removed Console agent(s): agent-a1clients" in capsys.readouterr().out


# --- Deregistration after a re-IP (#1954) ---

REIP_VARS: dict[str, Any] = {
    **FULL_VARS,
    "ip_address": "192.0.2.7",
    "deployed_inputs": {"ip_address": "192.0.2.5"},
}


def _delete_paths(fake: FakeConsole) -> list[str]:
    return [path for method, path, _, _ in fake.requests if method == "DELETE"]


def test_load_config_reads_deployed_ip() -> None:
    assert reg.load_config(REIP_VARS).deployed_ip == "192.0.2.5"
    assert reg.load_config(FULL_VARS).deployed_ip == ""
    assert reg.load_config({**FULL_VARS, "deployed_inputs": "x"}).deployed_ip == ""


def test_deregister_falls_back_to_deployed_address_for_inactive_agent(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "inactive")]}
    msg = reg.deregister(reg.load_config(REIP_VARS))
    assert "agent-a1clients" in msg
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-a1clients"]


def test_deregister_fallback_never_deletes_an_active_agent(
    fake: FakeConsole, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "active")]}
    msg = reg.deregister(reg.load_config(REIP_VARS))
    assert _delete_paths(fake) == []
    assert "192.0.2.5" in msg
    assert "agent-a1clients" in msg
    assert "never removed" in msg
    assert "Agents > Manage agents" in warnings_file.read_text()


def test_deregister_fallback_treats_status_case_insensitively(fake: FakeConsole) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "ACTIVE")]}
    reg.deregister(reg.load_config(REIP_VARS))
    assert _delete_paths(fake) == []


def test_deregister_configured_address_wins_over_deployed(fake: FakeConsole) -> None:
    fake.connectors = {
        "occms": [
            _occm("agent-new1clients", "https://192.0.2.7", "inactive"),
            _occm("agent-a1clients", "https://192.0.2.5", "inactive"),
        ]
    }
    reg.deregister(reg.load_config(REIP_VARS))
    assert _delete_paths(fake) == ["/agents-mgmt/agent/agent-new1clients"]


def test_deregister_without_a_recorded_address_warns(
    fake: FakeConsole, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    fake.connectors = {"occms": [_occm("agent-c3clients", "https://192.0.2.50")]}
    msg = reg.deregister(reg.load_config(FULL_VARS))
    assert "192.0.2.5" in msg
    assert "no deployed address was recorded" in msg
    assert _delete_paths(fake) == []
    record = json.loads(warnings_file.read_text().splitlines()[0])
    assert record["source"] == "console-connector"
    assert "Agents > Manage agents" in record["message"]


def test_deregister_names_both_addresses_when_nothing_matches(fake: FakeConsole) -> None:
    msg = reg.deregister(reg.load_config(REIP_VARS))
    assert "192.0.2.7 or 192.0.2.5" in msg
    assert _delete_paths(fake) == []


def test_deregister_same_deployed_address_searches_once_without_warning(
    fake: FakeConsole, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    same = {**FULL_VARS, "deployed_inputs": {"ip_address": "192.0.2.5"}}
    msg = reg.deregister(reg.load_config(same))
    assert " or " not in msg
    assert not warnings_file.exists()


def test_main_remove_uses_deployed_address(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.connectors = {"occms": [_occm("agent-a1clients", "https://192.0.2.5", "inactive")]}
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(REIP_VARS))
    assert reg.main(["--remove"]) == 0
    out = capsys.readouterr()
    assert "removed Console agent(s): agent-a1clients" in out.out
    for secret in (SECRET, TOKEN):
        assert secret not in out.out + out.err


# --- Fetching the latest installer from the Console (#1948) ---

SAS = "sv=2024&sig=SASSECRET123"
VERSION = "4.13.0"
INSTALLER = f"netapp-console-agent-{VERSION}"
CONSOLE_VARS: dict[str, Any] = {**FULL_VARS, "console_account_id": "acc-1"}
MIRROR_VARS: dict[str, Any] = {
    "console_agent_url_base": "https://mirror.example.com/cc",
    "console_agent_installer": INSTALLER,
    "console_agent_sha256": "0" * 64,
}


def _release(version: str, **over: Any) -> dict[str, Any]:
    item = {
        "id": f"rel-{version}",
        "releaseType": "STANDARD_RESTRICTED_INSTALLER",
        "releaseVersion": version,
        "state": "ACTIVE",
        "checksum": "not-the-bundle-digest",
    }
    item.update(over)
    return item


def test_installer_source_choices() -> None:
    assert reg.installer_source({**MIRROR_VARS}) == "mirror"
    assert reg.installer_source({**MIRROR_VARS, **FULL_VARS}) == "mirror"
    assert reg.installer_source({**FULL_VARS}) == "console"
    with pytest.raises(reg.RegistrationError, match="console_agent_sha256"):
        reg.installer_source(
            {"console_agent_url_base": "https://x", "console_agent_installer": "i"}
        )
    with pytest.raises(reg.RegistrationError, match="console_client_secret"):
        reg.installer_source({"console_client_id": "cid", "console_admin_email": "a@example.com"})
    with pytest.raises(reg.RegistrationError, match="no installer source"):
        reg.installer_source({})


def test_pick_latest_release_orders_numerically_and_filters() -> None:
    listing = {
        "items": [
            _release("4.9.0"),
            _release("4.13.0"),
            _release("4.100.0", state="INACTIVE"),
            _release("5.0.0", releaseType="STANDARD_RESTRICTED_OVA"),
            _release("not-a-version"),
            {"releaseVersion": "9.9.9", "state": "ACTIVE"},
        ]
    }
    assert reg.pick_latest_release(listing)["releaseVersion"] == "4.13.0"


@pytest.mark.parametrize(
    "listing", [{"items": []}, {}, [], {"items": [_release("1.0", state="X")]}]
)
def test_pick_latest_release_empty_errors(listing: Any) -> None:
    with pytest.raises(reg.RegistrationError, match="no active agent installer"):
        reg.pick_latest_release(listing)


def test_release_lookup_and_signing_request(fake: FakeConsole) -> None:
    fake.releases = {"items": [_release(VERSION)]}
    fake.sign_response = {"signedUrl": f"{fake.base}/download/bundle.tar.gz?{SAS}"}  # type: ignore[attr-defined]
    listing = reg.list_releases(TOKEN)
    release = reg.pick_latest_release(listing)
    url = reg.sign_release_url(TOKEN, "acc-1", release["id"])
    assert url.endswith(SAS)
    method, path, auth, _ = fake.requests[0]
    query = urllib_parse_qs(path)
    assert (method, auth) == ("GET", f"Bearer {TOKEN}")
    assert query["filter"] == [reg.RELEASE_FILTER]
    assert "%20" in path and "+" not in path.split("?", 1)[1]
    method, path, auth, body = fake.requests[1]
    assert (method, path, auth) == (
        "PATCH",
        f"/gradual/agent/releases/rel-{VERSION}",
        f"Bearer {TOKEN}",
    )
    assert body == {"stateDesired": "SIGN_URL"}
    assert fake.headers[1]["x-organization-id"] == "acc-1"


def urllib_parse_qs(path: str) -> dict[str, list[str]]:
    from urllib.parse import parse_qs, urlsplit

    return parse_qs(urlsplit(path).query)


@pytest.mark.parametrize(
    "response", [{}, {"signedUrl": ""}, [], {"signedUrl": "ftp://x/y?sig=SASSECRET123"}]
)
def test_sign_release_url_rejects_missing_or_wrong_scheme(
    fake: FakeConsole, monkeypatch: pytest.MonkeyPatch, response: Any
) -> None:
    fake.sign_response = response
    monkeypatch.setattr(reg, "SIGNED_URL_SCHEME", "https")
    with pytest.raises(reg.RegistrationError) as err:
        reg.sign_release_url(TOKEN, "acc-1", "rel-1")
    assert "SASSECRET123" not in str(err.value)


def test_safe_url_drops_query() -> None:
    assert (
        reg.safe_url("https://h.example.com/p/a.tar.gz?sig=SASSECRET123#f")
        == "https://h.example.com/p/a.tar.gz"
    )


def test_download_sends_no_authorization_and_error_hides_sas(
    fake: FakeConsole, tmp_path: Path
) -> None:
    fake.bundle = b"payload"
    url = f"{fake.base}/download/bundle.tar.gz?{SAS}"  # type: ignore[attr-defined]
    dest = tmp_path / "b.tar.gz"
    reg.download(url, dest)
    assert dest.read_bytes() == b"payload"
    assert fake.download_auth == [""]
    fake.download_status = 403
    with pytest.raises(reg.RegistrationError) as err:
        reg.download(url, dest)
    assert "403" in str(err.value) and "SASSECRET123" not in str(err.value)


def test_download_connection_error_hides_sas(tmp_path: Path) -> None:
    with pytest.raises(reg.RegistrationError) as err:
        reg.download(f"http://127.0.0.1:1/x?{SAS}", tmp_path / "b")
    assert "SASSECRET123" not in str(err.value)


# --- bundle, digest and signature ---


@pytest.fixture
def signer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A test signing certificate whose identity the helper's pin is patched to expect."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl CLI not available to sign test installers")
    cert, key = _gen_cert(tmp_path, "signer", "/C=US/O=Test Signer, Inc/CN=Test Signer")
    monkeypatch.setattr(reg, "SIGNER_SUBJECT", ("C=US", "O=Test Signer, Inc", "CN=Test Signer"))
    monkeypatch.setattr(reg, "SIGNER_ISSUER", ("C=US", "O=Test Signer, Inc", "CN=Test Signer"))
    return {"cert": cert, "key": key}


def _bundle(
    tmp_path: Path,
    signer: dict[str, Path],
    *,
    body: bytes = b"#!/bin/sh\necho installer\n",
    digest: str = "",
    sign_body: bytes | None = None,
    cert: Path | None = None,
    extra: list[tarfile.TarInfo] | None = None,
    skip: str = "",
    top_dir: str = "",
) -> bytes:
    """Build a .tar.gz bundle laid out like the Console's.

    top_dir: wrap the files in this directory and add its directory entry, as tar does.
    """
    work = tmp_path / "bundle-src"
    work.mkdir(exist_ok=True)
    signed = work / "signed"
    signed.write_bytes(body if sign_body is None else sign_body)
    sig = work / "sig"
    subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(signer["key"]), "-out", str(sig), str(signed)],
        check=True,
        capture_output=True,
    )
    files = {
        INSTALLER: body,
        f"{INSTALLER}.sha256": (digest or hashlib.sha256(body).hexdigest()).encode()
        + f"  {INSTALLER}\n".encode(),
        f"{INSTALLER}.md5": b"d41d8cd98f00b204e9800998ecf8427e  x\n",
        f"{INSTALLER}.sig": sig.read_bytes(),
        "installer_signing.crt": (cert or signer["cert"]).read_bytes(),
    }
    buf = io.BytesIO()
    folder = top_dir or f"{INSTALLER}.77"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        if top_dir:
            entry = tarfile.TarInfo(top_dir)
            entry.type = tarfile.DIRTYPE
            entry.mode = 0o755
            tar.addfile(entry)
        for name, data in files.items():
            if name == skip:
                continue
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tar.addfile(info)
    return buf.getvalue()


def _write(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "bundle.tar.gz"
    path.write_bytes(data)
    return path


def test_extract_bundle_extracts_four_members_and_ignores_md5(
    tmp_path: Path, signer: dict[str, Path]
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    name = reg.extract_bundle(_write(tmp_path, _bundle(tmp_path, signer)), out)
    assert name == INSTALLER
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [INSTALLER, f"{INSTALLER}.sha256", f"{INSTALLER}.sig", "installer_signing.crt"]
    )


def test_extract_bundle_skips_a_top_level_directory_entry(
    tmp_path: Path, signer: dict[str, Path]
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    data = _bundle(tmp_path, signer, top_dir=INSTALLER)
    assert reg.extract_bundle(_write(tmp_path, data), out) == INSTALLER
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [INSTALLER, f"{INSTALLER}.sha256", f"{INSTALLER}.sig", "installer_signing.crt"]
    )


def test_extract_bundle_in_a_directory_still_rejects_symlink_installer(
    tmp_path: Path, signer: dict[str, Path]
) -> None:
    link = tarfile.TarInfo(f"{INSTALLER}/{INSTALLER}")
    link.type = tarfile.SYMTYPE
    link.linkname = "/etc/passwd"
    out = tmp_path / "out"
    out.mkdir()
    data = _bundle(tmp_path, signer, top_dir=INSTALLER, skip=INSTALLER, extra=[link])
    with pytest.raises(reg.RegistrationError, match="not a regular file"):
        reg.extract_bundle(_write(tmp_path, data), out)


@pytest.mark.parametrize(
    "missing", [INSTALLER, f"{INSTALLER}.sig", f"{INSTALLER}.sha256", "installer_signing.crt"]
)
def test_extract_bundle_missing_member(
    tmp_path: Path, signer: dict[str, Path], missing: str
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(reg.RegistrationError):
        reg.extract_bundle(_write(tmp_path, _bundle(tmp_path, signer, skip=missing)), out)


def test_extract_bundle_rejects_symlink_member(tmp_path: Path, signer: dict[str, Path]) -> None:
    link = tarfile.TarInfo(f"{INSTALLER}.77/{INSTALLER}.sig")
    link.type = tarfile.SYMTYPE
    link.linkname = "/etc/passwd"
    out = tmp_path / "out"
    out.mkdir()
    data = _bundle(tmp_path, signer, skip=f"{INSTALLER}.sig", extra=[link])
    with pytest.raises(reg.RegistrationError, match="not a regular file"):
        reg.extract_bundle(_write(tmp_path, data), out)


def test_extract_bundle_rejects_traversal_member(tmp_path: Path, signer: dict[str, Path]) -> None:
    evil = tarfile.TarInfo("../evil")
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(reg.RegistrationError, match="unsafe path"):
        reg.extract_bundle(_write(tmp_path, _bundle(tmp_path, signer, extra=[evil])), out)
    assert not (tmp_path / "evil").exists()


def test_extract_bundle_rejects_a_non_archive(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(reg.RegistrationError, match="cannot read"):
        reg.extract_bundle(_write(tmp_path, b"not a tarball"), out)


def test_check_sha256_match_mismatch_and_malformed(tmp_path: Path) -> None:
    installer = tmp_path / INSTALLER
    installer.write_bytes(b"abc")
    good = hashlib.sha256(b"abc").hexdigest()
    digest_file = tmp_path / "d.sha256"
    digest_file.write_text(f"{good.upper()}  {INSTALLER}\n")
    assert reg.check_sha256(installer, digest_file) == good
    digest_file.write_text("0" * 64 + "\n")
    with pytest.raises(reg.RegistrationError, match="does not match"):
        reg.check_sha256(installer, digest_file)
    for bad in ("", "zz", "a" * 63):
        digest_file.write_text(bad)
        with pytest.raises(reg.RegistrationError, match="SHA-256 digest"):
            reg.check_sha256(installer, digest_file)


def _extracted(tmp_path: Path, signer: dict[str, Path], **kw: Any) -> Path:
    out = tmp_path / "ex"
    out.mkdir(exist_ok=True)
    reg.extract_bundle(_write(tmp_path, _bundle(tmp_path, signer, **kw)), out)
    return out


def test_verify_signature_good_returns_key_fingerprint(
    tmp_path: Path, signer: dict[str, Path]
) -> None:
    out = _extracted(tmp_path, signer)
    fingerprint = reg.verify_signature(
        out / INSTALLER, out / f"{INSTALLER}.sig", out / "installer_signing.crt"
    )
    assert len(fingerprint) == 64
    assert (
        reg.verify_signature(
            out / INSTALLER,
            out / f"{INSTALLER}.sig",
            out / "installer_signing.crt",
            fingerprint.upper(),
        )
        == fingerprint
    )


def test_verify_signature_rejects_tampered_installer(
    tmp_path: Path, signer: dict[str, Path]
) -> None:
    out = _extracted(tmp_path, signer, sign_body=b"something else")
    with pytest.raises(reg.RegistrationError, match="does not verify"):
        reg.verify_signature(
            out / INSTALLER, out / f"{INSTALLER}.sig", out / "installer_signing.crt"
        )


def test_verify_signature_rejects_wrong_identity(
    tmp_path: Path, signer: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _extracted(tmp_path, signer)
    monkeypatch.setattr(reg, "SIGNER_SUBJECT", ("C=US", "CN=Someone Else"))
    with pytest.raises(reg.RegistrationError, match="not signed by the expected"):
        reg.verify_signature(
            out / INSTALLER, out / f"{INSTALLER}.sig", out / "installer_signing.crt"
        )
    monkeypatch.setattr(reg, "SIGNER_SUBJECT", ("C=US", "O=Test Signer, Inc", "CN=Test Signer"))
    monkeypatch.setattr(reg, "SIGNER_ISSUER", ("C=US", "CN=Other CA"))
    with pytest.raises(reg.RegistrationError, match="not signed by the expected"):
        reg.verify_signature(
            out / INSTALLER, out / f"{INSTALLER}.sig", out / "installer_signing.crt"
        )


def test_verify_signature_rejects_wrong_key_pin(tmp_path: Path, signer: dict[str, Path]) -> None:
    out = _extracted(tmp_path, signer)
    with pytest.raises(
        reg.RegistrationError,
        match="does not match console_agent_signing_key_sha256; NetApp may have rotated",
    ):
        reg.verify_signature(
            out / INSTALLER, out / f"{INSTALLER}.sig", out / "installer_signing.crt", "0" * 64
        )


def test_verify_signature_without_openssl_fails(
    tmp_path: Path, signer: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _extracted(tmp_path, signer)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(reg.RegistrationError, match="cannot run openssl"):
        reg.verify_signature(
            out / INSTALLER, out / f"{INSTALLER}.sig", out / "installer_signing.crt"
        )


# --- end to end ---


def _serve_release(fake: FakeConsole, bundle: bytes) -> None:
    fake.releases = {"items": [_release("4.12.0"), _release(VERSION)]}
    fake.sign_response = {"signedUrl": f"{fake.base}/download/bundle.tar.gz?{SAS}"}  # type: ignore[attr-defined]
    fake.bundle = bundle


def test_main_fetch_installer_end_to_end(
    tmp_path: Path,
    fake: FakeConsole,
    signer: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    body = b"#!/bin/sh\necho installer\n"
    _serve_release(fake, _bundle(tmp_path, signer, body=body))
    out = tmp_path / "dl"
    out.mkdir()
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(CONSOLE_VARS))
    assert reg.main(["--fetch-installer", str(out)]) == 0
    captured = capsys.readouterr()
    assert captured.out == f"console {hashlib.sha256(body).hexdigest()} {INSTALLER}\n"
    for secret in (SECRET, TOKEN, SAS, "SASSECRET123"):
        assert secret not in captured.out + captured.err
    assert [p.name for p in out.iterdir()] == [INSTALLER]
    assert (out / INSTALLER).read_bytes() == body
    assert fake.download_auth == [""]
    assert fake.headers[2]["x-organization-id"] == "acc-1"


def test_main_fetch_installer_tampered_leaves_nothing(
    tmp_path: Path,
    fake: FakeConsole,
    signer: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _serve_release(fake, _bundle(tmp_path, signer, sign_body=b"other"))
    out = tmp_path / "dl"
    out.mkdir()
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(CONSOLE_VARS))
    assert reg.main(["--fetch-installer", str(out)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "does not verify" in captured.err
    assert "SASSECRET123" not in captured.err
    assert list(out.iterdir()) == []


def test_main_fetch_installer_digest_mismatch_fails(
    tmp_path: Path,
    fake: FakeConsole,
    signer: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _serve_release(fake, _bundle(tmp_path, signer, digest="1" * 64))
    out = tmp_path / "dl"
    out.mkdir()
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(CONSOLE_VARS))
    assert reg.main([f"--fetch-installer={out}"]) == 1
    assert "does not match" in capsys.readouterr().err
    assert list(out.iterdir()) == []


def test_main_fetch_installer_mirror_makes_no_request(
    tmp_path: Path,
    fake: FakeConsole,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps({**CONSOLE_VARS, **MIRROR_VARS}))
    assert reg.main(["--fetch-installer", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "mirror\n"
    assert fake.requests == []


def test_main_fetch_installer_needs_a_source(
    tmp_path: Path,
    fake: FakeConsole,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps({"ip_address": "192.0.2.5"}))
    assert reg.main(["--fetch-installer", str(tmp_path)]) == 1
    assert "no installer source" in capsys.readouterr().err
    assert fake.requests == []


def test_main_fetch_installer_rejects_malformed_key_pin(
    tmp_path: Path,
    fake: FakeConsole,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pvars = {**CONSOLE_VARS, "console_agent_signing_key_sha256": "xyz"}
    monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", json.dumps(pvars))
    assert reg.main(["--fetch-installer", str(tmp_path)]) == 1
    assert "64 hex" in capsys.readouterr().err
    assert fake.requests == []


def test_post_script_runs_fetch_before_ssh_and_cleans_up() -> None:
    text = (SCRIPT.parent / "console-connector-post-terraform.sh").read_text()
    assert text.index("--fetch-installer") < text.index("--- Phase 1")
    assert "if ! FETCH_RESULT=$(python3" in text
    assert 'rm -rf "${INSTALLER_DIR}"' in text


def test_site_explicit_console_site_wins_over_vm_name() -> None:
    cfg = reg.load_config({**FULL_VARS, "console_site": "site1"})
    assert cfg.site == "site1"


def test_site_defaults_to_vm_name_when_console_site_empty() -> None:
    cfg = reg.load_config({**FULL_VARS, "console_site": ""})
    assert cfg.site == "agent1"


def test_site_is_default_without_vm_name_or_console_site() -> None:
    vars_ = {k: v for k, v in FULL_VARS.items() if k != "vm_name"}
    assert reg.load_config(vars_).site == "default"
