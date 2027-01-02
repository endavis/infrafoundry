"""``OmvValidator``: offline findings and the connectivity check."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers.omv.client import OmvRpcError
from infrafoundry.providers.omv.settings import OmvSettings
from infrafoundry.providers.omv.validator import OmvValidator

from .rpc_fake import FakeOmv

pytestmark = pytest.mark.unit

SETTINGS = OmvSettings("https://192.0.2.10", "admin", "pw-example-0123")
GOOD = {
    "api_url": "https://192.0.2.10",
    "username": "secret://sops/omv/username",
    "password": "secret://sops/omv/password",
}


def _validator(settings: dict[str, Any], fake: FakeOmv) -> OmvValidator:
    env = EnvironmentConfig(name="test", provider_settings={"omv": settings})
    return OmvValidator(env, ValidationReport(), Path("unused"), lambda _s: fake)


def _failed(validator: OmvValidator) -> list[str]:
    return [r.check_name for r in validator.report.results if not r.passed]


def test_offline_reports_schema_and_settings_problems() -> None:
    resource = ResourceConfig(name="a", type="nfs_share", provider="omv", config={})
    validator = _validator({}, FakeOmv())
    validator.validate_references([resource])
    assert _failed(validator) == ["omv_schema_a", "omv_settings_0"]


def test_offline_passes_and_contacts_nothing() -> None:
    fake = FakeOmv()
    validator = _validator(GOOD, fake)
    validator.validate_offline([])
    assert _failed(validator) == []
    assert fake.calls == []


@pytest.mark.parametrize(("enabled", "failed"), [(True, []), (False, ["omv_nfs_enabled"])])
def test_connectivity(enabled: bool, failed: list[str]) -> None:
    fake = FakeOmv()
    fake.nfs_enabled = enabled
    validator = _validator(GOOD, fake)
    with patch("infrafoundry.providers.omv.validator.load_settings", return_value=SETTINGS):
        validator.validate_connectivity()
    assert _failed(validator) == failed
    assert fake.logouts == 1


def test_connectivity_failure_is_reported() -> None:
    fake = FakeOmv()
    fake.login_error = OmvRpcError("Session.login failed")
    validator = _validator(GOOD, fake)
    with patch("infrafoundry.providers.omv.validator.load_settings", return_value=SETTINGS):
        validator.validate_connectivity()
    assert _failed(validator) == ["omv_connectivity"]
