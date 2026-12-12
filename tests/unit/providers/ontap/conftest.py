"""Shared builders and the in-memory ONTAP fake for the ONTAP provider tests.

Documentation values only: ``cluster1``, ``svm1``, ``cluster1-01``, ``e0d``, 192.0.2.x.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers._netapp.ontap import OntapAPIError
from infrafoundry.providers.ontap.components.manager import OntapManager
from infrafoundry.providers.ontap.settings import OntapSettings

HOST_IP = "192.0.2.1"

SETTINGS = OntapSettings(
    host="cluster1.example.com",
    username="admin-example",
    password="pw-example",
    fingerprint="a" * 64,
    api_spec_dir=Path("/spec-example"),
)

RAW_SETTINGS: dict[str, Any] = {
    "host": "cluster1.example.com",
    "username": "secret://env_secrets/ontap/username",
    "password": "secret://env_secrets/ontap/password",
    "tls_fingerprint": "AB:" * 31 + "AB",
}


def record(
    name: str = "lif1",
    *,
    svm: str = "svm1",
    address: str = "192.0.2.10",
    netmask: str = "24",
    node: str = "cluster1-01",
    port: str = "e0d",
    policy: str = "default-data-files",
    auto_revert: bool = False,
    scope: str = "svm",
    is_home: bool = True,
    uuid: str | None = None,
) -> dict[str, Any]:
    """Build a nested ``network/ip/interfaces`` REST record."""
    return {
        "uuid": uuid or f"uuid-{svm}-{name}",
        "name": name,
        "scope": scope,
        "svm": {"name": svm},
        "ip": {"address": address, "netmask": netmask},
        "location": {
            "home_node": {"name": node},
            "home_port": {"name": port, "node": {"name": node}},
            "auto_revert": auto_revert,
            "is_home": is_home,
        },
        "service_policy": {"name": policy},
    }


def mgmt_record(
    name: str = "cluster_mgmt",
    *,
    address: str = "192.0.2.1",
    netmask: str = "24",
    uuid: str | None = None,
) -> dict[str, Any]:
    """Build a cluster-scope ``network/ip/interfaces`` record (no SVM)."""
    return {
        "uuid": uuid or f"uuid-{name}",
        "name": name,
        "scope": "cluster",
        "ip": {"address": address, "netmask": netmask},
        "service_policy": {"name": "default-management"},
    }


def mgmt_lif(resource_name: str = "cluster_mgmt", /, **config: Any) -> ResourceConfig:
    """Build a ``network.ip.management_interface`` resource; defaults match ``mgmt_record()``."""
    values: dict[str, Any] = {"role": "cluster", "address": "192.0.2.1", "netmask": 24}
    values.update(config)
    return ResourceConfig(
        name=resource_name,
        type="network.ip.management_interface",
        provider="ontap",
        config={k: v for k, v in values.items() if v is not None},
    )


def lif(resource_name: str = "lif1", /, **config: Any) -> ResourceConfig:
    """Build a ``network.ip.interface`` resource; defaults match ``record()``."""
    values: dict[str, Any] = {
        "svm": "svm1",
        "address": "192.0.2.10",
        "netmask": 24,
        "home_node": "cluster1-01",
        "home_port": "e0d",
        "service_policy": "default-data-files",
    }
    values.update(config)
    return ResourceConfig(
        name=resource_name,
        type="network.ip.interface",
        provider="ontap",
        config={k: v for k, v in values.items() if v is not None},
    )


def route_record(
    destination: str = "0.0.0.0/0",
    gateway: str = "192.0.2.254",
    svm: str | None = None,
    uuid: str | None = None,
) -> dict[str, Any]:
    """Build a ``network/ip/routes`` record (nested, as REST returns it)."""
    address, _, prefix = destination.partition("/")
    row: dict[str, Any] = {
        "uuid": uuid or f"uuid-route-{svm or 'cluster'}-{destination}-{gateway}",
        "scope": "svm" if svm else "cluster",
        "destination": {"address": address, "netmask": prefix},
        "gateway": gateway,
    }
    if svm:
        row["svm"] = {"name": svm}
    return row


def route(resource_name: str = "default_route", /, **config: Any) -> ResourceConfig:
    """Build a ``network.ip.route`` resource; defaults match ``route_record()``."""
    values: dict[str, Any] = {"destination": "0.0.0.0/0", "gateway": "192.0.2.254"}
    values.update(config)
    return ResourceConfig(
        name=resource_name,
        type="network.ip.route",
        provider="ontap",
        config={k: v for k, v in values.items() if v is not None},
    )


def ntp_record(server: str = "ntp.example.com") -> dict[str, Any]:
    """Build a ``cluster/ntp/servers`` record."""
    return {"server": server, "version": "auto"}


def ntp(resource_name: str = "ntp1", /, **config: Any) -> ResourceConfig:
    """Build a ``cluster.ntp.server`` resource; defaults match ``ntp_record()``."""
    values: dict[str, Any] = {"server": "ntp.example.com"}
    values.update(config)
    return ResourceConfig(
        name=resource_name,
        type="cluster.ntp.server",
        provider="ontap",
        config={k: v for k, v in values.items() if v is not None},
    )


def export_rule_record(
    index: int,
    clients: list[str] | None = None,
    ro: list[str] | None = None,
    rw: list[str] | None = None,
    superuser: list[str] | None = None,
    protocols: list[str] | None = None,
) -> dict[str, Any]:
    """Build one rule of a ``protocols/nfs/export-policies`` record."""
    return {
        "index": index,
        "clients": [{"match": c} for c in (clients or ["192.0.2.0/24"])],
        "ro_rule": ro or ["sys"],
        "rw_rule": rw or ["sys"],
        "superuser": superuser or ["sys"],
        "protocols": protocols or ["any"],
    }


def export_policy_record(
    policy: str = "policy1",
    svm: str = "svm1",
    id: int = 12,
    rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a ``protocols/nfs/export-policies`` record."""
    return {"id": id, "name": policy, "svm": {"name": svm}, "rules": rules or []}


def export_rule(resource_name: str = "r1", /, **config: Any) -> ResourceConfig:
    """Build a ``protocols.nfs.export_policy.rule`` resource; defaults match the record."""
    values: dict[str, Any] = {
        "svm": "svm1",
        "policy": "policy1",
        "clients": "192.0.2.0/24",
        "ro_rule": ["sys"],
        "rw_rule": ["sys"],
    }
    values.update(config)
    return ResourceConfig(
        name=resource_name,
        type="protocols.nfs.export_policy.rule",
        provider="ontap",
        config={k: v for k, v in values.items() if v is not None},
    )


def make_env(
    settings: dict[str, Any] | None = None, secrets: dict[str, Any] | None = None
) -> EnvironmentConfig:
    """Build an EnvironmentConfig with ONTAP provider settings."""
    return EnvironmentConfig(
        name="test",
        provider_settings={"ontap": settings} if settings is not None else {},
        secrets=secrets or {},
    )


def _set(body: dict[str, Any], dotted: str, value: Any) -> None:
    *parents, leaf = dotted.split(".")
    for step in parents:
        body = body.setdefault(step, {})
    body[leaf] = value


class FakeOntapService:
    """A stateful stand-in for the cluster: writes change what the next read returns."""

    def __init__(
        self,
        rows: list[dict[str, Any]] | None = None,
        *,
        fail_on: Callable[[str, dict[str, Any]], bool] | None = None,
    ) -> None:
        self.rows: list[dict[str, Any]] = list(rows or [])
        self.calls: list[tuple[str, str | None, dict[str, Any]]] = []
        self.reads: list[list[str]] = []
        self.mgmt_reads = 0
        self.routes: list[dict[str, Any]] = []
        self.route_reads = 0
        self.ntp_servers: list[dict[str, Any]] = []
        self.ntp_reads = 0
        self.export_policies: list[dict[str, Any]] = []
        self.export_reads = 0
        self.fail_on = fail_on
        self.version = "NetApp Release 9.18.1"
        self.names: dict[str, set[str]] = {
            "svms": {"svm1"},
            "nodes": {"cluster1-01"},
            "ports": {"cluster1-01:e0d"},
        }

    def _maybe_fail(self, kind: str, fields: dict[str, Any]) -> None:
        if self.fail_on is not None and self.fail_on(kind, fields):
            raise OntapAPIError("ONTAP rejected the request: boom (code 1)")

    def list_interfaces(self, svms: Sequence[str]) -> list[dict[str, Any]]:
        self.reads.append(list(svms))
        return [copy.deepcopy(r) for r in self.rows if r.get("svm", {}).get("name") in svms]

    def list_management_interfaces(self) -> list[dict[str, Any]]:
        self.mgmt_reads += 1
        return [copy.deepcopy(r) for r in self.rows if r.get("scope") == "cluster"]

    def create_interface(self, **fields: Any) -> None:
        self._maybe_fail("create", fields)
        self.calls.append(("create", None, dict(fields)))
        new: dict[str, Any] = {"scope": "svm", "location": {"is_home": True}}
        for dotted, value in fields.items():
            _set(new, dotted, value)
        new["uuid"] = f"uuid-{new['svm']['name']}-{new['name']}"
        self.rows.append(new)

    def update_interface(self, uuid: str, **fields: Any) -> None:
        self._maybe_fail("update", fields)
        self.calls.append(("update", uuid, dict(fields)))
        row = next(r for r in self.rows if r["uuid"] == uuid)
        for dotted, value in fields.items():
            _set(row, dotted, value)

    def delete_interface(self, uuid: str) -> None:
        self._maybe_fail("delete", {})
        self.calls.append(("delete", uuid, {}))
        self.rows = [r for r in self.rows if r["uuid"] != uuid]

    def list_routes(self) -> list[dict[str, Any]]:
        self.route_reads += 1
        return [copy.deepcopy(r) for r in self.routes]

    def create_route(self, **fields: Any) -> None:
        self._maybe_fail("create_route", fields)
        self.calls.append(("create_route", None, dict(fields)))
        new: dict[str, Any] = {"scope": "svm" if "svm.name" in fields else "cluster"}
        for dotted, value in fields.items():
            _set(new, dotted, value)
        new["uuid"] = f"uuid-new-route-{len(self.routes)}"
        self.routes.append(new)

    def delete_route(self, uuid: str) -> None:
        self._maybe_fail("delete_route", {})
        self.calls.append(("delete_route", uuid, {}))
        self.routes = [r for r in self.routes if r["uuid"] != uuid]

    def list_ntp_servers(self) -> list[dict[str, Any]]:
        self.ntp_reads += 1
        return [copy.deepcopy(r) for r in self.ntp_servers]

    def create_ntp_server(self, server: str) -> None:
        self._maybe_fail("create_ntp", {"server": server})
        self.calls.append(("create_ntp", None, {"server": server}))
        self.ntp_servers.append(ntp_record(server))

    def delete_ntp_server(self, server: str) -> None:
        self._maybe_fail("delete_ntp", {"server": server})
        self.calls.append(("delete_ntp", server, {}))
        self.ntp_servers = [r for r in self.ntp_servers if r["server"] != server]

    def cluster_info(self) -> dict[str, Any]:
        return {"name": "cluster1", "version": {"full": self.version}}

    def list_names(self, kind: str) -> set[str]:
        return set(self.names[kind])

    @property
    def writes(self) -> list[str]:
        return [c[0] for c in self.calls]

    def list_export_policies(self) -> list[dict[str, Any]]:
        self.export_reads += 1
        return [copy.deepcopy(p) for p in self.export_policies]

    def _policy(self, policy_id: int) -> dict[str, Any]:
        return next(p for p in self.export_policies if p["id"] == policy_id)

    def create_export_rule(self, policy_id: int, body: dict[str, Any]) -> None:
        self._maybe_fail("create_export", body)
        self.calls.append(("create_export", f"{policy_id}/-", body))
        rules = self._policy(policy_id)["rules"]
        new = export_rule_record(max((r["index"] for r in rules), default=0) + 1)
        new.update(copy.deepcopy(body))
        rules.append(new)

    def update_export_rule(self, policy_id: int, index: int, body: dict[str, Any]) -> None:
        self._maybe_fail("update_export", body)
        self.calls.append(("update_export", f"{policy_id}/{index}", body))
        rule = next(r for r in self._policy(policy_id)["rules"] if r["index"] == index)
        rule.update(copy.deepcopy(body))

    def delete_export_rule(self, policy_id: int, index: int) -> None:
        """Delete a rule and renumber the higher indexes down by one, as ONTAP does."""
        self._maybe_fail("delete_export", {})
        self.calls.append(("delete_export", f"{policy_id}/{index}", {}))
        policy = self._policy(policy_id)
        policy["rules"] = [r for r in policy["rules"] if r["index"] != index]
        for rule in policy["rules"]:
            if rule["index"] > index:
                rule["index"] -= 1


def manager_for(
    fake: FakeOntapService, tmp_path: Path, host_ip: str | None = HOST_IP
) -> OntapManager:
    """Build a manager that talks to the fake and resolves the host to ``host_ip``."""
    return OntapManager(tmp_path, lambda _settings: fake, lambda _host: host_ip)


@pytest.fixture(autouse=True)
def _settings_loader() -> Iterator[None]:
    """Serve ``SETTINGS`` to every manager instead of reading a config repository."""
    with patch("infrafoundry.providers.ontap.components.manager.load_settings") as loader:
        loader.return_value = SETTINGS
        yield


@pytest.fixture
def fake() -> FakeOntapService:
    """A cluster that holds one converged LIF."""
    return FakeOntapService([record()])
