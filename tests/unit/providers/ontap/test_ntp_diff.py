"""``cluster.ntp.server`` diff: creates, deletes, add-only and the managed set (#1927)."""

from __future__ import annotations

import pytest

from infrafoundry.providers.ontap.components.ntp import NtpDiff, compute_ntp_diff
from infrafoundry.providers.ontap.ntp_schema import DesiredNtpServer

from .conftest import ntp_record

pytestmark = pytest.mark.unit

A = "ntp.example.com"
B = "192.0.2.123"


def _diff(
    desired: list[DesiredNtpServer],
    live: list[str],
    *,
    add_only: bool = False,
    managed: set[tuple[str]] | None = None,
    report: bool = True,
) -> NtpDiff:
    return compute_ntp_diff(
        desired,
        [ntp_record(s) for s in live],
        add_only=add_only,
        managed_keys=managed,
        report_unmanaged=report,
    )


def test_a_missing_server_is_created_and_a_present_one_is_a_no_op() -> None:
    diff = _diff([DesiredNtpServer("a", A), DesiredNtpServer("b", B)], [B])
    assert [(c.kind, c.key) for c in diff.changes] == [("create", (A,))]
    assert diff.count("create") == 1 and diff.count("delete") == 0 and not diff.is_empty


def test_a_live_row_that_normalizes_to_the_declared_key_matches() -> None:
    assert _diff([DesiredNtpServer("a", A)], ["NTP.Example.com"]).is_empty


def test_absent_deletes_a_live_server_but_not_under_add_only() -> None:
    desired = [DesiredNtpServer("gone", A, absent=True)]
    assert [(c.kind, c.resource_name) for c in _diff(desired, [A]).changes] == [("delete", "gone")]
    skipped = _diff(desired, [A], add_only=True)
    assert skipped.is_empty and skipped.unmanaged == [f"{A} (absent: true, skipped: add-only)"]
    assert _diff(desired, []).is_empty


def test_an_undeclared_managed_server_is_deleted_but_not_under_add_only() -> None:
    desired = [DesiredNtpServer("keep", B)]
    diff = _diff(desired, [B, A], managed={(A,)})
    assert [(c.kind, c.key, c.resource_name) for c in diff.changes] == [("delete", (A,), A)]
    assert _diff(desired, [B, A], managed={(A,)}, add_only=True).is_empty


def test_an_undeclared_unmanaged_server_is_reported_only_when_ntp_is_declared() -> None:
    desired = [DesiredNtpServer("keep", B)]
    diff = _diff(desired, [B, A], managed=set())
    assert diff.is_empty and diff.unmanaged == [A]
    assert _diff([], [A], managed=set(), report=False).unmanaged == []
    assert _diff(desired, [B, A], managed=None).unmanaged == [A]
