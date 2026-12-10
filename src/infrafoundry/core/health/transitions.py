"""Status transitions between health runs, and the mute rules that silence them (#1756)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time
from fnmatch import fnmatchcase

from infrafoundry.core.config.models import HealthMuteConfig
from infrafoundry.core.health.store import StoredResult
from infrafoundry.core.health.types import FAILURE_STATUSES, CheckResult, HealthStatus

_FAILURES = {s.value for s in FAILURE_STATUSES}


@dataclass(frozen=True)
class Transition:
    """A change of one target's status that is worth telling someone about."""

    environment: str
    check_name: str
    provider: str
    resource: str | None
    old_status: str | None
    new_status: str
    expected: bool
    message: str
    checked_at: datetime
    run_id: str

    @property
    def target(self) -> str:
        """``provider`` or ``provider/resource``."""
        return f"{self.provider}/{self.resource}" if self.resource else self.provider

    @property
    def is_recovery(self) -> bool:
        """Whether the new status is not a failure."""
        return self.new_status not in _FAILURES or self.expected


def detect_transitions(
    environment: str,
    run_id: str,
    checked_at: datetime,
    previous: Mapping[tuple[str, str, str | None], StoredResult],
    current: Sequence[CheckResult],
) -> list[Transition]:
    """Return the results whose status changed and where one side is a failure.

    A ``skipped`` result never produces a transition. A target with no previous record
    produces one only when it fails now.

    Args:
        environment: Environment name.
        run_id: Id of the run that produced ``current``.
        checked_at: When the run was recorded.
        previous: The last non-skipped stored result per target, read before the run.
        current: The results of this run.

    Returns:
        The transitions, in the order of ``current``.
    """
    out: list[Transition] = []
    for result in current:
        if result.status == HealthStatus.SKIPPED:
            continue
        before = previous.get((result.check_name, result.provider, result.resource))
        if before is None:
            notify = result.is_failure
        else:
            notify = before.status != result.status.value and (
                before.is_failure or result.is_failure
            )
        if not notify:
            continue
        out.append(
            Transition(
                environment=environment,
                check_name=result.check_name,
                provider=result.provider,
                resource=result.resource,
                old_status=before.status if before else None,
                new_status=result.status.value,
                expected=result.expected,
                message=result.message,
                checked_at=checked_at,
                run_id=run_id,
            )
        )
    return out


def _in_daily_window(window: str, now: datetime) -> bool:
    start_text, end_text = window.split("-")
    start = time.fromisoformat(start_text)
    end = time.fromisoformat(end_text)
    current = now.time().replace(second=0, microsecond=0, tzinfo=None)
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def _rule_active(rule: HealthMuteConfig, now: datetime) -> bool:
    if rule.until is not None and now < rule.until:
        return True
    return rule.daily is not None and _in_daily_window(rule.daily, now)


def matching_mute(
    transition: Transition, mutes: Sequence[HealthMuteConfig], now: datetime
) -> HealthMuteConfig | None:
    """Return the first active mute rule that matches ``transition``, or ``None``.

    The ``daily`` window is evaluated in ``now``'s own timezone.

    Args:
        transition: The transition to test.
        mutes: The configured rules.
        now: The current time (timezone-aware).

    Returns:
        The matching rule.
    """
    for rule in mutes:
        if rule.check is not None and rule.check != transition.check_name:
            continue
        if rule.target is not None and not (
            fnmatchcase(transition.provider, rule.target)
            or fnmatchcase(transition.target, rule.target)
        ):
            continue
        if _rule_active(rule, now):
            return rule
    return None
