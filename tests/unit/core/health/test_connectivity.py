"""Tests for the connectivity health check (#1755). No network: probes are injected."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.health.connectivity import ConnectivityCheck, classify_report
from infrafoundry.core.health.types import HealthContext, HealthStatus, HealthTarget
from infrafoundry.core.transient import Endpoint
from infrafoundry.core.validation import ValidationLevel, ValidationReport

ENDPOINT = Endpoint(host="192.0.2.10", port=22, timeout=1.0)
SENTINEL = "sentinel-secret-value-123"


def _report(*checks: tuple[bool, str, ValidationLevel, dict[str, Any] | None]) -> ValidationReport:
    report = ValidationReport()
    for passed, message, level, details in checks:
        report.add_check("c", passed, message, level, details)
    return report


def _fail(message: str, details: dict[str, Any] | None = None) -> Any:
    return (False, message, ValidationLevel.ERROR, details)


def test_ok_when_only_passes_and_warnings() -> None:
    report = _report(
        (True, "fine", ValidationLevel.INFO, None),
        (False, "meh", ValidationLevel.WARNING, None),
    )

    assert classify_report(report)[0] == HealthStatus.OK


def test_empty_report_is_skipped() -> None:
    assert classify_report(ValidationReport())[0] == HealthStatus.SKIPPED


@pytest.mark.parametrize(
    ("message", "status"),
    [
        ("Proxmox API credentials invalid (401 Unauthorized)", HealthStatus.AUTH_FAILED),
        ("Connection timeout after 10s", HealthStatus.OFFLINE),
        ("Connection failed: refused", HealthStatus.OFFLINE),
        ("something odd happened", HealthStatus.ERROR),
        (
            "Host key for fw-prod has changed and you have requested strict checking",
            HealthStatus.HOST_KEY_CHANGED,
        ),
    ],
)
def test_message_classification(message: str, status: HealthStatus) -> None:
    assert classify_report(_report(_fail(message)))[0] == status


def test_hint_wins_over_message_markers() -> None:
    report = _report(_fail("Connection timeout", {"health_status": "auth_failed"}))

    assert classify_report(report)[0] == HealthStatus.AUTH_FAILED


def test_invalid_hint_falls_back_to_message() -> None:
    report = _report(_fail("Connection timeout", {"health_status": "bogus"}))

    assert classify_report(report)[0] == HealthStatus.OFFLINE


def test_host_key_wins_over_auth() -> None:
    report = _report(
        _fail("401 Unauthorized"),
        _fail("Host key verification failed"),
    )

    assert classify_report(report)[0] == HealthStatus.HOST_KEY_CHANGED


def test_classified_message_is_scrubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FW_API_TOKEN", SENTINEL)

    _, message = classify_report(_report(_fail(f"odd failure with {SENTINEL}")))

    assert SENTINEL not in message


class _Doctor:
    """A provider with only the plain connectivity hook."""

    def __init__(self, *checks: Any, raises: Exception | None = None) -> None:
        self._checks = checks
        self._raises = raises
        self.calls = 0

    def validate_connectivity(self, env_config: Any, report: ValidationReport) -> None:
        self.calls += 1
        if self._raises is not None:
            raise self._raises
        for passed, message, level, details in self._checks:
            report.add_check("c", passed, message, level, details)


class _Scoped:
    """A provider with the resource-scoped hook; records what it got."""

    def __init__(self) -> None:
        self.seen: list[Any] | None = None

    def validate_connectivity_for_resources(
        self, resources: list[Any], env_config: Any, report: ValidationReport
    ) -> None:
        self.seen = resources
        report.add_check("c", True, "ok", ValidationLevel.INFO)

    def validate_connectivity(self, env_config: Any, report: ValidationReport) -> None:
        raise AssertionError("scoped hook must win")


class _Reachable(_Doctor):
    def reachability_endpoint(self, env_name: str) -> Endpoint:
        return ENDPOINT


def _ctx(**providers: Any) -> HealthContext:
    return HealthContext(
        "prod", object(), {pid: (prov, ["res-1"]) for pid, prov in providers.items()}
    )


def _never_transient(_cfg: Any, _pid: str) -> bool:
    return False


def test_one_target_per_provider_sorted() -> None:
    ctx = _ctx(b=_Doctor(), a=_Doctor())

    assert ConnectivityCheck().targets(ctx) == [HealthTarget("a"), HealthTarget("b")]


def test_transient_offline_is_expected_and_skips_doctor() -> None:
    provider = _Reachable()
    check = ConnectivityCheck(probe=lambda _e: "connection refused", transient=lambda _c, _p: True)

    result = check.run(_ctx(**{"openwrt@office": provider}), HealthTarget("openwrt@office"))

    assert result.status == HealthStatus.OFFLINE
    assert result.expected is True
    assert result.is_failure is False
    assert provider.calls == 0


def test_non_transient_offline_is_a_failure() -> None:
    check = ConnectivityCheck(probe=lambda _e: "connection timed out", transient=_never_transient)

    result = check.run(_ctx(fw=_Reachable()), HealthTarget("fw"))

    assert result.status == HealthStatus.OFFLINE
    assert result.is_failure is True


def test_reachable_endpoint_runs_the_doctor() -> None:
    provider = _Reachable((True, "ok", ValidationLevel.INFO, None))
    check = ConnectivityCheck(probe=lambda _e: None, transient=_never_transient)

    result = check.run(_ctx(fw=provider), HealthTarget("fw"))

    assert result.status == HealthStatus.OK
    assert provider.calls == 1


def test_scoped_hook_gets_resources() -> None:
    provider = _Scoped()

    result = ConnectivityCheck().run(_ctx(fw=provider), HealthTarget("fw"))

    assert result.status == HealthStatus.OK
    assert provider.seen == ["res-1"]


def test_provider_without_hook_is_skipped() -> None:
    result = ConnectivityCheck().run(_ctx(fw=object()), HealthTarget("fw"))

    assert result.status == HealthStatus.SKIPPED


def test_unloaded_provider_is_an_error() -> None:
    result = ConnectivityCheck().run(_ctx(), HealthTarget("fw"))

    assert result.status == HealthStatus.ERROR


def test_raising_hook_gives_scrubbed_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FW_API_TOKEN", SENTINEL)
    provider = _Doctor(raises=RuntimeError(f"boom {SENTINEL}"))

    result = ConnectivityCheck().run(_ctx(fw=provider), HealthTarget("fw"))

    assert result.status == HealthStatus.ERROR
    assert SENTINEL not in result.message
    assert "RuntimeError" in result.message


@pytest.mark.parametrize(
    ("helper", "args", "hint"),
    [
        ("_add_unauthorized_error", (), "auth_failed"),
        ("_add_forbidden_error", (), "auth_failed"),
        ("_add_timeout_error", ("https://fw-prod.example.com", 5), "offline"),
        ("_add_connection_error", ("https://fw-prod.example.com", OSError("down")), "offline"),
    ],
)
def test_connectivity_validator_hints_drive_classification(
    helper: str, args: tuple[Any, ...], hint: str
) -> None:
    from infrafoundry.core.validation_helpers.connectivity_validator import ConnectivityValidator

    report = ValidationReport()
    getattr(ConnectivityValidator("proxmox", report), helper)(*args)

    assert report.results[0].details is not None
    assert report.results[0].details["health_status"] == hint
    assert classify_report(report)[0] == HealthStatus(hint)
