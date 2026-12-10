"""Status transitions and mute rules (#1756)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from infrafoundry.core.config.models import HealthMuteConfig
from infrafoundry.core.health.store import StoredResult
from infrafoundry.core.health.transitions import Transition, detect_transitions, matching_mute
from infrafoundry.core.health.types import CheckResult, HealthStatus

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
Key = tuple[str, str, str | None]


def _prev(
    status: str, *, expected: bool = False, provider: str = "fw-prod"
) -> dict[Key, StoredResult]:
    stored = StoredResult("r0", "prod", "connectivity", provider, None, status, expected, "", T0)
    return {("connectivity", provider, None): stored}


def _now(status: HealthStatus, *, expected: bool = False, provider: str = "fw-prod") -> CheckResult:
    return CheckResult("connectivity", provider, status, "msg", expected=expected)


def _detect(previous: dict[Key, StoredResult], *current: CheckResult) -> list[Transition]:
    return detect_transitions("prod", "r1", T0, previous, list(current))


def test_ok_to_offline_notifies() -> None:
    (t,) = _detect(_prev("ok"), _now(HealthStatus.OFFLINE))
    assert (t.old_status, t.new_status, t.is_recovery) == ("ok", "offline", False)


def test_recovery_notifies() -> None:
    (t,) = _detect(_prev("offline"), _now(HealthStatus.OK))
    assert t.is_recovery


def test_failure_to_other_failure_notifies() -> None:
    (t,) = _detect(_prev("offline"), _now(HealthStatus.AUTH_FAILED))
    assert t.new_status == "auth_failed"


def test_unchanged_does_not_notify() -> None:
    assert _detect(_prev("ok"), _now(HealthStatus.OK)) == []
    assert _detect(_prev("offline"), _now(HealthStatus.OFFLINE)) == []


def test_expected_offline_does_not_notify() -> None:
    assert _detect(_prev("ok"), _now(HealthStatus.OFFLINE, expected=True)) == []
    assert _detect(_prev("offline", expected=True), _now(HealthStatus.OK)) == []


def test_skipped_never_notifies() -> None:
    assert _detect(_prev("offline"), _now(HealthStatus.SKIPPED)) == []


def test_new_target_notifies_only_when_failing() -> None:
    (t,) = _detect({}, _now(HealthStatus.OFFLINE))
    assert t.old_status is None
    assert _detect({}, _now(HealthStatus.OK)) == []


def _rule(**kwargs: object) -> HealthMuteConfig:
    return HealthMuteConfig.model_validate(kwargs)


def _transition(provider: str = "fw-prod", resource: str | None = None) -> Transition:
    return Transition(
        "prod", "connectivity", provider, resource, "ok", "offline", False, "", T0, "r1"
    )


def test_mute_target_glob_matches_provider_and_resource() -> None:
    until = T0 + timedelta(hours=1)
    assert matching_mute(_transition(), [_rule(target="fw-*", until=until)], T0) is not None
    assert matching_mute(_transition(), [_rule(target="vm-*", until=until)], T0) is None
    by_resource = _rule(target="fw-prod/lan*", until=until)
    assert matching_mute(_transition(resource="lan1"), [by_resource], T0) is not None
    assert matching_mute(_transition(resource="wan"), [by_resource], T0) is None


def test_mute_check_filter() -> None:
    until = T0 + timedelta(hours=1)
    assert matching_mute(_transition(), [_rule(check="connectivity", until=until)], T0)
    assert matching_mute(_transition(), [_rule(check="other", until=until)], T0) is None


def test_mute_until() -> None:
    assert matching_mute(_transition(), [_rule(until=T0 - timedelta(minutes=1))], T0) is None
    assert matching_mute(_transition(), [_rule(until=T0 + timedelta(minutes=1))], T0) is not None


def test_mute_daily_window_wrapping_midnight() -> None:
    rule = _rule(daily="23:00-02:00")
    assert matching_mute(_transition(), [rule], datetime(2026, 1, 2, 1, 0, tzinfo=UTC))
    assert matching_mute(_transition(), [rule], datetime(2026, 1, 2, 23, 30, tzinfo=UTC))
    assert matching_mute(_transition(), [rule], datetime(2026, 1, 2, 12, 0, tzinfo=UTC)) is None
    assert matching_mute(_transition(), [rule], datetime(2026, 1, 2, 2, 0, tzinfo=UTC)) is None


def test_mute_daily_uses_the_timezone_of_now() -> None:
    rule = _rule(daily="09:00-10:00")
    plus_two = timezone(timedelta(hours=2))
    assert matching_mute(_transition(), [rule], datetime(2026, 1, 2, 9, 30, tzinfo=plus_two))
    assert matching_mute(_transition(), [rule], datetime(2026, 1, 2, 9, 30, tzinfo=UTC))
