"""Tests for the AIQUM initial setup script.

The script ``blueprints/aiqum/scripts/aiqum-initial-setup.py`` is a standalone
Python file (not a package module), so we import it via ``importlib`` using
its filesystem path. Since #644 the script is stdlib-only -- the tests mock
the inline ``AIQUMClient`` (and, at a lower level, ``urllib.request.urlopen``)
instead of ``requests.*``.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import importlib.util
import io
import json
import shutil
import smtplib
import socket
import ssl
import struct
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, create_autospec, patch
from urllib.error import HTTPError, URLError

import pytest

# ---------------------------------------------------------------------------
# Import the standalone script as a module
# ---------------------------------------------------------------------------
SCRIPT_PATH = (
    Path(__file__).resolve().parents[2]
    / "blueprints"
    / "aiqum"
    / "scripts"
    / "aiqum-initial-setup.py"
)

spec = importlib.util.spec_from_file_location("aiqum_initial_setup", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
aiqum_setup = importlib.util.module_from_spec(spec)
sys.modules["aiqum_initial_setup"] = aiqum_setup
spec.loader.exec_module(aiqum_setup)

# Re-export for convenience
AIQUMClient = aiqum_setup.AIQUMClient
create_alert = aiqum_setup.create_alert
load_config = aiqum_setup.load_config
make_ssl_context = aiqum_setup.make_ssl_context
make_pinned_context = aiqum_setup.make_pinned_context
send_test_email = aiqum_setup.send_test_email
DEFAULT_ALERT_SEVERITIES = aiqum_setup.DEFAULT_ALERT_SEVERITIES
DEFAULT_ALERT_EVENT_TYPES = aiqum_setup.DEFAULT_ALERT_EVENT_TYPES


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------
BASE_URL = "https://198.51.100.50"


@pytest.fixture(autouse=True)
def _pinned_certificate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give ``main()`` a certificate file and a stand-in context (the client is mocked)."""
    monkeypatch.setenv("AIQUM_CA_PEM_FILE", "/nonexistent/aiqum.pem")
    monkeypatch.setattr(aiqum_setup, "make_pinned_context", lambda _pem: MagicMock())


def _make_client() -> Any:
    """Build a real AIQUMClient instance for unit tests that mock urlopen."""
    return AIQUMClient(BASE_URL, "umadmin", "secret", make_ssl_context())


def _mock_urlopen_response(status: int = 200, body: bytes = b"") -> MagicMock:
    """Build a context-manager mock that mimics urlopen's return value."""
    resp = MagicMock()
    resp.status = status
    resp.read.return_value = body
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=resp)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


def _make_config(alert_email: str = "") -> dict[str, Any]:
    """Build a minimal config dict for main()."""
    return {
        "ip_address": "198.51.100.50",
        "aiqum_admin_password": "newpass",
        "aiqum_admin_user": "umadmin",
        "aiqum_admin_email": "admin@example.com",
        "smtp_server": "smtp.example.com",
        "smtp_port": 587,
        "smtp_user": "aiqum",
        "smtp_password": "smtppass",
        "ontap_cluster_ip": "192.0.2.220",
        "ontap_admin_user": "admin",
        "ontap_admin_password": "ontappass",
        "aiqum_alert_email": alert_email,
    }


def _http_error(code: int, body: bytes = b"") -> HTTPError:
    """Build an HTTPError whose .read() returns ``body``."""
    err = HTTPError(
        url=BASE_URL + "/x",
        code=code,
        msg="err",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(body),
    )
    return err


# ---------------------------------------------------------------------------
# Tests: AIQUMClient
# ---------------------------------------------------------------------------
class TestAIQUMClient:
    """Tests for the inline stdlib HTTP client."""

    def test_basic_auth_header_encoded_correctly(self) -> None:
        """Constructor encodes ``user:password`` as Basic auth."""
        client = AIQUMClient(BASE_URL, "bob", "hunter2", make_ssl_context())
        header = client._auth_header
        assert header.startswith("Basic ")
        decoded = base64.b64decode(header.split(" ", 1)[1]).decode("ascii")
        assert decoded == "bob:hunter2"

    def test_set_auth_re_encodes_header(self) -> None:
        """set_auth replaces the Authorization header with new credentials."""
        client = AIQUMClient(BASE_URL, "bob", "old", make_ssl_context())
        client.set_auth("bob", "new")
        decoded = base64.b64decode(client._auth_header.split(" ", 1)[1]).decode("ascii")
        assert decoded == "bob:new"

    def test_get_with_params_builds_query_string(self) -> None:
        """GET with params appends ``?key=value`` to the URL."""
        client = _make_client()
        mock_urlopen = MagicMock(return_value=_mock_urlopen_response(200, b"{}"))
        with patch("aiqum_initial_setup.urlopen", mock_urlopen):
            code, body = client.get(
                "/api/management-server/admin/options",
                params={"option": "autosupport.enabled"},
            )

        req = mock_urlopen.call_args.args[0]
        assert code == 200
        assert body == {}
        assert "?option=autosupport.enabled" in req.full_url
        assert req.get_method() == "GET"

    def test_post_serializes_json_body(self) -> None:
        """POST serializes the body to JSON bytes and sets Content-Type."""
        client = _make_client()
        mock_urlopen = MagicMock(return_value=_mock_urlopen_response(201, b'{"ok":true}'))
        with patch("aiqum_initial_setup.urlopen", mock_urlopen):
            code, body = client.post("/api/foo", body={"x": 1})

        req = mock_urlopen.call_args.args[0]
        assert code == 201
        assert body == {"ok": True}
        assert req.data == json.dumps({"x": 1}).encode("utf-8")
        assert req.get_header("Content-type") == "application/json"
        assert req.get_method() == "POST"

    def test_put_uses_put_method_and_custom_content_type(self) -> None:
        """PUT with a custom content type forwards the header."""
        client = _make_client()
        mock_urlopen = MagicMock(return_value=_mock_urlopen_response(204, b""))
        with patch("aiqum_initial_setup.urlopen", mock_urlopen):
            code, body = client.put("/api/foo", body={"k": "v"}, content_type=aiqum_setup.HAL_JSON)

        req = mock_urlopen.call_args.args[0]
        assert code == 204
        assert body == {}
        assert req.get_method() == "PUT"
        assert req.get_header("Content-type") == aiqum_setup.HAL_JSON

    def test_swallows_http_error_returns_status_and_body(self) -> None:
        """HTTPError is captured; code and parsed body are returned."""
        client = _make_client()
        with patch(
            "aiqum_initial_setup.urlopen",
            side_effect=_http_error(401, b'{"error":"nope"}'),
        ):
            code, body = client.get("/api/management-server/admin/options")

        assert code == 401
        assert body == {"error": "nope"}

    def test_non_json_error_body_returned_as_raw(self) -> None:
        """Non-JSON error bodies are returned under ``_raw`` instead of crashing."""
        client = _make_client()
        with patch(
            "aiqum_initial_setup.urlopen",
            side_effect=_http_error(500, b"oops not json"),
        ):
            code, body = client.get("/api/foo")

        assert code == 500
        assert body == {"_raw": "oops not json"}

    def test_empty_response_body_returns_empty_dict(self) -> None:
        """A 204 with no body returns ``(204, {})``."""
        client = _make_client()

        with patch(
            "aiqum_initial_setup.urlopen",
            return_value=_mock_urlopen_response(204, b""),
        ):
            code, body = client.post("/api/foo", body={"x": 1})

        assert code == 204
        assert body == {}

    def test_authorization_header_sent_on_request(self) -> None:
        """Every request carries the Basic auth header."""
        client = _make_client()
        mock_urlopen = MagicMock(return_value=_mock_urlopen_response(200, b"{}"))
        with patch("aiqum_initial_setup.urlopen", mock_urlopen):
            client.get("/api/foo")

        req = mock_urlopen.call_args.args[0]
        auth = req.get_header("Authorization")
        assert auth is not None
        assert auth.startswith("Basic ")

    def test_uses_client_timeout_by_default(self) -> None:
        """A request without its own timeout uses the client's timeout."""
        client = AIQUMClient(BASE_URL, "umadmin", "secret", make_ssl_context(), timeout=7)
        mock_urlopen = MagicMock(return_value=_mock_urlopen_response(200, b"{}"))
        with patch("aiqum_initial_setup.urlopen", mock_urlopen):
            client.post("/api/foo", body={})

        assert mock_urlopen.call_args.kwargs["timeout"] == 7

    def test_post_timeout_overrides_client_timeout(self) -> None:
        """A per-call timeout on POST replaces the client's timeout (#1167)."""
        client = AIQUMClient(BASE_URL, "umadmin", "secret", make_ssl_context(), timeout=7)
        mock_urlopen = MagicMock(return_value=_mock_urlopen_response(201, b"{}"))
        with patch("aiqum_initial_setup.urlopen", mock_urlopen):
            client.post("/api/foo", body={}, timeout=99)

        assert mock_urlopen.call_args.kwargs["timeout"] == 99


# ---------------------------------------------------------------------------
# Tests: load_config
# ---------------------------------------------------------------------------
class TestLoadConfig:
    """Tests for the env-var-driven config loader."""

    def test_returns_parsed_json_when_env_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """INFRAFOUNDRY_PACKAGE_VARS set to JSON returns the parsed dict."""
        monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", '{"foo": 1, "bar": "baz"}')
        result = load_config()
        assert result == {"foo": 1, "bar": "baz"}

    def test_raises_when_env_unset(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Missing INFRAFOUNDRY_PACKAGE_VARS raises RuntimeError."""
        monkeypatch.delenv("INFRAFOUNDRY_PACKAGE_VARS", raising=False)
        with pytest.raises(RuntimeError, match="INFRAFOUNDRY_PACKAGE_VARS"):
            load_config()

    def test_raises_when_env_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Empty INFRAFOUNDRY_PACKAGE_VARS raises RuntimeError."""
        monkeypatch.setenv("INFRAFOUNDRY_PACKAGE_VARS", "")
        with pytest.raises(RuntimeError, match="foundry infra apply"):
            load_config()


# ---------------------------------------------------------------------------
# Tests: create_alert function
# ---------------------------------------------------------------------------
class TestCreateAlert:
    """Tests for the ``create_alert`` helper."""

    def test_returns_true_on_201(self) -> None:
        """Successful creation (201) returns True."""
        client = create_autospec(AIQUMClient, instance=True)
        client.post.return_value = (201, {})
        assert create_alert(client, "My Alert", "user@example.com") is True
        client.post.assert_called_once()

    def test_returns_true_on_200(self) -> None:
        """Some API versions return 200; should also succeed."""
        client = create_autospec(AIQUMClient, instance=True)
        client.post.return_value = (200, {})
        assert create_alert(client, "My Alert", "user@example.com") is True

    def test_returns_true_on_409_already_exists(self, capsys: pytest.CaptureFixture[str]) -> None:
        """409 means the alert already exists -- treated as success."""
        client = create_autospec(AIQUMClient, instance=True)
        client.post.return_value = (409, {})
        assert create_alert(client, "My Alert", "user@example.com") is True
        assert "already exists" in capsys.readouterr().out

    def test_returns_false_on_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Non-success status codes return False and print a message."""
        client = create_autospec(AIQUMClient, instance=True)
        client.post.return_value = (500, {})
        assert create_alert(client, "My Alert", "user@example.com") is False
        assert "Failed to create alert: 500" in capsys.readouterr().out

    def test_payload_structure(self) -> None:
        """The POST payload matches the expected AIQUM alert API structure."""
        client = create_autospec(AIQUMClient, instance=True)
        client.post.return_value = (201, {})

        create_alert(client, "Alerts to me@test.com", "me@test.com")

        args, kwargs = client.post.call_args
        # body is passed as a keyword arg in the rewrite
        payload = kwargs.get("body") if "body" in kwargs else args[1]

        assert payload["name"] == "Alerts to me@test.com"
        assert payload["enabled"] is True
        assert payload["action"]["notification"]["emails"] == ["me@test.com"]
        assert payload["action"]["notification"]["send_snmp_trap"] is False
        assert payload["resource"] == [{"type": "cluster", "include_all": True}]
        assert payload["event"]["severities"] == DEFAULT_ALERT_SEVERITIES
        assert payload["event"]["types"] == DEFAULT_ALERT_EVENT_TYPES

    def test_posts_to_correct_url(self) -> None:
        """The request targets the management-server alerts endpoint."""
        client = create_autospec(AIQUMClient, instance=True)
        client.post.return_value = (201, {})

        create_alert(client, "My Alert", "user@example.com")

        args, _ = client.post.call_args
        assert args[0] == "/api/management-server/alerts"


# ---------------------------------------------------------------------------
# Tests: send_test_email function
# ---------------------------------------------------------------------------
class TestSendTestEmail:
    """Tests for the ``send_test_email`` helper (unchanged by #644)."""

    def test_returns_true_on_success(self) -> None:
        """Successful send returns True."""
        config = _make_config("alerts@test.com")
        with patch("aiqum_initial_setup.smtplib.SMTP") as mock_smtp:
            mock_srv = MagicMock()
            mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_srv)
            mock_smtp.return_value.__exit__ = MagicMock(return_value=False)
            result = send_test_email(config, "alerts@test.com")

        assert result is True
        mock_srv.starttls.assert_called_once()
        mock_srv.login.assert_called_once_with("aiqum", "smtppass")
        mock_srv.send_message.assert_called_once()

    def test_returns_false_on_smtp_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        """SMTP failure returns False and prints error."""
        config = _make_config("alerts@test.com")
        with patch("aiqum_initial_setup.smtplib.SMTP") as mock_smtp:
            mock_smtp.return_value.__enter__ = MagicMock(
                side_effect=smtplib.SMTPException("connection refused")
            )
            mock_smtp.return_value.__exit__ = MagicMock(return_value=False)
            result = send_test_email(config, "alerts@test.com")

        assert result is False
        assert "SMTP error" in capsys.readouterr().out

    def test_uses_correct_smtp_settings(self) -> None:
        """SMTP connection uses server and port from config."""
        config = _make_config("alerts@test.com")
        with patch("aiqum_initial_setup.smtplib.SMTP") as mock_smtp:
            mock_srv = MagicMock()
            mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_srv)
            mock_smtp.return_value.__exit__ = MagicMock(return_value=False)
            send_test_email(config, "alerts@test.com")

        mock_smtp.assert_called_once_with("smtp.example.com", 587, timeout=30)


# ---------------------------------------------------------------------------
# Tests: main() integration for Step 7
# ---------------------------------------------------------------------------
def _make_mock_client(
    get_return: tuple[Any, ...] = (200, {}),
    post_return: tuple[Any, ...] = (201, {}),
    put_return: tuple[Any, ...] = (200, {}),
) -> Any:
    """Build a MagicMock that satisfies the AIQUMClient surface used by main()."""
    client = create_autospec(AIQUMClient, instance=True)
    client.get.return_value = get_return
    client.post.return_value = post_return
    client.put.return_value = put_return
    return client


class TestMainAlertStep:
    """Tests for Step 7 (alert creation) within ``main()``."""

    @patch("aiqum_initial_setup.send_test_email", return_value=True)
    @patch("aiqum_initial_setup.create_alert", return_value=True)
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_calls_create_alert_when_email_set(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        mock_create_alert: MagicMock,
        mock_send_test: MagicMock,
    ) -> None:
        """Step 7 calls create_alert when aiqum_alert_email is configured."""
        mock_load_config.return_value = _make_config("alerts@test.com")
        mock_client_cls.return_value = _make_mock_client()

        result = aiqum_setup.main()

        assert result == 0
        mock_create_alert.assert_called_once()
        args, _ = mock_create_alert.call_args
        # create_alert(client, name, email)
        assert args[1] == "Alerts to alerts@test.com"
        assert args[2] == "alerts@test.com"
        mock_send_test.assert_called_once()

    @patch("aiqum_initial_setup.create_alert")
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_skips_alert_when_email_empty(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        mock_create_alert: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Step 7 skips alert creation when aiqum_alert_email is empty."""
        mock_load_config.return_value = _make_config("")
        mock_client_cls.return_value = _make_mock_client()

        result = aiqum_setup.main()

        assert result == 0
        mock_create_alert.assert_not_called()
        assert "Skipping alert setup" in capsys.readouterr().out

    @patch("aiqum_initial_setup.create_alert")
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_skips_alert_when_email_missing(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        mock_create_alert: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Step 7 skips alert creation when aiqum_alert_email key is absent."""
        config = _make_config()
        del config["aiqum_alert_email"]
        mock_load_config.return_value = config
        mock_client_cls.return_value = _make_mock_client()

        result = aiqum_setup.main()

        assert result == 0
        mock_create_alert.assert_not_called()
        assert "Skipping alert setup" in capsys.readouterr().out

    @patch("aiqum_initial_setup.send_test_email")
    @patch("aiqum_initial_setup.create_alert", return_value=False)
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_returns_zero_when_alert_fails(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        mock_create_alert: MagicMock,
        mock_send_test: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """main() returns 0 even when alert creation fails (non-fatal)."""
        mock_load_config.return_value = _make_config("alerts@test.com")
        mock_client_cls.return_value = _make_mock_client()

        result = aiqum_setup.main()

        assert result == 0
        mock_create_alert.assert_called_once()
        mock_send_test.assert_not_called()
        assert "FAILED (non-fatal)" in capsys.readouterr().out


def _cluster_post_raising(exc: Exception) -> Any:
    """Build a ``client.post`` side effect that raises ``exc`` on the cluster add only."""

    def post(path: str, **kwargs: Any) -> tuple[int, dict[str, Any]]:
        if path == "/api/admin/datasources/clusters":
            raise exc
        return (201, {})

    return post


class TestMainClusterStep:
    """Tests for Step 5 (add ONTAP cluster) within ``main()`` (#1167)."""

    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_cluster_add_uses_long_timeout(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
    ) -> None:
        """Step 5 posts with CLUSTER_ADD_TIMEOUT, not the client's default."""
        mock_load_config.return_value = _make_config("")
        client = _make_mock_client()
        mock_client_cls.return_value = client

        aiqum_setup.main()

        cluster_calls = [
            c for c in client.post.call_args_list if c.args[0] == "/api/admin/datasources/clusters"
        ]
        assert len(cluster_calls) == 1
        assert cluster_calls[0].kwargs["timeout"] == aiqum_setup.CLUSTER_ADD_TIMEOUT
        assert aiqum_setup.CLUSTER_ADD_TIMEOUT > 86  # the slowest add observed

    @pytest.mark.parametrize(
        "exc",
        [TimeoutError("The read operation timed out"), URLError("connection refused")],
    )
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_cluster_add_transport_error_is_non_fatal(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        exc: Exception,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A timeout or connection error on Step 5 is reported and Steps 6+ still run."""
        mock_load_config.return_value = _make_config("")
        client = _make_mock_client()
        client.post.side_effect = _cluster_post_raising(exc)
        mock_client_cls.return_value = client

        result = aiqum_setup.main()

        out = capsys.readouterr().out
        assert result == 0
        assert "Cluster: no response" in out
        assert "(non-fatal)" in out
        assert "Setup complete: OK" in out


# ---------------------------------------------------------------------------
# Tests: ONTAP DNS pre-check (#1168)
# ---------------------------------------------------------------------------
AIQUM_IP = "198.51.100.50"


def _dns_response(
    query: bytes, addresses: list[str], rcode: int = 0, extra_cname: bool = False
) -> bytes:
    """Build a DNS response to ``query`` using compression pointers for the answers."""
    qid = query[:2]
    question = query[12:]
    answers = b""
    if extra_cname:
        # CNAME answer (type 5) with a 2-byte pointer rdata, to be skipped
        answers += b"\xc0\x0c" + struct.pack(">HHIH", 5, 1, 60, 2) + b"\xc0\x0c"
    for address in addresses:
        answers += b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + socket.inet_aton(address)
    count = len(addresses) + (1 if extra_cname else 0)
    header = qid + struct.pack(">HHHHH", 0x8180 | rcode, 1, count, 0, 0)
    return header + question + answers


def _ontap_dns_body(servers: list[str], domains: list[str]) -> bytes:
    return json.dumps({"records": [{"servers": servers, "domains": domains}]}).encode()


def _dns_config() -> dict[str, Any]:
    config = _make_config("")
    config["vm_name"] = "aiqum"
    config["ontap_cert_fingerprint"] = "aa" * 32
    return config


class TestDnsPacket:
    """Tests for the stdlib DNS query builder and response parser."""

    def test_build_query_layout(self) -> None:
        packet = aiqum_setup.build_dns_query("aiqum.lab.example.", 0x1234)
        assert packet[:2] == b"\x12\x34"
        assert struct.unpack(">HHHHH", packet[2:12]) == (0x0100, 1, 0, 0, 0)
        assert packet[12:] == b"\x05aiqum\x03lab\x07example\x00" + struct.pack(">HH", 1, 1)

    def test_parse_answer_with_compression_pointer_and_cname(self) -> None:
        query = aiqum_setup.build_dns_query("aiqum", 7)
        response = _dns_response(query, [AIQUM_IP, "203.0.113.9"], extra_cname=True)
        assert aiqum_setup.parse_dns_a_records(response, 7) == [AIQUM_IP, "203.0.113.9"]

    def test_parse_nxdomain_returns_empty(self) -> None:
        query = aiqum_setup.build_dns_query("aiqum", 7)
        assert aiqum_setup.parse_dns_a_records(_dns_response(query, [], rcode=3), 7) == []

    def test_parse_id_mismatch_raises(self) -> None:
        query = aiqum_setup.build_dns_query("aiqum", 7)
        with pytest.raises(ValueError, match="mismatch"):
            aiqum_setup.parse_dns_a_records(_dns_response(query, [AIQUM_IP]), 8)

    def test_parse_truncated_raises(self) -> None:
        query = aiqum_setup.build_dns_query("aiqum", 7)
        response = _dns_response(query, [AIQUM_IP])
        with pytest.raises(ValueError, match="truncated"):
            aiqum_setup.parse_dns_a_records(response[:-2], 7)

    def test_query_dns_a_over_udp(self) -> None:
        """query_dns_a sends the query to port 53 and parses the reply."""
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sent: list[bytes] = []

        def sendto(packet: bytes, addr: tuple[str, int]) -> None:
            sent.append(packet)
            assert addr == ("198.51.100.1", 53)

        def recvfrom(size: int) -> tuple[bytes, tuple[str, int]]:
            return _dns_response(sent[0], [AIQUM_IP]), ("198.51.100.1", 53)

        sock.sendto.side_effect = sendto
        sock.recvfrom.side_effect = recvfrom
        with patch("aiqum_initial_setup.socket.socket", return_value=sock):
            assert aiqum_setup.query_dns_a("198.51.100.1", "aiqum") == [AIQUM_IP]
        sock.settimeout.assert_called_once_with(aiqum_setup.DNS_QUERY_TIMEOUT)

    def test_query_dns_a_timeout_is_oserror(self) -> None:
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.recvfrom.side_effect = TimeoutError("timed out")
        with (
            patch("aiqum_initial_setup.socket.socket", return_value=sock),
            pytest.raises(OSError),
        ):
            aiqum_setup.query_dns_a("198.51.100.1", "aiqum")


class TestCheckOntapResolvesAiqum:
    """Outcomes of check_ontap_resolves_aiqum."""

    def _rest(self, servers: list[str], domains: list[str]) -> Any:
        return patch(
            "aiqum_initial_setup._ontap_get_json",
            return_value=json.loads(_ontap_dns_body(servers, domains)),
        )

    def test_match_returns_true(self) -> None:
        def fake(server: str, name: str, timeout: float = 3) -> list[str]:
            return [AIQUM_IP] if name == "aiqum.lab.example" else []

        with (
            self._rest(["198.51.100.1"], ["lab.example"]) as get_mock,
            patch("aiqum_initial_setup.query_dns_a", side_effect=fake),
        ):
            verdict, detail = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is True
        assert "aiqum.lab.example" in detail
        host, path, _token, fingerprint = get_mock.call_args.args
        assert (host, path, fingerprint) == (
            "192.0.2.220",
            "/api/name-services/dns?fields=servers,domains",
            "aa" * 32,
        )

    def test_wrong_ip_returns_false(self) -> None:
        with (
            self._rest(["198.51.100.1"], []),
            patch("aiqum_initial_setup.query_dns_a", return_value=["192.0.2.9"]),
        ):
            verdict, message = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is False
        assert "'aiqum'" in message
        assert "198.51.100.1" in message
        assert "ontappass" not in message

    def test_no_answer_returns_false(self) -> None:
        with (
            self._rest(["198.51.100.1", "198.51.100.2"], ["lab.example"]),
            patch("aiqum_initial_setup.query_dns_a", return_value=[]),
        ):
            verdict, message = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is False
        assert "198.51.100.2" in message

    def test_second_server_can_match(self) -> None:
        def fake(server: str, name: str, timeout: float = 3) -> list[str]:
            if server == "198.51.100.1":
                raise TimeoutError("timed out")
            return [AIQUM_IP]

        with (
            self._rest(["198.51.100.1", "198.51.100.2"], []),
            patch("aiqum_initial_setup.query_dns_a", side_effect=fake),
        ):
            verdict, _ = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is True

    @pytest.mark.parametrize(
        "exc",
        [
            OSError("refused"),
            TimeoutError("timed out"),
            OSError("ONTAP REST returned HTTP 401"),
            aiqum_setup.OntapCertificateMismatchError("different certificate"),
        ],
    )
    def test_rest_failure_is_inconclusive(self, exc: Exception) -> None:
        with patch("aiqum_initial_setup._ontap_get_json", side_effect=exc):
            verdict, reason = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is None
        assert reason

    def test_bad_json_is_inconclusive(self) -> None:
        with patch(
            "aiqum_initial_setup._ontap_get_json",
            side_effect=json.JSONDecodeError("bad", "not json", 0),
        ):
            verdict, _ = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is None

    def test_no_dns_servers_is_inconclusive(self) -> None:
        with self._rest([], ["lab.example"]):
            verdict, reason = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is None
        assert "no DNS servers" in reason

    def test_all_servers_unreachable_is_inconclusive(self) -> None:
        with (
            self._rest(["198.51.100.1"], ["lab.example"]),
            patch("aiqum_initial_setup.query_dns_a", side_effect=TimeoutError("timed out")),
        ):
            verdict, reason = aiqum_setup.check_ontap_resolves_aiqum(_dns_config())
        assert verdict is None
        assert "198.51.100.1" in reason

    def test_missing_vm_name_is_skipped(self) -> None:
        with patch("aiqum_initial_setup._ontap_get_json") as get_mock:
            assert aiqum_setup.check_ontap_resolves_aiqum(_make_config("")) == (None, "")
        get_mock.assert_not_called()

    @pytest.mark.parametrize("value", [None, ""])
    def test_unset_fingerprint_is_inconclusive_without_contact(self, value: str | None) -> None:
        config = _dns_config()
        config["ontap_cert_fingerprint"] = value
        with (
            patch("aiqum_initial_setup._ontap_get_json") as get_mock,
            patch("aiqum_initial_setup.http.client.HTTPSConnection") as conn_mock,
        ):
            verdict, message = aiqum_setup.check_ontap_resolves_aiqum(config)
        assert verdict is None
        assert "ontap_cert_fingerprint" in message
        get_mock.assert_not_called()
        conn_mock.assert_not_called()

    def test_invalid_fingerprint_is_inconclusive_without_contact(self) -> None:
        config = _dns_config()
        config["ontap_cert_fingerprint"] = "not-a-fingerprint"
        with patch("aiqum_initial_setup.http.client.HTTPSConnection") as conn_mock:
            verdict, message = aiqum_setup.check_ontap_resolves_aiqum(config)
        assert verdict is None
        assert "SHA-256" in message
        conn_mock.assert_not_called()


class TestOntapFingerprint:
    """normalize_fingerprint accepts the forms openssl prints."""

    HEX = "0123456789abcdef" * 4

    def _colons(self, upper: bool) -> str:
        pairs = [self.HEX[i : i + 2] for i in range(0, 64, 2)]
        text = ":".join(pairs)
        return text.upper() if upper else text

    def test_forms_normalize_equal(self) -> None:
        forms = [
            self.HEX,
            self.HEX.upper(),
            self._colons(True),
            f"sha256 Fingerprint={self._colons(True)}",
            f"SHA256 Fingerprint={self._colons(True)}\n",
        ]
        assert {aiqum_setup.normalize_fingerprint(f) for f in forms} == {self.HEX}

    @pytest.mark.parametrize("value", ["", "abcd", "zz" * 32, "aa" * 33])
    def test_invalid_raises(self, value: str) -> None:
        with pytest.raises(ValueError, match="SHA-256"):
            aiqum_setup.normalize_fingerprint(value)


def _gen_cert(tmp_path: Path) -> tuple[Path, Path]:
    cert, key = tmp_path / "ontap.pem", tmp_path / "ontap.key"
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
            "/CN=ontap.example",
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
def ontap_tls(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """A local TLS server posing as ONTAP, recording the requests it receives."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl CLI not available to generate test certificates")
    cert, key = _gen_cert(tmp_path)
    state: dict[str, Any] = {
        "hits": [],
        "status": 200,
        "body": _ontap_dns_body(["198.51.100.1"], ["lab.example"]),
        "fingerprint": hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest(),
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            state["hits"].append((self.path, self.headers.get("Authorization", "")))
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(state["body"])))
            self.end_headers()
            self.wfile.write(state["body"])

        def log_message(self, format: str, *args: Any) -> None:
            return

    class QuietServer(HTTPServer):
        def handle_error(self, request: Any, client_address: Any) -> None:
            return

    server = QuietServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(cert), str(key))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["host"] = f"127.0.0.1:{server.server_address[1]}"
    yield state
    server.shutdown()
    server.server_close()


class TestFetchOntapDnsPinned:
    """fetch_ontap_dns against a local TLS server."""

    def _config(self, state: dict[str, Any], fingerprint: str) -> dict[str, Any]:
        config = _dns_config()
        config["ontap_cluster_ip"] = state["host"]
        config["ontap_cert_fingerprint"] = fingerprint
        return config

    @pytest.mark.parametrize("form", ["plain", "upper", "colons", "prefixed"])
    def test_matching_fingerprint_reads_dns(self, ontap_tls: dict[str, Any], form: str) -> None:
        fp = ontap_tls["fingerprint"]
        colons = ":".join(fp[i : i + 2] for i in range(0, 64, 2)).upper()
        value = {
            "plain": fp,
            "upper": fp.upper(),
            "colons": colons,
            "prefixed": f"sha256 Fingerprint={colons}",
        }[form]
        result = aiqum_setup.fetch_ontap_dns(self._config(ontap_tls, value))
        assert result == (["198.51.100.1"], ["lab.example"])
        config = self._config(ontap_tls, value)
        expected_token = base64.b64encode(
            f"{config['ontap_admin_user']}:{config['ontap_admin_password']}".encode()
        ).decode()
        assert ontap_tls["hits"] == [
            ("/api/name-services/dns?fields=servers,domains", f"Basic {expected_token}")
        ]

    def test_mismatch_sends_no_request(self, ontap_tls: dict[str, Any]) -> None:
        config = self._config(ontap_tls, "00" * 32)
        with pytest.raises(aiqum_setup.OntapCertificateMismatchError) as excinfo:
            aiqum_setup.fetch_ontap_dns(config)
        message = str(excinfo.value)
        assert ":".join(["00"] * 32) in message
        presented = ontap_tls["fingerprint"].upper()
        assert ":".join(presented[i : i + 2] for i in range(0, 64, 2)) in message
        assert ontap_tls["hits"] == []
        verdict, reason = aiqum_setup.check_ontap_resolves_aiqum(config)
        assert verdict is None
        assert "different certificate" in reason
        assert ontap_tls["hits"] == []

    def test_http_error_is_oserror(self, ontap_tls: dict[str, Any]) -> None:
        ontap_tls["status"] = 401
        config = self._config(ontap_tls, ontap_tls["fingerprint"])
        with pytest.raises(OSError, match="HTTP 401"):
            aiqum_setup.fetch_ontap_dns(config)
        assert aiqum_setup.check_ontap_resolves_aiqum(config)[0] is None

    def test_non_json_body_is_inconclusive(self, ontap_tls: dict[str, Any]) -> None:
        ontap_tls["body"] = b"not json"
        config = self._config(ontap_tls, ontap_tls["fingerprint"])
        assert aiqum_setup.check_ontap_resolves_aiqum(config)[0] is None

    def test_timeout_is_passed_to_connection(self, ontap_tls: dict[str, Any]) -> None:
        real = aiqum_setup.http.client.HTTPSConnection
        conn_mock = MagicMock(side_effect=lambda *a, **k: real(*a, **k))
        fake_http = MagicMock()
        fake_http.client.HTTPSConnection = conn_mock
        fake_http.client.HTTPException = aiqum_setup.http.client.HTTPException
        with patch("aiqum_initial_setup.http", fake_http):
            aiqum_setup.fetch_ontap_dns(self._config(ontap_tls, ontap_tls["fingerprint"]))
        assert conn_mock.call_args.kwargs["timeout"] == aiqum_setup.ONTAP_REST_TIMEOUT

    def test_unset_fingerprint_raises_value_error(self) -> None:
        config = _dns_config()
        config["ontap_cert_fingerprint"] = ""
        with pytest.raises(ValueError, match="not set"):
            aiqum_setup.fetch_ontap_dns(config)


class TestMainDnsPreCheck:
    """main() Step 5 behaviour driven by the DNS pre-check (#1168)."""

    @staticmethod
    def _cluster_posts(client: MagicMock) -> list[Any]:
        return [
            c for c in client.post.call_args_list if c.args[0] == "/api/admin/datasources/clusters"
        ]

    @patch("aiqum_initial_setup.check_ontap_resolves_aiqum", return_value=(False, "no DNS"))
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_unresolvable_skips_cluster_add_and_continues(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        _check: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        mock_load_config.return_value = _dns_config()
        client = _make_mock_client()
        mock_client_cls.return_value = client

        result = aiqum_setup.main()

        out = capsys.readouterr().out
        assert result == 0
        assert self._cluster_posts(client) == []
        assert "ERROR: no DNS" in out
        assert "misleading" in out
        assert "publish_dns" in out
        assert "Setup complete: OK" in out

    @patch(
        "aiqum_initial_setup.check_ontap_resolves_aiqum",
        return_value=(None, "none of ONTAP's DNS servers (x) answered"),
    )
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_inconclusive_warns_and_still_adds(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        _check: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        mock_load_config.return_value = _dns_config()
        client = _make_mock_client()
        mock_client_cls.return_value = client

        result = aiqum_setup.main()

        out = capsys.readouterr().out
        assert result == 0
        assert len(self._cluster_posts(client)) == 1
        assert "WARNING: DNS pre-check inconclusive" in out

    @patch("aiqum_initial_setup.check_ontap_resolves_aiqum", return_value=(True, "ok detail"))
    @patch("aiqum_initial_setup.load_config")
    @patch("aiqum_initial_setup.AIQUMClient")
    def test_resolvable_adds_cluster(
        self,
        mock_client_cls: MagicMock,
        mock_load_config: MagicMock,
        _check: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        mock_load_config.return_value = _dns_config()
        client = _make_mock_client()
        mock_client_cls.return_value = client

        assert aiqum_setup.main() == 0

        assert len(self._cluster_posts(client)) == 1
        assert "DNS pre-check: OK (ok detail)" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Tests: module-level constants
# ---------------------------------------------------------------------------
class TestAlertConstants:
    """Verify the alert constants are well-formed."""

    def test_severities_are_strings(self) -> None:
        assert all(isinstance(s, str) for s in DEFAULT_ALERT_SEVERITIES)
        assert len(DEFAULT_ALERT_SEVERITIES) == 3

    def test_event_types_are_strings(self) -> None:
        assert all(isinstance(t, str) for t in DEFAULT_ALERT_EVENT_TYPES)

    def test_event_types_count(self) -> None:
        """The curated list should have 62 event types (from prod)."""
        assert len(DEFAULT_ALERT_EVENT_TYPES) == 62


# ---------------------------------------------------------------------------
# Sanity: script imports only stdlib modules (catches regressions)
# ---------------------------------------------------------------------------
class TestStdlibOnly:
    """Guardrail that blocks regressions to third-party imports."""

    def test_only_stdlib_imports(self) -> None:
        """Every import in the script must be a stdlib module (per #644)."""
        tree = ast.parse(SCRIPT_PATH.read_text())
        stdlib = set(sys.stdlib_module_names)
        offenders: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0]
                    if root not in stdlib:
                        offenders.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module is None:
                    continue
                root = node.module.split(".", 1)[0]
                if root not in stdlib:
                    offenders.append(node.module)
        assert offenders == [], f"Non-stdlib imports found: {offenders}"


# ---------------------------------------------------------------------------
# Certificate verification of the AIQUM connection
# ---------------------------------------------------------------------------
def _gen_named_cert(directory: Path, name: str) -> tuple[Path, Path]:
    """Generate a self-signed certificate whose CN is not the address it is served on."""
    cert, key = directory / f"{name}.pem", directory / f"{name}.key"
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
            f"/CN={name}",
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
def served_certs(tmp_path: Path) -> Iterator[tuple[Path, int, Path]]:
    """A local HTTPS server on 127.0.0.1; yields ``(its cert, port, another cert)``."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl CLI not available to generate test certificates")
    cert, key = _gen_named_cert(tmp_path, "aiqum-short-name")
    other, _ = _gen_named_cert(tmp_path, "other-name")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(cert), str(key))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield cert, int(server.server_address[1]), other
    server.shutdown()
    server.server_close()


class TestPinnedContext:
    """The AIQUM connection trusts exactly the certificate read from the VM."""

    def test_context_requires_verification(self, served_certs: tuple[Path, int, Path]) -> None:
        cert, _port, _other = served_certs
        ctx = make_pinned_context(str(cert))
        assert ctx.verify_mode == ssl.CERT_REQUIRED
        assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2

    def test_the_served_certificate_is_accepted_when_connecting_by_address(
        self, served_certs: tuple[Path, int, Path]
    ) -> None:
        cert, port, _other = served_certs
        client = AIQUMClient(
            f"https://127.0.0.1:{port}", "umadmin", "secret", make_pinned_context(str(cert))
        )

        code, _body = client.get("/api/management-server/admin/options")

        assert code == 200

    def test_another_certificate_is_refused(self, served_certs: tuple[Path, int, Path]) -> None:
        _cert, port, other = served_certs
        client = AIQUMClient(
            f"https://127.0.0.1:{port}", "umadmin", "secret", make_pinned_context(str(other))
        )

        with pytest.raises((URLError, ssl.SSLError, OSError)):
            client.get("/api/management-server/admin/options")

    def test_the_unverified_context_is_not_used_for_the_connection(self) -> None:
        text = SCRIPT_PATH.read_text()
        main_src = text.split("def main()", 1)[1]
        assert "make_ssl_context" not in main_src

    @pytest.mark.parametrize("content", ["", "no certificate here\n"])
    def test_a_file_without_a_certificate_is_rejected(self, tmp_path: Path, content: str) -> None:
        pem = tmp_path / "empty.pem"
        pem.write_text(content)
        with pytest.raises(ValueError, match="expected exactly one"):
            make_pinned_context(str(pem))

    def test_two_certificates_are_rejected(self, served_certs: tuple[Path, int, Path]) -> None:
        cert, _port, other = served_certs
        both = cert.parent / "both.pem"
        both.write_text(cert.read_text() + other.read_text())
        with pytest.raises(ValueError, match="expected exactly one"):
            make_pinned_context(str(both))


class TestMainRequiresTheCertificate:
    """``main()`` never falls back to an unverified connection."""

    @patch("aiqum_initial_setup.AIQUMClient")
    @patch("aiqum_initial_setup.load_config")
    def test_missing_variable_stops_before_any_request(
        self,
        mock_load_config: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.delenv("AIQUM_CA_PEM_FILE")
        mock_load_config.return_value = _make_config("")

        assert aiqum_setup.main() == 1

        mock_client_cls.assert_not_called()
        assert "AIQUM_CA_PEM_FILE" in capsys.readouterr().out

    @patch("aiqum_initial_setup.AIQUMClient")
    @patch("aiqum_initial_setup.load_config")
    def test_unusable_file_stops_before_any_request(
        self,
        mock_load_config: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(aiqum_setup, "make_pinned_context", make_pinned_context)
        monkeypatch.setenv("AIQUM_CA_PEM_FILE", str(tmp_path / "missing.pem"))
        mock_load_config.return_value = _make_config("")

        assert aiqum_setup.main() == 1

        mock_client_cls.assert_not_called()
        assert "cannot use the AIQUM certificate" in capsys.readouterr().out
