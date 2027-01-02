"""A fake Proxmox client that keeps the live and the staged network of each node."""

from __future__ import annotations

import copy
from typing import Any

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig

UPID = "UPID:node:reload"


def vlan_row(name: str, address: str | None = None, **extra: Any) -> dict[str, Any]:
    parent, tag = name.rsplit(".", 1)
    row: dict[str, Any] = {
        "iface": name,
        "type": "vlan",
        "vlan-id": tag,
        "vlan-raw-device": parent,
        "autostart": 1,
        "active": 1,
        "method": "static",
    }
    if address:
        row["cidr"] = address
    row.update(extra)
    return row


def static_row(name: str, kind: str, address: str | None = None, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"iface": name, "type": kind, "autostart": 1, "active": 1, **extra}
    if address:
        row["cidr"] = address
    return row


def resource(name: str, **config: Any) -> ResourceConfig:
    return ResourceConfig(
        name=name, type="node_vlan", provider="proxmox", config={"name": name, **config}
    )


class FakeNetworkClient:
    """Nodes ``pve1`` and ``pve2``, managed over ``vmbr0.60``, corosync on ``eno2``."""

    def __init__(self, nodes: tuple[str, ...] = ("pve1", "pve2"), cluster: bool = True) -> None:
        self.api_url = "https://192.0.2.11:8006/api2/json"
        self.cluster = cluster
        self.quorate = 1
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.failures: dict[tuple[str, str], list[Exception]] = {}
        self.task: dict[str, Any] = {"status": "stopped", "exitstatus": "OK"}
        self.nodes: dict[str, dict[str, Any]] = {}
        self.live: dict[str, dict[str, dict[str, Any]]] = {}
        self.staged: dict[str, dict[str, dict[str, Any]] | None] = {}
        for number, name in enumerate(nodes, start=1):
            self.nodes[name] = {
                "ip": f"192.0.2.1{number}",
                "online": 1,
                "ring0_addr": f"198.51.100.1{number}",
            }
            self.staged[name] = None
            self.live[name] = {}
            self.add(name, static_row("eno1", "eth"))
            self.add(name, static_row("eno2", "eth", f"198.51.100.1{number}/24"))
            self.add(name, static_row("vmbr0", "bridge", bridge_ports="eno1"))
            self.add(name, vlan_row("vmbr0.60", f"192.0.2.1{number}/24", gateway="192.0.2.1"))

    def add(self, node: str, row: dict[str, Any]) -> None:
        self.live[node][row["iface"]] = row

    @property
    def writes(self) -> list[tuple[str, str, dict[str, Any]]]:
        return [c for c in self.calls if c[0] != "GET"]

    @property
    def reloads(self) -> list[str]:
        return [e for m, e, _ in self.writes if m == "PUT" and e.endswith("/network")]

    def _record(self, method: str, endpoint: str, data: dict[str, Any] | None = None) -> None:
        self.calls.append((method, endpoint, dict(data or {})))
        if queue := self.failures.get((method, endpoint)):
            raise queue.pop(0)

    def get_json(self, endpoint: str) -> dict[str, Any]:
        self._record("GET", endpoint)
        parts = endpoint.split("/")
        if endpoint == "cluster/status":
            data = [
                {"type": "node", "name": n, "ip": v["ip"], "online": v["online"]}
                for n, v in self.nodes.items()
            ]
            if self.cluster:
                data.append({"type": "cluster", "name": "lab", "quorate": self.quorate})
            return {"data": data}
        if endpoint == "cluster/config/nodes":
            return {
                "data": [{"node": n, "ring0_addr": v["ring0_addr"]} for n, v in self.nodes.items()]
            }
        if parts[2] == "tasks":
            return {"data": dict(self.task)}
        node = parts[1]
        staged = self.staged[node]
        rows = self.live[node] if staged is None else staged
        payload: dict[str, Any] = {"data": copy.deepcopy(list(rows.values()))}
        if staged is not None:
            payload["changes"] = "--- interfaces\n+++ interfaces.new\n"
        return payload

    def _staging(self, node: str) -> dict[str, dict[str, Any]]:
        staged = self.staged[node]
        if staged is None:
            staged = self.staged[node] = copy.deepcopy(self.live[node])
        return staged

    def _stage(self, node: str, name: str, data: dict[str, Any]) -> None:
        staged = self._staging(node)
        if data.get("gateway") and any(r.get("gateway") for n, r in staged.items() if n != name):
            raise APIError("Default gateway already exists", status_code=400)
        row = staged.setdefault(name, vlan_row(name, active=0))
        # Like Proxmox VE: an update that omits cidr6 drops the IPv6 address.
        for key in ("cidr6", "address6", "netmask6", "method6"):
            row.pop(key, None)
        row.update({k: v for k, v in data.items() if k not in ("iface", "delete")})
        if "delete" in data:
            row.pop(data["delete"], None)
        if "mtu" in data:
            row["mtu"] = str(data["mtu"])
        if "comments" in data:
            row["comments"] = f"{data['comments']}\n"

    def post_json(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        self._record("POST", endpoint, data)
        self._stage(endpoint.split("/")[1], data["iface"], data)
        return {"data": None}

    def put_json(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        parts = endpoint.split("/")
        node = parts[1]
        self._record("PUT", endpoint, data)
        if len(parts) == 4:
            self._stage(node, parts[3], data)
            return {"data": None}
        self.reload(node)
        return {"data": UPID}

    def reload(self, node: str) -> None:
        if (staged := self.staged[node]) is not None:
            for row in staged.values():
                row["active"] = 1
            self.live[node] = staged
            self.staged[node] = None

    def delete_json(self, endpoint: str) -> dict[str, Any]:
        self._record("DELETE", endpoint)
        parts = endpoint.split("/")
        if len(parts) == 3:
            self.staged[parts[1]] = None
        else:
            del self._staging(parts[1])[parts[3]]
        return {"data": None}
