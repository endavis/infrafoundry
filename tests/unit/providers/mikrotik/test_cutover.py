"""The --connect-address cutover for MikroTik (#1913): plan checks and the two-stage apply."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.connect_address import (
    connect_address_for,
    connect_addresses,
    replace_url_host,
    reset_for_tests,
)
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.mikrotik.client import RouterOSConnectionError
from infrafoundry.providers.mikrotik.components.manager import MikroTikManager
from infrafoundry.providers.mikrotik.settings import MikroTikSettings

from .conftest import FakeRouterOS, converged_wan_edge, resolve_literal, resource

OLD = "192.0.2.2"
NEW = "198.51.100.2"
CONFIGURED = MikroTikSettings(api_url=f"https://{NEW}", username="admin", password="pw-example")


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _Dead:
    """A client for an address that never answers."""

    def get(self, path: str) -> list[dict[str, str]]:
        raise RouterOSConnectionError("no route")


class Harness:
    """A manager whose settings follow the connect-address registry, like ``load_settings``."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, fake: FakeRouterOS, api_url: str = CONFIGURED.api_url
    ) -> None:
        self.fake = fake
        self.built: list[MikroTikSettings] = []
        self.dead_after_first = False
        configured = replace(CONFIGURED, api_url=api_url)

        def load(config_dir: Path, env_name: str) -> MikroTikSettings:
            override = connect_address_for("mikrotik")
            if not override:
                return configured
            return replace(
                configured,
                api_url=replace_url_host(configured.api_url, override),
                configured_api_url=configured.api_url,
            )

        monkeypatch.setattr(
            "infrafoundry.providers.mikrotik.components.manager.load_settings", load
        )
        self.clock = _Clock()
        self.manager = MikroTikManager(
            Path("."),
            client_factory=self._client,
            host_resolver=resolve_literal,
            sleep=self.clock.sleep,
            monotonic=self.clock.monotonic,
        )

    def _client(self, settings: MikroTikSettings) -> Any:
        self.built.append(settings)
        if self.dead_after_first and len(self.built) > 1:
            return _Dead()
        return self.fake


def _renumbered() -> list[ResourceConfig]:
    return [
        resource("ip.address", "mgmt", address=f"{NEW}/24", interface="vlan99")
        if r.name == "mgmt"
        else r
        for r in converged_wan_edge()
    ]


def _managed() -> dict[str, list[ResourceConfig]]:
    return {"ip.address": [resource("ip.address", "mgmt", address=f"{OLD}/24", interface="vlan99")]}


def test_plan_records_cutover(wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(monkeypatch, wan_edge)

    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", _renumbered(), managed_resources=_managed())

    assert plan.refusals == []
    assert plan.cutover == (OLD, NEW)
    assert [s.kind for s in plan.steps if s.type_name == "ip.address"] == ["create", "delete"]
    assert plan.steps[-1].management


def test_plan_without_override_refuses_with_hint(
    wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(monkeypatch, wan_edge, api_url=f"https://{OLD}")

    plan = harness.manager.plan("test", _renumbered(), managed_resources=_managed())
    result = harness.manager.apply("test", plan)

    assert any(f"--connect-address mikrotik={OLD}" in r for r in plan.refusals)
    assert result.refusals and wan_edge.writes() == []


def test_plan_refuses_when_new_address_is_not_in_the_end_state(
    wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(monkeypatch, wan_edge, api_url="https://203.0.113.9")

    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", _renumbered(), managed_resources=_managed())

    assert any("management address 203.0.113.9" in r for r in plan.refusals)


def test_same_address_override_is_no_cutover(
    wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(monkeypatch, wan_edge, api_url=f"https://{OLD}")

    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", converged_wan_edge())

    assert plan.cutover is None and plan.refusals == []


def test_apply_moves_the_connection_between_stages(
    wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(monkeypatch, wan_edge)

    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", _renumbered(), managed_resources=_managed())
        harness.built.clear()
        result = harness.manager.apply("test", plan)
        assert connect_address_for("mikrotik") is None

    assert result.success and result.cutover_to == NEW
    assert [s.api_url for s in harness.built] == [
        f"https://{OLD}",  # stage 1
        f"https://{NEW}",  # poll
        f"https://{NEW}",  # stage 2
    ]
    assert harness.built[1].timeout == 10
    assert [a["address"] for a in wan_edge.tables["ip/address"]] == [f"{NEW}/24"]
    assert len(result.completed) == len(plan.steps)


def test_poll_timeout_leaves_old_address_and_hints(
    wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(monkeypatch, wan_edge)

    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", _renumbered(), managed_resources=_managed())
        harness.built.clear()
        harness.dead_after_first = True
        result = harness.manager.apply("test", plan)

    assert not result.success and result.cutover_to is None
    assert result.error and "within 180s" in result.error
    assert f"--connect-address mikrotik={OLD}" in result.error
    assert harness.clock.now >= 180
    assert result.released == []
    assert any(a["address"] == f"{OLD}/24" for a in wan_edge.tables["ip/address"])


def test_stage_one_failure_does_not_release(
    wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(monkeypatch, wan_edge)
    wan_edge.errors[("PUT", "ip/address")] = RouterOSConnectionError("boom")

    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", _renumbered(), managed_resources=_managed())
        harness.built.clear()
        result = harness.manager.apply("test", plan)
        assert connect_address_for("mikrotik") == OLD

    assert not result.success and result.failed is not None
    assert len(harness.built) == 1


def test_stage_two_failure_counts_both_stages(
    wan_edge: FakeRouterOS, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(monkeypatch, wan_edge)
    wan_edge.errors[("DELETE", "ip/address/*30")] = RouterOSConnectionError("boom")

    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", _renumbered(), managed_resources=_managed())
        harness.built.clear()
        result = harness.manager.apply("test", plan)

    assert not result.success and result.cutover_to == NEW
    assert result.error and f"step {len(plan.steps)} of {len(plan.steps)}" in result.error
