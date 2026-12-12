"""Export-policy rule steps in the manager: ordering, apply, release, destroy, cutover (#1931)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.connect_address import (
    connect_address_for,
    connect_addresses,
    reset_for_tests,
)
from infrafoundry.core.provider import ResourceConfig

from .conftest import (
    FakeOntapService,
    export_policy_record,
    export_rule,
    export_rule_record,
    lif,
    manager_for,
    mgmt_lif,
    mgmt_record,
    ntp,
    ntp_record,
    record,
)
from .test_cutover import NEW, NODE, OLD, _cutover_manager, _loader

pytestmark = pytest.mark.unit

OLD_NET = "192.0.2.0/24"
NEW_NET = "198.51.100.0/24"
TYPE = "protocols.nfs.export_policy.rule"


@pytest.fixture(autouse=True)
def _clean_override() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def _fake(*rules: dict[str, Any], rows: list[dict[str, Any]] | None = None) -> FakeOntapService:
    fake = FakeOntapService(rows)
    fake.export_policies = [export_policy_record(rules=list(rules))]
    return fake


def _writes(fake: FakeOntapService) -> list[tuple[str, str | None]]:
    return [(c[0], c[1]) for c in fake.calls]


def _clients(fake: FakeOntapService) -> list[tuple[int, str]]:
    return [(r["index"], r["clients"][0]["match"]) for r in fake.export_policies[0]["rules"]]


def test_a_plan_reads_the_policies_once_and_only_when_rules_are_in_play(tmp_path: Path) -> None:
    fake = _fake(export_rule_record(1))
    manager = manager_for(fake, tmp_path)
    manager.plan("test", [export_rule()])
    assert fake.export_reads == 1
    manager.plan("test", [lif()])
    assert fake.export_reads == 1
    plan = manager.plan("test", [lif()], managed_resources={TYPE: [export_rule(clients=NEW_NET)]})
    assert fake.export_reads == 2 and plan.export_rules.is_empty


def test_steps_run_last_as_updates_then_creates_then_deletes_from_the_highest_index(
    tmp_path: Path,
) -> None:
    fake = FakeOntapService([record()])
    fake.ntp_servers = [ntp_record("ntp-old.example.com")]
    fake.export_policies = [
        export_policy_record(
            rules=[
                export_rule_record(1, ["192.0.2.1"]),
                export_rule_record(2, ["192.0.2.2"]),
                export_rule_record(3, ["192.0.2.3"]),
                export_rule_record(4, ["192.0.2.4"]),
                export_rule_record(5, ["192.0.2.5"]),
            ]
        )
    ]
    plan = manager_for(fake, tmp_path).plan(
        "test",
        [
            lif(address="192.0.2.30"),
            ntp("old-ntp", server="ntp-old.example.com", absent=True),
            export_rule("d2", clients="192.0.2.2", absent=True),
            export_rule("d5", clients="192.0.2.5", absent=True),
            export_rule("new", clients=NEW_NET),
            export_rule("up", clients="192.0.2.3", ro_rule=["krb5"]),
        ],
    )
    tail = [(s.kind, s.index) for s in plan.steps if s.export_rule]
    assert tail == [("update", 3), ("create", None), ("delete", 5), ("delete", 2)]
    flags = [s.export_rule for s in plan.steps]
    assert flags == [False] * (len(flags) - 4) + [True] * 4 and not flags[0]
    assert (
        plan.summary_lines()[-1]
        == f"{TYPE}: 1 to create, 1 to update, 2 to delete, 2 unmanaged (kept)"
    )
    assert plan.has_changes


def test_two_deletes_remove_the_right_rules_despite_renumbering(tmp_path: Path) -> None:
    fake = _fake(*[export_rule_record(i, [f"192.0.2.{i}"]) for i in range(1, 6)])
    manager = manager_for(fake, tmp_path)
    plan = manager.plan(
        "test",
        [
            export_rule("a", clients="192.0.2.2", absent=True),
            export_rule("b", clients="192.0.2.5", absent=True),
        ],
    )
    assert manager.apply("test", plan).success
    assert _writes(fake) == [("delete_export", "12/5"), ("delete_export", "12/2")]
    assert _clients(fake) == [(1, "192.0.2.1"), (2, "192.0.2.3"), (3, "192.0.2.4")]


def test_apply_sends_the_bodies_and_names_the_outcomes(tmp_path: Path) -> None:
    fake = _fake(export_rule_record(1, [OLD_NET]), export_rule_record(2, ["192.0.2.9"]))
    manager = manager_for(fake, tmp_path)
    plan = manager.plan(
        "test",
        [
            export_rule("new", clients=NEW_NET),
            export_rule("old", absent=True),
            export_rule("chg", clients="192.0.2.9", rw_rule=["none"]),
        ],
    )
    result = manager.apply("test", plan)
    assert result.success
    assert _writes(fake) == [
        ("update_export", "12/2"),
        ("create_export", "12/-"),
        ("delete_export", "12/1"),
    ]
    assert fake.calls[0][2] == {"rw_rule": ["none"]}
    assert fake.calls[1][2]["clients"] == [{"match": NEW_NET}]
    assert {(o.address, o.action) for o in result.outcomes} == {
        (f"ontap_{TYPE.replace('.', '_')}.new", "create"),
        (f"ontap_{TYPE.replace('.', '_')}.old", "delete"),
        (f"ontap_{TYPE.replace('.', '_')}.chg", "update"),
    }
    assert result.counts == {"create": 1, "update": 1, "delete": 1}


def test_a_managed_rule_dropped_from_the_yaml_is_deleted_and_released(tmp_path: Path) -> None:
    fake = _fake(export_rule_record(1, [OLD_NET]))
    manager = manager_for(fake, tmp_path)
    managed = {TYPE: [export_rule("gone")]}
    result = manager.apply(
        "test",
        manager.plan("test", [export_rule("keep", clients=NEW_NET)], managed_resources=managed),
    )
    assert result.success
    assert _writes(fake) == [("create_export", "12/-"), ("delete_export", "12/1")]
    assert [o.resource_name for o in result.outcomes if o.action == "delete"] == ["gone"]
    assert result.released == [{"resource_type": TYPE, "name": "gone"}]


def test_an_unparsable_managed_rule_is_neither_deleted_nor_released(tmp_path: Path) -> None:
    fake = _fake(export_rule_record(1))
    manager = manager_for(fake, tmp_path)
    broken = ResourceConfig(
        name="broken", type=TYPE, provider="ontap", config={"svm": "svm1", "policy": "policy1"}
    )
    plan = manager.plan("test", [export_rule("keep")], managed_resources={TYPE: [broken]})
    result = manager.apply("test", plan)
    assert result.success and fake.calls == [] and result.released == []


def test_drift_and_target_runs_never_delete_rules(tmp_path: Path) -> None:
    fake = _fake(export_rule_record(1))
    manager = manager_for(fake, tmp_path)
    managed = {TYPE: [export_rule("gone")]}
    resources = [export_rule("keep", clients=NEW_NET), export_rule("old", absent=True)]
    drift = manager.plan("test", resources, add_only=True, managed_resources=managed)
    assert [s.kind for s in drift.steps] == ["create"]
    targeted = manager.plan("test", resources, managed_resources=managed, target_resources=["keep"])
    assert [s.kind for s in targeted.steps] == ["create"]


def test_a_missing_policy_refuses_the_plan_and_writes_nothing(tmp_path: Path) -> None:
    fake = FakeOntapService()
    plan = manager_for(fake, tmp_path).plan("test", [export_rule()])
    assert plan.refusals and "export policy 'policy1'" in plan.refusals[0]
    assert plan.steps == []


def test_a_create_failure_names_the_rule_and_the_completed_steps(tmp_path: Path) -> None:
    fake = _fake(export_rule_record(1, ["192.0.2.9"]))
    fake.fail_on = lambda kind, fields: kind == "create_export"
    manager = manager_for(fake, tmp_path)
    resources = [export_rule("a", clients="192.0.2.9", rw_rule=["none"]), export_rule("b")]
    result = manager.apply("test", manager.plan("test", resources))
    assert not result.success and result.error is not None
    assert f"create {TYPE} 'svm1/policy1 [192.0.2.0/24]'" in result.error
    assert "1 step(s) completed before it:" in result.error
    assert f"- update {TYPE} 'svm1/policy1 [192.0.2.9]' (update)" in result.error


def test_plan_destroy_deletes_declared_live_rules_from_the_highest_index(tmp_path: Path) -> None:
    fake = _fake(
        export_rule_record(1, ["192.0.2.1"]),
        export_rule_record(2, ["192.0.2.2"]),
        export_rule_record(3, ["192.0.2.3"]),
    )
    manager = manager_for(fake, tmp_path)
    plan = manager.plan_destroy(
        "test",
        [
            export_rule("a", clients="192.0.2.1"),
            export_rule("b", clients="192.0.2.3"),
            export_rule("c", clients="192.0.2.8"),
            export_rule("d", clients="192.0.2.2", absent=True),
        ],
    )
    assert [(s.kind, s.index) for s in plan.steps] == [("delete", 3), ("delete", 1)]
    assert manager.apply("test", plan).success
    assert _clients(fake) == [(1, "192.0.2.2")]


def test_resource_ids_include_rules_keyed_by_label(tmp_path: Path) -> None:
    fake = _fake(export_rule_record(1))
    ids = manager_for(fake, tmp_path).resource_ids(
        "test", [export_rule("a"), export_rule("b", clients=NEW_NET)]
    )
    assert ids == {"a": "svm1/policy1 [192.0.2.0/24]"}


def test_the_cutover_runs_the_export_steps_at_the_new_address(tmp_path: Path) -> None:
    rows_old = [mgmt_record(), mgmt_record(NODE, address="192.0.2.11")]
    rows_new = [mgmt_record(address=NEW), mgmt_record(NODE, address="192.0.2.12")]
    old = _fake(export_rule_record(1, [OLD_NET]), rows=rows_old)
    new = _fake(export_rule_record(1, [OLD_NET]), rows=rows_new)
    new.ntp_servers = old.ntp_servers = [ntp_record("ntp-old.example.com")]
    manager, built, _ = _cutover_manager(tmp_path, old, new)
    resources = [
        mgmt_lif(address=NEW),
        mgmt_lif("n1", role="node", name=NODE, address="192.0.2.12"),
        ntp("new-ntp", server="198.51.100.123"),
        export_rule("new", clients=NEW_NET),
        export_rule("old", absent=True),
    ]
    with (
        connect_addresses({"ontap": OLD}),
        patch(
            "infrafoundry.providers.ontap.components.manager.load_settings",
            side_effect=_loader([]),
        ),
    ):
        plan = manager.plan("test", resources)
        assert not plan.refusals and plan.cutover == (OLD, NEW)
        result = manager.apply("test", plan)
        released = connect_address_for("ontap") is None
    assert result.success and result.cutover_to == NEW and released
    assert _writes(old) == [("update", f"uuid-{NODE}"), ("update", "uuid-cluster_mgmt")]
    assert _writes(new) == [
        ("create_ntp", None),
        ("create_export", "12/-"),
        ("delete_export", "12/1"),
    ]
    assert built == [old, new, new]
