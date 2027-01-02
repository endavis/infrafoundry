"""Apply, destroy and verification of ``node_vlan`` (#2186)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.node_network.manager import (
    NodeNetworkManager,
    NodeNetworkResult,
)
from tests.helpers.fake_proxmox_network import FakeNetworkClient, resource, vlan_row

pytestmark = pytest.mark.unit


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _manager(client: FakeNetworkClient) -> NodeNetworkManager:
    clock = Clock()
    return NodeNetworkManager(
        client,  # type: ignore[arg-type]
        sleep=clock.sleep,
        clock=clock,
        resolve=lambda host: [host],
    )


def _vlan(name: str, node: str, tag: int, host: int, **extra: Any) -> ResourceConfig:
    return resource(
        name, node=node, interface=f"vmbr0.{tag}", address=f"203.0.113.{host}/24", **extra
    )


def _both_nodes() -> list[ResourceConfig]:
    return [_vlan("b", "pve2", 70, 12), _vlan("a", "pve1", 70, 11)]


def _apply(
    client: FakeNetworkClient, resources: list[ResourceConfig], **kwargs: Any
) -> NodeNetworkResult:
    return _manager(client).apply(resources, **kwargs)


def test_one_reload_per_node_in_name_order() -> None:
    client = FakeNetworkClient()
    resources = [*_both_nodes(), _vlan("c", "pve1", 80, 80, mtu=1400, comment="backup")]

    result = _apply(client, resources)

    assert result.success, result.error
    assert client.reloads == ["nodes/pve1/network", "nodes/pve2/network"]
    assert result.completed == ["pve1", "pve2"]
    assert result.counts == {"create": 3, "update": 0, "delete": 0}
    assert {o.resource_name for o in result.outcomes} == {"a", "b", "c"}
    assert not any("cidr6" in data or "gateway6" in data for _, _, data in client.writes)
    assert _manager(client).plan(resources).steps == []


def test_an_empty_plan_writes_nothing() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))

    result = _apply(client, [_vlan("a", "pve1", 70, 11)])

    assert result.success
    assert client.writes == []


@pytest.mark.parametrize("matching", [False, True], ids=["with steps", "empty diff"])
def test_pending_changes_on_any_node_stop_before_any_write(matching: bool) -> None:
    client = FakeNetworkClient()
    if matching:
        client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))
        client.add("pve2", vlan_row("vmbr0.70", "203.0.113.12/24"))
    client._staging("pve2")

    result = _apply(client, _both_nodes())

    assert any("pending network changes on pve2" in r for r in result.refusals)
    assert client.writes == []
    assert client.staged["pve2"] is not None


def test_a_staging_error_reverts_and_never_reloads() -> None:
    client = FakeNetworkClient()
    client.failures[("POST", "nodes/pve1/network")] = [APIError("boom", status_code=500)]

    result = _apply(client, _both_nodes())

    assert "staged changes were reverted" in str(result.error)
    assert client.reloads == []
    assert client.writes[-1][:2] == ("DELETE", "nodes/pve1/network")
    assert result.completed == []


def test_a_failed_revert_is_reported() -> None:
    client = FakeNetworkClient()
    client.failures[("POST", "nodes/pve1/network")] = [APIError("boom", status_code=500)]
    client.failures[("DELETE", "nodes/pve1/network")] = [APIError("gone")]

    result = _apply(client, _both_nodes())

    assert "staged changes remain on pve1" in str(result.error)


def test_a_refused_reload_reverts() -> None:
    client = FakeNetworkClient()
    client.failures[("PUT", "nodes/pve1/network")] = [APIError("no", status_code=400)]

    result = _apply(client, _both_nodes())

    assert "reload was refused" in str(result.error)
    assert client.staged["pve1"] is None
    assert "vmbr0.70" not in client.live["pve1"]


@pytest.mark.parametrize("status", [None, 502], ids=["lost connection", "5xx"])
def test_an_unanswered_reload_is_polled_without_a_revert(status: int | None) -> None:
    client = FakeNetworkClient()
    original = client.put_json

    def put(endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        answer = original(endpoint, data)
        if endpoint == "nodes/pve1/network":
            client.failures[("GET", "cluster/status")] = [APIError("down"), APIError("down")]
            raise APIError("lost", status_code=status)
        return answer

    client.put_json = put  # type: ignore[method-assign]

    result = _apply(client, _both_nodes())

    assert result.success, result.error
    assert not any(m == "DELETE" for m, _, _ in client.writes)


def _fail_task(client: FakeNetworkClient) -> None:
    client.task = {"status": "stopped", "exitstatus": "command failed"}


def _never_applies(client: FakeNetworkClient) -> None:
    client.reload = lambda node: None  # type: ignore[method-assign]


def _loses_quorum(client: FakeNetworkClient) -> None:
    original = client.reload

    def reload(node: str) -> None:
        original(node)
        client.quorate = 0

    client.reload = reload  # type: ignore[method-assign]


def _stays_inactive(client: FakeNetworkClient) -> None:
    original = client.reload

    def reload(node: str) -> None:
        original(node)
        del client.live[node]["vmbr0.70"]["active"]

    client.reload = reload  # type: ignore[method-assign]


@pytest.mark.parametrize(
    ("break_it", "detail"),
    [
        (_fail_task, "command failed"),
        (_never_applies, "still pending"),
        (_loses_quorum, "not quorate"),
        (_stays_inactive, "not active"),
    ],
)
def test_a_failed_verification_stops_before_the_next_node(break_it: Any, detail: str) -> None:
    client = FakeNetworkClient()
    break_it(client)

    result = _apply(client, _both_nodes())

    assert detail in str(result.error)
    assert "ifreload -a" in str(result.error)
    assert "Nodes finished before it: none" in str(result.error)
    assert client.reloads == ["nodes/pve1/network"]
    assert not any(e.startswith("nodes/pve2") for _, e, _ in client.writes)


def test_a_failure_on_the_second_node_keeps_the_first_outcome() -> None:
    client = FakeNetworkClient()
    client.failures[("POST", "nodes/pve2/network")] = [APIError("boom")]

    result = _apply(client, _both_nodes(), managed_resources={"node_vlan": []})

    assert "finished before it: pve1" in str(result.error)
    assert [o.resource_name for o in result.outcomes] == ["a"]
    assert result.counts["create"] == 1
    assert result.released == []


@pytest.mark.parametrize("change", ["row", "pending"])
def test_a_change_between_plan_and_staging_stops_the_run(change: str) -> None:
    client = FakeNetworkClient()
    original = client.get_json
    reads: list[str] = []

    def get(endpoint: str) -> dict[str, Any]:
        if endpoint == "nodes/pve1/network":
            reads.append(endpoint)
            if len(reads) == 2:
                if change == "row":
                    client.live["pve1"]["eno1"]["mtu"] = "9000"
                else:
                    client._staging("pve1")
        return original(endpoint)

    client.get_json = get  # type: ignore[method-assign]

    result = _apply(client, _both_nodes())

    assert "nothing was written" in str(result.error)
    assert client.writes == []


def test_a_single_node_without_a_cluster() -> None:
    client = FakeNetworkClient(nodes=("pve1",), cluster=False)

    result = _apply(client, [_vlan("a", "pve1", 70, 11)])

    assert result.success, result.error
    assert not any(e == "cluster/config/nodes" for _, e, _ in client.calls)


def test_removed_rows_are_released_after_a_full_run_only() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))
    managed = {"node_vlan": [_vlan("old", "pve1", 70, 11), _vlan("gone", "pve1", 90, 90)]}

    result = _apply(client, [], managed_resources=managed)

    assert "vmbr0.70" not in client.live["pve1"]
    assert [r["name"] for r in result.released] == ["old", "gone"]
    assert _apply(client, [], managed_resources=managed, add_only=True).released == []


def test_destroy_deletes_the_declared_interfaces_that_exist() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))
    client.add("pve1", vlan_row("vmbr0.80", "203.0.113.80/24"))

    result = _manager(client).destroy(_both_nodes())

    assert result.success, result.error
    assert result.counts["delete"] == 1
    assert "vmbr0.70" not in client.live["pve1"]
    assert "vmbr0.80" in client.live["pve1"]


def test_destroy_refuses_the_node_address_and_the_last_gateway() -> None:
    client = FakeNetworkClient()
    mgmt = resource("mgmt", node="pve1", interface="vmbr0.60", address="192.0.2.11/24")

    result = _manager(client).destroy([mgmt])

    assert any("reached by" in r for r in result.refusals)
    assert any("without a default gateway" in r for r in result.refusals)
    assert client.writes == []


def test_an_update_keeps_the_static_ipv6_address() -> None:
    client = FakeNetworkClient()
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24", cidr6="2001:db8:70::11/64"))

    result = _apply(client, [_vlan("a", "pve1", 70, 11, mtu=1400)])

    assert result.success, result.error
    assert client.live["pve1"]["vmbr0.70"]["cidr6"] == "2001:db8:70::11/64"


def test_a_refused_first_change_staged_nothing() -> None:
    client = FakeNetworkClient()
    client.failures[("POST", "nodes/pve1/network")] = [APIError("no", status_code=403)]

    result = _apply(client, _both_nodes())

    assert result.error is not None
    assert "nothing was staged" in result.error
    assert [m for m, _, _ in client.writes] == ["POST"]
