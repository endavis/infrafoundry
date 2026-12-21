"""The executor checks each provider against the approved plan just before applying (#2083)."""

from __future__ import annotations

import io
import json
import shutil
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import click
import pytest
from rich.console import Console

from infrafoundry.core.approved_plan import ApprovedRun, plan_fingerprint
from infrafoundry.core.deployment_executor import DeploymentExecutor
from infrafoundry.core.exceptions import ApplyDeclinedError, DeploymentError, PlanChangedError
from infrafoundry.core.execution_planner import ProviderBatch
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.terraform_runner import TerraformRunner

KEY = b"k" * 32


def _res(name: str, provider: str) -> ResourceConfig:
    return ResourceConfig(name=name, type="vm", provider=provider, config={})


class _FakeTerraform(TerraformRunner):
    """A Terraform runner whose plan and apply are scripted; nothing is executed."""

    def __init__(self, rig: _Rig) -> None:
        super().__init__()
        self.rig = rig

    def plan(self, provider: Any, **kwargs: Any) -> Any:
        return self.rig.plan_terraform(provider, kwargs)

    def apply(self, provider: Any, auto_approve: bool = False, **kwargs: Any) -> Any:
        return self.rig.apply(provider, kwargs)

    def get_resource_ids(self, provider: Any) -> dict[str, str]:
        return {}


class _Rig:
    """Two providers, ``opnsense`` then ``proxmox``, each with one runner."""

    def __init__(self, tmp_path: Path, *, terraform: bool = False) -> None:
        self.out = io.StringIO()
        self.console = Console(file=self.out, width=200, no_color=True)
        self.live = {"opnsense": "a", "proxmox": "a"}
        self.order: list[str] = []
        self.applied_kwargs: list[dict[str, Any]] = []
        self.plan_calls: list[tuple[str, dict[str, Any]]] = []
        self.on_apply: dict[str, Any] = {}
        self.answers: list[Any] = []
        self.questions = 0
        self.failing: str | None = None
        self.deletes: dict[str, list[str]] = {}
        self.tool = "terraform" if terraform else "direct"
        runner: Any = _FakeTerraform(self) if terraform else MagicMock()
        if not terraform:
            runner.priority = 0
            runner.plan = MagicMock(side_effect=self.plan_direct)
            runner.apply = MagicMock(side_effect=lambda p, **kw: self.apply(p, kw))
            runner.get_resource_ids = MagicMock(return_value={})
        registry = MagicMock()
        registry.list_runners.return_value = [self.tool]
        registry.create_runner.side_effect = lambda name, console=None: runner
        self.providers: dict[str, Any] = {}
        for name in ("opnsense", "proxmox"):
            provider = MagicMock()
            provider.name = name
            self.providers[name] = provider
        self.state = MagicMock()
        self.state.track_resource.return_value = MagicMock(id=1, terraform_id=None)
        self.state.get_managed_resources.return_value = []
        self.executor = DeploymentExecutor(
            runner_registry=registry,
            state_manager=self.state,
            event_manager=MagicMock(),
            providers=self.providers,
            console=self.console,
        )
        self.approval = ApprovedRun(self._ask, tmp_path / "env" / ".approved-plan", KEY)
        self.by_provider = {
            "opnsense": [_res("fw", "opnsense")],
            "proxmox": [_res("vm", "proxmox")],
        }

    def _ask(self) -> bool:
        self.questions += 1
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return bool(answer() if callable(answer) else answer)

    def fingerprint(self, name: str) -> str:
        return plan_fingerprint(KEY, {"provider": name, "state": self.live[name]})

    def plan_direct(self, provider: Any, **kwargs: Any) -> dict[str, Any]:
        self.plan_calls.append((provider.name, kwargs))
        if provider.name == self.failing:
            return {"success": False, "error": "device unreachable"}
        self.console.print(f"  direct plan for {provider.name}: state {self.live[provider.name]}")
        return {"success": True, "fingerprint": self.fingerprint(provider.name)}

    def plan_terraform(self, provider: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
        self.plan_calls.append((provider.name, kwargs))
        result: dict[str, Any] = {
            "success": True,
            "fingerprint": self.fingerprint(provider.name),
            "output": f"Plan: 1 to add (state {self.live[provider.name]})",
        }
        if "plan_out" in kwargs:
            result["plan_file"] = kwargs["plan_out"]
        if provider.name in self.deletes:
            result["planned_deletes"] = [
                {"address": f"x.{n}", "action": "delete", "resource_name": n}
                for n in self.deletes[provider.name]
            ]
        return result

    def apply(self, provider: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
        self.order.append(f"apply:{provider.name}")
        self.applied_kwargs.append({"provider": provider.name, **kwargs})
        hook = self.on_apply.get(provider.name)
        if hook:
            hook()
        return {"success": True}

    def plan_step(self, *, save_files: bool = False) -> None:
        """What the plan step does: plan each provider and keep what was approved."""
        for name, provider in self.providers.items():
            options = self.approval.plan_options(
                name, self.tool, saves_plan=save_files and self.tool == "terraform"
            )
            if self.tool == "terraform":
                result = self.plan_terraform(provider, options)
            else:
                result = self.plan_direct(provider, **options)
            self.approval.remember(name, self.tool, result)
        self.plan_calls.clear()
        self.out.truncate(0)
        self.out.seek(0)

    def run_serial(self) -> dict[str, Any]:
        return self.executor.apply_serial(
            "dev",
            1,
            self.by_provider,
            None,
            True,
            approval=self.approval,
            before_provider=lambda pid, rs: self.order.append(f"before:{pid}"),
        )

    def first_apply_changes(self, value: str = "after-first") -> None:
        self.on_apply["opnsense"] = lambda: self.live.update(proxmox=value)

    def text(self) -> str:
        return self.out.getvalue()


@pytest.fixture
def rig(tmp_path: Path) -> _Rig:
    return _Rig(tmp_path)


class TestDirectRunnerCheck:
    def test_an_unchanged_plan_applies_without_a_question_or_a_second_print(
        self, rig: _Rig
    ) -> None:
        rig.plan_step()
        rig.run_serial()
        assert rig.order == ["before:opnsense", "apply:opnsense", "before:proxmox", "apply:proxmox"]
        assert rig.questions == 0
        assert [name for name, _ in rig.plan_calls] == ["opnsense", "proxmox"]
        assert "direct plan for" not in rig.text()  # a matching plan prints nothing
        assert rig.approval.applied == ["opnsense", "proxmox"]
        assert rig.approval.run_changed is True

    def test_the_plan_is_made_again_with_the_approved_scope(self, rig: _Rig) -> None:
        rig.plan_step()
        rig.run_serial()
        _, kwargs = rig.plan_calls[0]
        assert kwargs["plan_key"] == KEY
        assert kwargs["resource_names"] == ["fw"]
        assert kwargs["report_orphans"] is True and kwargs["verbose"] is True
        assert "plan_out" not in kwargs  # a direct runner saves no file

    def test_a_change_before_the_first_write_stops_the_run_before_anything_happens(
        self, rig: _Rig
    ) -> None:
        rig.plan_step()
        rig.live["opnsense"] = "changed-elsewhere"
        with pytest.raises(PlanChangedError, match="'opnsense'") as err:
            rig.run_serial()
        assert rig.order == []  # no tailnet cleanup, no apply
        rig.state.track_resource.assert_not_called()  # no CREATING row
        assert "New plan for 'opnsense'" in rig.text()
        assert "direct plan for opnsense: state changed-elsewhere" in rig.text()
        assert "Nothing of 'opnsense' was changed" in str(err.value)
        assert rig.questions == 0

    def test_a_change_after_an_earlier_provider_was_applied_asks_again(self, rig: _Rig) -> None:
        rig.answers = [True]
        rig.plan_step()
        rig.first_apply_changes()
        rig.run_serial()
        assert rig.questions == 1
        assert rig.order[-1] == "apply:proxmox"
        assert "direct plan for proxmox: state after-first" in rig.text()

    def test_a_no_keeps_the_applied_provider_and_names_both_lists(self, rig: _Rig) -> None:
        rig.answers = [False]
        rig.plan_step()
        rig.first_apply_changes()
        with pytest.raises(ApplyDeclinedError) as err:
            rig.run_serial()
        assert rig.order == ["before:opnsense", "apply:opnsense"]
        assert "Applied: opnsense" in str(err.value)
        assert "Not applied: proxmox" in str(err.value)

    def test_ctrl_c_at_the_second_question_is_a_no(self, rig: _Rig) -> None:
        rig.answers = [click.Abort()]
        rig.plan_step()
        rig.first_apply_changes()
        with pytest.raises(ApplyDeclinedError) as err:
            rig.run_serial()
        assert isinstance(err.value.__cause__, click.Abort)
        assert "apply:proxmox" not in rig.order

    def test_a_change_during_the_second_question_asks_a_third_time(self, rig: _Rig) -> None:
        rig.answers = [lambda: rig.live.update(proxmox="during-question") or True, True]
        rig.plan_step()
        rig.first_apply_changes()
        rig.run_serial()
        assert rig.questions == 2
        assert rig.order[-1] == "apply:proxmox"
        assert "state during-question" in rig.text()

    def test_a_hook_that_ran_makes_a_difference_a_question_not_a_stop(self, rig: _Rig) -> None:
        rig.answers = [True]
        rig.plan_step()
        rig.approval.run_changed = True  # a before_apply hook or handler ran
        rig.live["opnsense"] = "prepared-by-hook"
        rig.run_serial()
        assert rig.questions == 1
        assert rig.order[:2] == ["before:opnsense", "apply:opnsense"]

    def test_a_device_that_fails_the_second_plan_stops_before_any_write(self, rig: _Rig) -> None:
        rig.plan_step()
        rig.failing = "opnsense"
        with pytest.raises(DeploymentError, match="device unreachable"):
            rig.run_serial()
        assert rig.order == []
        rig.state.track_resource.assert_not_called()

    def test_a_configuration_change_during_the_question_stops_the_run(self, rig: _Rig) -> None:
        def changed() -> None:
            raise PlanChangedError("the configuration changed")

        rig.answers = [True]
        rig.plan_step()
        rig.approval.config_check = changed
        rig.first_apply_changes()
        with pytest.raises(PlanChangedError, match="configuration"):
            rig.run_serial()
        assert "apply:proxmox" not in rig.order

    def test_a_runner_without_a_fingerprint_runs_as_today(self, rig: _Rig) -> None:
        rig.run_serial()  # nothing was remembered: the runner gave no fingerprint
        assert rig.order[-1] == "apply:proxmox"
        assert rig.plan_calls == []
        assert "plan_file" not in rig.applied_kwargs[0]

    def test_without_an_approval_nothing_is_checked(self, rig: _Rig) -> None:
        rig.plan_step()
        rig.executor.apply_serial("dev", 1, rig.by_provider, None, True)
        assert rig.plan_calls == []
        assert all("plan_file" not in k for k in rig.applied_kwargs)
        assert rig.approval.applied == [] and rig.approval.run_changed is False


class TestParallel:
    def _batches(self, rig: _Rig, *groups: list[str]) -> None:
        batches = [
            ProviderBatch(providers=g, resources_by_provider={p: rig.by_provider[p] for p in g})
            for g in groups
        ]
        rig.executor.execution_planner.plan_apply = MagicMock(return_value=batches)  # type: ignore[method-assign]

    def _run(self, rig: _Rig) -> Any:
        return rig.executor.apply_parallel(
            "dev",
            1,
            rig.by_provider,
            None,
            True,
            2,
            approval=rig.approval,
            before_provider=lambda pid, rs: rig.order.append(f"before:{pid}"),
        )

    def test_a_difference_in_the_first_batch_stops_before_any_provider_starts(
        self, rig: _Rig
    ) -> None:
        self._batches(rig, ["opnsense", "proxmox"])
        rig.plan_step()
        rig.live["proxmox"] = "changed-elsewhere"
        with pytest.raises(PlanChangedError, match="'proxmox'"):
            self._run(rig)
        assert rig.order == []

    def test_a_difference_in_a_later_batch_asks_in_the_main_thread(self, rig: _Rig) -> None:
        self._batches(rig, ["opnsense"], ["proxmox"])
        asked_in: list[str] = []

        def ask() -> bool:
            asked_in.append(threading.current_thread().name)
            return True

        rig.answers = [ask]
        rig.plan_step()
        rig.first_apply_changes()
        self._run(rig)
        assert asked_in == [threading.current_thread().name]
        assert rig.order.index("apply:opnsense") < rig.order.index("apply:proxmox")
        assert rig.approval.applied == ["opnsense", "proxmox"]

    def test_a_no_in_a_later_batch_names_the_applied_and_the_rest(self, rig: _Rig) -> None:
        self._batches(rig, ["opnsense"], ["proxmox"])
        rig.answers = [False]
        rig.plan_step()
        rig.first_apply_changes()
        with pytest.raises(ApplyDeclinedError, match="Not applied: proxmox"):
            self._run(rig)
        assert "apply:proxmox" not in rig.order


class TestTerraformPlanFile:
    @pytest.fixture
    def tf(self, tmp_path: Path) -> _Rig:
        return _Rig(tmp_path, terraform=True)

    def test_nothing_applied_yet_applies_the_approved_file_without_planning_again(
        self, tf: _Rig
    ) -> None:
        tf.plan_step(save_files=True)
        first_file = tf.approval.remembered("opnsense")["terraform"].plan_file
        assert first_file is not None
        tf.run_serial()
        assert tf.applied_kwargs[0]["plan_file"] == first_file
        # the first provider was not planned again; the second was, after the first applied
        assert [n for n, _ in tf.plan_calls] == ["proxmox"]
        _, kwargs = tf.plan_calls[0]
        assert kwargs["strict_outputs"] is True and kwargs["plan_out"]

    def test_a_later_provider_with_the_same_plan_applies_its_new_file(self, tf: _Rig) -> None:
        tf.plan_step(save_files=True)
        tf.run_serial()
        assert tf.questions == 0
        assert tf.applied_kwargs[1]["plan_file"].endswith("proxmox-terraform.tfplan")

    def test_a_later_provider_whose_plan_changed_asks_again(self, tf: _Rig) -> None:
        tf.answers = [True]
        tf.plan_step(save_files=True)
        tf.first_apply_changes()
        tf.run_serial()
        assert tf.questions == 1
        assert "New plan for 'proxmox'" in tf.text()
        # the full plan output is shown, since counts alone can look the same
        assert "Plan: 1 to add (state after-first)" in tf.text()
        assert tf.applied_kwargs[1]["plan_file"]

    def test_a_replacement_that_appears_gets_its_tailnet_cleanup(self, tf: _Rig) -> None:
        tf.answers = [True]
        tf.plan_step(save_files=True)
        tf.on_apply["opnsense"] = lambda: (
            tf.live.update(proxmox="after-first"),
            tf.deletes.update(proxmox=["vm"]),
        )
        with patch(
            "infrafoundry.core.deployment_executor.primary_outcomes",
            side_effect=lambda provider, resources, outcomes, action=None: outcomes,
        ):
            tf.run_serial()
        assert tf.approval.planned_deletes["proxmox"] == {"vm"}

    def test_a_plan_without_a_fingerprint_gets_no_file_and_no_check(self, tf: _Rig) -> None:
        tf.run_serial()
        assert all("plan_file" not in k for k in tf.applied_kwargs)

    def test_a_skipped_plan_is_skipped_again_at_apply(self, tf: _Rig) -> None:
        for name in tf.providers:
            tf.approval.remember(name, "terraform", {"fingerprint": "fixed", "skipped": True})
        tf.run_serial()
        assert tf.plan_calls == []  # no new plan, no question, no file
        assert tf.questions == 0
        assert all("plan_file" not in k for k in tf.applied_kwargs)


@pytest.mark.skipif(shutil.which("terraform") is None, reason="needs a terraform binary")
class TestRealTerraformThroughTheExecutor:
    """Two providers with the built-in terraform_data resource: no provider download, no network."""

    def _setup(self, tmp_path: Path) -> tuple[_Rig, TerraformRunner, dict[str, Path]]:
        rig = _Rig(tmp_path, terraform=True)
        runner = TerraformRunner()
        rig.executor.runners["terraform"] = runner
        dirs: dict[str, Path] = {}
        for name, provider in rig.providers.items():
            tf_dir = tmp_path / "gen" / name
            tf_dir.mkdir(parents=True)
            (tf_dir / "main.tf").write_text(
                'resource "terraform_data" "a" {\n  input = "one"\n}\n', encoding="utf-8"
            )
            provider.terraform_dir = tf_dir
            provider.terraform_parallelism = None
            provider.get_terraform_env_vars.return_value = {}
            provider.get_terraform_output_refs.return_value = []
            provider.get_terraform_resource_types.return_value = {}
            provider.get_helper_terraform_name_prefixes.return_value = []
            dirs[name] = tf_dir
        rig.state.get_managed_resources.return_value = []
        return rig, runner, dirs

    def _plan_step(self, rig: _Rig, runner: TerraformRunner) -> None:
        for name, provider in rig.providers.items():
            options = rig.approval.plan_options(name, "terraform", saves_plan=True)
            result = runner.plan(provider, **options)
            assert result["success"], result
            rig.approval.remember(name, "terraform", result)

    @staticmethod
    def _stored_input(tf_dir: Path) -> str:
        state = json.loads((tf_dir / "terraform.tfstate").read_text(encoding="utf-8"))
        return str(state["resources"][0]["instances"][0]["attributes"]["input"]["value"])

    def test_the_plan_that_was_approved_is_the_plan_that_is_applied(self, tmp_path: Path) -> None:
        rig, runner, dirs = self._setup(tmp_path)
        self._plan_step(rig, runner)
        (dirs["opnsense"] / "main.tf").write_text(  # edited while the question waits
            'resource "terraform_data" "a" {\n  input = "two"\n}\n', encoding="utf-8"
        )
        rig.executor.apply_serial("dev", 1, rig.by_provider, None, True, approval=rig.approval)
        # the first provider applied the saved plan, the edit did not reach it; the second was
        # planned again after it, found the same plan and was applied without a question
        assert self._stored_input(dirs["opnsense"]) == "one"
        assert self._stored_input(dirs["proxmox"]) == "one"
        assert rig.questions == 0

    def test_an_edit_that_changes_a_later_providers_plan_asks_again(self, tmp_path: Path) -> None:
        rig, runner, dirs = self._setup(tmp_path)
        self._plan_step(rig, runner)
        rig.answers = [True]
        (dirs["proxmox"] / "main.tf").write_text(
            'resource "terraform_data" "a" {\n  input = "two"\n}\n', encoding="utf-8"
        )
        rig.executor.apply_serial("dev", 1, rig.by_provider, None, True, approval=rig.approval)
        assert rig.questions == 1
        assert self._stored_input(dirs["proxmox"]) == "two"  # the plan that was then approved

    def test_a_state_that_moved_stops_the_provider_before_it_writes(self, tmp_path: Path) -> None:
        rig, runner, dirs = self._setup(tmp_path)
        self._plan_step(rig, runner)
        # someone applies the same directory behind the run's back: its state moves
        other = runner.plan(
            rig.providers["opnsense"], plan_key=KEY, plan_out=str(tmp_path / "other.tfplan")
        )
        assert other["success"]
        assert runner.apply(
            rig.providers["opnsense"], auto_approve=True, plan_file=str(tmp_path / "other.tfplan")
        )["success"]
        with pytest.raises(DeploymentError, match="stale"):
            rig.executor.apply_serial("dev", 1, rig.by_provider, None, True, approval=rig.approval)
        assert not (dirs["proxmox"] / "terraform.tfstate").exists()  # nothing of the rest ran
