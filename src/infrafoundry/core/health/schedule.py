"""Cadence of health checks (#1756): which checks are due on this run."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from infrafoundry.core.config.models import interval_seconds

#: A timer that fires every N minutes lands slightly early; this keeps it from slipping a slot.
GRACE = timedelta(seconds=30)


def parse_interval(text: str) -> timedelta:
    """Parse an interval such as ``30s``, ``5m``, ``1h`` or ``1d``.

    Args:
        text: A number followed by ``s``, ``m``, ``h`` or ``d``; at least one minute.

    Returns:
        The interval.

    Raises:
        ValueError: If the text is malformed or shorter than one minute.
    """
    return timedelta(seconds=interval_seconds(text))


def due_checks(
    names: Sequence[str],
    intervals: Mapping[str, timedelta],
    last_run: Mapping[str, datetime],
    now: datetime,
) -> list[str]:
    """Return the checks of ``names`` that are due at ``now``.

    A check with no interval, or that never ran, is always due.

    Args:
        names: The selected check names.
        intervals: Configured interval per check name.
        last_run: Newest recorded run time per check name.
        now: The current time (timezone-aware).

    Returns:
        The due names, in the order of ``names``.
    """
    due: list[str] = []
    for name in names:
        interval = intervals.get(name)
        previous = last_run.get(name)
        if interval is None or previous is None or now - previous + GRACE >= interval:
            due.append(name)
    return due
