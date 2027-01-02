"""A small Kubernetes REST client for the restore (#1749).

Reuses the connection details :class:`KubeconfigValidator` resolves (server URL, bearer
token or client certificate, CA bundle); there is no ``kubectl`` and no extra package.
Kubeconfigs with ``exec`` auth stay unsupported, as in validation.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

import requests

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.validation import ValidationLevel
from infrafoundry.providers.kubernetes.validators.kubeconfig_validator import (
    KubeConnectionInfo,
)

from .spec import RestoreError

MERGE_PATCH = "application/merge-patch+json"
_WORKLOADS = {
    "Deployment": "/apis/apps/v1/namespaces/{ns}/deployments/{name}",
    "StatefulSet": "/apis/apps/v1/namespaces/{ns}/statefulsets/{name}",
}


class KubeApiError(InfraFoundryError):
    """The Kubernetes API refused a request or could not be reached."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Record the HTTP status.

        Args:
            message: What failed.
            status: HTTP status, or ``None`` when the request did not complete.
        """
        super().__init__(message)
        self.status = status


class KubeOps(Protocol):
    """The cluster operations the restore needs (a fake implements it in tests)."""

    def get_workload(self, kind: str, namespace: str, name: str) -> dict[str, Any]:
        """Return the Deployment or StatefulSet object."""

    def scale_workload(self, kind: str, namespace: str, name: str, replicas: int) -> None:
        """Set the replica count."""

    def list_pods(self, namespace: str, selector: str) -> list[str]:
        """Return the names of the pods matching a label selector."""

    def list_pod_objects(self, namespace: str) -> list[dict[str, Any]]:
        """Return every pod object in a namespace."""

    def get_cronjob(self, namespace: str, name: str) -> dict[str, Any]:
        """Return the CronJob object."""

    def suspend_cronjob(self, namespace: str, name: str, suspend: bool) -> None:
        """Set ``spec.suspend``."""

    def create_job(self, namespace: str, manifest: dict[str, Any]) -> None:
        """Create a Job."""

    def get_job(self, namespace: str, name: str) -> dict[str, Any]:
        """Return the Job object."""

    def delete_job(self, namespace: str, name: str) -> None:
        """Delete a Job and its pods; a missing Job is not an error."""

    def list_jobs(self, namespace: str, selector: str) -> list[dict[str, Any]]:
        """Return the Jobs matching a label selector."""

    def job_logs(self, namespace: str, name: str, tail_lines: int | None = None) -> str:
        """Return the log of the Job's pod."""

    def close(self) -> None:
        """Release credentials."""

    def get_claim(self, namespace: str, name: str) -> dict[str, Any]:
        """Return the PersistentVolumeClaim object."""

    def get_secret_keys(self, namespace: str, name: str) -> list[str]:
        """Return the key names of a Secret, never its values."""


class KubeApi:
    """:class:`KubeOps` over the Kubernetes REST API with ``requests``."""

    def __init__(
        self,
        info: KubeConnectionInfo,
        *,
        session: requests.Session | None = None,
        on_close: Callable[[], None] | None = None,
        timeout: int = 30,
    ) -> None:
        """Create the client.

        Args:
            info: Connection details from the kubeconfig.
            session: HTTP session; tests inject a fake.
            on_close: Called by :meth:`close`, to delete temporary credential files.
            timeout: Seconds for each request.
        """
        self._info = info
        self._session = session or requests.Session()
        self._on_close = on_close
        self._timeout = timeout

    def close(self) -> None:
        """Close the session and remove temporary credential files."""
        self._session.close()
        if self._on_close is not None:
            self._on_close()
            self._on_close = None

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
        content_type: str | None = None,
        allow_missing: bool = False,
    ) -> requests.Response:
        headers = dict(self._info.headers)
        if content_type:
            headers["Content-Type"] = content_type
        try:
            response = self._session.request(
                method,
                f"{self._info.server_url}{path}",
                headers=headers,
                params=params,
                json=body,
                verify=self._info.ca_bundle or self._info.verify_ssl,
                cert=self._info.client_cert,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise KubeApiError(f"{method} {path} failed: {exc}") from exc
        if allow_missing and response.status_code == 404:
            return response
        if response.status_code >= 400:
            raise KubeApiError(
                f"{method} {path} returned HTTP {response.status_code}: {response.text[:200]}",
                response.status_code,
            )
        return response

    def _json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        data = self._request(method, path, **kwargs).json()
        return data if isinstance(data, dict) else {}

    def get_workload(self, kind: str, namespace: str, name: str) -> dict[str, Any]:
        """Return the Deployment or StatefulSet object."""
        return self._json("GET", _WORKLOADS[kind].format(ns=namespace, name=name))

    def scale_workload(self, kind: str, namespace: str, name: str, replicas: int) -> None:
        """Set the replica count through the scale subresource."""
        path = _WORKLOADS[kind].format(ns=namespace, name=name) + "/scale"
        self._request(
            "PATCH", path, body={"spec": {"replicas": replicas}}, content_type=MERGE_PATCH
        )

    def list_pods(self, namespace: str, selector: str) -> list[str]:
        """Return the names of the pods matching a label selector."""
        data = self._json(
            "GET", f"/api/v1/namespaces/{namespace}/pods", params={"labelSelector": selector}
        )
        return [str(i["metadata"]["name"]) for i in data.get("items", [])]

    def list_pod_objects(self, namespace: str) -> list[dict[str, Any]]:
        """Return every pod object in a namespace."""
        data = self._json("GET", f"/api/v1/namespaces/{namespace}/pods")
        return [dict(i) for i in data.get("items", [])]

    def get_cronjob(self, namespace: str, name: str) -> dict[str, Any]:
        """Return the CronJob object."""
        return self._json("GET", f"/apis/batch/v1/namespaces/{namespace}/cronjobs/{name}")

    def get_claim(self, namespace: str, name: str) -> dict[str, Any]:
        """Return the PersistentVolumeClaim object."""
        return self._json("GET", f"/api/v1/namespaces/{namespace}/persistentvolumeclaims/{name}")

    def get_secret_keys(self, namespace: str, name: str) -> list[str]:
        """Return the key names of a Secret; the values are discarded."""
        data = self._json("GET", f"/api/v1/namespaces/{namespace}/secrets/{name}")
        return sorted(str(key) for key in data.get("data") or {})

    def suspend_cronjob(self, namespace: str, name: str, suspend: bool) -> None:
        """Set ``spec.suspend``."""
        self._request(
            "PATCH",
            f"/apis/batch/v1/namespaces/{namespace}/cronjobs/{name}",
            body={"spec": {"suspend": suspend}},
            content_type=MERGE_PATCH,
        )

    def create_job(self, namespace: str, manifest: dict[str, Any]) -> None:
        """Create a Job."""
        self._request("POST", f"/apis/batch/v1/namespaces/{namespace}/jobs", body=manifest)

    def get_job(self, namespace: str, name: str) -> dict[str, Any]:
        """Return the Job object."""
        return self._json("GET", f"/apis/batch/v1/namespaces/{namespace}/jobs/{name}")

    def list_jobs(self, namespace: str, selector: str) -> list[dict[str, Any]]:
        """Return the Jobs matching a label selector."""
        data = self._json(
            "GET",
            f"/apis/batch/v1/namespaces/{namespace}/jobs",
            params={"labelSelector": selector},
        )
        return [i for i in data.get("items", []) if isinstance(i, dict)]

    def delete_job(self, namespace: str, name: str) -> None:
        """Delete a Job with its pods; a missing Job is ignored."""
        self._request(
            "DELETE",
            f"/apis/batch/v1/namespaces/{namespace}/jobs/{name}",
            params={"propagationPolicy": "Background"},
            allow_missing=True,
        )

    def job_logs(self, namespace: str, name: str, tail_lines: int | None = None) -> str:
        """Return the log of the Job's first pod ('' when it has none)."""
        pods = self.list_pods(namespace, f"job-name={name}")
        if not pods:
            return ""
        params = {"tailLines": str(tail_lines)} if tail_lines else None
        path = f"/api/v1/namespaces/{namespace}/pods/{pods[0]}/log"
        return self._request("GET", path, params=params).text


def connect(env_config: EnvironmentConfig, provider_id: str) -> KubeApi:
    """Open a client for one cluster, using the kubeconfig the provider's settings name.

    Args:
        env_config: The environment's configuration.
        provider_id: ``kubernetes`` or ``kubernetes@<cluster>``.

    Returns:
        A connected client; call :meth:`KubeApi.close` when done.

    Raises:
        RestoreError: If the cluster cannot be reached with the kubeconfig.
    """
    from infrafoundry.core.validation import ValidationReport
    from infrafoundry.providers.kubernetes.validator import KubernetesValidator

    scratch = ValidationReport()
    validator = KubernetesValidator(env_config, scratch, provider_name=provider_id)
    info, probe = validator.probe_connection()
    if info is None:
        probe.cleanup()
        reasons = [
            r.message
            for r in scratch.results
            if r.level in (ValidationLevel.WARNING, ValidationLevel.ERROR)
        ] or ["the kubeconfig gave no usable connection (token or client certificate needed)"]
        raise RestoreError("connect", "; ".join(reasons))
    return KubeApi(info, on_close=probe.cleanup)
