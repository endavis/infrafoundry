"""CLI tests for ``infra apply --run-handler`` (#1974)."""

from typing import Any
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner, Result

from infrafoundry.cli.main import main
from infrafoundry.core.events.run_handler import HandlerSelectionError, RunHandler
from infrafoundry.core.events.types import EventType
from infrafoundry.core.orchestrator import Orchestrator


@pytest.fixture(autouse=True)
def _pin_max_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INFRAFOUNDRY_MAX_WORKERS", raising=False)


@pytest.fixture
def orch() -> Mock:
    mock = Mock(spec=Orchestrator)
    mock.config_manager = Mock()
    mock.config_manager.resolve_package_filter.return_value = ["vm1"]
    mock.resolve_run_handlers.return_value = [
        RunHandler("on_create", EventType.RESOURCE_CREATED, {"name": "setup"})
    ]
    return mock


def _invoke(orch: Mock, args: list[str], input_: str | None = None) -> Result:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=orch):
        return CliRunner().invoke(main, ["infra", "apply", "--env", "test", *args], input=input_)


def test_run_handler_without_package_is_a_usage_error(orch: Mock) -> None:
    result = _invoke(orch, ["--run-handler", "setup", "--auto-approve"])
    assert result.exit_code == 2
    assert "--run-handler requires --package" in result.output
    orch.apply.assert_not_called()


def test_run_handler_resolved_and_passed_down(orch: Mock) -> None:
    result = _invoke(orch, ["-p", "cluster1", "--run-handler", "setup", "--auto-approve"])
    assert result.exit_code == 0
    orch.resolve_run_handlers.assert_called_once_with("test", "cluster1", ("setup",))
    kwargs = orch.apply.call_args.kwargs
    assert [h.label for h in kwargs["run_handlers"]] == ["on_create:setup"]
    assert kwargs["package_filter"] == "cluster1"


def test_selection_error_exits_2_with_message(orch: Mock) -> None:
    orch.resolve_run_handlers.side_effect = HandlerSelectionError("no handler named 'x'")
    result = _invoke(orch, ["-p", "cluster1", "--run-handler", "x", "--auto-approve"])
    assert result.exit_code == 2
    assert "--run-handler: no handler named 'x'" in result.output
    orch.apply.assert_not_called()


def test_preview_line_shown_before_confirmation(orch: Mock) -> None:
    answers: list[bool] = []

    def apply(*_args: object, approve: Any = None, **_kwargs: object) -> dict[str, Any]:
        answers.append(bool(approve()))
        return {}

    orch.apply.side_effect = apply
    result = _invoke(orch, ["-p", "cluster1", "--run-handler", "setup"], input_="n\n")
    preview = "After the apply, runs handler(s): on_create:setup"
    assert preview in result.output
    # The line is shown ahead of the question, which is asked after the plan.
    assert result.output.index(preview) < result.output.index("Do you want to continue?")
    assert answers == [False]  # the orchestrator got a refusal, so it applies nothing


def test_plain_package_apply_passes_no_run_handlers(orch: Mock) -> None:
    result = _invoke(orch, ["-p", "cluster1", "--auto-approve"])
    assert result.exit_code == 0
    assert "run_handlers" not in orch.apply.call_args.kwargs
    orch.resolve_run_handlers.assert_not_called()
