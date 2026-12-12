"""Schema checks for ``protocols.nfs.export_policy.rule`` (#1931)."""

from __future__ import annotations

import pytest

from infrafoundry.providers.ontap import export_rule_schema as schema

from .conftest import export_policy_record, export_rule, export_rule_record

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("192.0.2.7", "192.0.2.7"),
        ("192.0.2.0/24", "192.0.2.0/24"),
        ("192.0.2.0/255.255.255.0", "192.0.2.0/24"),
        ("2001:db8::/32", "2001:db8::/32"),
        ("2001:DB8::1", "2001:db8::1"),
        ("Host.Example.com.", "host.example.com"),
        (".Example.com", ".example.com"),
        ("@NetGroup1", "@NetGroup1"),
    ],
)
def test_normalize_client(value: str, expected: str) -> None:
    assert schema.normalize_client(value) == expected


def test_a_cidr_with_host_bits_is_rejected_when_declared_and_tolerated_live() -> None:
    with pytest.raises(ValueError, match="not a network address"):
        schema.normalize_client("192.0.2.5/24")
    assert schema.normalize_client("192.0.2.5/24", strict=False) == "192.0.2.0/24"


def test_a_valid_resource_passes_and_accepts_name_and_absent() -> None:
    assert schema.check_resources([export_rule("r1", name="r1")]) == []
    assert (
        schema.check_resources([export_rule("r1", absent=True, ro_rule=None, rw_rule=None)]) == []
    )


def test_findings() -> None:
    cases = {
        "unknown field": export_rule("a", bogus=1),
        "missing required": export_rule("a", ro_rule=None),
        "a client match is empty": export_rule("a", clients=[""]),
        "missing required field(s): clients": export_rule("a", clients=[]),
        "only strings": export_rule("a", clients=[1]),
        "'svm' must be a string": export_rule("a", svm=3),
        "field 'ro_rule'": export_rule("a", ro_rule=[""]),
        "not a network address": export_rule("a", clients="192.0.2.5/24"),
    }
    for expected, resource in cases.items():
        [finding] = schema.check_resources([resource])
        assert expected in finding.message, expected


def test_a_duplicate_key_is_found_even_when_the_clients_are_ordered_differently() -> None:
    findings = schema.check_resources(
        [
            export_rule("a", clients=["192.0.2.0/24", "198.51.100.0/24"]),
            export_rule("b", clients=["198.51.100.0/24", "192.0.2.0/24"]),
        ]
    )
    assert [f.resource for f in findings] == ["b"]
    assert "duplicate export rule svm1/policy1" in findings[0].message


def test_a_string_rule_field_becomes_a_list() -> None:
    [desired] = schema.desired_from_resources([export_rule("a", ro_rule="SYS", protocols="NFS3")])
    assert desired.fields == {"ro_rule": ["sys"], "rw_rule": ["sys"], "protocols": ["nfs3"]}
    assert desired.key == ("svm1", "policy1", "192.0.2.0/24")
    assert schema.rule_body(desired)["clients"] == [{"match": "192.0.2.0/24"}]


def test_live_rules_flattens_policies() -> None:
    policies = [
        export_policy_record(
            rules=[
                export_rule_record(1, ["198.51.100.0/24", "192.0.2.7"], ro=["SYS"]),
                export_rule_record(2),
            ]
        ),
        {"id": 9, "name": "bare", "svm": {"name": "svm1"}},
        {"id": 8, "name": None},
    ]
    views = schema.live_rules(policies)
    assert [(v["policy_id"], v["index"]) for v in views] == [(12, 1), (12, 2)]
    assert views[0]["clients"] == ("192.0.2.7", "198.51.100.0/24")
    assert views[0]["ro_rule"] == ["sys"]
