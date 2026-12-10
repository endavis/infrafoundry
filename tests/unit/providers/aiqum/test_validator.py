"""AIQUM validator: offline findings, the spec file and connectivity."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlparse

import pytest

from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers._netapp.aiqum import AiqumConnectionError
from infrafoundry.providers.aiqum import validator as aiqum_validator
from infrafoundry.providers.aiqum.validator import AiqumValidator

from .conftest import RAW_SETTINGS, SETTINGS, FakeAiqumService, make_env, record, source

pytestmark = pytest.mark.unit

SECRETS = {"aiqum": {"username": "u", "password": "p"}}


def _names(report: ValidationReport) -> list[str]:
    return [c.check_name for c in report.results if not c.passed]


def _settings(spec_dir: Path | None = None) -> dict[str, Any]:
    return {**RAW_SETTINGS, **({"api_spec_dir": str(spec_dir)} if spec_dir else {})}


@pytest.fixture
def spec_dir(tmp_path: Path) -> Path:
    (tmp_path / "aiqum").mkdir()
    (tmp_path / "aiqum" / "all.json").write_text('{"paths": {}}')
    return tmp_path


def test_valid_offline_has_no_findings(spec_dir: Path) -> None:
    report = ValidationReport()
    AiqumValidator(make_env(_settings(spec_dir), SECRETS), report).validate_offline([source()])
    assert _names(report) == []


def test_missing_spec_is_a_finding_that_names_the_path_and_the_download(tmp_path: Path) -> None:
    report = ValidationReport()
    AiqumValidator(make_env(_settings(tmp_path), SECRETS), report).validate_offline([source()])
    [check] = [c for c in report.results if c.check_name == "aiqum_spec"]
    assert str(tmp_path / "aiqum" / "all.json") in check.message
    assert "AIQUM OpenAPI spec" in check.message
    urls = re.findall(r"https://\S+", check.message)
    assert urls and urlparse(urls[0].rstrip(".,)")).hostname == "raw.githubusercontent.com"
    assert "aiqum/all.json" in urls[0]


def test_plaintext_secret_and_missing_env_secret_are_findings(spec_dir: Path) -> None:
    report = ValidationReport()
    env = make_env({**_settings(spec_dir), "password": "plain"}, SECRETS)
    AiqumValidator(env, report).validate_offline([source()])
    assert "aiqum_settings" in _names(report)
    report = ValidationReport()
    AiqumValidator(make_env(_settings(spec_dir), {}), report).validate_offline([source()])
    assert {"aiqum_secret_username", "aiqum_secret_password"} <= set(_names(report))


def test_schema_findings_reach_the_report(spec_dir: Path) -> None:
    report = ValidationReport()
    env = make_env(_settings(spec_dir), SECRETS)
    AiqumValidator(env, report).validate_offline([source(password="plaintext")])
    assert any(c.check_name == "aiqum_schema_cluster1-aiqum" for c in report.results)


def test_connectivity_reports_the_number_of_sources(tmp_path: Path) -> None:
    report = ValidationReport()
    fake = FakeAiqumService([record(), record("b", address="192.0.2.2")])
    with patch.object(aiqum_validator, "load_settings", return_value=SETTINGS):
        AiqumValidator(
            make_env(RAW_SETTINGS), report, tmp_path, lambda _s: fake
        ).validate_connectivity()
    [check] = [c for c in report.results if c.check_name == "aiqum_reachable"]
    assert check.passed and "2 cluster data source" in check.message


def test_connectivity_failure_is_a_finding(tmp_path: Path) -> None:
    report = ValidationReport()

    def refuse(_s: object) -> FakeAiqumService:
        raise AiqumConnectionError("cannot reach 'aiqum.example.com': ConnectTimeout")

    with patch.object(aiqum_validator, "load_settings", return_value=SETTINGS):
        AiqumValidator(make_env(RAW_SETTINGS), report, tmp_path, refuse).validate_connectivity()
    assert _names(report) == ["aiqum_connectivity"]


def test_connectivity_without_a_config_dir_is_a_finding() -> None:
    report = ValidationReport()
    AiqumValidator(make_env(RAW_SETTINGS), report).validate_connectivity()
    assert _names(report) == ["aiqum_connectivity"]


def test_sops_secret_uri_is_checked_against_the_secrets(spec_dir: Path) -> None:
    settings = {**_settings(spec_dir), "password": "secret://sops/aiqum/password"}
    report = ValidationReport()
    AiqumValidator(make_env(settings, SECRETS), report).validate_offline([source()])
    assert "aiqum_secret_password" not in _names(report)
    report = ValidationReport()
    AiqumValidator(make_env(settings, {}), report).validate_offline([source()])
    assert "aiqum_secret_password" in _names(report)
