"""Tests for the short package secret warning on ``infra plan`` and ``infra doctor`` (#2090)."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.config.package_loader import RESERVED_SECRETS
from infrafoundry.core.orchestrator_workflows import ProviderResourceBatch, ValidationOrchestrator
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.stored_config import (
    MIN_VALUE_LENGTH,
    MIN_WARN_LENGTH,
    ShortValueUse,
    short_value_uses,
    stored_config,
)
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.core.validation_helpers import report_short_package_secret_uses
from tests.unit.test_plan_offline_validation import _Harness, _offline_provider

SHORT = "abc123"
LONG = "abc123-long-enough"


_DEFAULT: dict[str, Any] = {"token": SHORT}


def _res(
    config: dict[str, Any],
    secrets: dict[str, Any] | None = _DEFAULT,
    name: str = "vm1",
    package: str | None = "pkg",
) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        provider="proxmox",
        type="vm",
        config=config,
        package_name=package,
        package_variables={},
        package_secrets=secrets,
    )


def _uses(config: dict[str, Any], secrets: dict[str, Any] | None = None) -> list[ShortValueUse]:
    return short_value_uses(_res(config, _DEFAULT if secrets is None else secrets))


def test_equal_string_in_plain_field_is_reported() -> None:
    assert _uses({"label": SHORT}) == [ShortValueUse("token", "label")]


def test_whitespace_is_stripped() -> None:
    assert _uses({"label": f"  {SHORT}\n"}) == [ShortValueUse("token", "label")]


def test_nested_path_and_list_index() -> None:
    uses = _uses({"opts": {"items": [{"x": "no"}, {"label": SHORT}]}})
    assert uses == [ShortValueUse("token", "opts.items[1].label")]


def test_value_inside_longer_string_is_not_reported() -> None:
    assert _uses({"label": f"prefix {SHORT} suffix"}) == []


def test_long_value_is_never_reported() -> None:
    assert len("x" * MIN_VALUE_LENGTH) == MIN_VALUE_LENGTH
    assert _uses({"label": "x" * MIN_VALUE_LENGTH}, {"token": "x" * MIN_VALUE_LENGTH}) == []


def test_secret_named_field_is_not_reported() -> None:
    assert _uses({"password": SHORT, "api": {"secret_key": SHORT}}) == []


def test_kept_field_is_not_reported() -> None:
    assert _uses({"name": SHORT, "address": SHORT}) == []


def test_very_short_values_are_not_reported() -> None:
    short = "x" * (MIN_WARN_LENGTH - 1)
    assert _uses({"label": short}, {"token": short}) == []
    assert _uses({"label": "x" * MIN_WARN_LENGTH}, {"token": "x" * MIN_WARN_LENGTH}) != []


def test_numbers_are_not_reported() -> None:
    assert _uses({"cores": 12345}, {"token": 12345}) == []
    assert _uses({"cores": 12345}, {"token": "12345"}) == []
    assert _uses({"cores": "12345"}, {"token": 12345}) == []


@pytest.mark.parametrize(
    "value", ["", "   ", "secret://env_secrets/db/x", "::1", "02:00:00:00:00:01"]
)
def test_empty_uri_and_address_values_are_not_reported(value: str) -> None:
    assert _uses({"label": value}, {"token": value}) == []


def test_booleans_and_reserved_keys_are_ignored() -> None:
    assert _uses({"label": "True"}, {"token": True}) == []
    reserved = dict.fromkeys(RESERVED_SECRETS, SHORT)
    assert _uses({"label": SHORT}, reserved) == []


def test_no_secrets_no_report() -> None:
    assert short_value_uses(_res({"label": SHORT}, None)) == []


def test_two_variables_with_the_same_value_are_both_reported() -> None:
    uses = _uses({"label": SHORT}, {"a": SHORT, "b": SHORT})
    assert uses == [ShortValueUse("a", "label"), ShortValueUse("b", "label")]


def test_agrees_with_stored_config() -> None:
    """Whatever is reported is stored as it is; a longer value in the same field is replaced."""
    config = {"label": SHORT, "note": f"x {SHORT}"}
    resource = _res(config, {"token": SHORT})
    assert short_value_uses(resource) == [ShortValueUse("token", "label")]
    assert stored_config(resource) == config
    longer = _res({"label": LONG}, {"token": LONG})
    assert short_value_uses(longer) == []
    assert stored_config(longer) != longer.config


def _report(resources: list[ResourceConfig]) -> ValidationReport:
    report = ValidationReport()
    report_short_package_secret_uses(resources, report)
    return report


def test_warning_names_everything_but_the_value() -> None:
    report = _report([_res({"label": SHORT})])
    [result] = report.results
    assert result.level == ValidationLevel.WARNING
    assert not result.passed
    for part in ("pkg", "token", "vm1", "label"):
        assert part in result.message
    assert "package.<key>" in result.message
    assert SHORT not in result.message
    assert SHORT not in result.check_name
    assert str(len(SHORT)) not in result.message.replace(str(MIN_VALUE_LENGTH), "")


def test_one_warning_per_package_variable_resource_field() -> None:
    twice = _res({"label": SHORT})
    other = _res({"label": SHORT}, name="vm2")
    assert len(_report([twice, twice, other]).results) == 2


def test_resource_without_secrets_is_skipped() -> None:
    assert _report([_res({"label": SHORT}, None)]).results == []


def _validation(h: _Harness) -> ValidationOrchestrator:
    def batches(by: dict[str, list[ResourceConfig]], *_args: Any) -> list[ProviderResourceBatch]:
        return [ProviderResourceBatch(n, r, len(r)) for n, r in by.items()]

    config_manager = MagicMock()
    config_manager.load_environment.return_value = EnvironmentConfig(name="dev")
    return ValidationOrchestrator(
        config_manager=config_manager,
        console=h.console,
        get_providers=lambda: h.providers,
        load_resources=lambda _env: ([r for v in h.resources.values() for r in v], h.resources),
        iter_provider_batches=batches,
    )


def test_plan_shows_the_warning_once_and_continues(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    h = _Harness(
        {"proxmox": _offline_provider(None)},
        {"proxmox": [_res({"label": SHORT})]},
    )

    result = h.plan()

    assert "proxmox" in result
    assert h.text.count("is used in field 'label' of resource 'vm1'") == 1
    assert "Config validation: packages" in h.text
    assert SHORT not in h.text
    assert SHORT not in caplog.text


def test_plan_without_secrets_prints_nothing_about_packages() -> None:
    h = _Harness(
        {"proxmox": _offline_provider(None)},
        {"proxmox": [_res({"label": SHORT}, None)]},
    )
    h.plan()
    assert "Config validation: packages" not in h.text


def test_doctor_shows_the_warning_once_without_failing(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    h = _Harness({"proxmox": MagicMock()}, {"proxmox": [_res({"label": SHORT})]})

    results = _validation(h).validate("dev", None, verbose=False)

    assert h.text.count("is used in field 'label' of resource 'vm1'") == 1
    assert results["packages"]["warnings"] == 1
    assert results["packages"]["errors"] == 0
    assert all(r["passed"] for r in results.values())
    assert SHORT not in h.text
    assert SHORT not in caplog.text


def test_doctor_without_findings_adds_nothing() -> None:
    h = _Harness(
        {"proxmox": _offline_provider(None)}, {"proxmox": [_res({"label": LONG}, {"token": LONG})]}
    )
    results = _validation(h).validate("dev", None, verbose=False)
    assert "packages" not in results
