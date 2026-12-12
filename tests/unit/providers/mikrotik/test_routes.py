"""ip.route: schema, diff, ordering, lock-out refusals and the management cutover (#1926)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from infrafoundry.core.connect_address import (
    connect_addresses,
    reset_for_tests,
)
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.mikrotik import MikroTikProvider
from infrafoundry.providers.mikrotik.components.diff import compute_type_diff
from infrafoundry.providers.mikrotik.components.manager import MikroTikPlan
from infrafoundry.providers.mikrotik.schema import (
    SPECS,
    check_resources,
    desired_from_resources,
    key_of,
)

from .conftest import FakeRouterOS, converged_wan_edge, manager_for, resource
from .test_cutover import NEW, OLD, Harness

DEFAULT = {"dst-address": "0.0.0.0/0"}


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def route(name: str = "default", gateway: str = "192.0.2.1", **extra: Any) -> ResourceConfig:
    return resource("ip.route", name, gateway=gateway, **{**DEFAULT, **extra})


def live_route(gateway: str = "192.0.2.1", **extra: str) -> dict[str, str]:
    return {
        ".id": "*50",
        "dst-address": "0.0.0.0/0",
        "gateway": gateway,
        "distance": "1",
        "disabled": "false",
        "dynamic": "false",
        **extra,
    }


def edge_with(*routes: dict[str, str]) -> FakeRouterOS:
    fake = FakeRouterOS.from_fixture("wan_edge")
    fake.tables["ip/route"] = list(routes)
    return fake


def _messages(resources: list[ResourceConfig]) -> str:
    return "\n".join(f.message for f in check_resources(resources))


# ---- schema ----


def test_valid_route_and_name_accepted() -> None:
    assert check_resources([route()]) == []
    assert check_resources([route(name="uplink", comment="x", distance=5, disabled=False)]) == []
    assert check_resources([route(gateway="ether1")]) == []


@pytest.mark.parametrize(
    ("res", "needle"),
    [
        (route(**{"dst-address": "default"}), "dst-address"),
        (route(**{"dst-address": "192.0.2.5/24"}), "dst-address"),
        (route(**{"dst-address": "2001:db8::/32"}), "dst-address"),
        (route(gateway="2001:db8::1"), "gateway"),
        (route(gateway="192.0.2.999"), "gateway"),
        (route(distance=0), "distance"),
        (route(distance=256), "distance"),
        (route(bogus=1), "unknown field"),
        (resource("ip.route", "r", **DEFAULT), "missing required"),
    ],
)
def test_bad_route_rejected(res: ResourceConfig, needle: str) -> None:
    assert needle in _messages([res])


def test_routing_table_defaults_to_main_in_the_key() -> None:
    (omitted,) = desired_from_resources([route()])
    (explicit,) = desired_from_resources([route(**{"routing-table": "main"})])
    assert omitted.key == explicit.key == ("0.0.0.0/0", "192.0.2.1", "main")


def test_absent_needs_only_destination_and_gateway() -> None:
    assert check_resources([route(absent=True)]) == []


def test_omitted_and_explicit_main_are_duplicates() -> None:
    findings = _messages([route("a"), route("b", **{"routing-table": "main"})])
    assert "duplicate identity key" in findings


def test_live_row_without_table_keys_as_main() -> None:
    assert key_of(SPECS["ip.route"], live_route()) == ("0.0.0.0/0", "192.0.2.1", "main")


# ---- diff ----


def _diff(live: list[dict[str, str]], *declared: ResourceConfig, managed: Any = None) -> Any:
    return compute_type_diff(
        SPECS["ip.route"],
        desired_from_resources(list(declared)),
        live,
        add_only=False,
        managed_keys=managed,
    )


def test_diff_creates_missing_route() -> None:
    diff = _diff([], route())
    assert [c.kind for c in diff.changes] == ["create"]


def test_diff_clean_when_live_matches() -> None:
    live = live_route(**{"pvid": "x", "routing-table": "main"})
    assert _diff([live], route(distance="1", disabled="no")).changes == []


def test_diff_updates_distance_and_comment_in_place() -> None:
    diff = _diff([live_route()], route(distance=10, comment="uplink"))
    (change,) = diff.changes
    assert change.kind == "update" and change.changed == ("distance", "comment")


def test_diff_gateway_change_is_create_and_delete() -> None:
    key = ("0.0.0.0/0", "192.0.2.1", "main")
    diff = _diff([live_route()], route(gateway="198.51.100.1"), managed={key})
    assert sorted(c.kind for c in diff.changes) == ["create", "delete"]


def test_diff_ignores_dynamic_routes() -> None:
    diff = _diff([live_route(dynamic="true")], route(gateway="198.51.100.1"))
    assert [c.kind for c in diff.changes] == ["create"]


def test_diff_absent_deletes_and_unmanaged_is_kept() -> None:
    assert [c.kind for c in _diff([live_route()], route(absent=True)).changes] == ["delete"]
    diff = _diff([live_route()])
    assert diff.changes == [] and diff.unmanaged == ["0.0.0.0/0/192.0.2.1/main"]


# ---- planning with the manager ----


def _plan(
    fake: FakeRouterOS,
    monkeypatch: pytest.MonkeyPatch,
    resources: list[ResourceConfig],
    managed: dict[str, list[ResourceConfig]] | None = None,
) -> MikroTikPlan:
    manager = manager_for(fake, monkeypatch)
    return manager.plan("test", resources, managed_resources=managed)


def _base() -> list[ResourceConfig]:
    return converged_wan_edge()


def _managed_default() -> dict[str, list[ResourceConfig]]:
    return {"ip.route": [route()]}


def test_route_create_is_a_plain_step(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = edge_with()
    plan = _plan(fake, monkeypatch, [*_base(), route()])
    assert plan.refusals == []
    (step,) = [s for s in plan.steps if s.type_name == "ip.route"]
    assert (step.kind, step.phase, step.management) == ("create", "B", False)
    assert step.body["gateway"] == "192.0.2.1"
    result = manager_for(fake, monkeypatch).apply("test", plan)
    assert result.success and result.outcomes[0].address == "mikrotik_ip_route.default"


def test_route_only_plan_reads_the_route_table_once(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = edge_with()
    _plan(fake, monkeypatch, [*_base(), route()])
    assert fake.calls.count(("GET", "ip/route")) == 1


def test_route_create_follows_address_create_and_delete_precedes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = edge_with(live_route("198.51.100.1"))
    resources = [
        *[r for r in _base() if r.name != "mgmt"],
        resource("ip.address", "mgmt", address="192.0.2.2/24", interface="vlan99"),
        resource("ip.address", "extra", address="198.51.100.2/24", interface="vlan99"),
        route(gateway="198.51.100.9"),
        route("old", gateway="198.51.100.1", absent=True),
    ]
    plan = _plan(fake, monkeypatch, resources)
    order = [(s.kind, s.type_name) for s in plan.steps]
    assert order.index(("create", "ip.address")) < order.index(("create", "ip.route"))
    assert plan.refusals == []


def test_route_delete_runs_before_address_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = edge_with(live_route("198.51.100.1"))
    fake.tables["ip/address"].append(
        {
            ".id": "*31",
            "address": "198.51.100.2/24",
            "interface": "vlan99",
            "disabled": "false",
            "dynamic": "false",
        }
    )
    resources = [
        *_base(),
        route(gateway="198.51.100.1", absent=True),
        resource("ip.address", "x", address="198.51.100.2/24", interface="vlan99", absent=True),
    ]
    plan = _plan(fake, monkeypatch, resources)
    deletes = [s.type_name for s in plan.steps if s.kind == "delete"]
    assert deletes == ["ip.route", "ip.address"]


def test_route_delete_via_management_subnet_is_a_management_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = edge_with(
        live_route("192.0.2.1"), live_route("203.0.113.1", **{"dst-address": "10.0.0.0/8"})
    )
    resources = [
        *_base(),
        route(gateway="192.0.2.1", absent=True),
        route("far", gateway="203.0.113.1", absent=True, **{"dst-address": "10.0.0.0/8"}),
        route(
            "repl", gateway="192.0.2.254", **{"dst-address": "0.0.0.0/0", "routing-table": "alt"}
        ),
    ]
    plan = _plan(fake, monkeypatch, resources)
    by_gateway = {s.key[1]: s.management for s in plan.steps if s.kind == "delete"}
    assert by_gateway == {"192.0.2.1": True, "203.0.113.1": False}
    created = [s for s in plan.steps if s.kind == "create" and s.type_name == "ip.route"]
    assert not any(s.management for s in created)


# ---- lock-out ----


def test_deleting_the_only_default_route_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = edge_with(live_route(), live_route("203.0.113.1", **{"dst-address": "10.0.0.0/8"}))
    plan = _plan(fake, monkeypatch, [*_base(), route(absent=True)])
    assert any("last enabled default route" in r for r in plan.refusals)
    other = _plan(
        fake,
        monkeypatch,
        [
            *_base(),
            route("far", gateway="203.0.113.1", absent=True, **{"dst-address": "10.0.0.0/8"}),
        ],
    )
    assert other.refusals == []


def test_default_delete_allowed_with_replacement(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = edge_with(live_route())
    resources = [*_base(), route(absent=True), route("new", gateway="192.0.2.254")]
    assert _plan(fake, monkeypatch, resources).refusals == []


def test_default_delete_allowed_with_another_default_in_the_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = edge_with(live_route(), live_route("192.0.2.2", **{"distance": "2"}))
    assert _plan(fake, monkeypatch, [*_base(), route(absent=True)]).refusals == []


def test_default_delete_allowed_with_dynamic_dhcp_default(monkeypatch: pytest.MonkeyPatch) -> None:
    dhcp = live_route("192.0.2.254", dynamic="true", **{".id": "*60"})
    fake = edge_with(live_route(), dhcp)
    assert _plan(fake, monkeypatch, [*_base(), route(absent=True)]).refusals == []


def test_default_in_another_table_does_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    other = live_route("192.0.2.254", **{"routing-table": "alt", ".id": "*61"})
    fake = edge_with(live_route(), other)
    plan = _plan(fake, monkeypatch, [*_base(), route(absent=True)])
    assert any("routing table 'main'" in r for r in plan.refusals)


def test_disabling_the_only_default_route_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = edge_with(live_route())
    plan = _plan(fake, monkeypatch, [*_base(), route(disabled=True)])
    assert any("last enabled default route" in r for r in plan.refusals)


def test_destroy_of_the_only_default_route_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = edge_with(live_route())
    plan = manager_for(fake, monkeypatch).plan_destroy("test", [route()])
    assert any("last enabled default route" in r for r in plan.refusals)


# ---- cutover ----


def _cutover_resources(
    *, with_route: bool = True, gateway: str = "198.51.100.1"
) -> list[ResourceConfig]:
    resources = [
        resource("ip.address", "mgmt", address=f"{NEW}/24", interface="vlan99")
        if r.name == "mgmt"
        else r
        for r in converged_wan_edge()
    ]
    if with_route:
        resources.append(route(gateway=gateway))
    return resources


def _cutover_managed() -> dict[str, list[ResourceConfig]]:
    return {
        "ip.address": [resource("ip.address", "mgmt", address=f"{OLD}/24", interface="vlan99")],
        "ip.route": [route()],
    }


def _cutover_fake() -> FakeRouterOS:
    return edge_with(live_route("192.0.2.1"))


def test_cutover_moves_address_and_default_route(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _cutover_fake()
    harness = Harness(monkeypatch, fake)
    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan(
            "test", _cutover_resources(), managed_resources=_cutover_managed()
        )
        assert plan.refusals == [] and plan.warnings == []
        order = [(s.kind, s.type_name) for s in plan.steps]
        assert order == [
            ("create", "ip.address"),
            ("create", "ip.route"),
            ("delete", "ip.route"),
            ("delete", "ip.address"),
        ]
        assert plan.steps[2].management
        harness.built.clear()
        result = harness.manager.apply("test", plan)
    assert result.success and result.cutover_to == NEW
    assert [s.api_url for s in harness.built] == [
        f"https://{OLD}",
        f"https://{NEW}",
        f"https://{NEW}",
    ]
    assert [r["gateway"] for r in fake.tables["ip/route"]] == ["198.51.100.1"]


def test_cutover_warns_without_a_default_route_via_the_new_subnet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = Harness(monkeypatch, _cutover_fake())
    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan(
            "test", _cutover_resources(with_route=False), managed_resources=_cutover_managed()
        )
    assert any("no enabled default route points into 198.51.100.0/24" in w for w in plan.warnings)


def test_cutover_does_not_warn_with_a_dhcp_client_on_the_interface(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = Harness(monkeypatch, _cutover_fake())
    resources = [
        *_cutover_resources(with_route=False),
        resource("ip.dhcp-client", "wan", interface="vlan99"),
    ]
    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", resources, managed_resources=_cutover_managed())
    assert not any("default route" in w for w in plan.warnings)


def test_gateway_change_on_the_same_subnet_applies_in_one_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _cutover_fake()
    manager = manager_for(fake, monkeypatch)
    resources = [*_base(), route(gateway="192.0.2.254")]
    plan = manager.plan("test", resources, managed_resources={"ip.route": [route()]})
    assert plan.cutover is None and plan.refusals == []
    assert [(s.kind, s.type_name) for s in plan.steps] == [
        ("create", "ip.route"),
        ("delete", "ip.route"),
    ]
    assert manager.apply("test", plan).success
    assert [r["gateway"] for r in fake.tables["ip/route"]] == ["192.0.2.254"]


def test_unmanaged_old_route_stays_and_cutover_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _cutover_fake()
    harness = Harness(monkeypatch, fake)
    managed = {"ip.address": _cutover_managed()["ip.address"]}
    with connect_addresses({"mikrotik": OLD}):
        plan = harness.manager.plan("test", _cutover_resources(), managed_resources=managed)
        result = harness.manager.apply("test", plan)
    assert result.success
    assert sorted(r["gateway"] for r in fake.tables["ip/route"]) == ["192.0.2.1", "198.51.100.1"]


# ---- provider ----


def test_route_is_deletable_and_has_a_dependency(tmp_path: Any) -> None:
    provider = MikroTikProvider(tmp_path, tmp_path / "generated")
    assert "ip.route" in provider.deletable_types()
    assert provider.get_dependencies()["ip.route"] == ["ip.address"]
