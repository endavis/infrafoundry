"""Cadence of health checks (#1756)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from infrafoundry.core.health.schedule import GRACE, due_checks, parse_interval

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
FIVE = timedelta(minutes=5)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("60s", timedelta(seconds=60)),
        ("5m", FIVE),
        ("1h", timedelta(hours=1)),
        ("1d", timedelta(days=1)),
    ],
)
def test_parse_interval(text: str, expected: timedelta) -> None:
    assert parse_interval(text) == expected


@pytest.mark.parametrize("text", ["0m", "5x", "30s"])
def test_parse_interval_rejects(text: str) -> None:
    with pytest.raises(ValueError, match="interval"):
        parse_interval(text)


def test_no_interval_is_always_due() -> None:
    assert due_checks(["connectivity"], {}, {"connectivity": NOW}, NOW) == ["connectivity"]


def test_never_run_is_due() -> None:
    assert due_checks(["connectivity"], {"connectivity": FIVE}, {}, NOW) == ["connectivity"]


def test_due_inside_the_grace() -> None:
    last = NOW - timedelta(minutes=4, seconds=45)
    assert timedelta(seconds=15) <= GRACE
    assert due_checks(["c"], {"c": FIVE}, {"c": last}, NOW) == ["c"]


def test_not_due_before_the_interval() -> None:
    last = NOW - timedelta(minutes=3)
    assert due_checks(["c"], {"c": FIVE}, {"c": last}, NOW) == []


def test_keeps_the_order_of_names() -> None:
    result = due_checks(["b", "a"], {}, {}, NOW)
    assert result == ["b", "a"]
