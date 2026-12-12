"""``cluster.ntp.server`` schema: normalization, findings and the live view (#1927)."""

from __future__ import annotations

import pytest

from infrafoundry.providers.ontap import ntp_schema

from .conftest import ntp

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("192.0.2.123", "192.0.2.123"),
        ("2001:DB8::0001", "2001:db8::1"),
        ("NTP.Example.com.", "ntp.example.com"),
        (" ntp1.example.net ", "ntp1.example.net"),
    ],
)
def test_normalize_server(value: str, expected: str) -> None:
    assert ntp_schema.normalize_server(value) == expected


@pytest.mark.parametrize(
    "value", ["bad host!", "", "-a.example.com", "300.1.1.1", "a..b", "a" * 64]
)
def test_normalize_server_rejects_what_is_neither_address_nor_host(value: str) -> None:
    with pytest.raises(ValueError, match="not an IP address or a host name"):
        ntp_schema.normalize_server(value)


def test_valid_resources_pass_and_name_and_absent_are_accepted() -> None:
    resources = [ntp("a"), ntp("b", server="192.0.2.1", absent=True, name="b")]
    assert ntp_schema.check_resources(resources) == []
    desired = ntp_schema.desired_from_resources(resources)
    assert [(d.key, d.absent) for d in desired] == [
        (("ntp.example.com",), False),
        (("192.0.2.1",), True),
    ]


def test_findings_for_unknown_missing_unreadable_and_duplicate() -> None:
    findings = ntp_schema.check_resources(
        [
            ntp("a", version="4"),
            ntp("b", server=None),
            ntp("c", server="bad host!"),
            ntp("d", server="ntp.example.com"),
            ntp("e", server="NTP.example.com."),
            ntp("f", server="ntp.example.com"),
        ]
    )
    messages = {f.resource: f.message for f in findings}
    assert "unknown field(s): version" in messages["a"]
    assert "missing required field(s): server" in messages["b"]
    assert "not an IP address or a host name" in messages["c"]
    assert "duplicate NTP server ntp.example.com" in messages["e"]
    assert set(messages) == {"a", "b", "c", "e"}


def test_live_view_normalizes_or_keeps_the_raw_value() -> None:
    assert ntp_schema.live_view({"server": "NTP.Example.com"}) == {"server": "ntp.example.com"}
    assert ntp_schema.live_view({"server": "bad host!"}) == {"server": "bad host!"}
    assert ntp_schema.live_view({}) == {"server": None}
