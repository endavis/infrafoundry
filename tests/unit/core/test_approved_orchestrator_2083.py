"""The orchestrator holds an answered apply to the plan that was approved (#2083).

The orchestrator and state database are real and live in ``tmp_path``, as does the output
directory: no test resolves the real ``generated/`` directory. The providers' plan and apply
are stubbed.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock, patch

import click
import pytest
from rich.console import Console

from infrafoundry.core.approved_plan import APPROVED_PLAN_DIRNAME, ApprovedRun
from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import ApplyDeclinedError, PlanChangedError
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.orchestrator_workflows import ApplyOrchestrator, RollbackOrchestrator
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.state import DeploymentStatus, StateManager
from tests.unit.core.test_rollback_2026 import World, _make_world


class _Rig:
    """A real orchestrator over a real configuration directory; plan and apply are stubs."""

    def __init__(self, tmp_path: Path) -> None:
        self.envs = tmp_path / "envs"
        (self.envs / "dev").mkdir(parents=True)
        (self.envs / "dev" / "settings.yaml").write_text("name: dev\n", encoding="utf-8")
        self.out = tmp_path / "out"
        # a neighbour the cleanup must never touch
        (self.out / "dev" / "terraform" / "p").mkdir(parents=True)
        (self.out / "dev" / "terraform" / "p" / "main.tf").write_text("keep", encoding="utf-8")
        state = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
        state.initialize()
        self.orchestrator = Orchestrator(
            config_manager=ConfigManager(self.envs), state_manager=state, output_dir=self.out
        )
        self.orchestrator.console = Console(file=io.StringIO(), width=200)
        self.orchestrator.requirements_manager = Mock()
        self.plan_dir = self.out / "dev" / APPROVED_PLAN_DIRNAME
        self.events: list[str] = []
        self.plan_kwargs: dict[str, Any] = {}
        self.apply_kwargs: dict[str, Any] = {}
        self.during_plan: Callable[[], Any] | None = None
        self.during_apply: Callable[[], Any] | None = None
        self.plan_dir_existed_at_apply = False

        def plan(*_args: Any, **kwargs: Any) -> dict[str, Any]:
            self.events.append("plan")
            self.plan_kwargs = kwargs
            approval = kwargs.get("approval")
            if approval is not None:
                # a Terraform runner saving its plan, as the plan step does
                options = approval.plan_options("p", "terraform", saves_plan=True)
                Path(options["plan_out"]).write_text(
                    "secret-values-in-clear-text", encoding="utf-8"
                )
            if self.during_plan:
                self.during_plan()
            return {"opnsense": {"resources": 1}}

        def apply_serial(*_args: Any, **kwargs: Any) -> dict[str, Any]:
            self.events.append("apply")
            self.apply_kwargs = kwargs
            self.plan_dir_existed_at_apply = self.plan_dir.exists()
            if self.during_apply:
                self.during_apply()
            return {}

        self.orchestrator.plan_orchestrator = Mock()
        self.orchestrator.plan_orchestrator.plan = Mock(side_effect=plan)
        applier = self.orchestrator.apply_orchestrator
        applier._load_resources = Mock(return_value=([], {"opnsense": []}))
        applier._load_environment = Mock(return_value=EnvironmentConfig(name="dev"))
        applier._apply_serial = Mock(side_effect=apply_serial)
        applier._apply_parallel = Mock(side_effect=apply_serial)

    def approve(self, answer: Any = True) -> Callable[[], bool]:
        def approve() -> bool:
            self.events.append("approve")
            if isinstance(answer, BaseException):
                raise answer
            return bool(answer)

        return approve

    def apply(self, answer: Any = True, **kwargs: Any) -> Any:
        return self.orchestrator.apply("dev", approve=self.approve(answer), **kwargs)

    def assert_clean(self) -> None:
        assert not self.plan_dir.exists()
        assert (self.out / "dev" / "terraform" / "p" / "main.tf").read_text() == "keep"
        assert self.orchestrator.state_manager.get_lock("dev") is None


@pytest.fixture
def rig(tmp_path: Path) -> _Rig:
    return _Rig(tmp_path)


class TestApprovedRunWiring:
    def test_an_answered_run_gets_one_approval_for_the_plan_and_the_apply(self, rig: _Rig) -> None:
        rig.apply()
        plan_approval = rig.plan_kwargs["approval"]
        apply_approval = rig.apply_kwargs["approval"]
        assert isinstance(plan_approval, ApprovedRun) and plan_approval is apply_approval
        assert rig.plan_dir_existed_at_apply
        rig.assert_clean()

    def test_the_saved_plan_directory_is_private_and_ignored(self, rig: _Rig) -> None:
        seen: dict[str, Any] = {}

        def look() -> None:
            seen["gitignore"] = (rig.plan_dir / ".gitignore").read_text()
            seen["files"] = sorted(p.name for p in rig.plan_dir.iterdir())

        rig.during_apply = look
        rig.apply()
        assert seen["gitignore"] == "*\n"
        assert seen["files"] == [".gitignore", "p-terraform.tfplan"]

    def test_a_leftover_of_a_killed_run_is_removed_by_the_next_answered_run(
        self, rig: _Rig
    ) -> None:
        rig.plan_dir.mkdir(parents=True)
        (rig.plan_dir / "old-terraform.tfplan").write_text("stale")
        seen: dict[str, bool] = {}
        rig.during_apply = lambda: seen.update(old=(rig.plan_dir / "old-terraform.tfplan").exists())
        rig.apply()
        assert seen == {"old": False}
        rig.assert_clean()

    @pytest.mark.parametrize("auto", [True, False])
    def test_without_a_question_nothing_is_checked(self, rig: _Rig, auto: bool) -> None:
        digest = Mock(side_effect=AssertionError("no digest without a question"))
        rig.orchestrator.config_manager.config_digest = digest  # type: ignore[method-assign]
        rig.orchestrator.apply("dev", auto_approve=auto)
        assert "approval" not in rig.plan_kwargs
        assert "approval" not in rig.apply_kwargs
        assert "before_provider" not in rig.apply_kwargs
        assert not rig.plan_dir.exists()
        digest.assert_not_called()


class TestPlanFileNeverOutlivesTheRun:
    def _during(self, rig: _Rig, how: str) -> None:
        def boom() -> None:
            raise {
                "runtime": RuntimeError("runner failed"),
                "interrupt": KeyboardInterrupt(),
                "abort": click.Abort(),
                "changed": PlanChangedError("changed"),
                "declined": ApplyDeclinedError("declined"),
            }[how]

        rig.during_apply = boom

    def test_success(self, rig: _Rig) -> None:
        rig.apply()
        assert rig.plan_dir_existed_at_apply
        rig.assert_clean()

    @pytest.mark.parametrize("how", ["runtime", "interrupt", "abort", "changed", "declined"])
    def test_an_exception_during_the_apply(self, rig: _Rig, how: str) -> None:
        self._during(rig, how)
        expected = {
            "runtime": RuntimeError,
            "interrupt": KeyboardInterrupt,
            "abort": click.Abort,
            "changed": PlanChangedError,
            "declined": ApplyDeclinedError,
        }[how]
        with pytest.raises(expected):
            rig.apply()
        assert rig.plan_dir_existed_at_apply
        rig.assert_clean()

    def test_a_refusal(self, rig: _Rig) -> None:
        assert rig.apply(False) == {}
        assert rig.events == ["plan", "approve"]
        rig.assert_clean()

    @pytest.mark.parametrize("answer", [click.Abort(), KeyboardInterrupt()])
    def test_an_interrupt_at_the_question(self, rig: _Rig, answer: BaseException) -> None:
        with pytest.raises(type(answer)):
            rig.apply(answer)
        rig.assert_clean()

    def test_a_failing_plan_step(self, rig: _Rig) -> None:
        def fail() -> None:
            raise RuntimeError("plan failed")

        rig.during_plan = fail
        with pytest.raises(RuntimeError):
            rig.apply()
        rig.assert_clean()


class TestConfigurationEdits:
    def test_an_edit_while_the_question_waits_stops_the_run_before_the_apply(
        self, rig: _Rig
    ) -> None:
        def edit() -> bool:
            (rig.envs / "dev" / "settings.yaml").write_text("name: dev\nx: 2\n", encoding="utf-8")
            return True

        with pytest.raises(PlanChangedError, match="changed after the plan"):
            rig.orchestrator.apply("dev", approve=edit)
        assert "apply" not in rig.events
        rig.assert_clean()

    def test_an_edit_while_the_plan_is_made_stops_the_run_after_the_question(
        self, rig: _Rig
    ) -> None:
        rig.during_plan = lambda: (rig.envs / "dev" / "new.yaml").write_text("x: 1\n")
        with pytest.raises(PlanChangedError):
            rig.apply()
        assert rig.events == ["plan", "approve"]
        rig.assert_clean()

    def test_an_untouched_configuration_goes_through(self, rig: _Rig) -> None:
        rig.during_plan = lambda: (rig.envs / "dev" / ".settings.yaml.swp").write_text("swap")
        rig.apply()
        assert "apply" in rig.events

    def test_an_edit_during_a_renewed_question_stops_the_run(self, rig: _Rig) -> None:
        # the executor asks again through the approval; its config check stops the run
        def renewed() -> None:
            approval: ApprovedRun = rig.apply_kwargs["approval"]
            (rig.envs / "dev" / "settings.yaml").write_text("name: dev\nx: 3\n", encoding="utf-8")
            approval.check_config()

        rig.during_apply = renewed
        with pytest.raises(PlanChangedError):
            rig.apply()
        rig.assert_clean()


class TestApplyOrchestratorMarksTheRun:
    """A hook or handler that ran before the apply makes a difference a question, not a stop."""

    def _applier(self, hooks: Any = None, handler_results: list[Any] | None = None) -> Any:
        events = Mock()
        events.emit_event.return_value = handler_results or []
        state = Mock()
        state.create_deployment.return_value = 1
        resource = ResourceConfig(name="vm", type="vm", provider="p", config={})
        env_config = EnvironmentConfig(name="dev")
        if hooks is not None:
            env_config.hooks = hooks
        serial = Mock(return_value={})
        applier = ApplyOrchestrator(
            console=Console(file=io.StringIO()),
            state_manager=state,
            event_manager=events,
            load_resources=Mock(return_value=([resource], {"p": [resource]})),
            apply_serial=serial,
            apply_parallel=Mock(),
            get_current_user=Mock(return_value="tester"),
            load_environment=Mock(return_value=env_config),
        )
        applier.serial = serial  # type: ignore[attr-defined]
        return applier

    def _run(self, applier: Any, approval: ApprovedRun | None, **kwargs: Any) -> None:
        applier.apply("dev", None, True, False, 2, approval=approval, **kwargs)

    def _approval(self, tmp_path: Path) -> ApprovedRun:
        return ApprovedRun(lambda: True, tmp_path / ".approved-plan")

    def test_nothing_ran_before_the_apply(self, tmp_path: Path) -> None:
        approval = self._approval(tmp_path)
        applier = self._applier()
        self._run(applier, approval)
        assert approval.run_changed is False
        assert applier.serial.call_args.kwargs["approval"] is approval

    def test_a_before_apply_handler_that_ran(self, tmp_path: Path) -> None:
        approval = self._approval(tmp_path)
        self._run(self._applier(handler_results=[Mock()]), approval)
        assert approval.run_changed is True

    def test_an_environment_before_apply_hook(self, tmp_path: Path) -> None:
        from infrafoundry.core.hooks.models import HooksConfig

        approval = self._approval(tmp_path)
        hooks = HooksConfig.model_validate({"before_apply": [{"script": "prepare.sh"}]})
        with patch.object(ApplyOrchestrator, "_execute_env_hooks"):
            self._run(self._applier(hooks=hooks), approval)
        assert approval.run_changed is True

    def test_without_an_approval_the_call_is_unchanged(self, tmp_path: Path) -> None:
        applier = self._applier(handler_results=[Mock()])
        self._run(applier, None)
        assert "approval" not in applier.serial.call_args.kwargs
        assert "before_provider" not in applier.serial.call_args.kwargs

    def test_a_replacement_in_the_current_plan_gets_its_tailnet_cleanup(
        self, tmp_path: Path
    ) -> None:
        approval = self._approval(tmp_path)
        applier = self._applier()
        removed: list[list[str]] = []
        with patch(
            "infrafoundry.core.orchestrator_workflows._remove_tailnet_devices",
            side_effect=lambda console, resources, env_config: removed.append(
                [r.name for r in resources]
            ),
        ):
            self._run(applier, approval, planned_deletes={"p": ["old"]})
            before = applier.serial.call_args.kwargs["before_provider"]
            vm = ResourceConfig(name="vm", type="vm", provider="p", config={})
            old = ResourceConfig(name="old", type="vm", provider="p", config={})
            before("p", [vm, old])
            approval.planned_deletes["p"] = {"vm"}  # a new plan replaces the first
            before("p", [vm, old])
        assert removed == [["old"], ["vm"]]


def _world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> World:
    """A rollback world whose output directory is in ``tmp_path``, never ``generated/``."""
    monkeypatch.setenv("INFRAFOUNDRY_OUTPUT_DIR", str(tmp_path / "out"))
    return _make_world(tmp_path, **kwargs)


class TestRollback:
    def test_a_confirmed_rollback_is_checked_and_cleans_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _world(tmp_path, monkeypatch)
        seen = self._wire(world)
        world.checkout(world.first_sha)
        world.orchestrator.rollback(
            world.deployment_id, auto_approve=False, confirm_callback=lambda: True
        )
        assert isinstance(seen["plan"].get("approval"), ApprovedRun)
        assert isinstance(seen["apply"].get("approval"), ApprovedRun)
        assert not (tmp_path / "out" / "dev" / APPROVED_PLAN_DIRNAME).exists()

    def test_auto_approve_with_a_recorded_commit_is_not_checked(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _world(tmp_path, monkeypatch)
        seen = self._wire(world)
        world.checkout(world.first_sha)
        world.orchestrator.rollback(world.deployment_id, auto_approve=True)
        assert "approval" not in seen["plan"] and "approval" not in seen["apply"]

    def test_auto_approve_without_a_recorded_commit_is_checked(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _world(tmp_path, monkeypatch, record_commit=False)
        seen = self._wire(world)
        world.orchestrator.rollback(
            world.deployment_id, auto_approve=True, confirm_callback=lambda: True
        )
        assert isinstance(seen["plan"].get("approval"), ApprovedRun)

    def test_a_changed_configuration_stops_a_rollback_without_a_recorded_commit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _world(tmp_path, monkeypatch, record_commit=False)
        seen = self._wire(world)
        cast(Mock, world.orchestrator.config_manager).config_digest.side_effect = [
            "before",
            "after",
        ]
        with pytest.raises(PlanChangedError):
            world.orchestrator.rollback(
                world.deployment_id, auto_approve=False, confirm_callback=lambda: True
            )
        assert seen["apply"] == {}  # the apply never ran

    def test_a_later_no_does_not_print_completed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _world(tmp_path, monkeypatch)
        buffer = io.StringIO()
        world.orchestrator.rollback_orchestrator.console = Console(file=buffer, width=200)
        self._wire(world, apply_error=ApplyDeclinedError("Stopped at 'p'"))
        world.checkout(world.first_sha)
        with pytest.raises(ApplyDeclinedError):
            world.orchestrator.rollback(
                world.deployment_id, auto_approve=False, confirm_callback=lambda: True
            )
        assert "completed" not in buffer.getvalue()
        assert not (tmp_path / "out" / "dev" / APPROVED_PLAN_DIRNAME).exists()

    @staticmethod
    def _wire(world: World, apply_error: BaseException | None = None) -> dict[str, Any]:
        seen: dict[str, Any] = {"plan": {}, "apply": {}}

        def plan(*_a: Any, **kwargs: Any) -> dict[str, Any]:
            seen["plan"] = kwargs
            return {}

        def apply_serial(*_a: Any, **kwargs: Any) -> dict[str, Any]:
            seen["apply"] = kwargs
            if apply_error is not None:
                raise apply_error
            return {}

        cast(Mock, world.orchestrator.plan_orchestrator).plan = Mock(side_effect=plan)
        cast(Any, world.orchestrator.apply_orchestrator)._apply_serial = Mock(
            side_effect=apply_serial
        )
        return seen

    def test_the_rollback_workflow_passes_check_plan_only_when_it_is_off(self) -> None:
        deployment = Mock(rollback_data={"environment": "dev", "resources": []}, commit_sha="abc")
        deployment.started_at = None
        state = Mock()
        state.get_deployment_by_id.return_value = deployment
        calls: list[dict[str, Any]] = []

        def run_locked(*args: Any, **kwargs: Any) -> dict[str, Any]:
            calls.append(kwargs)
            return {}

        workflow = RollbackOrchestrator(
            console=Console(file=io.StringIO()),
            state_manager=state,
            run_locked=run_locked,
            read_checkout=lambda env: Mock(head="abc", dirty=False, dirty_paths=()),
        )
        workflow.rollback(1, auto_approve=True)
        workflow.rollback(1, auto_approve=False, confirm_callback=lambda: True)
        assert calls == [{"check_plan": False}, {}]


def test_the_deployment_row_of_a_later_no_is_failed_with_the_message(rig: _Rig) -> None:
    def decline() -> None:
        raise ApplyDeclinedError("Stopped at 'p': Applied: a. Not applied: b.")

    rig.during_apply = decline
    with pytest.raises(ApplyDeclinedError):
        rig.apply()
    rows = rig.orchestrator.state_manager.get_deployment_history(environment="dev", command="apply")
    assert [r.status for r in rows] == [DeploymentStatus.FAILED]
    assert "Not applied: b." in str(rows[0].error_message)
