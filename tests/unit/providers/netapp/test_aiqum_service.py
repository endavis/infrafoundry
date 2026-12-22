"""The AIQUM service layer, driven through the real ``AIQUMAPIClient``.

A tiny OpenAPI spec lives in ``tmp_path``, the HTTP session is a fake, and nothing touches an
AIQUM. A pynetappfoundry upgrade that breaks the in-memory adapter fails here.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from pathlib import Path
from typing import Any

import pytest
import requests

pytest.importorskip("pynetappfoundry")

from infrafoundry.providers._netapp.aiqum import (
    ADD_TIMEOUT,
    AiqumAPIError,
    AiqumConnectionError,
    AiqumSpecMissingError,
    connect_aiqum,
)
from infrafoundry.providers._netapp.ontap import ConnectionParams

pytestmark = pytest.mark.unit

PIN = "ab" * 32
PASSWORD = "pw-aiqum-example-not-secret"
CLUSTER_PASSWORD = "pw-cluster-example-not-secret"
PATH = "/admin/datasources/clusters"
SPEC: dict[str, Any] = {"paths": {PATH: {"get": {}, "post": {}}, f"{PATH}/{{key}}": {"delete": {}}}}
ROW = {"key": "k1", "name": "cluster1", "address": "192.0.2.80", "status": "ok"}


class FakeSession(requests.Session):
    """Records requests and answers from a queue of canned responses."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str, Any, Any, Any]] = []
        self.responses: list[tuple[int, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:  # type: ignore[override]
        headers = dict(kwargs.get("headers") or {})
        self.calls.append((method, url, kwargs.get("json"), kwargs.get("timeout"), headers))
        status, body = self.responses.pop(0) if self.responses else (200, {"records": [ROW]})
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        response.headers["Content-Type"] = "application/json"
        response.url = url
        return response


@pytest.fixture
def spec_file(tmp_path: Path) -> Path:
    path = tmp_path / "apis" / "aiqum" / "all.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(SPEC))
    return path


@pytest.fixture
def session() -> FakeSession:
    return FakeSession()


def _params(spec_file: Path, **changes: Any) -> ConnectionParams:
    values: dict[str, Any] = {
        "host": "192.0.2.5",
        "username": "umadmin-example",
        "password": PASSWORD,
        "fingerprint": PIN,
        "ca_bundle": None,
        "verify_ssl": None,
        "timeout": 5,
        "spec_file": spec_file,
    }
    values.update(changes)
    return ConnectionParams(**values)


def _tree(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


def test_reads_and_writes_send_the_expected_requests(spec_file: Path, session: FakeSession) -> None:
    service = connect_aiqum(_params(spec_file), session=session)
    assert service.list_cluster_sources() == [ROW]
    session.responses = [(201, {})]
    assert service.add_cluster_source(
        address="192.0.2.80", username="admin", password=CLUSTER_PASSWORD, port=443
    )
    session.responses = [(200, {})]
    service.delete_cluster_source("k/1 odd")

    (m1, u1, b1, _t1, h1), (m2, u2, b2, _t2, _h2), (m3, u3, b3, _t3, _h3) = session.calls
    assert (m1, u1, b1) == ("GET", "https://192.0.2.5/api/admin/datasources/clusters", None)
    token = base64.b64encode(f"umadmin-example:{PASSWORD}".encode()).decode()
    assert h1["authorization"] == f"Basic {token}"
    assert (m2, u2) == ("POST", "https://192.0.2.5/api/admin/datasources/clusters")
    assert b2 == {
        "address": "192.0.2.80",
        "username": "admin",
        "password": CLUSTER_PASSWORD,
        "port": 443,
        "protocol": "https",
    }
    assert (m3, b3) == ("DELETE", None)
    assert u3 == "https://192.0.2.5/api/admin/datasources/clusters/k%2F1%20odd"


def test_add_is_not_retried_and_gets_a_long_timeout_that_is_restored(
    spec_file: Path, session: FakeSession
) -> None:
    service = connect_aiqum(_params(spec_file), session=session)
    session.responses = [(201, {})]
    service.add_cluster_source(address="192.0.2.80", username="a", password="p", port=443)
    assert session.calls[0][3] == ADD_TIMEOUT >= 180
    service.list_cluster_sources()
    assert session.calls[1][3] == 5  # restored after the add

    session.responses = [(500, {"error": {"message": "boom"}}), (201, {})]
    with pytest.raises(AiqumAPIError):
        service.add_cluster_source(address="192.0.2.80", username="a", password="p", port=443)
    assert [c[0] for c in session.calls].count("POST") == 2  # one POST for the failed add only
    service.list_cluster_sources()
    assert session.calls[-1][3] == 5  # restored after a failure too


def test_a_conflict_on_add_returns_false(spec_file: Path, session: FakeSession) -> None:
    service = connect_aiqum(_params(spec_file), session=session)
    session.responses = [(409, {"error": {"message": "exists"}})]
    assert not service.add_cluster_source(
        address="192.0.2.80", username="a", password="p", port=443
    )


def test_an_http_error_carries_aiqums_message_and_no_credential(
    spec_file: Path, session: FakeSession
) -> None:
    service = connect_aiqum(_params(spec_file), session=session)
    session.responses = [(400, {"error": {"message": "cluster unreachable"}})]
    with pytest.raises(AiqumAPIError) as caught:
        service.add_cluster_source(
            address="192.0.2.80", username="a", password=CLUSTER_PASSWORD, port=443
        )
    assert "cluster unreachable" in str(caught.value) and "HTTP 400" in str(caught.value)
    assert CLUSTER_PASSWORD not in str(caught.value) and PASSWORD not in str(caught.value)


def test_an_http_error_carries_the_status_code_and_the_same_message(
    spec_file: Path, session: FakeSession
) -> None:
    service = connect_aiqum(_params(spec_file), session=session)
    session.responses = [(404, {"error": {"message": "cluster unreachable"}})]
    with pytest.raises(AiqumAPIError) as caught:
        service.list_cluster_sources()
    assert caught.value.status == 404
    assert "cluster unreachable" in str(caught.value) and "HTTP 404" in str(caught.value)
    assert AiqumAPIError("plain").status is None


def test_an_api_error_carries_the_http_status(spec_file: Path, session: FakeSession) -> None:
    """The status code lets the manager retry a 5xx only (#2099); the message stays as is."""
    service = connect_aiqum(_params(spec_file), session=session)
    for status in (503, 400):
        session.responses = [(status, {"error": {"message": "boom"}})]
        with pytest.raises(AiqumAPIError) as caught:
            service.add_cluster_source(
                address="192.0.2.80", username="a", password=CLUSTER_PASSWORD, port=443
            )
        assert caught.value.status == status
        assert str(caught.value) == f"AIQUM rejected the request (HTTP {status}): boom"
    assert AiqumAPIError("no status").status is None


def test_an_error_without_json_falls_back_to_the_status(
    spec_file: Path, session: FakeSession
) -> None:
    service = connect_aiqum(_params(spec_file), session=session)
    session.responses = [(400, "not an object")]
    with pytest.raises(AiqumAPIError, match=r"HTTP 400\)?$"):
        service.list_cluster_sources()


def test_nothing_is_written_to_disk(
    spec_file: Path, session: FakeSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    before = _tree(tmp_path)
    service = connect_aiqum(_params(spec_file, fingerprint=None, verify_ssl=False), session=session)
    service.list_cluster_sources()
    session.responses = [(201, {})]
    service.add_cluster_source(address="192.0.2.80", username="a", password="p", port=443)
    assert _tree(tmp_path) == before and os.listdir(work) == []


def test_credentials_stay_out_of_debug_logs(
    spec_file: Path, session: FakeSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    service = connect_aiqum(_params(spec_file), session=session)
    service.list_cluster_sources()
    session.responses = [(201, {})]
    service.add_cluster_source(
        address="192.0.2.80", username="a", password=CLUSTER_PASSWORD, port=443
    )
    token = base64.b64encode(f"umadmin-example:{PASSWORD}".encode()).decode()
    assert CLUSTER_PASSWORD not in caplog.text
    assert PASSWORD not in caplog.text and token not in caplog.text


def test_trust_modes_reach_the_client(spec_file: Path, tmp_path: Path) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("-----BEGIN CERTIFICATE-----\n")
    assert connect_aiqum(_params(spec_file))._client.verify_ssl is False  # type: ignore[attr-defined]
    chain = connect_aiqum(_params(spec_file, fingerprint=None, verify_ssl=True))
    assert chain._client.verify_ssl is True  # type: ignore[attr-defined]
    bundled = connect_aiqum(_params(spec_file, fingerprint=None, ca_bundle=bundle))
    assert bundled._client.verify_ssl == str(bundle)  # type: ignore[attr-defined]


def test_a_pin_mismatch_says_to_re_pin(spec_file: Path, session: FakeSession) -> None:
    from pynetappfoundry.clients.trust import HostIdentityChangedError

    service = connect_aiqum(_params(spec_file), session=session)

    def mismatch(*_a: Any, **_k: Any) -> Any:
        raise HostIdentityChangedError("192.0.2.5:443", Path("x"), "reset", detail="changed")

    session.request = mismatch  # type: ignore[method-assign]
    with pytest.raises(AiqumConnectionError, match="re-pin tls_fingerprint"):
        service.list_cluster_sources()


def test_unreachable_aiqum_is_a_connection_error_without_the_detail(
    spec_file: Path, session: FakeSession
) -> None:
    service = connect_aiqum(_params(spec_file), session=session)

    def down(*_a: Any, **_k: Any) -> Any:
        raise requests.ConnectionError("password-looking-detail")

    session.request = down  # type: ignore[method-assign]
    with pytest.raises(AiqumConnectionError) as caught:
        service.list_cluster_sources()
    assert "password-looking-detail" not in str(caught.value)


def test_missing_spec_names_the_path_and_the_download_url(tmp_path: Path) -> None:
    missing = tmp_path / "apis" / "aiqum" / "all.json"
    with pytest.raises(AiqumSpecMissingError) as caught:
        connect_aiqum(_params(missing))
    text = str(caught.value)
    assert str(missing) in text and "AIQUM OpenAPI spec" in text
    assert text.count("https://raw.githubusercontent.com/") == 1
    assert text.endswith("docs/example-config/apis/aiqum/all.json to that path")


def test_check_host_name_mounts_the_adapter_and_keeps_the_trust_settings(
    spec_file: Path, tmp_path: Path
) -> None:
    from infrafoundry.core.tls_server_name import ServerNameAdapter

    bundle = tmp_path / "ca.pem"
    bundle.write_text("-----BEGIN CERTIFICATE-----\n")
    service = connect_aiqum(
        _params(
            spec_file,
            fingerprint=None,
            ca_bundle=bundle,
            verify_ssl=True,
            check_host_name="aiqum.example.com",
        )
    )
    client = service._client  # type: ignore[attr-defined]
    adapter = client.session.get_adapter("https://192.0.2.5/api/admin")
    assert isinstance(adapter, ServerNameAdapter)
    assert adapter.poolmanager.connection_pool_kw["assert_hostname"] == "aiqum.example.com"


def test_a_pin_ignores_check_host_name(spec_file: Path) -> None:
    from infrafoundry.core.tls_server_name import ServerNameAdapter

    service = connect_aiqum(_params(spec_file, check_host_name="aiqum.example.com"))
    client = service._client  # type: ignore[attr-defined]
    assert not isinstance(client.session.get_adapter("https://192.0.2.5/api"), ServerNameAdapter)
