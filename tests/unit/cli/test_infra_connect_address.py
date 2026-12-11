"""``--connect-address`` on ``infra plan`` and ``infra apply`` (#1900). No network."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner, Result

from infrafoundry.cli.main import main
from infrafoundry.core.connect_address import connect_address_for, reset_for_tests


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


@pytest.fixture
def orchestrator() -> Iterator[MagicMock]:
    with patch("infrafoundry.cli.main._get_orchestrator") as get_orchestrator:
        orch = get_orchestrator.return_value
        orch.config_manager.load_environment.return_value.provider_settings = {
            "opnsense": {"firewalls": {"fw-b": {}}}
        }
        yield orch


def _invoke(tmp_path: Path, *args: str) -> Result:
    with patch("infrafoundry.cli.main._load_env_credentials"):
        return CliRunner().invoke(main, ["-c", str(tmp_path), "infra", *args])


@pytest.mark.parametrize("command", ["plan", "apply"])
def test_override_is_active_during_the_call_and_cleared_after(
    tmp_path: Path, orchestrator: MagicMock, command: str
) -> None:
    seen: list[str | None] = []

    def capture(*_args: Any, **_kwargs: Any) -> None:
        seen.append(connect_address_for("opnsense@fw-b"))

    getattr(orchestrator, command).side_effect = capture
    extra = ["--auto-approve"] if command == "apply" else []
    result = _invoke(
        tmp_path, command, "-e", "prod", "--connect-address", "opnsense@fw-b=192.0.2.1", *extra
    )
    assert result.exit_code == 0, result.output
    assert seen == ["192.0.2.1"]
    assert connect_address_for("opnsense@fw-b") is None


@pytest.mark.parametrize("command", ["plan", "apply"])
def test_undeclared_instance_is_a_usage_error(
    tmp_path: Path, orchestrator: MagicMock, command: str
) -> None:
    result = _invoke(
        tmp_path, command, "-e", "prod", "--connect-address", "opnsense@nope=192.0.2.1"
    )
    assert result.exit_code == 2
    assert "not declared" in result.output
    getattr(orchestrator, command).assert_not_called()


def test_malformed_value_is_a_usage_error(tmp_path: Path, orchestrator: MagicMock) -> None:
    result = _invoke(tmp_path, "plan", "-e", "prod", "--connect-address", "opnsense=fw.example.com")
    assert result.exit_code == 2
    assert "not an IP address" in result.output
    orchestrator.plan.assert_not_called()
