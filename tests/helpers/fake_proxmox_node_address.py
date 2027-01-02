"""A fake three node cluster behind the Proxmox API and SSH, for ``node_address``.

Restarting ``pve-cluster`` publishes the address of the node's hosts line, and
``pvecm updatecerts`` puts the published address into the certificate.
"""

from __future__ import annotations

import hashlib
from typing import Any

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError


def old_ip(number: int) -> str:
    return f"192.0.2.1{number}"


def new_ip(number: int) -> str:
    return f"198.51.100.1{number}"


def hosts_text(node: str, address: str) -> str:
    return (
        "127.0.0.1 localhost.localdomain localhost\n"
        f"{address} {node}.example.com {node}\n"
        "\n"
        "# The following lines are desirable for IPv6 capable hosts\n"
        "::1     ip6-localhost ip6-loopback\n"
    )


def resource(name: str, **config: Any) -> ResourceConfig:
    return ResourceConfig(
        name=name, type="node_address", provider="proxmox", config={"name": name, **config}
    )


def declared(*numbers: int, **extra: Any) -> list[ResourceConfig]:
    """One resource per node that moves it to its new address."""
    return [
        resource(f"pve{n}", node=f"pve{n}", fqdn=f"pve{n}.example.com", address=new_ip(n), **extra)
        for n in numbers
    ]


class FakeCluster:
    """The state, the API client and the SSH runner of a cluster in one object."""

    def __init__(self, nodes: int = 3) -> None:
        self.calls: list[tuple[str, str]] = []
        """Every API and SSH call, in order: ``(method or ssh host, endpoint or script)``."""
        self.failures: dict[tuple[str, str], list[Exception]] = {}
        """Exceptions to raise, by ``(method, endpoint)`` or ``("SSH", script substring)``."""
        self.lose_post: str | None = None
        """``"before"`` or ``"after"`` the write: the POST answer is lost."""
        self.drop_after_restart = 0
        """How many calls fail after each restart of ``pve-cluster``."""
        self.publishes = True
        self._dropping = 0
        self.cluster = True
        self.quorate = 1
        self.nodes: dict[str, dict[str, Any]] = {}
        self.ha: list[dict[str, Any]] = []
        for n in range(1, nodes + 1):
            self.nodes[f"pve{n}"] = {
                "online": 1,
                "published": old_ip(n),
                "hosts": hosts_text(f"pve{n}", old_ip(n)),
                "addresses": [old_ip(n), new_ip(n), f"203.0.113.1{n}"],
                "ring": f"203.0.113.1{n}",
                "san": ["127.0.0.1", "localhost", old_ip(n), f"pve{n}", f"pve{n}.example.com"],
                "custom": False,
            }

    # -- views ------------------------------------------------------------------------------

    @property
    def writes(self) -> list[tuple[str, str]]:
        """The calls that change something."""
        return [
            c
            for c in self.calls
            if c[0] == "POST" or (c[0] != "GET" and ("restart" in c[1] or "updatecerts" in c[1]))
        ]

    def digest(self, node: str) -> str:
        return hashlib.sha1(self.nodes[node]["hosts"].encode(), usedforsecurity=False).hexdigest()

    # -- API --------------------------------------------------------------------------------

    def _record(self, method: str, endpoint: str) -> None:
        self.calls.append((method, endpoint))
        if self._dropping and method == "GET":
            self._dropping -= 1
            raise APIError("connection refused")
        if queue := self.failures.get((method, endpoint)):
            raise queue.pop(0)

    def get_json(self, endpoint: str) -> dict[str, Any]:
        self._record("GET", endpoint)
        parts = endpoint.split("/")
        if endpoint == "cluster/status":
            rows: list[dict[str, Any]] = [
                {"type": "node", "name": n, "ip": v["published"], "online": v["online"]}
                for n, v in self.nodes.items()
            ]
            if self.cluster:
                rows.append({"type": "cluster", "name": "lab", "quorate": self.quorate})
            return {"data": rows}
        if endpoint == "cluster/config/nodes":
            return {"data": [{"node": n, "ring0_addr": v["ring"]} for n, v in self.nodes.items()]}
        if endpoint == "cluster/ha/resources":
            return {"data": list(self.ha)}
        node = self.nodes[parts[1]]
        if parts[2] == "hosts":
            return {"data": {"data": node["hosts"], "digest": self.digest(parts[1])}}
        if parts[2] == "network":
            return {
                "data": [
                    {"iface": f"vmbr{i}", "type": "bridge", "cidr": f"{a}/24", "autostart": 1}
                    for i, a in enumerate(node["addresses"])
                ]
            }
        if parts[2] == "certificates":
            info = [
                {"filename": "pve-root-ca.pem"},
                {"filename": "pve-ssl.pem", "san": list(node["san"])},
            ]
            if node["custom"]:
                info.append({"filename": "pveproxy-ssl.pem", "san": ["pve.example.net"]})
            return {"data": info}
        return {"data": {"uptime": 1}}

    def post_json(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        self._record("POST", endpoint)
        node = endpoint.split("/")[1]
        if self.lose_post == "before":
            raise APIError("connection reset")
        if data["digest"] != self.digest(node):
            raise APIError("detected modified configuration", status_code=500)
        self.nodes[node]["hosts"] = data["data"]
        if self.lose_post == "after":
            raise APIError("connection reset")
        return {"data": None}

    # -- SSH --------------------------------------------------------------------------------

    def run(self, host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        self.calls.append((host, script))
        node = self.nodes.get(host.split(".")[0])
        for (kind, needle), queue in self.failures.items():
            if kind == "SSH" and needle in script and queue:
                raise queue.pop(0)
        if self._dropping and script.startswith("test -d"):
            self._dropping -= 1
            raise CorosyncSshError(f"{what} on '{host}' failed (exit 255)")
        if node is not None and "restart pve-cluster" in script:
            if self.publishes:
                node["published"] = node["hosts"].split("\n")[1].split()[0]
            self._dropping = self.drop_after_restart
        if node is not None and "updatecerts" in script:
            node["san"] = ["127.0.0.1", "localhost", node["published"], host]
        return ""
