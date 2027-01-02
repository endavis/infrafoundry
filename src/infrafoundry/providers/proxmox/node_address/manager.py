"""Read the nodes, then change one node at a time and verify it before the next (#2188).

The hosts file is written over the API, with its digest. SSH is used to restart the services
that use the address. Nothing is rolled back: the run stops, names the step that failed, and
the next apply does what is still missing.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

from infrafoundry.core.exceptions import APIError, InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.corosync.live import ha_warnings
from infrafoundry.providers.proxmox.corosync.spec import RING_KEY_RE
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError, NodeSsh
from infrafoundry.providers.proxmox.node_network.manager import READ_ERRORS, NodeNetworkResult
from infrafoundry.providers.proxmox.node_network.plan import LiveInterface

from .plan import (
    CERTIFICATE,
    HOSTS,
    PUBLISH,
    LiveCluster,
    LiveNode,
    NodeAddressPlan,
    NodeChange,
    NodeState,
    certificate_names,
    compute_plan,
)
from .spec import TYPE_NAME, NodeAddress, addresses_from_resources

logger = logging.getLogger(__name__)

RESTART_CLUSTER = "systemctl restart pve-cluster"
RENEW_CERTIFICATE = "set -eu\npvecm updatecerts --force\nsystemctl restart pveproxy"
# Each pveproxy worker keeps the certificates of the other nodes and refreshes them at most once
# a minute. Until then it answers requests for a node with a new certificate with HTTP 596.
CERTIFICATE_CACHE_SECONDS = 65
_CHECK_ERRORS = (*READ_ERRORS, CorosyncSshError)


def _health(entries: Mapping[str, Mapping[str, Any]], quorate: bool) -> str | None:
    """Return why the cluster is not healthy, or None."""
    offline = sorted(n for n, e in entries.items() if str(e.get("online")) != "1")
    if offline:
        return f"offline node(s): {', '.join(offline)}"
    return None if quorate else "the cluster is not quorate"


class NodeAddressManager:
    """Manages the address the nodes of one cluster use for themselves."""

    def __init__(
        self,
        client: ProxmoxClient,
        ssh: NodeSsh,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        timeout: float = 120,
        interval: float = 5,
    ) -> None:
        """Wire the API client, the SSH runner and the (injectable) clock."""
        self._client = client
        self._ssh = ssh
        self._sleep = sleep
        self._clock = clock
        self._timeout = timeout
        self._interval = interval
        self._renewed: float | None = None
        """When the last certificate was reissued."""

    def plan(
        self,
        resources: list[ResourceConfig],
        *,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
        add_only: bool = False,
    ) -> NodeAddressPlan:
        """Compare the declared addresses with the nodes; writes nothing.

        Args:
            resources: The provider's resources, all of them.
            managed_resources: Managed rows by type; one that left the config is only reported.
            target_resources: Restrict to these resource names.
            add_only: The run releases no row.
        """
        targets = set(target_resources or [])
        wanted = [
            a
            for a in addresses_from_resources(resources)
            if not targets or a.resource_name in targets
        ]
        plan = NodeAddressPlan()
        if wanted:
            plan = compute_plan(wanted, self._read_cluster(wanted))
            if plan.steps:
                plan.warnings.extend(ha_warnings(self._client))
        if not add_only and not targets:
            plan.warnings.extend(
                f"'{name}' left the config; the node's address is left as it is"
                for name in self._left(resources, managed_resources)
            )
        return plan

    def apply(
        self,
        resources: list[ResourceConfig],
        *,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
        add_only: bool = False,
    ) -> NodeNetworkResult:
        """Plan again and change node by node; see :meth:`plan` for the arguments."""
        plan = self.plan(
            resources,
            managed_resources=managed_resources,
            target_resources=target_resources,
            add_only=add_only,
        )
        result = NodeNetworkResult(warnings=list(plan.warnings), refusals=list(plan.refusals))
        if result.refusals:
            return result
        hosts = {a.node: a.ssh_host or a.node for a in addresses_from_resources(resources)}
        for node, change in sorted(plan.changes.items()):
            peer = next(n for n in plan.nodes if n != node)
            error = self._apply_node(change, hosts.get(node, node), hosts.get(peer, peer))
            if error is not None:
                finished = ", ".join(result.completed) or "none"
                result.error = (
                    f"node {node}: {error} Nodes finished before it: {finished}. Nothing was "
                    "rolled back."
                )
                break
            result.completed.append(node)
            name = change.resource_name
            result.outcomes.append(ResourceOutcome(f"proxmox_node_address.{name}", "update", name))
        result.counts["update"] = len(result.completed)
        if result.success:
            self._wait_for_caches()
        if result.success and not add_only and not target_resources:
            result.released = [
                {"resource_type": TYPE_NAME, "name": name}
                for name in self._left(resources, managed_resources)
            ]
        return result

    @staticmethod
    def _left(
        resources: list[ResourceConfig],
        managed_resources: Mapping[str, list[ResourceConfig]] | None,
    ) -> list[str]:
        """Names of the managed rows that are no longer declared."""
        declared = {r.name for r in resources if r.type == TYPE_NAME}
        rows = (managed_resources or {}).get(TYPE_NAME, [])
        return [n for n in dict.fromkeys(r.name for r in rows) if n not in declared]

    # -- reads ----------------------------------------------------------------------------

    def _get(self, endpoint: str, kind: type) -> Any:
        data = self._client.get_json(endpoint).get("data")
        if not isinstance(data, kind):
            raise APIError(f"unexpected answer from {endpoint}", provider="proxmox")
        return data

    def _status(self) -> tuple[dict[str, dict[str, Any]], bool, bool]:
        """Return the node rows by name, whether this is a cluster, and whether it is quorate."""
        status = self._get("cluster/status", list)
        nodes = {str(e["name"]): e for e in status if e.get("type") == "node"}
        cluster = [e for e in status if e.get("type") == "cluster"]
        quorate = all(str(e.get("quorate")) == "1" for e in cluster)
        return nodes, bool(cluster), quorate

    def _hosts(self, node: str) -> tuple[str, str]:
        """Return the hosts file of *node* and its digest."""
        data = self._get(f"nodes/{node}/hosts", dict)
        text, digest = data.get("data"), data.get("digest")
        if not isinstance(text, str) or not isinstance(digest, str) or not digest:
            raise APIError(f"unexpected hosts answer of node {node}", provider="proxmox")
        return text, digest

    def _certificate_names(self, node: str) -> frozenset[str]:
        return certificate_names(self._get(f"nodes/{node}/certificates/info", list))

    def _node_state(self, node: str) -> NodeState:
        text, digest = self._hosts(node)
        rows = self._get(f"nodes/{node}/network", list)
        addresses = frozenset(a for row in rows for a in LiveInterface.from_row(row).addresses)
        return NodeState(text, digest, addresses, self._certificate_names(node))

    def _read_cluster(self, wanted: list[NodeAddress]) -> LiveCluster:
        entries, has_cluster, quorate = self._status()
        rings: dict[str, tuple[str, ...]] = {}
        if has_cluster:
            for entry in self._get("cluster/config/nodes", list):
                name = str(entry.get("name") or entry.get("node"))
                rings[name] = tuple(
                    str(v) for k, v in entry.items() if RING_KEY_RE.match(str(k)) and v
                )
        scoped = {a.node for a in wanted}
        nodes: dict[str, LiveNode] = {}
        for name, entry in entries.items():
            online = str(entry.get("online")) == "1"
            state: NodeState | None = None
            error: str | None = None
            if online and has_cluster and name in scoped:
                try:
                    state = self._node_state(name)
                except READ_ERRORS as exc:
                    error = str(exc)
            nodes[name] = LiveNode(
                name=name,
                online=online,
                ip=str(entry["ip"]) if entry.get("ip") else None,
                ring_addresses=rings.get(name, ()),
                state=state,
                error=error,
            )
        return LiveCluster(nodes=nodes, has_cluster=has_cluster, quorate=quorate)

    # -- writes ---------------------------------------------------------------------------

    def _apply_node(self, change: NodeChange, host: str, peer: str) -> str | None:
        """Change and verify one node; return None on success, else what went wrong."""
        node = change.node
        try:
            entries, _, quorate = self._status()
            if problem := _health(entries, quorate):
                return f"{problem}; nothing was written to this node."
            if self._hosts(node)[1] != change.digest:
                return "/etc/hosts changed since the plan; nothing was written to this node."
            self._ssh.run(host, "true", what="SSH check")
            self._handshake(peer, change.address)
        except _CHECK_ERRORS as exc:
            return f"a check before the first write failed ({exc}); nothing was written to it."

        if HOSTS in change.kinds and (error := self._write_hosts(change)):
            return f"step '{HOSTS}': {error}"
        if PUBLISH in change.kinds and (error := self._publish(change, host)):
            return f"step '{PUBLISH}': {error}"
        if CERTIFICATE in change.kinds and (error := self._renew(change, host)):
            return f"step '{CERTIFICATE}': {error}"
        detail = self._wait(
            lambda: self._ready(node, change.address, host) or self._reachable(peer, change.address)
        )
        return None if detail is None else f"the change could not be verified ({detail})."

    def _write_hosts(self, change: NodeChange) -> str | None:
        node = change.node
        failure = "no error was reported"
        try:
            self._client.post_json(
                f"nodes/{node}/hosts", {"data": change.hosts, "digest": change.digest}
            )
        except InfraFoundryError as exc:
            failure = exc.message
        # Always read back: an answer can get lost after the write.
        try:
            text = self._hosts(node)[0]
        except READ_ERRORS as exc:
            return f"/etc/hosts could not be read back ({exc}); check it on {node}."
        if text != change.hosts:
            return f"/etc/hosts is not as expected after the write ({failure}); check it on {node}."
        return None

    def _publish(self, change: NodeChange, host: str) -> str | None:
        failure = ""
        try:
            self._ssh.run(host, RESTART_CLUSTER, what="restarting pve-cluster")
        except CorosyncSshError as exc:
            failure = f"; {exc}"
        detail = self._wait(lambda: self._ready(change.node, change.address, host))
        if detail is None:
            return None
        return (
            f"the cluster did not publish {change.address} ({detail}{failure}). If pve-cluster "
            f"does not start on {change.node}, put {change.published} back on the node's line in "
            f"/etc/hosts and run '{RESTART_CLUSTER}'."
        )

    def _renew(self, change: NodeChange, host: str) -> str | None:
        node = change.node
        try:
            self._ssh.run(host, RENEW_CERTIFICATE, what="reissuing the certificate")
        except CorosyncSshError as exc:
            return (
                f"{exc}. Run 'systemctl restart pveproxy' on {node}: the next plan can be empty "
                "while the old certificate is still served."
            )
        self._renewed = self._clock()
        detail = self._wait(lambda: self._named(node, change.address))
        return None if detail is None else f"{detail}."

    def _wait_for_caches(self) -> None:
        """Wait until no pveproxy worker rejects a new certificate, for what runs next."""
        if self._renewed is not None:
            left = CERTIFICATE_CACHE_SECONDS - (self._clock() - self._renewed)
            if left > 0:
                logger.info("waiting %.0fs for the certificate caches of the nodes", left)
                self._sleep(left)

    # -- checks ---------------------------------------------------------------------------

    def _handshake(self, peer: str, address: str) -> None:
        """Complete a TLS handshake from *peer* with the web server at *address*."""
        self._ssh.run(
            peer,
            f"timeout 10 openssl s_client -connect {address}:8006 </dev/null >/dev/null",
            what=f"TLS check of {address}:8006",
        )

    def _reachable(self, peer: str, address: str) -> str | None:
        try:
            self._handshake(peer, address)
        except CorosyncSshError as exc:
            return str(exc)
        return None

    def _ready(self, node: str, address: str, host: str) -> str | None:
        """Return why the node is not back with *address*, or None."""
        try:
            entries, _, quorate = self._status()
            if problem := _health(entries, quorate):
                return problem
            published = entries.get(node, {}).get("ip")
            if published != address:
                return f"the cluster publishes {published} for {node}"
            self._get(f"nodes/{node}/status", dict)
            self._ssh.run(host, f"test -d /etc/pve/nodes/{node}", what="checking /etc/pve")
        except _CHECK_ERRORS as exc:
            return str(exc)
        return None

    def _named(self, node: str, address: str) -> str | None:
        try:
            names = self._certificate_names(node)
        except READ_ERRORS as exc:
            return str(exc)
        return None if address in names else f"the certificate of {node} does not name {address}"

    def _wait(self, check: Callable[[], str | None]) -> str | None:
        """Poll *check* until it passes; return None on success, else the last failure."""
        start = self._clock()
        while True:
            detail = check()
            if detail is None:
                return None
            if self._clock() - start >= self._timeout:
                return f"{detail}, after {self._timeout:g}s"
            self._sleep(self._interval)
