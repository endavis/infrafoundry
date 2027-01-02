"""Read the nodes, then apply one node at a time: stage, reload once, verify.

A staging error reverts the staged changes. Nothing is rolled back after a reload: the run
stops before the next node and says what to do on the console.
"""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from infrafoundry.core.exceptions import APIError, InfraFoundryError
from infrafoundry.core.managed_set import ReleasedResource
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.corosync.spec import RING_KEY_RE

from .plan import (
    CREATE,
    DELETE,
    UPDATE,
    LiveCluster,
    LiveInterface,
    LiveNode,
    NodeNetworkPlan,
    Resolver,
    Step,
    compute_destroy,
    compute_plan,
    count_steps,
    differences,
    scope_nodes,
)
from .spec import TYPE_NAME, NodeVlan, managed_keys, vlans_from_resources

logger = logging.getLogger(__name__)

# A read that cannot be parsed counts like one that failed.
_READ_ERRORS = (InfraFoundryError, KeyError, TypeError, ValueError, AttributeError)

_CONSOLE = (
    "On the console of {node}, check /etc/network/interfaces, correct it and run 'ifreload -a'. "
    "Nothing was rolled back."
)


def _resolve(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, None)]


@dataclass
class NodeNetworkResult:
    """The outcome of an apply or destroy."""

    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    counts: dict[str, int] = field(default_factory=lambda: count_steps([]))
    outcomes: list[ResourceOutcome] = field(default_factory=list)
    completed: list[str] = field(default_factory=list)
    """Nodes that were changed and verified."""
    released: list[ReleasedResource] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """True when nothing was refused and every node was verified."""
        return not self.refusals and self.error is None


def _refused(exc: InfraFoundryError) -> bool:
    """True when the API answered with a client error, so the write did not happen."""
    status = exc.status_code if isinstance(exc, APIError) else None
    return status is not None and 400 <= status < 500


def _outcomes(steps: list[Step]) -> list[ResourceOutcome]:
    """One outcome per resource name; a changed identity is one ``update``."""
    actions: dict[str, str] = {}
    for step in steps:
        actions[step.resource_name] = UPDATE if step.replaces else step.kind
    return [
        ResourceOutcome(f"proxmox_node_network.{name}", action, name)
        for name, action in actions.items()
    ]


class NodeNetworkManager:
    """Manages the VLAN interfaces of the nodes of one cluster."""

    def __init__(
        self,
        client: ProxmoxClient,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        resolve: Resolver = _resolve,
        timeout: float = 60,
        interval: float = 3,
    ) -> None:
        """Wire the API client and the (injectable) clock and name resolver."""
        self._client = client
        self._sleep = sleep
        self._clock = clock
        self._resolve = resolve
        self._timeout = timeout
        self._interval = interval

    def plan(
        self,
        resources: list[ResourceConfig],
        *,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
        add_only: bool = False,
    ) -> NodeNetworkPlan:
        """Diff the declared interfaces against the nodes; writes nothing.

        Args:
            resources: The provider's resources, all of them.
            managed_resources: Managed rows by type; only these are ever deleted.
            target_resources: Restrict to these resource names.
            add_only: Suppress the delete of interfaces that left the config.
        """
        desired = vlans_from_resources(resources)
        managed, _ = managed_keys(list((managed_resources or {}).get(TYPE_NAME, [])))
        targets = set(target_resources or [])
        if not scope_nodes(desired, managed, targets, add_only):
            return NodeNetworkPlan()
        return compute_plan(
            desired,
            self._read_cluster(),
            managed,
            resolve=self._resolve,
            targets=targets,
            add_only=add_only,
        )

    def apply(
        self,
        resources: list[ResourceConfig],
        *,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
        add_only: bool = False,
    ) -> NodeNetworkResult:
        """Plan again and write; see :meth:`plan` for the arguments."""
        plan = self.plan(
            resources,
            managed_resources=managed_resources,
            target_resources=target_resources,
            add_only=add_only,
        )
        targets = set(target_resources or [])
        wanted = [
            v for v in vlans_from_resources(resources) if not targets or v.resource_name in targets
        ]
        result = self._run(plan, wanted)
        if result.success and not add_only and not targets:
            rows = list((managed_resources or {}).get(TYPE_NAME, []))
            _, unreadable = managed_keys(rows)
            declared = {r.name for r in resources if r.type == TYPE_NAME}
            result.released = [
                {"resource_type": TYPE_NAME, "name": name}
                for name in dict.fromkeys(r.name for r in rows)
                if name not in declared and name not in unreadable
            ]
        return result

    def destroy(
        self,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> NodeNetworkResult:
        """Delete the selected declared interfaces that exist.

        Args:
            resources: The provider's resources.
            target_resources: Restrict to these resource names.
        """
        desired = vlans_from_resources(resources)
        targets = set(target_resources or [])
        if not any(not targets or d.resource_name in targets for d in desired):
            return NodeNetworkResult()
        plan = compute_destroy(
            desired, self._read_cluster(), resolve=self._resolve, targets=targets
        )
        return self._run(plan, [])

    # -- reads ----------------------------------------------------------------------------

    def _data(self, endpoint: str) -> list[dict[str, Any]]:
        data = self._client.get_json(endpoint).get("data")
        if not isinstance(data, list):
            raise APIError(f"unexpected answer from {endpoint}", provider="proxmox")
        return data

    def _status(self) -> tuple[dict[str, dict[str, Any]], bool, bool]:
        """Return the node rows by name, whether this is a cluster, and whether it is quorate."""
        status = self._data("cluster/status")
        nodes = {str(e["name"]): e for e in status if e.get("type") == "node"}
        cluster = [e for e in status if e.get("type") == "cluster"]
        quorate = all(str(e.get("quorate")) == "1" for e in cluster)
        return nodes, bool(cluster), quorate

    def _node_network(self, node: str) -> tuple[dict[str, LiveInterface], bool]:
        endpoint = f"nodes/{node}/network"
        payload = self._client.get_json(endpoint)
        data = payload.get("data")
        if not isinstance(data, list):
            raise APIError(f"unexpected answer from {endpoint}", provider="proxmox")
        interfaces = {i.name: i for i in (LiveInterface.from_row(row) for row in data)}
        return interfaces, bool(payload.get("changes"))

    def _read_cluster(self) -> LiveCluster:
        entries, has_cluster, quorate = self._status()
        rings: dict[str, tuple[str, ...]] = {}
        if has_cluster:
            for entry in self._data("cluster/config/nodes"):
                name = str(entry.get("name") or entry.get("node"))
                rings[name] = tuple(
                    str(v) for k, v in entry.items() if RING_KEY_RE.match(str(k)) and v
                )
        nodes: dict[str, LiveNode] = {}
        for name, entry in entries.items():
            online = str(entry.get("online")) == "1"
            interfaces, pending = self._node_network(name) if online else ({}, False)
            nodes[name] = LiveNode(
                name=name,
                online=online,
                ip=str(entry["ip"]) if entry.get("ip") else None,
                ring_addresses=rings.get(name, ()),
                interfaces=interfaces,
                pending=pending,
            )
        return LiveCluster(
            nodes=nodes,
            has_cluster=has_cluster,
            quorate=quorate,
            api_host=urlsplit(self._client.api_url).hostname,
        )

    # -- writes ---------------------------------------------------------------------------

    def _run(self, plan: NodeNetworkPlan, wanted: list[NodeVlan]) -> NodeNetworkResult:
        result = NodeNetworkResult(warnings=list(plan.warnings), refusals=list(plan.refusals))
        # Refused also without steps: the API shows the staged config, so an empty diff on
        # such a node proves nothing.
        if plan.pending:
            result.refusals.append(
                f"pending network changes on {', '.join(plan.pending)}; apply or revert them first"
            )
        if result.refusals or plan.live is None:
            return result

        done: list[Step] = []
        for node in sorted({s.node for s in plan.steps}):
            steps = [s for s in plan.steps if s.node == node]
            error = self._apply_node(
                node, steps, plan.live.nodes[node], [v for v in wanted if v.node == node]
            )
            if error is not None:
                finished = ", ".join(result.completed) or "none"
                result.error = f"node {node}: {error} Nodes finished before it: {finished}."
                break
            result.completed.append(node)
            done.extend(steps)
        result.counts = count_steps(done)
        result.outcomes = _outcomes(done)
        return result

    def _apply_node(
        self, node: str, steps: list[Step], planned: LiveNode, wanted: list[NodeVlan]
    ) -> str | None:
        """Stage, reload and verify one node; return None on success, else what went wrong."""
        try:
            entries, _, quorate = self._status()
            if str(entries.get(node, {}).get("online")) != "1" or not quorate:
                return "the node is offline or the cluster is not quorate; nothing was written."
            interfaces, pending = self._node_network(node)
        except _READ_ERRORS as exc:
            return f"it could not be read again ({exc}); nothing was written."
        if pending:
            return "someone staged network changes since the plan; nothing was written."
        before = {name: i.stable_row for name, i in planned.interfaces.items()}
        if before != {name: i.stable_row for name, i in interfaces.items()}:
            return "its network changed since the plan; nothing was written. Plan again."

        base = f"nodes/{node}/network"
        staged = False
        try:
            for step in steps:
                if step.kind == CREATE:
                    self._client.post_json(base, step.params)
                elif step.kind == DELETE:
                    self._client.delete_json(f"{base}/{step.interface}")
                else:
                    self._client.put_json(f"{base}/{step.interface}", step.params)
                staged = True
        except InfraFoundryError as exc:
            if not staged and _refused(exc):
                return f"the first change was refused ({exc.message}); nothing was staged."
            return f"staging failed ({exc.message}). {self._revert(node)}"

        upid: str | None = None
        try:
            answer = self._client.put_json(base, {}).get("data")
            upid = answer if isinstance(answer, str) else None
        except APIError as exc:
            if _refused(exc):
                return f"the reload was refused ({exc.message}). {self._revert(node)}"
            # The reload may have started: a lost connection is expected on a network change.
            logger.debug("node_vlan: no answer to the reload of %s", node)

        detail = self._wait(node, upid, steps, wanted)
        if detail is None:
            return None
        return f"the change could not be verified ({detail}). {_CONSOLE.format(node=node)}"

    def _revert(self, node: str) -> str:
        try:
            self._client.delete_json(f"nodes/{node}/network")
        except InfraFoundryError as exc:
            return (
                f"Reverting failed too ({exc.message}): staged changes remain on {node}; revert "
                "them in the web UI."
            )
        return "The staged changes were reverted."

    def _wait(
        self, node: str, upid: str | None, steps: list[Step], wanted: list[NodeVlan]
    ) -> str | None:
        """Poll until the node is as wanted; return None on success, else the last failure."""
        start = self._clock()
        task_done = upid is None
        while True:
            try:
                if not task_done:
                    task = self._client.get_json(f"nodes/{node}/tasks/{upid}/status")["data"]
                    if task.get("status") == "stopped":
                        if task.get("exitstatus") != "OK":
                            return f"the reload task ended with '{task.get('exitstatus')}'"
                        task_done = True
                detail = (
                    self._verify(node, steps, wanted)
                    if task_done
                    else "the reload task has not finished"
                )
            except _READ_ERRORS as exc:
                detail = str(exc)
            if detail is None:
                return None
            if self._clock() - start >= self._timeout:
                return f"{detail}, after {self._timeout:g}s"
            self._sleep(self._interval)

    def _verify(self, node: str, steps: list[Step], wanted: list[NodeVlan]) -> str | None:
        entries, _, quorate = self._status()
        if str(entries.get(node, {}).get("online")) != "1":
            return "the node is not online"
        if not quorate:
            return "the cluster is not quorate"
        interfaces, pending = self._node_network(node)
        if pending:
            return "the changes are still pending"
        for step in steps:
            if step.kind == DELETE and step.interface in interfaces:
                return f"{step.interface} still exists"
        for vlan in wanted:
            found = interfaces.get(vlan.interface)
            if found is None:
                return f"{vlan.interface} does not exist"
            if changed := differences(vlan, found):
                return f"{vlan.interface} differs: {', '.join(changed)}"
            if not found.active:
                return f"{vlan.interface} is not active"
        return None
