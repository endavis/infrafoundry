"""AIQUM REST service layer over pynetappfoundry (ADR-0042).

:func:`connect_aiqum` builds an :class:`AiqumService` for one Active IQ Unified Manager
instance. Credentials and the TLS pin are injected in memory (see ``_adapter``). The
pynetappfoundry ``AIQUMAPIClient`` ships no data-source methods, so the service uses its
generic ``get_all_records`` and ``call_endpoint``. Errors map to the exceptions below; no
message carries a credential, and request bodies (which hold the ONTAP password) are
never logged: ``call_endpoint`` logs the body of GET requests only.

pynetappfoundry is imported inside functions only, so importing this module works on a
core-only install and :func:`connect_aiqum` is where a missing extra surfaces.
"""

from __future__ import annotations

import logging
import urllib.parse
from typing import TYPE_CHECKING, Any, Protocol

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.tls_server_name import ServerNameAdapter
from infrafoundry.providers._netapp import require_pynetappfoundry
from infrafoundry.providers._netapp.ontap import ConnectionParams, spec_hint

if TYPE_CHECKING:
    from pynetappfoundry.clients.aiqum.api import AIQUMAPIClient
    from requests import Session

logger = logging.getLogger(__name__)

CLUSTERS_PATH = "/admin/datasources/clusters"
"""Relative to the API base path (``/api``)."""
ADD_TIMEOUT = 180
"""Adding a cluster returns only after AIQUM has set up its agent link to the cluster:
12 s when it works, 86 s when the cluster cannot reach AIQUM (#1167)."""
CONFLICT = 409


class AiqumError(InfraFoundryError):
    """Base class of the AIQUM service errors. Never carries a credential."""


class AiqumAPIError(AiqumError):
    """AIQUM rejected a request."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Initialize the error.

        Args:
            message: The message, without credentials.
            status: The HTTP status code of the response, when there was one.
        """
        super().__init__(message)
        self.status = status


class AiqumConnectionError(AiqumError):
    """AIQUM could not be reached, or its certificate did not match the pin."""


class AiqumSpecMissingError(AiqumError):
    """The AIQUM OpenAPI spec is not where ``api_spec_dir`` points."""


class AiqumService(Protocol):
    """What the provider's manager needs from AIQUM."""

    def list_cluster_sources(self) -> list[dict[str, Any]]:
        """Return AIQUM's cluster data sources (``key``, ``name``, ``address``, ``status``,
        ``status_message``, ``operation``)."""
        ...

    def add_cluster_source(self, *, address: str, username: str, password: str, port: int) -> bool:
        """Add a cluster data source (one POST, never retried).

        Returns:
            True when AIQUM created it, False when it answered 409 (already present).
        """
        ...

    def delete_cluster_source(self, key: str) -> None:
        """Delete the cluster data source with this key."""
        ...


class PynetappAiqumService:
    """An :class:`AiqumService` backed by a real ``AIQUMAPIClient``."""

    def __init__(self, client: AIQUMAPIClient, host: str) -> None:
        """Initialize the service.

        Args:
            client: The pynetappfoundry client, built by :func:`connect_aiqum`.
            host: The AIQUM address, for messages.
        """
        self._client = client
        self._host = host

    def _translate(self, exc: Exception) -> AiqumError:
        """Map a library or HTTP exception to a service error without credentials."""
        import requests
        from pynetappfoundry.clients.trust import HostIdentityChangedError

        if isinstance(exc, HostIdentityChangedError):
            return AiqumConnectionError(
                f"the TLS certificate presented by '{self._host}' does not match the pinned "
                "tls_fingerprint; if the certificate was replaced on purpose, re-pin "
                "tls_fingerprint (openssl x509 -noout -fingerprint -sha256)"
            )
        if isinstance(exc, requests.HTTPError):
            status = getattr(getattr(exc, "response", None), "status_code", None)
            return AiqumAPIError(_http_message(exc), status if isinstance(status, int) else None)
        if isinstance(exc, requests.exceptions.SSLError):
            return AiqumConnectionError(
                f"TLS verification of '{self._host}' failed: check tls_fingerprint, ca_bundle "
                "and verify_ssl"
            )
        if isinstance(exc, requests.RequestException):
            return AiqumConnectionError(f"cannot reach '{self._host}': {type(exc).__name__}")
        return AiqumError(f"{type(exc).__name__}: {exc}")

    def list_cluster_sources(self) -> list[dict[str, Any]]:
        """Return AIQUM's cluster data sources."""
        try:
            response = self._client.get_all_records(CLUSTERS_PATH)
        except Exception as exc:
            raise self._translate(exc) from None
        records = response.get("records") if isinstance(response, dict) else response
        return [r for r in records or [] if isinstance(r, dict)]

    def add_cluster_source(self, *, address: str, username: str, password: str, port: int) -> bool:
        """Add a cluster data source with one POST, no retry and a 180 s timeout.

        The client has no per-call timeout, so its timeout is raised around the call and
        restored afterwards. The body holds the ONTAP password and is never logged.
        """
        import requests
        from pynetappfoundry.core.models import RetryConfig

        body = {
            "address": address,
            "username": username,
            "password": password,
            "port": port,
            "protocol": "https",
        }
        previous = self._client.timeout
        self._client.timeout = max(previous, ADD_TIMEOUT)
        try:
            self._client.call_endpoint(
                CLUSTERS_PATH,
                method="POST",
                body=body,
                retry_config=RetryConfig(enabled=False),
            )
        except requests.HTTPError as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == CONFLICT:
                return False
            raise self._translate(exc) from None
        except Exception as exc:
            raise self._translate(exc) from None
        finally:
            self._client.timeout = previous
        return True

    def delete_cluster_source(self, key: str) -> None:
        """Delete the cluster data source with this key."""
        try:
            self._client.call_endpoint(
                f"{CLUSTERS_PATH}/{{key}}",
                method="DELETE",
                path_params={"key": urllib.parse.quote(key, safe="")},
            )
        except Exception as exc:
            raise self._translate(exc) from None


def _http_message(exc: Exception) -> str:
    """Return AIQUM's error message of a failed request, else the status line."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    message: Any = None
    try:
        body = response.json() if response is not None else {}
    except ValueError:
        body = {}
    if isinstance(body, dict):
        error = body.get("error")
        message = error.get("message") if isinstance(error, dict) else body.get("message")
    if message:
        return f"AIQUM rejected the request (HTTP {status}): {message}"
    return f"AIQUM rejected the request (HTTP {status})" if status else "AIQUM rejected the request"


def connect_aiqum(params: ConnectionParams, *, session: Session | None = None) -> AiqumService:
    """Build the service for one AIQUM, with credentials and the TLS pin held in memory.

    Args:
        params: Host, credentials, trust settings and the spec path.
        session: A ``requests`` session to use; replaced in tests.

    Raises:
        NetAppDependencyError: If pynetappfoundry is not installed.
        AiqumSpecMissingError: If the OpenAPI spec is not at ``params.spec_file``.
    """
    require_pynetappfoundry()
    if not params.spec_file.is_file():
        raise AiqumSpecMissingError(spec_hint(params.spec_file, "aiqum"))

    from pynetappfoundry.clients.aiqum.api import AIQUMAPIClient

    from ._adapter import InMemoryConfig, PinnedFingerprintStore

    config = InMemoryConfig(
        cluster=params.host,
        username=params.username,
        password=params.password,
        spec_dir=params.spec_file.parent.parent,
        timeout=params.timeout,
        trust=PinnedFingerprintStore(params.fingerprint),
        verify=params.verify_ssl if params.fingerprint is None else None,
        ca_bundle=str(params.ca_bundle) if params.ca_bundle else None,
        section="aiqums",
    )
    extra: dict[str, Any] = {} if session is None else {"session": session}
    client = AIQUMAPIClient(params.host, config, **extra)
    if params.check_host_name and params.fingerprint is None:
        # The host is an IP address (a ``--connect-address`` run, #1920): add SNI and the
        # host name check for the configured name, keeping ``verify`` and ``ca_bundle``.
        client.session.mount(client.base_url, ServerNameAdapter(params.check_host_name))
    return PynetappAiqumService(client, params.host)
