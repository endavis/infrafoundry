"""Changing node addresses one node at a time (#2188)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError
from infrafoundry.providers.proxmox.node_address.manager import (
    CERTIFICATE_CACHE_SECONDS,
    RENEW_CERTIFICATE,
    RESTART_CLUSTER,
    NodeAddressManager,
)
from tests.helpers.fake_proxmox_node_address import (
    FakeCluster,
    declared,
    hosts_text,
    new_ip,
    old_ip,
)

pytestmark = pytest.mark.unit


def _manager(fake: Any) -> NodeAddressManager:
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    return NodeAddressManager(fake, fake, sleep=sleep, clock=lambda: now[0])


def _probe(address: str) -> str:
    return f"timeout 10 openssl s_client -connect {address}:8006 </dev/null >/dev/null"


def test_the_order_of_writes_and_the_next_node_waits_for_verification() -> None:
    fake = FakeCluster()

    result = _manager(fake).apply(declared(2, 1))

    assert result.success, result.error
    assert result.completed == ["pve1", "pve2"]
    assert result.counts["update"] == 2
    assert [o.action for o in result.outcomes] == ["update", "update"]
    assert fake.writes == [
        ("POST", "nodes/pve1/hosts"),
        ("pve1", RESTART_CLUSTER),
        ("pve1", RENEW_CERTIFICATE),
        ("POST", "nodes/pve2/hosts"),
        ("pve2", RESTART_CLUSTER),
        ("pve2", RENEW_CERTIFICATE),
    ]
    # The final check of pve1 (a handshake from its peer pve2) comes before pve2 is written.
    verified = len(fake.calls) - 1 - fake.calls[::-1].index(("pve2", _probe(new_ip(1))))
    assert verified < fake.calls.index(("POST", "nodes/pve2/hosts"))
    assert fake.nodes["pve1"]["hosts"] == hosts_text("pve1", new_ip(1))
    assert _manager(fake).plan(declared(1, 2)).steps == []


def test_the_declared_ssh_host_is_used_for_the_node_and_the_peer() -> None:
    fake = FakeCluster()
    resources = declared(1, ssh_host="pve1.example.com")

    result = _manager(fake).apply(resources)

    assert result.success, result.error
    assert ("pve1.example.com", RESTART_CLUSTER) in fake.calls
    assert ("pve2", _probe(new_ip(1))) in fake.calls


@pytest.mark.parametrize(
    ("needle", "rest"),
    [
        ("restart pve-cluster", [RESTART_CLUSTER, RENEW_CERTIFICATE]),
        ("updatecerts", [RENEW_CERTIFICATE]),
    ],
)
def test_a_second_apply_does_only_the_rest(needle: str, rest: list[str]) -> None:
    fake = FakeCluster()
    fake.publishes = needle != "restart pve-cluster"
    fake.failures[("SSH", needle)] = [CorosyncSshError("boom")]

    first = _manager(fake).apply(declared(1))
    assert not first.success
    fake.publishes = True
    fake.calls.clear()
    second = _manager(fake).apply(declared(1))

    assert second.success, second.error
    assert fake.writes == [("pve1", script) for script in rest]


def test_a_stop_after_the_hosts_write() -> None:
    fake = FakeCluster()
    fake.nodes["pve1"]["hosts"] = hosts_text("pve1", new_ip(1))

    result = _manager(fake).apply(declared(1))

    assert result.success, result.error
    assert fake.writes == [("pve1", RESTART_CLUSTER), ("pve1", RENEW_CERTIFICATE)]


def test_a_failed_publish_names_the_step_and_the_way_back() -> None:
    fake = FakeCluster()
    fake.publishes = False

    result = _manager(fake).apply(declared(1, 2))

    assert result.error is not None
    assert "step 'publish'" in result.error
    assert f"put {old_ip(1)} back" in result.error
    assert "Nodes finished before it: none" in result.error
    assert ("POST", "nodes/pve2/hosts") not in fake.calls
    assert ("pve1", RENEW_CERTIFICATE) not in fake.calls


def test_a_restart_error_is_not_fatal_when_the_node_is_verified() -> None:
    fake = FakeCluster()
    original = fake.run

    def run(host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        original(host, script, stdin, what)
        if script == RESTART_CLUSTER:
            raise CorosyncSshError("timed out")
        return ""

    fake.run = run  # type: ignore[method-assign]

    assert _manager(fake).apply(declared(1)).success


def test_the_digest_changed_before_the_write() -> None:
    fake = FakeCluster()
    manager = _manager(fake)
    plan = manager.plan(declared(1))
    manager.plan = lambda *a, **k: plan  # type: ignore[method-assign]
    fake.nodes["pve1"]["hosts"] += "192.0.2.99 other.example.com\n"

    result = manager.apply(declared(1))

    assert result.error is not None
    assert "changed since the plan" in result.error
    assert fake.writes == []


@pytest.mark.parametrize(("when", "succeeds"), [("after", True), ("before", False)])
def test_a_lost_post_answer_is_settled_by_reading_back(when: str, succeeds: bool) -> None:
    fake = FakeCluster()
    fake.lose_post = when

    result = _manager(fake).apply(declared(1))

    assert result.success is succeeds
    if not succeeds:
        assert result.error is not None
        assert "not as expected" in result.error
        assert ("pve1", RESTART_CLUSTER) not in fake.calls


def test_a_hosts_file_that_cannot_be_read_back_stops_the_run() -> None:
    fake = FakeCluster()
    original = fake.post_json

    def post(endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        fake.failures[("GET", "nodes/pve1/hosts")] = [APIError("gone")]
        return original(endpoint, data)

    fake.post_json = post  # type: ignore[method-assign]

    result = _manager(fake).apply(declared(1))

    assert result.error is not None
    assert "could not be read back" in result.error
    assert ("pve1", RESTART_CLUSTER) not in fake.calls


@pytest.mark.parametrize("needle", ["openssl", "true"])
def test_a_failed_preflight_writes_nothing(needle: str) -> None:
    fake = FakeCluster()
    fake.failures[("SSH", needle)] = [CorosyncSshError("refused")]

    result = _manager(fake).apply(declared(1))

    assert result.error is not None
    assert "nothing was written" in result.error
    assert fake.writes == []


def test_a_node_going_offline_before_its_turn_stops_the_run() -> None:
    fake = FakeCluster()
    manager = _manager(fake)
    plan = manager.plan(declared(1))
    manager.plan = lambda *a, **k: plan  # type: ignore[method-assign]
    fake.nodes["pve3"]["online"] = 0

    result = manager.apply(declared(1))

    assert result.error is not None
    assert "offline node(s): pve3" in result.error
    assert fake.writes == []


def test_api_and_ssh_drop_during_the_restart() -> None:
    fake = FakeCluster()
    fake.drop_after_restart = 4

    result = _manager(fake).apply(declared(1))

    assert result.success, result.error


def test_a_timeout_stops_before_the_next_node() -> None:
    fake = FakeCluster()
    fake.drop_after_restart = 10_000

    result = _manager(fake).apply(declared(1, 2))

    assert result.error is not None
    assert "after 120s" in result.error
    assert ("POST", "nodes/pve2/hosts") not in fake.calls


def test_a_failed_certificate_script_gives_the_pveproxy_hint() -> None:
    fake = FakeCluster()
    fake.failures[("SSH", "updatecerts")] = [CorosyncSshError("pveproxy failed")]

    result = _manager(fake).apply(declared(1, 2))

    assert result.error is not None
    assert "systemctl restart pveproxy" in result.error
    assert ("POST", "nodes/pve2/hosts") not in fake.calls


def test_a_certificate_that_is_not_reissued_stops_the_run() -> None:
    fake = FakeCluster()
    original = fake.run

    def run(host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        return "" if "updatecerts" in script else original(host, script, stdin, what)

    fake.run = run  # type: ignore[method-assign]

    result = _manager(fake).apply(declared(1, 2))

    assert result.error is not None
    assert "does not name" in result.error
    assert ("POST", "nodes/pve2/hosts") not in fake.calls


def test_a_custom_certificate_is_ignored() -> None:
    fake = FakeCluster()
    fake.nodes["pve1"]["custom"] = True

    assert _manager(fake).apply(declared(1)).success
    assert _manager(fake).plan(declared(1)).steps == []


def test_an_unreadable_node_is_refused() -> None:
    fake = FakeCluster()
    fake.failures[("GET", "nodes/pve1/certificates/info")] = [APIError("denied")]

    result = _manager(fake).apply(declared(1))

    assert "could not be read" in result.refusals[0]
    assert fake.writes == []


def test_active_ha_resources_warn() -> None:
    fake = FakeCluster()
    fake.ha = [{"sid": "ct:100", "state": "started"}]

    assert "ct:100" in _manager(fake).plan(declared(1)).warnings[0]


def test_release_only_on_a_full_run() -> None:
    fake = FakeCluster()
    rows = {"node_address": declared(1, 2)}

    full = _manager(fake).apply(declared(1), managed_resources=rows)

    assert full.released == [{"resource_type": "node_address", "name": "pve2"}]
    assert "left as it is" in full.warnings[-1]
    targeted = _manager(fake).apply(declared(1), managed_resources=rows, target_resources=["pve1"])
    assert targeted.released == []
    assert _manager(fake).apply(declared(1), managed_resources=rows, add_only=True).released == []


def test_a_row_alone_makes_no_api_call() -> None:
    fake = FakeCluster()

    result = _manager(fake).apply([], managed_resources={"node_address": declared(1)})

    assert result.success
    assert result.released == [{"resource_type": "node_address", "name": "pve1"}]
    assert fake.calls == []


def test_a_target_limits_the_steps() -> None:
    plan = _manager(FakeCluster()).plan(declared(1, 2), target_resources=["pve2"])

    assert {s.node for s in plan.steps} == {"pve2"}


@pytest.mark.parametrize("renewed", [True, False])
def test_a_run_ends_only_when_every_certificate_cache_has_expired(renewed: bool) -> None:
    fake = FakeCluster()
    if not renewed:
        fake.nodes["pve1"]["san"].append(new_ip(1))
    now = [0.0]
    reissued: list[float] = []
    run = fake.run

    def timed_run(host: str, script: str, stdin: str | None = None, what: str = "ssh") -> str:
        if script == RENEW_CERTIFICATE:
            reissued.append(now[0])
        return run(host, script, stdin, what)

    def sleep(seconds: float) -> None:
        now[0] += seconds

    fake.run = timed_run  # type: ignore[method-assign]
    manager = NodeAddressManager(fake, fake, sleep=sleep, clock=lambda: now[0])  # type: ignore[arg-type]

    assert manager.apply(declared(1)).success
    assert bool(reissued) is renewed
    assert now[0] == (reissued[-1] + CERTIFICATE_CACHE_SECONDS if renewed else 0)
