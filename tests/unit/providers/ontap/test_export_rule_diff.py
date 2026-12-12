"""The pure diff of export-policy rules (#1931)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.providers.ontap import export_rule_schema as schema
from infrafoundry.providers.ontap.components.export_rule import (
    ExportRuleDiff,
    compute_export_rule_diff,
)

from .conftest import export_policy_record, export_rule, export_rule_record

pytestmark = pytest.mark.unit

OLD = "192.0.2.0/24"
NEW = "198.51.100.0/24"
KEY_OLD = ("svm1", "policy1", OLD)


def _diff(
    desired: list[Any],
    rules: list[dict[str, Any]],
    *,
    add_only: bool = False,
    managed: set[Any] | None = None,
    policies: list[dict[str, Any]] | None = None,
) -> ExportRuleDiff:
    return compute_export_rule_diff(
        schema.desired_from_resources(desired),
        policies if policies is not None else [export_policy_record(rules=rules)],
        add_only=add_only,
        managed_keys=managed,
        report_scopes={("svm1", "policy1")},
    )


def test_a_missing_rule_is_a_create_with_the_policy_id_and_body() -> None:
    diff = _diff([export_rule(clients=NEW, protocols=["nfs3"])], [])
    [change] = diff.changes
    assert (change.kind, change.policy_id, change.index) == ("create", 12, None)
    assert change.fields == {
        "clients": [{"match": NEW}],
        "ro_rule": ["sys"],
        "rw_rule": ["sys"],
        "protocols": ["nfs3"],
    }


def test_a_matching_rule_is_a_no_op_whatever_the_spelling() -> None:
    rule = export_rule_record(3, ["198.51.100.9", "192.0.2.0/24"], ro=["SYS"])
    desired = export_rule(clients=["192.0.2.0/255.255.255.0", "198.51.100.9"])
    assert _diff([desired], [rule]).is_empty


@pytest.mark.parametrize("name", ["ro_rule", "rw_rule", "superuser", "protocols"])
def test_a_changed_field_is_one_update_of_only_that_field(name: str) -> None:
    diff = _diff([export_rule(**{name: ["krb5"]})], [export_rule_record(4)])
    [change] = diff.changes
    assert (change.kind, change.policy_id, change.index) == ("update", 12, 4)
    assert change.fields == {name: ["krb5"]}


def test_an_undeclared_optional_field_is_never_compared() -> None:
    rule = export_rule_record(1, superuser=["none"], protocols=["nfs4"])
    assert _diff([export_rule()], [rule]).is_empty


def test_a_clients_change_is_a_create_plus_a_delete_of_the_managed_old_key() -> None:
    diff = _diff([export_rule(clients=NEW)], [export_rule_record(1)], managed={KEY_OLD})
    assert sorted((c.kind, c.index) for c in diff.changes) == [("create", None), ("delete", 1)]


def test_absent_deletes_except_under_add_only() -> None:
    desired = [export_rule(absent=True)]
    [change] = _diff(desired, [export_rule_record(2)]).changes
    assert (change.kind, change.index) == ("delete", 2)
    kept = _diff(desired, [export_rule_record(2)], add_only=True)
    assert kept.is_empty and "absent: true, skipped: add-only" in kept.unmanaged[0]
    assert _diff(desired, []).is_empty


def test_an_undeclared_rule_is_deleted_only_when_managed_and_not_add_only() -> None:
    live = [export_rule_record(1), export_rule_record(2, [NEW])]
    desired = [export_rule(clients=NEW)]
    diff = _diff(desired, live, managed={KEY_OLD})
    assert [(c.kind, c.index) for c in diff.changes] == [("delete", 1)]
    assert _diff(desired, live, managed={KEY_OLD}, add_only=True).unmanaged == [
        "svm1/policy1 [192.0.2.0/24]"
    ]
    assert _diff(desired, live, managed=set()).unmanaged == ["svm1/policy1 [192.0.2.0/24]"]
    assert _diff(desired, live, managed=None).changes == []


def test_unmanaged_rules_are_reported_only_inside_the_declared_policies() -> None:
    other = export_policy_record("other", id=13, rules=[export_rule_record(1)])
    mine = export_policy_record(rules=[export_rule_record(1, [NEW])])
    diff = _diff([export_rule(clients=NEW)], [], policies=[mine, other])
    assert diff.unmanaged == [] and diff.is_empty


def test_the_lowest_index_wins_when_two_rules_share_an_identity() -> None:
    live = [export_rule_record(5), export_rule_record(2)]
    [change] = _diff([export_rule(ro_rule=["krb5"])], live).changes
    assert change.index == 2


def test_a_missing_policy_is_a_refusal_and_no_create() -> None:
    diff = _diff([export_rule()], [], policies=[export_policy_record("policy2")])
    assert diff.changes == []
    assert diff.refusals == [
        "r1: export policy 'policy1' on svm 'svm1' is not on the cluster; create it first"
    ]
