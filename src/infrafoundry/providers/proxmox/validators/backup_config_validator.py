"""Offline validation of the ``backup`` key of ``vm`` and ``container`` resources (#2103)."""

from __future__ import annotations

import re
from typing import Any, override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox.backup.spec import GuestKind, backup_problems
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext

_WEEKDAYS = frozenset(
    {
        "mon",
        "tue",
        "wed",
        "thu",
        "fri",
        "sat",
        "sun",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    }
)
_SPECIAL = frozenset({"minutely", "hourly", "daily", "weekly", "monthly", "yearly"})
_NUMBER = re.compile(r"^\d+$")


def _field_ok(text: str, low: int, high: int) -> bool:
    """Check one calendar field: ``*``, ``*/n``, or a comma list of ``a``, ``a..b``, ``/n``."""
    if not text:
        return False
    for item in text.split(","):
        base, slash, step = item.partition("/")
        if slash and (not _NUMBER.match(step) or int(step) < 1):
            return False
        if base == "*":
            continue
        low_text, dots, high_text = base.partition("..")
        parts = [low_text, high_text] if dots else [low_text]
        if not all(_NUMBER.match(part) and low <= int(part) <= high for part in parts):
            return False
        if dots and int(low_text) > int(high_text):
            return False
    return True


def _weekdays_ok(text: str) -> bool:
    for item in text.lower().split(","):
        names = item.split("..")
        if not 1 <= len(names) <= 2 or not all(name in _WEEKDAYS for name in names):
            return False
    return True


def _date_ok(text: str) -> bool:
    parts = text.split("-")
    if len(parts) == 2:
        return _field_ok(parts[0], 1, 12) and _field_ok(parts[1], 1, 31)
    if len(parts) == 3:
        return (
            _field_ok(parts[0], 1970, 2200)
            and _field_ok(parts[1], 1, 12)
            and _field_ok(parts[2], 1, 31)
        )
    return False


def _time_ok(text: str) -> bool:
    parts = text.split(":")
    if len(parts) not in (2, 3):
        return False
    limits = [(0, 23), (0, 59), (0, 59)]
    return all(_field_ok(part, *limits[i]) for i, part in enumerate(parts))


def schedule_problem(schedule: str) -> str | None:
    """Return what is wrong with a calendar event, or None when it looks valid.

    The grammar is ``[weekdays] [[year-]month-day] [hour:minute[:second]]``, each field a
    comma list of numbers, ``a..b`` ranges, ``*`` and ``/step``; a lone ``*/15`` or ``30`` is
    a minute, and ``minutely`` to ``yearly`` are names. Proxmox stays the final judge.
    """
    tokens = schedule.split()
    if not tokens:
        return "the schedule is empty"
    if len(tokens) == 1 and (tokens[0].lower() in _SPECIAL or _field_ok(tokens[0], 0, 59)):
        return None
    last = -1  # weekday = 0, date = 1, time = 2; the parts come in that order
    for token in tokens:
        if token.replace(",", "").replace("..", "").isalpha():
            rank, ok = 0, _weekdays_ok(token)
        elif ":" in token:
            rank, ok = 2, _time_ok(token)
        elif "-" in token:
            rank, ok = 1, _date_ok(token)
        else:
            return f"'{token}' is not a weekday, a date or a time"
        if not ok:
            return f"'{token}' is not a valid part of a schedule"
        if rank <= last:
            return "the schedule parts must be in the order weekdays, date, time"
        last = rank
    return None


class BackupConfigValidator(SpecializedValidator[ProxmoxConfigContext]):
    """Checks the ``backup`` key of VMs and containers, and a declared storage's content."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize with the report to add results to."""
        self.report = report

    @override
    def validate(self, context: ProxmoxConfigContext) -> None:
        """Validate the ``backup`` key of every VM and container.

        Args:
            context: Validation context carrying the inputs this validator checks.
        """
        storages = {
            str((r.config or {}).get("name") or r.name): r.config or {} for r in context.storage
        }
        groups: tuple[tuple[GuestKind, list[ResourceConfig]], ...] = (
            ("vm", context.vms),
            ("container", context.containers),
        )
        for kind, resources in groups:
            for resource in resources:
                self._validate(kind, resource.name, resource.config or {}, storages)

    def _validate(
        self,
        kind: GuestKind,
        name: str,
        config: dict[str, Any],
        storages: dict[str, dict[str, Any]],
    ) -> None:
        prefix = f"proxmox_{kind}_{name}_backup"
        for problem in backup_problems(config, kind):
            self._error(prefix, f"{kind} '{name}': {problem}")
        value = config.get("backup")
        if not isinstance(value, dict):
            return
        schedule = value.get("schedule")
        if isinstance(schedule, str) and schedule.strip() and (p := schedule_problem(schedule)):
            self._error(f"{prefix}_schedule", f"{kind} '{name}': backup.schedule: {p}")
        storage = value.get("storage")
        declared = storages.get(storage) if isinstance(storage, str) else None
        if declared is not None and "backup" not in (declared.get("content_types") or []):
            self._error(
                f"{prefix}_storage",
                f"{kind} '{name}': storage '{storage}' is declared without 'backup' in "
                "content_types",
            )

    def _error(self, check_name: str, message: str) -> None:
        self.report.add_check(
            check_name=check_name, passed=False, message=message, level=ValidationLevel.ERROR
        )
