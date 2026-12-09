"""The ``foundry health check`` and ``health status`` commands (#1755). No network."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner, Result

from infrafoundry.cli.main import main
from infrafoundry.core.health.types import HealthContext
from infrafoundry.core.state import StateManager
from infrafoundry.core.validation import ValidationLevel, ValidationReport

SENTINEL = "sentinel-secret-value-123"


class _Provider:
    """A provider whose connectivity hook passes or fails with a fixed message."""

    def __init__(self, failure: str | None = None) -> None:
        self._failure = failure

    def validate_connectivity(self, env_config: Any, report: ValidationReport) -> None:
        if self._failure is None:
            report.add_check("c", True, "ok", ValidationLevel.INFO)
        else:
            report.add_check("c", False, self._failure, ValidationLevel.ERROR)


@pytest.fixture
def state(tmp_path: Path) -> Iterator[StateManager]:
    mgr = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    mgr.initialize()
    yield mgr
    mgr.cleanup()


@pytest.fixture
def orchestrator(state: StateManager) -> Iterator[MagicMock]:
    with patch("infrafoundry.cli.main._get_orchestrator") as get_orchestrator:
        orch = get_orchestrator.return_value
        orch.state_manager = state
        yield orch


def _context(**providers: _Provider) -> HealthContext:
    return HealthContext("prod", object(), {pid: (p, []) for pid, p in providers.items()})


def _invoke(tmp_path: Path, *args: str) -> Result:
    with patch("infrafoundry.cli.main._load_env_credentials"):
        return CliRunner().invoke(main, ["-c", str(tmp_path), "health", *args])


def test_group_and_command_help(tmp_path: Path) -> None:
    for args in (["--help"], ["-h"], ["check", "--help"], ["status", "-h"]):
        result = _invoke(tmp_path, *args)
        assert result.exit_code == 0, result.output
    assert "check" in _invoke(tmp_path, "--help").output
    assert "status" in _invoke(tmp_path, "-h").output


def test_check_exits_zero_and_persists(orchestrator: MagicMock, tmp_path: Path) -> None:
    orchestrator.health_context.return_value = _context(**{"fw-prod": _Provider()})

    result = _invoke(tmp_path, "check", "--env", "prod")

    assert result.exit_code == 0, result.output
    assert "fw-prod" in result.output
    status = _invoke(tmp_path, "status", "--env", "prod", "--json")
    rows = json.loads(status.output)["results"]
    assert [(r["provider"], r["status"]) for r in rows] == [("fw-prod", "ok")]


def test_check_exits_one_on_failure_and_json_is_scrubbed(
    orchestrator: MagicMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FW_API_TOKEN", SENTINEL)
    orchestrator.health_context.return_value = _context(
        **{"fw-prod": _Provider(f"401 Unauthorized for {SENTINEL}")}
    )

    result = _invoke(tmp_path, "check", "--env", "prod", "--json")

    assert result.exit_code == 1
    assert SENTINEL not in result.output
    data = json.loads(result.output)
    assert data["failed"] is True
    assert data["results"][0]["status"] == "auth_failed"
    stored = _invoke(tmp_path, "status", "--env", "prod", "--json")
    assert SENTINEL not in stored.output


def test_check_rejects_unknown_check(orchestrator: MagicMock, tmp_path: Path) -> None:
    result = _invoke(tmp_path, "check", "--env", "prod", "--checks", "nope")

    assert result.exit_code == 2
    assert "nope" in result.output
    orchestrator.health_context.assert_not_called()


def test_check_accepts_named_check(orchestrator: MagicMock, tmp_path: Path) -> None:
    orchestrator.health_context.return_value = _context(**{"fw-prod": _Provider()})

    result = _invoke(tmp_path, "check", "--env", "prod", "--checks", "connectivity")

    assert result.exit_code == 0, result.output


def test_status_with_nothing_recorded(orchestrator: MagicMock, tmp_path: Path) -> None:
    result = _invoke(tmp_path, "status", "--env", "prod")

    assert result.exit_code == 0
    assert "No health results recorded" in result.output


def test_status_latest_vs_history(orchestrator: MagicMock, tmp_path: Path) -> None:
    orchestrator.health_context.return_value = _context(**{"fw-prod": _Provider()})
    _invoke(tmp_path, "check", "--env", "prod")
    _invoke(tmp_path, "check", "--env", "prod")

    latest = json.loads(_invoke(tmp_path, "status", "--env", "prod", "--json").output)
    history = json.loads(
        _invoke(tmp_path, "status", "--env", "prod", "--history", "5", "--json").output
    )

    assert len(latest["results"]) == 1
    assert len(history["results"]) == 2
    text = _invoke(tmp_path, "status", "--env", "prod", "--history", "5")
    assert text.exit_code == 0
    assert "fw-prod" in text.output


def test_status_rejects_zero_history(orchestrator: MagicMock, tmp_path: Path) -> None:
    result = _invoke(tmp_path, "status", "--env", "prod", "--history", "0")

    assert result.exit_code == 2
