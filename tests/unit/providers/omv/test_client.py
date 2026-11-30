"""Tests for the OpenMediaVault JSON-RPC client."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests
from requests.adapters import HTTPAdapter

from infrafoundry.providers.omv.client import OmvClient, OmvConnectionError, OmvRpcError
from infrafoundry.providers.omv.settings import OmvSettings

pytestmark = pytest.mark.unit

PASSWORD = "pw-example-0123"
TRACE = "#0 /usr/share/openmediavault/engined/rpc/session.inc(42): secret-server-path"
SETTINGS = OmvSettings("https://192.0.2.10", "admin", PASSWORD, verify_ssl=False, timeout=7)


def _response(status: int, body: Any) -> MagicMock:
    response = MagicMock(spec=requests.Response)
    response.status_code = status
    response.json.return_value = body
    return response


def test_call_posts_the_rpc_body_with_timeout_and_verify() -> None:
    client = OmvClient(SETTINGS)
    with patch.object(
        requests.Session, "post", return_value=_response(200, {"response": {"a": 1}, "error": None})
    ) as post:
        assert client.call("WebGui", "getSettings", {"x": 1}) == {"a": 1}

    assert post.call_args.args == ("https://192.0.2.10/rpc.php",)
    assert post.call_args.kwargs["json"] == {
        "service": "WebGui",
        "method": "getSettings",
        "params": {"x": 1},
    }
    assert post.call_args.kwargs["timeout"] == 7
    assert client._session.verify is False


def test_params_default_to_an_empty_object_and_timeout_can_be_overridden() -> None:
    client = OmvClient(SETTINGS)
    with patch.object(
        requests.Session, "post", return_value=_response(200, {"response": None, "error": None})
    ) as post:
        assert client.call("Config", "applyChanges", timeout=99) is None
    assert post.call_args.kwargs["json"]["params"] == {}
    assert post.call_args.kwargs["timeout"] == 99


def test_an_http_400_gives_the_message_and_never_the_trace() -> None:
    body = {
        "response": None,
        "error": {"code": 0, "message": "Incorrect username.", "trace": TRACE},
    }
    client = OmvClient(SETTINGS)
    with (
        patch.object(requests.Session, "post", return_value=_response(400, body)),
        pytest.raises(OmvRpcError) as caught,
    ):
        client.call("Session", "login")
    assert str(caught.value) == "Session.login failed: Incorrect username."
    assert "secret-server-path" not in str(caught.value)


def test_an_error_body_with_status_200_is_an_error() -> None:
    body = {"response": None, "error": {"message": "boom"}}
    with (
        patch.object(requests.Session, "post", return_value=_response(200, body)),
        pytest.raises(OmvRpcError, match="boom"),
    ):
        OmvClient(SETTINGS).call("A", "b")


def test_the_message_is_cut_to_200_characters() -> None:
    body = {"error": {"message": "x" * 500}}
    with (
        patch.object(requests.Session, "post", return_value=_response(400, body)),
        pytest.raises(OmvRpcError) as caught,
    ):
        OmvClient(SETTINGS).call("A", "b")
    assert len(str(caught.value)) == len("A.b failed: ") + 200


def test_an_http_error_without_a_body_names_the_status() -> None:
    response = _response(502, None)
    response.json.side_effect = ValueError
    with (
        patch.object(requests.Session, "post", return_value=response),
        pytest.raises(OmvRpcError, match=r"A\.b failed \(HTTP 502\)"),
    ):
        OmvClient(SETTINGS).call("A", "b")


def test_a_transport_error_names_the_class_only() -> None:
    exc = requests.ConnectionError(f"secret detail {PASSWORD}")
    with (
        patch.object(requests.Session, "post", side_effect=exc),
        pytest.raises(OmvConnectionError) as caught,
    ):
        OmvClient(SETTINGS).call("A", "b")
    assert "ConnectionError" in str(caught.value)
    assert PASSWORD not in str(caught.value) and "secret detail" not in str(caught.value)


def test_validated_mode_uses_https_with_the_adapter_and_a_restore_hint() -> None:
    settings = OmvSettings(
        "http://192.0.2.10",
        "admin",
        PASSWORD,
        verify_ssl=False,
        https_port=8443,
        tls_server_name="nas-a.example.com",
    )
    client = OmvClient(settings)
    assert client._session.verify is True
    adapter = client._session.get_adapter("https://192.0.2.10:8443/rpc.php")
    assert type(adapter) is not HTTPAdapter and adapter._server_name == "nas-a.example.com"  # type: ignore[attr-defined]
    with (
        patch.object(
            requests.Session, "post", side_effect=requests.exceptions.SSLError("x")
        ) as post,
        pytest.raises(OmvConnectionError, match="System > Workbench"),
    ):
        client.call("A", "b")
    assert post.call_args.args == ("https://192.0.2.10:8443/rpc.php",)


def test_an_unvalidated_ssl_error_has_no_restore_hint() -> None:
    with (
        patch.object(requests.Session, "post", side_effect=requests.exceptions.SSLError("x")),
        pytest.raises(OmvConnectionError) as caught,
    ):
        OmvClient(SETTINGS).call("A", "b")
    assert "SSLError" in str(caught.value) and "Workbench" not in str(caught.value)


def test_login_accepts_a_mapping_without_an_authenticated_key() -> None:
    answer = {"permissions": {}, "sessionid": "s", "status": 0, "username": "admin"}
    with patch.object(
        requests.Session, "post", return_value=_response(200, {"response": answer, "error": None})
    ) as post:
        OmvClient(SETTINGS).login()
    assert post.call_args.kwargs["json"]["params"] == {"username": "admin", "password": PASSWORD}
    assert post.call_args.kwargs["json"]["method"] == "login"


def test_login_refused_raises() -> None:
    body = {
        "response": None,
        "error": {"message": "Incorrect username or password.", "trace": TRACE},
    }
    with (
        patch.object(requests.Session, "post", return_value=_response(400, body)),
        pytest.raises(OmvRpcError, match="Incorrect username or password"),
    ):
        OmvClient(SETTINGS).login()


def test_login_without_a_mapping_raises() -> None:
    with (
        patch.object(
            requests.Session, "post", return_value=_response(200, {"response": None, "error": None})
        ),
        pytest.raises(OmvRpcError, match="no session"),
    ):
        OmvClient(SETTINGS).login()


def test_logout_ignores_failures() -> None:
    with patch.object(requests.Session, "post", side_effect=requests.ConnectionError("x")):
        OmvClient(SETTINGS).logout()
    with patch.object(
        requests.Session, "post", return_value=_response(400, {"error": {"message": "x"}})
    ):
        OmvClient(SETTINGS).logout()
