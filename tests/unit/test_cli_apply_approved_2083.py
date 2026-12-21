"""The CLI reports a run stopped because the plan was no longer the approved one (#2083)."""

from typing import Any
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.exceptions import ApplyDeclinedError, PlanChangedError
from infrafoundry.core.orchestrator import Orchestrator


@pytest.fixture(autouse=True)
def _pin_max_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INFRAFOUNDRY_MAX_WORKERS", raising=False)
    monkeypatch.setattr("infrafoundry.core.deployment_executor.os.cpu_count", lambda: 4)


DECLINED = "Stopped at 'proxmox': the new plan was not approved. Applied: opnsense."


def _invoke(orchestrator: Mock, args: list[str], input_text: str | None = None) -> Any:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator):
        return CliRunner().invoke(main, args, input=input_text)


def test_a_no_to_the_renewed_question_ends_like_a_no_to_the_first() -> None:
    orchestrator = Mock(spec=Orchestrator)
    orchestrator.apply.side_effect = ApplyDeclinedError(DECLINED)
    result = _invoke(orchestrator, ["infra", "apply", "--env", "test"], "y\n")
    assert result.exit_code == 0
    assert DECLINED in result.output
    assert "Apply complete!" not in result.output


def test_a_plan_that_changed_fails_the_command_and_names_the_provider() -> None:
    orchestrator = Mock(spec=Orchestrator)
    orchestrator.apply.side_effect = PlanChangedError(
        "The plan for 'opnsense' is no longer the one that was approved. "
        "Nothing of 'opnsense' was changed."
    )
    result = _invoke(orchestrator, ["infra", "apply", "--env", "test"], "y\n")
    assert result.exit_code != 0
    assert "Nothing of 'opnsense' was changed" in result.output
    assert "IF-RUNNER-005" in result.output
    assert "Apply complete!" not in result.output


def test_a_later_no_in_a_rollback_exits_cleanly_without_a_completion_message() -> None:
    orchestrator = Mock(spec=Orchestrator)
    orchestrator.state_manager = Mock()
    orchestrator.state_manager.get_deployment_by_id.return_value = Mock(
        rollback_data={"environment": "test"}
    )
    orchestrator.rollback.side_effect = ApplyDeclinedError(DECLINED)
    result = _invoke(orchestrator, ["infra", "rollback", "to", "1"], "y\n")
    assert result.exit_code == 0
    assert DECLINED in result.output
    assert "completed" not in result.output.lower()
