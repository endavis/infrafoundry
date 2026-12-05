"""The Kubernetes REST client used by the restore (#1749)."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.providers.kubernetes.restore.client import (
    MERGE_PATCH,
    KubeApi,
    KubeApiError,
    connect,
)
from infrafoundry.providers.kubernetes.restore.spec import RestoreError
from infrafoundry.providers.kubernetes.validators.kubeconfig_validator import KubeConnectionInfo

pytestmark = pytest.mark.unit


class Response:
    def __init__(self, status: int = 200, payload: Any = None, text: str = "") -> None:
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self) -> Any:
        return self._payload


class FakeSession:
    def __init__(self, *responses: Response) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.closed = False
        self.error: Exception | None = None

    def request(self, method: str, url: str, **kwargs: Any) -> Response:
        if self.error:
            raise self.error
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0) if self.responses else Response()

    def close(self) -> None:
        self.closed = True


INFO = KubeConnectionInfo(
    server_url="https://192.0.2.1:6443",
    headers={"Authorization": "Bearer token-example"},
    verify_ssl=True,
    ca_bundle="/ca.crt",
    client_cert=("/c.crt", "/c.key"),
)


def api(*responses: Response, info: KubeConnectionInfo = INFO) -> tuple[KubeApi, FakeSession]:
    session = FakeSession(*responses)
    return KubeApi(info, session=session, timeout=7), session  # type: ignore[arg-type]


def test_get_workload_url_headers_and_tls() -> None:
    kube, session = api(Response(payload={"spec": {"replicas": 2}}))
    assert kube.get_workload("StatefulSet", "app", "db") == {"spec": {"replicas": 2}}
    call = session.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://192.0.2.1:6443/apis/apps/v1/namespaces/app/statefulsets/db"
    assert call["headers"]["Authorization"] == "Bearer token-example"
    assert (call["verify"], call["cert"], call["timeout"]) == ("/ca.crt", ("/c.crt", "/c.key"), 7)


def test_verify_falls_back_to_the_flag() -> None:
    info = KubeConnectionInfo(server_url="https://192.0.2.1", verify_ssl=False)
    kube, session = api(info=info)
    kube.get_cronjob("app", "b")
    assert session.calls[0]["verify"] is False and session.calls[0]["cert"] is None


def test_scale_uses_the_scale_subresource_with_merge_patch() -> None:
    kube, session = api()
    kube.scale_workload("Deployment", "app", "web", 0)
    call = session.calls[0]
    assert call["method"] == "PATCH" and call["url"].endswith("/deployments/web/scale")
    assert call["json"] == {"spec": {"replicas": 0}}
    assert call["headers"]["Content-Type"] == MERGE_PATCH


def test_suspend_patches_the_cronjob() -> None:
    kube, session = api()
    kube.suspend_cronjob("app", "b", True)
    call = session.calls[0]
    assert call["url"].endswith("/apis/batch/v1/namespaces/app/cronjobs/b")
    assert call["json"] == {"spec": {"suspend": True}}
    assert call["headers"]["Content-Type"] == MERGE_PATCH


def test_list_pods_sends_the_selector() -> None:
    kube, session = api(Response(payload={"items": [{"metadata": {"name": "p-0"}}]}))
    assert kube.list_pods("app", "app=web") == ["p-0"]
    assert session.calls[0]["params"] == {"labelSelector": "app=web"}


def test_create_get_and_delete_job() -> None:
    kube, session = api(Response(), Response(payload={"status": {"succeeded": 1}}), Response(404))
    kube.create_job("app", {"kind": "Job"})
    assert kube.get_job("app", "j") == {"status": {"succeeded": 1}}
    kube.delete_job("app", "j")  # a missing Job is fine
    assert [c["method"] for c in session.calls] == ["POST", "GET", "DELETE"]
    assert session.calls[0]["json"] == {"kind": "Job"}
    assert session.calls[2]["params"] == {"propagationPolicy": "Background"}


def test_job_logs_reads_the_first_pod() -> None:
    pods = Response(payload={"items": [{"metadata": {"name": "j-abc"}}]})
    kube, session = api(pods, Response(text="hello"))
    assert kube.job_logs("app", "j", 40) == "hello"
    assert session.calls[0]["params"] == {"labelSelector": "job-name=j"}
    assert session.calls[1]["url"].endswith("/pods/j-abc/log")
    assert session.calls[1]["params"] == {"tailLines": "40"}


def test_job_logs_without_a_pod_is_empty() -> None:
    kube, _ = api(Response(payload={"items": []}))
    assert kube.job_logs("app", "j") == ""


def test_http_errors_raise_with_the_status() -> None:
    kube, _ = api(Response(403, text="forbidden"))
    with pytest.raises(KubeApiError, match="HTTP 403") as info:
        kube.get_cronjob("app", "b")
    assert info.value.status == 403


def test_transport_errors_are_wrapped() -> None:
    kube, session = api()
    session.error = requests.ConnectionError("down")
    with pytest.raises(KubeApiError, match="down"):
        kube.get_cronjob("app", "b")


def test_close_closes_the_session_and_cleans_up_once() -> None:
    cleaned: list[int] = []
    session = FakeSession()
    kube = KubeApi(INFO, session=session, on_close=lambda: cleaned.append(1))  # type: ignore[arg-type]
    kube.close()
    kube.close()
    assert session.closed and cleaned == [1]


class FakeProbe:
    def __init__(self) -> None:
        self.cleaned = 0

    def cleanup(self) -> None:
        self.cleaned += 1


def test_connect_returns_a_client_and_cleans_up_on_close(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = FakeProbe()
    from infrafoundry.providers.kubernetes import validator as validator_module

    monkeypatch.setattr(
        validator_module.KubernetesValidator, "probe_connection", lambda self: (INFO, probe)
    )
    kube = connect(EnvironmentConfig(name="dev"), "kubernetes")
    assert isinstance(kube, KubeApi) and probe.cleaned == 0
    kube.close()
    assert probe.cleaned == 1


def test_connect_failure_explains_and_cleans_up(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = FakeProbe()
    from infrafoundry.providers.kubernetes import validator as validator_module

    monkeypatch.setattr(
        validator_module.KubernetesValidator, "probe_connection", lambda self: (None, probe)
    )
    with pytest.raises(RestoreError, match="no usable connection") as info:
        connect(EnvironmentConfig(name="dev"), "kubernetes")
    assert info.value.step == "connect" and probe.cleaned == 1
