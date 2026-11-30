"""Minimal OpenMediaVault JSON-RPC client (``POST /rpc.php``).

One ``requests.Session`` holds the login cookie. A failed call answers HTTP 400 with an
``error`` object whose ``trace`` carries server file paths: only ``error.message`` is ever
read, and error messages and logs never carry request bodies or credentials.
"""

from __future__ import annotations

from typing import Any, Protocol

import requests

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.tls_server_name import ServerNameAdapter

from .settings import OmvSettings

MESSAGE_LIMIT = 200
"""Characters of ``error.message`` kept in an error text."""


class OmvRpcError(InfraFoundryError):
    """OpenMediaVault answered with an error. Carries its message, no trace or credentials."""


class OmvConnectionError(InfraFoundryError):
    """The NAS could not be reached."""


class OmvRpc(Protocol):
    """What the installer needs from an OpenMediaVault client (tests substitute a fake)."""

    def call(
        self,
        service: str,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: int | None = None,
    ) -> Any:
        """Call ``service.method`` and return the ``response`` value."""
        ...

    def login(self) -> None:
        """Open a session with the configured credentials."""
        ...

    def logout(self) -> None:
        """End the session; failures are ignored."""
        ...


class OmvClient:
    """JSON-RPC client over a cookie session.

    Once the NAS holds an installed Let's Encrypt production certificate
    (``settings.tls_server_name``, #1729) the client uses https with the CA chain and that
    host name checked, whatever ``verify_ssl`` says.
    """

    def __init__(self, settings: OmvSettings) -> None:
        """Initialize the client.

        Args:
            settings: Connection settings (credentials stay inside the settings object).
        """
        self._settings = settings
        self._url = f"{settings.base_url}/rpc.php"
        self._timeout = settings.timeout
        self._session = requests.Session()
        self._session.verify = settings.verify_ssl
        self._validated = settings.tls_server_name is not None
        if settings.tls_server_name:
            self._session.verify = True
            self._session.mount(settings.base_url, ServerNameAdapter(settings.tls_server_name))

    def call(
        self,
        service: str,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: int | None = None,
    ) -> Any:
        """Call ``service.method`` and return the ``response`` value.

        Args:
            service: The RPC service, for example ``WebGui``.
            method: The RPC method, for example ``getSettings``.
            params: The call's parameters; an empty object when omitted.
            timeout: Seconds to wait; the settings' ``timeout`` when omitted.

        Raises:
            OmvConnectionError: On a transport failure.
            OmvRpcError: On an HTTP error status or an ``error`` in the body.
        """
        name = f"{service}.{method}"
        body = {"service": service, "method": method, "params": params or {}}
        try:
            response = self._session.post(self._url, json=body, timeout=timeout or self._timeout)
        except requests.exceptions.SSLError as exc:
            if self._validated:
                raise OmvConnectionError(
                    f"The certificate OpenMediaVault presented at {self._settings.base_url} "
                    "failed validation (CA chain or host name). If the installed certificate "
                    "is wrong or expired, restore a working one in the OpenMediaVault web UI "
                    "(System > Certificates > SSL, System > Workbench), then run "
                    "'foundry certs issue' again."
                ) from exc
            raise OmvConnectionError(
                f"Could not reach OpenMediaVault at {self._settings.base_url}: {type(exc).__name__}"
            ) from exc
        except requests.RequestException as exc:
            raise OmvConnectionError(
                f"Could not reach OpenMediaVault at {self._settings.base_url}: {type(exc).__name__}"
            ) from exc
        payload = _decode(response)
        error = payload.get("error") if payload else None
        if response.status_code >= 400 or error:
            raise OmvRpcError(_error_text(name, response.status_code, error))
        return payload.get("response") if payload else None

    def login(self) -> None:
        """Open a session with ``Session.login``.

        A web login answers ``{permissions, sessionid, status, username}`` with no
        ``authenticated`` key, so an error body or an HTTP error is the failure and a
        mapping is the success.

        Raises:
            OmvConnectionError: On a transport failure.
            OmvRpcError: If the login is refused or the answer is not a mapping.
        """
        data = self.call(
            "Session",
            "login",
            {"username": self._settings.username, "password": self._settings.password},
        )
        if not isinstance(data, dict):
            raise OmvRpcError("Session.login failed: no session was opened")

    def logout(self) -> None:
        """End the session with ``Session.logout``; any failure is ignored."""
        try:
            self.call("Session", "logout")
        except InfraFoundryError:
            return


def _decode(response: requests.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _error_text(name: str, status: int, error: Any) -> str:
    """Build an error text from ``error.message`` only; the trace is never read."""
    text = f"{name} failed"
    message = error.get("message") if isinstance(error, dict) else None
    if isinstance(message, str) and message.strip():
        return f"{text}: {message.strip()[:MESSAGE_LIMIT]}"
    if status >= 400:
        return f"{text} (HTTP {status})"
    return text
