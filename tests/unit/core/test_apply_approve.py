"""``Orchestrator.apply(approve=...)``: plan first, ask, then apply (#2080)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import click
import pytest
import yaml
from rich.console import Console

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.plan_details import DEFERRED_NOTE
from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner
from infrafoundry.core.runners.terraform_runner import TerraformRunner
from infrafoundry.core.secrets import SecretManager
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.models import DeploymentStatus
from infrafoundry.providers.opnsense import OPNsenseProvider

PLANNED: dict[str, Any] = {"opnsense": {"resources": 1, "opnsense_direct_plan": {"success": True}}}


class _Harness:
    """An orchestrator whose plan and apply workflows are stubs that record their order."""

    def __init__(self, tmp_path: Path, plan_results: dict[str, Any] | None = None) -> None:
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        config_manager.list_package_manifests.return_value = []
        state = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
        state.initialize()
        self.output = io.StringIO()
        self.orchestrator = Orchestrator(config_manager=config_manager, state_manager=state)
        self.orchestrator.console = Console(file=self.output, width=200, force_terminal=False)
        self.events: list[str] = []
        self.apply_kwargs: dict[str, Any] = {}
        self.plan_kwargs: dict[str, Any] = {}
        self.lock_during: dict[str, Any] = {}
        results = PLANNED if plan_results is None else plan_results

        def plan(*_args: Any, **kwargs: Any) -> dict[str, Any]:
            self.events.append("plan")
            self.plan_kwargs = kwargs
            return results

        def apply(**kwargs: Any) -> dict[str, Any]:
            self.events.append("apply")
            self.apply_kwargs = kwargs
            return {"applied": True}

        self.plan_mock = Mock(side_effect=plan)
        self.apply_mock = Mock(side_effect=apply)
        self.orchestrator.plan_orchestrator = Mock()
        self.orchestrator.plan_orchestrator.plan = self.plan_mock
        self.orchestrator.apply_orchestrator = Mock()
        self.orchestrator.apply_orchestrator.apply = self.apply_mock

    def approver(self, answer: bool | BaseException) -> Any:
        def approve() -> bool:
            self.events.append("approve")
            self.lock_during["lock"] = self.orchestrator.state_manager.get_lock("dev")
            if isinstance(answer, BaseException):
                raise answer
            return answer

        return approve

    @property
    def lock(self) -> Any:
        return self.orchestrator.state_manager.get_lock("dev")


def test_approve_runs_after_the_plan_and_before_the_apply_with_the_lock_held(
    tmp_path: Path,
) -> None:
    h = _Harness(tmp_path)
    result = h.orchestrator.apply("dev", approve=h.approver(True))
    assert h.events == ["plan", "approve", "apply"]
    assert result == {"applied": True}
    assert h.lock_during["lock"] is not None
    assert h.lock is None


def test_the_plan_step_runs_once_and_the_approved_run_applies_without_asking_again(
    tmp_path: Path,
) -> None:
    h = _Harness(tmp_path)
    h.orchestrator.apply("dev", approve=h.approver(True))
    assert h.events.count("plan") == 1
    # The operator has approved, so the apply asks nothing more. What was approved is checked
    # against the device just before each provider is applied (#2083), not by asking again.
    assert h.apply_kwargs["auto_approve"] is True


def test_a_refusal_applies_nothing_and_releases_the_lock(tmp_path: Path) -> None:
    h = _Harness(tmp_path)
    result = h.orchestrator.apply("dev", approve=h.approver(False))
    assert result == {}
    assert h.events == ["plan", "approve"]
    h.apply_mock.assert_not_called()
    assert h.lock is None


@pytest.mark.parametrize(
    "interrupt", [click.Abort(), KeyboardInterrupt(), EOFError()], ids=["abort", "ctrl-c", "eof"]
)
def test_an_interrupt_at_the_question_applies_nothing_and_releases_the_lock(
    tmp_path: Path, interrupt: BaseException
) -> None:
    h = _Harness(tmp_path)
    with pytest.raises(type(interrupt)):
        h.orchestrator.apply("dev", approve=h.approver(interrupt))
    assert h.events == ["plan", "approve"]
    h.apply_mock.assert_not_called()
    assert h.lock is None


@pytest.mark.parametrize("answer", [False, click.Abort()], ids=["refused", "abort"])
def test_a_refusal_with_parallel_applies_nothing(tmp_path: Path, answer: Any) -> None:
    h = _Harness(tmp_path)
    approve = h.approver(answer)
    if isinstance(answer, BaseException):
        with pytest.raises(click.Abort):
            h.orchestrator.apply("dev", parallel=True, max_workers=2, approve=approve)
    else:
        assert h.orchestrator.apply("dev", parallel=True, max_workers=2, approve=approve) == {}
    h.apply_mock.assert_not_called()
    assert h.lock is None


def test_parallel_is_passed_on_when_approved(tmp_path: Path) -> None:
    h = _Harness(tmp_path)
    h.orchestrator.apply("dev", parallel=True, max_workers=2, approve=h.approver(True))
    assert h.apply_kwargs["parallel"] is True
    assert h.apply_kwargs["max_workers"] == 2


def test_without_approve_nothing_is_asked_and_auto_approve_is_as_before(tmp_path: Path) -> None:
    h = _Harness(tmp_path)
    h.orchestrator.apply("dev", auto_approve=False)
    assert h.events == ["plan", "apply"]
    assert h.apply_kwargs["auto_approve"] is False
    h.orchestrator.apply("dev", auto_approve=True)
    assert h.apply_kwargs["auto_approve"] is True


def test_every_provider_skipped_still_asks_and_says_nothing_was_planned(tmp_path: Path) -> None:
    skipped = {"opnsense": {"skipped": "offline", "reason": "no route"}}
    h = _Harness(tmp_path, plan_results=skipped)
    h.orchestrator.apply("dev", approve=h.approver(True))
    assert h.events == ["plan", "approve", "apply"]
    assert h.apply_kwargs["skip_providers"] == ["opnsense"]
    assert "Nothing was planned" in h.output.getvalue()


@pytest.mark.parametrize("plan_results", [{}, {"opnsense": {"skipped": "offline"}}])
def test_a_refusal_when_nothing_was_planned_runs_no_hook_and_no_handler(
    tmp_path: Path, plan_results: dict[str, Any]
) -> None:
    h = _Harness(tmp_path, plan_results=plan_results)
    handler = Mock()
    result = h.orchestrator.apply("dev", approve=h.approver(False), run_handlers=[handler])
    assert result == {}
    # before_apply hooks and --run-handler handlers run inside the apply step only.
    assert h.events == ["plan", "approve"]
    h.apply_mock.assert_not_called()
    assert h.lock is None


def test_a_partly_skipped_plan_still_asks(tmp_path: Path) -> None:
    results = {**PLANNED, "other": {"skipped": "offline", "reason": "no route"}}
    h = _Harness(tmp_path, plan_results=results)
    h.orchestrator.apply("dev", approve=h.approver(True))
    assert h.events == ["plan", "approve", "apply"]


def test_a_plan_failure_asks_nothing_and_releases_the_lock(tmp_path: Path) -> None:
    h = _Harness(tmp_path)
    h.plan_mock.side_effect = RuntimeError("plan failed")
    with pytest.raises(RuntimeError, match="plan failed"):
        h.orchestrator.apply("dev", approve=h.approver(True))
    assert h.events == []
    h.apply_mock.assert_not_called()
    assert h.lock is None


def test_deferred_types_are_called_out_before_the_question(tmp_path: Path) -> None:
    deferred = {
        "opnsense": {
            "resources": 1,
            "opnsense_direct_plan": {
                "success": True,
                "changes_summary": f"acmeclient.certs: {DEFERRED_NOTE}",
            },
        }
    }
    h = _Harness(tmp_path, plan_results=deferred)
    seen: list[str] = []

    def approve() -> bool:
        seen.append(h.output.getvalue())
        return True

    h.orchestrator.apply("dev", approve=approve)
    assert "cannot be planned until earlier changes are applied" in seen[0]


def test_no_note_when_everything_was_planned(tmp_path: Path) -> None:
    h = _Harness(tmp_path)
    h.orchestrator.apply("dev", approve=h.approver(True))
    assert "cannot be planned" not in h.output.getvalue()


def test_other_callers_of_the_plan_and_apply_helper_do_not_get_the_review_behaviour(
    tmp_path: Path,
) -> None:
    """A rollback asks even when nothing was planned and prints no deferral note."""
    h = _Harness(tmp_path, plan_results={"opnsense": {"skipped": "offline"}})
    asked: list[bool] = []

    def approve() -> bool:
        asked.append(True)
        return True

    with h.orchestrator.environment_lock("dev"):
        h.orchestrator._plan_and_apply(
            "dev",
            auto_approve=True,
            resource_filter=None,
            parallel=False,
            max_workers=1,
            approve=approve,
            rollback_from=7,
        )
    assert asked == [True]


# ---------------------------------------------------------------------------
# The real plan workflow: a refusal leaves no run in progress and nothing changed
# ---------------------------------------------------------------------------

SETTINGS = {
    "name": "dev",
    "providers": ["opnsense"],
    "provider_settings": {
        "opnsense": {"api_url": "https://fw.example.com", "api_key": "k", "api_secret": "s"}
    },
}


def _real_orchestrator(tmp_path: Path) -> Orchestrator:
    envs = tmp_path / "envs"
    env = envs / "dev"
    (env / "opnsense").mkdir(parents=True)
    (env / "settings.yaml").write_text(yaml.safe_dump(SETTINGS))
    gateways = {
        "opnsense": {
            "routing": {
                "gateways": [{"name": "gw", "config": {"interface": "wan", "gateway": "192.0.2.1"}}]
            }
        }
    }
    (env / "opnsense" / "gw.yaml").write_text(yaml.safe_dump(gateways))
    output = tmp_path / "generated"
    state = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
    state.initialize()
    orchestrator = Orchestrator(
        config_manager=ConfigManager(envs), state_manager=state, output_dir=output
    )
    secrets = Mock(spec=SecretManager)
    secrets.decrypt_file = Mock(return_value={})
    secrets.get_secret = Mock(return_value=None)
    orchestrator.plan_orchestrator._secret_manager_factory = Mock(return_value=secrets)
    orchestrator.register_provider(OPNsenseProvider(config_dir=envs, output_dir=output))
    return orchestrator


@pytest.mark.parametrize("parallel", [False, True])
@pytest.mark.parametrize("answer", [False, click.Abort()], ids=["refused", "abort"])
def test_a_refused_apply_leaves_no_run_in_progress(
    tmp_path: Path, answer: Any, parallel: bool
) -> None:
    orchestrator = _real_orchestrator(tmp_path)

    def approve() -> bool:
        if isinstance(answer, BaseException):
            raise answer
        return bool(answer)

    with (
        patch.object(TerraformRunner, "plan", return_value={"success": True}),
        patch.object(
            OPNsenseDirectRunner,
            "plan",
            return_value={"success": True, "has_changes": True, "changes_summary": "x"},
        ),
        patch.object(OPNsenseDirectRunner, "apply") as direct_apply,
        patch.object(TerraformRunner, "apply") as terraform_apply,
        patch.object(OPNsenseProvider, "check_endpoint_support", return_value=None),
    ):
        if isinstance(answer, BaseException):
            with pytest.raises(click.Abort):
                orchestrator.apply("dev", parallel=parallel, approve=approve)
        else:
            assert orchestrator.apply("dev", parallel=parallel, approve=approve) == {}
    direct_apply.assert_not_called()
    terraform_apply.assert_not_called()
    history = orchestrator.state_manager.get_deployment_history("dev")
    assert history  # the plan was recorded ...
    assert {d.command for d in history} == {"plan"}  # ... and no apply was started
    assert all(d.status != DeploymentStatus.IN_PROGRESS for d in history)
    assert orchestrator.state_manager.get_lock("dev") is None


def test_plan_passes_verbose_to_the_runner_only_when_set(tmp_path: Path) -> None:
    orchestrator = _real_orchestrator(tmp_path)
    with (
        patch.object(TerraformRunner, "plan", return_value={"success": True}),
        patch.object(OPNsenseDirectRunner, "plan", return_value={"success": True}) as direct_plan,
        patch.object(OPNsenseProvider, "check_endpoint_support", return_value=None),
    ):
        orchestrator.plan("dev")
        assert "verbose" not in direct_plan.call_args.kwargs
        orchestrator.plan("dev", verbose=True)
        assert direct_plan.call_args.kwargs["verbose"] is True
