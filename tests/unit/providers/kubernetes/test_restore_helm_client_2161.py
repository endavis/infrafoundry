"""``get_claim`` and ``get_secret_keys`` of the restore's REST client (#2161)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from infrafoundry.providers.kubernetes.restore.client import KubeApi, KubeApiError
from infrafoundry.providers.kubernetes.validators.kubeconfig_validator import KubeConnectionInfo

pytestmark = pytest.mark.unit


def client(status: int, body: object) -> tuple[KubeApi, MagicMock]:
    session = MagicMock()
    response = session.request.return_value
    response.status_code = status
    response.text = "text"
    response.json.return_value = body
    info = MagicMock(spec=KubeConnectionInfo)
    info.server_url = "https://k8s.example.com:6443"
    info.headers = {}
    info.ca_bundle = None
    info.verify_ssl = True
    info.client_cert = None
    return KubeApi(info, session=session), session


def test_get_claim_reads_the_claim() -> None:
    kube, session = client(200, {"metadata": {"name": "data"}})
    assert kube.get_claim("app", "data") == {"metadata": {"name": "data"}}
    assert session.request.call_args.args == (
        "GET",
        "https://k8s.example.com:6443/api/v1/namespaces/app/persistentvolumeclaims/data",
    )


def test_get_secret_keys_returns_names_only() -> None:
    kube, session = client(200, {"data": {"b": "c2VjcmV0", "a": "c2VjcmV0"}})
    assert kube.get_secret_keys("app", "backup") == ["a", "b"]
    assert session.request.call_args.args[1].endswith("/api/v1/namespaces/app/secrets/backup")


def test_a_secret_without_data_has_no_keys() -> None:
    kube, _ = client(200, {})
    assert kube.get_secret_keys("app", "backup") == []


@pytest.mark.parametrize("status", [403, 404])
def test_errors_keep_the_status(status: int) -> None:
    kube, _ = client(status, {})
    with pytest.raises(KubeApiError) as info:
        kube.get_claim("app", "data")
    assert info.value.status == status
