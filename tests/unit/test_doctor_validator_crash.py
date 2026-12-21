"""A crashing doctor validation fails the provider and the command (#2012)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from rich.console import Console

from infrafoundry.cli.main import main
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.orchestrator_workflows import (
    ProviderResourceBatch,
    ValidationOrchestrator,
)
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel


class _CrashingProvider:
    """Provider double whose two validation hooks raise."""

    def __init__(self, connectivity: Exception, references: Exception) -> None:
        self._connectivity = connectivity
        self._references = references

    def validate_connectivity(self, env_config: Any, report: Any) -> None:
        raise self._connectivity

    def validate_references(self, resources: Any, env_config: Any, report: Any) -> None:
        raise self._references


def _validation(provider: _CrashingProvider, output: io.StringIO) -> ValidationOrchestrator:
    resources = [ResourceConfig(name="vm1", provider="proxmox", type="vm", config={})]
    config_manager = MagicMock()
    config_manager.load_environment.return_value = EnvironmentConfig(name="dev")
    return ValidationOrchestrator(
        config_manager=config_manager,
        console=Console(file=output, width=200),
        get_providers=lambda: cast(Any, {"proxmox": provider}),
        load_resources=lambda env: (resources, {"proxmox": resources}),
        iter_provider_batches=lambda by_provider, _f, _r, _e: [
            ProviderResourceBatch(n, rs, len(rs)) for n, rs in by_provider.items()
        ],
    )


@pytest.mark.unit
def test_crashed_validations_fail_the_provider() -> None:
    provider = _CrashingProvider(RuntimeError("no route"), KeyError("missing-key"))

    results = _validation(provider, io.StringIO()).validate("dev", None, False)

    result = results["proxmox"]
    assert result["passed"] is False
    assert result["errors"] == 2
    assert result["checks"] == 2
    report = result["report"]
    messages = [r.message for r in report.results]
    assert all(r.level == ValidationLevel.ERROR and not r.passed for r in report.results)
    assert any("Connectivity" in m and "RuntimeError" in m and "no route" in m for m in messages)
    assert any("Reference" in m and "KeyError" in m for m in messages)


@pytest.mark.unit
def test_credential_in_exception_url_is_not_reported_or_printed() -> None:
    leak = RuntimeError("GET https://admin:hunter2pass@host.example.com/api failed")
    provider = _CrashingProvider(leak, ValueError("https://u:tok3nvalue@host.example.com/x"))
    output = io.StringIO()

    results = _validation(provider, output).validate("dev", None, False)

    stored = " ".join(r.message for r in results["proxmox"]["report"].results)
    for secret in ("hunter2pass", "tok3nvalue"):
        assert secret not in stored
        assert secret not in output.getvalue()
    assert "RuntimeError" in stored


@pytest.mark.unit
def test_doctor_exits_nonzero_when_a_validation_crashes(tmp_path: Path) -> None:
    provider = _CrashingProvider(RuntimeError("boom"), KeyError("k"))
    validation = _validation(provider, io.StringIO())
    orchestrator = MagicMock()
    orchestrator.validate.side_effect = validation.validate

    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
    ):
        result = CliRunner().invoke(main, ["-c", str(tmp_path), "infra", "doctor", "--env", "dev"])

    assert result.exit_code == 1
