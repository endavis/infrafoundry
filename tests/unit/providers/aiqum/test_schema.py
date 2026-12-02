"""The admin.datasources.cluster schema: parsing, defaults and rejected values."""

from __future__ import annotations

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.aiqum.schema import (
    check_resources,
    desired_from_resources,
    is_password_ref,
    normalize_address,
)

from .conftest import source

pytestmark = pytest.mark.unit


def _messages(*resources: ResourceConfig) -> list[str]:
    return [f.message for f in check_resources(list(resources))]


def test_valid_resource_has_no_findings_and_parses_with_defaults() -> None:
    assert _messages(source()) == []
    (desired,) = desired_from_resources([source()])
    assert desired.address == "192.0.2.80"
    assert desired.name == "cluster1"
    assert desired.username == "admin"
    assert desired.port == 443
    assert desired.password_ref == "package.ontap_password"
    assert desired.absent is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("192.0.2.80", "192.0.2.80"),
        (" 192.0.2.80 ", "192.0.2.80"),
        ("2001:DB8::1", "2001:db8::1"),
        ("Cluster1.Example.COM.", "cluster1.example.com"),
    ],
)
def test_addresses_are_normalized(raw: str, expected: str) -> None:
    assert normalize_address(raw) == expected


@pytest.mark.parametrize(
    "bad", ["https://192.0.2.80", "192.0.2.80/path", "192.0.2.80:443", "a b", "", "u@host"]
)
def test_scheme_path_port_and_spaces_in_the_address_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError, match="host name or IP"):
        normalize_address(bad)
    if bad:
        assert any("field 'address'" in m for m in _messages(source(address=bad)))


@pytest.mark.parametrize(
    ("ref", "ok"),
    [
        ("secret://env_secrets/aiqum/cluster", True),
        ("package.ontap_password", True),
        ("hunter2", False),
        ("package.", False),
        (12345, False),
    ],
)
def test_password_must_be_a_reference(ref: object, ok: bool) -> None:
    assert is_password_ref(ref) is ok


def test_plaintext_password_is_rejected_without_echoing_it() -> None:
    messages = _messages(source(password="hunter2-plaintext"))
    assert any("secret:// or package.<key> reference" in m for m in messages)
    assert not any("hunter2" in m for m in messages)


def test_missing_address_and_password_are_reported() -> None:
    assert any("address" in m for m in _messages(source(address=None)))
    assert any("password" in m for m in _messages(source(password=None)))


def test_unknown_fields_and_bad_port_are_reported() -> None:
    messages = _messages(source(color="red", port=70000))
    assert any("unknown field(s): color" in m for m in messages)
    assert any("'port'" in m for m in messages)


def test_absent_needs_only_an_address() -> None:
    assert _messages(source(password=None, name=None, absent=True)) == []
    assert any("'absent' may carry only" in m for m in _messages(source(absent=True, port=444)))


def test_duplicate_addresses_are_reported_once() -> None:
    messages = _messages(source("a"), source("b", address="192.0.2.80"))
    assert [m for m in messages if "duplicate" in m] == [
        "admin.datasources.cluster 'b': duplicate data source for address '192.0.2.80'"
    ]


def test_other_resource_types_are_skipped() -> None:
    other = ResourceConfig(name="x", type="other.type", provider="aiqum", config={})
    assert check_resources([other]) == [] and desired_from_resources([other]) == []
