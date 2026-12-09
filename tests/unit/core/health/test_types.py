"""Tests for the health types and message scrubbing (#1755)."""

from __future__ import annotations

import pytest

from infrafoundry.core.health.types import (
    MAX_MESSAGE_LENGTH,
    CheckResult,
    HealthStatus,
    scrub_message,
)

SENTINEL = "sentinel-secret-value-123"


@pytest.mark.parametrize(
    ("status", "expected", "failure"),
    [
        (HealthStatus.OK, False, False),
        (HealthStatus.SKIPPED, False, False),
        (HealthStatus.OFFLINE, False, True),
        (HealthStatus.OFFLINE, True, False),
        (HealthStatus.AUTH_FAILED, False, True),
        (HealthStatus.HOST_KEY_CHANGED, False, True),
        (HealthStatus.ERROR, False, True),
        (HealthStatus.ERROR, True, False),
    ],
)
def test_is_failure(status: HealthStatus, expected: bool, failure: bool) -> None:
    result = CheckResult("connectivity", "fw-prod", status, expected=expected)

    assert result.is_failure is failure


def test_scrub_masks_env_secret_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FW_API_TOKEN", SENTINEL)

    scrubbed = scrub_message(f"failed: {SENTINEL} and again ({SENTINEL})")

    assert SENTINEL not in scrubbed
    assert scrubbed.count("***") == 2


def test_scrub_ignores_short_values_and_non_secret_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FW_PASSWORD", "abc")
    monkeypatch.setenv("FW_REGION", "region-visible")

    assert scrub_message("abc region-visible") == "abc region-visible"


def test_scrub_strips_url_userinfo() -> None:
    scrubbed = scrub_message(f"GET https://admin:{SENTINEL}@fw-prod.example.com/api failed")

    assert SENTINEL not in scrubbed
    assert "admin" not in scrubbed
    assert "https://***@fw-prod.example.com/api" in scrubbed


def test_scrub_caps_length() -> None:
    scrubbed = scrub_message("x" * 2000)

    assert len(scrubbed) == MAX_MESSAGE_LENGTH
    assert scrubbed.endswith("...")
