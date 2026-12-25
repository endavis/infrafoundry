"""Unit tests for ``SystemWatchdogValidator`` and its wiring (#2123)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense.validator import OPNsenseValidator
from infrafoundry.providers.opnsense.validators import SystemWatchdogValidator
from infrafoundry.providers.opnsense.validators.context import OPNsenseValidationContext


def _run(config: Any) -> ValidationReport:
    report = ValidationReport()
    resource = ResourceConfig(
        name="system.watchdog", type="system.watchdog", provider="opnsense", config=config
    )
    SystemWatchdogValidator(report).validate(OPNsenseValidationContext(resources=[resource]))
    return report


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"enabled": True, "timeout": 120, "interval": 10},
        {"enabled": False},
        {"timeout": 60, "interval": 15},
        {"timeout": 900, "interval": 60},
        {"timeout": 60, "interval": 1},
    ],
)
def test_valid_configs_pass(config: dict[str, Any]) -> None:
    assert not _run(config).has_errors()


@pytest.mark.parametrize(
    "config",
    [
        {"timeout": 59},
        {"timeout": 901},
        {"interval": 0},
        {"interval": 61},
        {"timeout": 100, "interval": 26},  # below 4 times the interval
        {"timeout": True},
        {"interval": True},
        {"timeout": "120"},
        {"interval": 1.5},
        {"enabled": "yes"},
        {"enabled": 1},
        {"unknown": 1},
        {"timeout": 120, "interval": 10, "extra": True},
    ],
)
def test_invalid_configs_are_errors(config: dict[str, Any]) -> None:
    report = _run(config)
    failed = [c for c in report.results if not c.passed]
    assert failed
    assert all(c.level == ValidationLevel.ERROR for c in failed)


def test_opnsense_validator_wires_the_watchdog_validator() -> None:
    validator = OPNsenseValidator(MagicMock(), ValidationReport())
    assert isinstance(validator.system_watchdog_validator, SystemWatchdogValidator)
