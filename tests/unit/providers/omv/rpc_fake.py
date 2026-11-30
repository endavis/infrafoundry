"""A scripted OpenMediaVault JSON-RPC endpoint for the install tests (documentation values)."""

from __future__ import annotations

import copy
from typing import Any

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.providers.omv.client import OmvRpcError
from infrafoundry.providers.omv.components.certificate import NEW_OBJECT_UUID


class FakeOmv:
    """In-memory certificate list and web UI settings with a call log."""

    def __init__(self, *, sslport: int = 443) -> None:
        self.certs: list[dict[str, Any]] = []
        self.webgui: dict[str, Any] = {
            "port": 80,
            "enablessl": False,
            "sslport": sslport,
            "forcesslonly": False,
            "sslcertificateref": "",
            "timeout": 5,
        }
        self.calls: list[tuple[str, str, dict[str, Any], int | None]] = []
        self.errors: dict[tuple[str, str], InfraFoundryError] = {}
        self.created = 0
        self.logged_in = False
        self.logins = 0
        self.logouts = 0
        self.login_error: InfraFoundryError | None = None

    def names(self) -> list[str]:
        return [f"{service}.{method}" for service, method, _, _ in self.calls]

    def params(self, name: str) -> list[dict[str, Any]]:
        return [p for service, method, p, _ in self.calls if f"{service}.{method}" == name]

    def login(self) -> None:
        if self.login_error is not None:
            raise self.login_error
        self.logged_in = True
        self.logins += 1

    def logout(self) -> None:
        self.logged_in = False
        self.logouts += 1

    def call(
        self,
        service: str,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: int | None = None,
    ) -> Any:
        self.calls.append((service, method, copy.deepcopy(params or {}), timeout))
        error = self.errors.get((service, method))
        if error is not None:
            raise error
        key = (service, method)
        if key == ("CertificateMgmt", "getList"):
            return {"total": len(self.certs), "data": copy.deepcopy(self.certs)}
        if key == ("CertificateMgmt", "set"):
            return self._set_certificate(params or {})
        if key == ("CertificateMgmt", "delete"):
            return self._delete_certificate((params or {})["uuid"])
        if key == ("WebGui", "getSettings"):
            return copy.deepcopy(self.webgui)
        if key == ("WebGui", "setSettings"):
            self.webgui = copy.deepcopy(params or {})
            return None
        if key == ("Config", "applyChanges"):
            return None
        raise AssertionError(f"unexpected call {service}.{method}")

    def _set_certificate(self, params: dict[str, Any]) -> dict[str, Any]:
        uuid = params["uuid"]
        if uuid == NEW_OBJECT_UUID:
            self.created += 1
            row = {"uuid": f"uuid-{self.created}", **_stored(params)}
            self.certs.append(row)
            return copy.deepcopy(row)
        row = next(r for r in self.certs if r["uuid"] == uuid)
        row.update(_stored(params))
        return copy.deepcopy(row)

    def _delete_certificate(self, uuid: str) -> None:
        if self.webgui.get("sslcertificateref") == uuid:
            raise OmvRpcError(f"CertificateMgmt.delete failed: {uuid} is still referenced")
        remaining = [r for r in self.certs if r["uuid"] != uuid]
        if len(remaining) == len(self.certs):
            raise OmvRpcError(f"CertificateMgmt.delete failed: {uuid} does not exist")
        self.certs[:] = remaining


def _stored(params: dict[str, Any]) -> dict[str, Any]:
    return {
        "certificate": params["certificate"],
        "privatekey": params["privatekey"],
        "comment": params["comment"],
    }
