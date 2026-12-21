"""Saved Terraform plans: the plan that was shown is the plan that is applied (#2083)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.provider import ProviderBase
from infrafoundry.core.runners.terraform_runner import TerraformRunner

KEY = b"k" * 32


@pytest.fixture
def runner() -> TerraformRunner:
    return TerraformRunner()


@pytest.fixture
def provider(tmp_path: Path) -> MagicMock:
    mock = MagicMock(spec=ProviderBase)
    mock.terraform_dir = tmp_path / "terraform"
    mock.terraform_dir.mkdir(parents=True)
    return mock


def _shown(
    after: str = "one", before: str = "old", extra: list[dict[str, Any]] | None = None
) -> str:
    changes = [
        {
            "address": "terraform_data.a",
            "change": {
                "actions": ["update"],
                "before": {"v": before},
                "after": {"v": after},
                "after_unknown": {},
            },
        },
        {"address": "terraform_data.b", "change": {"actions": ["no-op"], "after": {"v": "x"}}},
        {"address": "data.x.y", "change": {"actions": ["read"], "after": {"v": "live"}}},
        *(extra or []),
    ]
    return json.dumps({"resource_changes": changes, "output_changes": {}})


def _ok(stdout: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=0, stdout=stdout, stderr="")


def _plan(
    runner: TerraformRunner,
    provider: MagicMock,
    tmp_path: Path,
    shown: str | SimpleNamespace | None = None,
    **kwargs: Any,
) -> tuple[Any, MagicMock]:
    out = tmp_path / "saved.tfplan"
    show = shown if isinstance(shown, SimpleNamespace) else _ok(shown or _shown())
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.side_effect = [_ok(), _ok("Plan: 0 to add, 1 to change, 0 to destroy."), show]
        result = runner.plan(provider, plan_key=KEY, plan_out=str(out), **kwargs)
    return result, mock_run


def _apply_process() -> MagicMock:
    process = MagicMock()
    process.stdout = iter([])
    process.stderr = MagicMock()
    process.stderr.__iter__ = MagicMock(return_value=iter([]))
    process.returncode = 0
    process.wait.return_value = 0
    return process


class TestSavedPlanCommand:
    def test_plan_saves_to_the_file_and_fingerprints_it(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        result, mock_run = _plan(runner, provider, tmp_path)
        plan_cmd = mock_run.call_args_list[1][0][0]
        assert f"-out={tmp_path / 'saved.tfplan'}" in plan_cmd
        show_cmd = mock_run.call_args_list[2][0][0]
        assert show_cmd[1:3] == ["show", "-json"]
        assert show_cmd[3] == str(tmp_path / "saved.tfplan")
        assert result["success"]
        assert result["plan_file"] == str(tmp_path / "saved.tfplan")
        assert len(result["fingerprint"]) == 64

    def test_show_output_is_not_in_the_result(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        shown = _shown(after="example-sensitive-value")
        result, _ = _plan(runner, provider, tmp_path, shown=shown)
        assert "example-sensitive-value" not in json.dumps(result, default=str)

    def test_same_state_gives_the_same_fingerprint_and_a_change_does_not(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        first, _ = _plan(runner, provider, tmp_path)
        second, _ = _plan(runner, provider, tmp_path)
        other, _ = _plan(runner, provider, tmp_path, shown=_shown(after="two"))
        assert first["fingerprint"] == second["fingerprint"]
        assert first["fingerprint"] != other["fingerprint"]

    def test_state_and_noop_entries_do_not_count(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        first, _ = _plan(runner, provider, tmp_path)
        second, _ = _plan(runner, provider, tmp_path, shown=_shown(before="other"))
        assert first["fingerprint"] == second["fingerprint"]

    def test_entry_order_does_not_count(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        extra = [{"address": "terraform_data.z", "change": {"actions": ["create"], "after": {}}}]
        a = json.loads(_shown(extra=extra))
        b = json.loads(_shown(extra=extra))
        b["resource_changes"].reverse()
        first, _ = _plan(runner, provider, tmp_path, shown=json.dumps(a))
        second, _ = _plan(runner, provider, tmp_path, shown=json.dumps(b))
        assert first["fingerprint"] == second["fingerprint"]

    @pytest.mark.parametrize("stdout", ["not json", "[]"])
    def test_unreadable_show_fails_the_plan_without_its_output(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path, stdout: str
    ) -> None:
        result, _ = _plan(runner, provider, tmp_path, shown=_ok(stdout))
        assert not result["success"]
        assert "plan_file" not in result
        assert stdout not in result["error"] or stdout == "[]"
        assert "Could not read the saved plan" in result["error"]

    def test_failing_show_fails_the_plan(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        shown = SimpleNamespace(returncode=1, stdout="", stderr="example-secret-detail")
        result, _ = _plan(runner, provider, tmp_path, shown=shown)
        assert not result["success"]
        assert "example-secret-detail" not in result["error"]

    def test_without_the_new_keywords_the_plan_is_unchanged(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = _ok("Plan: 1 to add")
            result = runner.plan(provider)
        assert mock_run.call_count == 2  # init, plan: no show
        assert not any(a.startswith("-out") for a in mock_run.call_args_list[1][0][0])
        assert "fingerprint" not in result
        assert "plan_file" not in result

    def test_key_without_file_fingerprints_nothing_to_show(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = _ok("Plan: 1 to add")
            result = runner.plan(provider, plan_key=KEY)
        assert "plan_file" not in result
        assert "fingerprint" not in result


class TestOutputReferences:
    @pytest.fixture
    def with_refs(self, provider: MagicMock) -> MagicMock:
        provider.get_terraform_output_refs.return_value = ["outputs.other.ip"]
        provider.get_terraform_env_vars.return_value = {}
        return provider

    def test_first_plan_with_references_is_not_saved(
        self, runner: TerraformRunner, with_refs: MagicMock, tmp_path: Path
    ) -> None:
        with patch(
            "infrafoundry.core.runners.terraform_runner.resolve_output_refs", return_value={}
        ) as resolve:
            result, _ = _plan(runner, with_refs, tmp_path)
        assert "plan_file" not in result
        assert result["fingerprint"]
        assert resolve.call_args.kwargs["strict"] is False

    def test_strict_plan_with_references_is_saved(
        self, runner: TerraformRunner, with_refs: MagicMock, tmp_path: Path
    ) -> None:
        with patch(
            "infrafoundry.core.runners.terraform_runner.resolve_output_refs", return_value={}
        ) as resolve:
            result, _ = _plan(runner, with_refs, tmp_path, strict_outputs=True)
        assert result["plan_file"] == str(tmp_path / "saved.tfplan")
        assert resolve.call_args.kwargs["strict"] is True


class TestSkippedPlan:
    def test_a_filter_that_matches_nothing_is_skipped_with_a_fixed_fingerprint(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        results = []
        for _ in range(2):
            with (
                patch("shutil.which", return_value="/usr/bin/terraform"),
                patch("subprocess.run", return_value=_ok()),
                patch.object(runner, "_resolve_terraform_targets", return_value=[]),
            ):
                results.append(
                    runner.plan(
                        provider,
                        target_resources=["nothing"],
                        plan_key=KEY,
                        plan_out=str(tmp_path / "x.tfplan"),
                    )
                )
        assert results[0]["skipped"]
        assert "plan_file" not in results[0]
        assert results[0]["fingerprint"] == results[1]["fingerprint"]


class TestApplySavedPlan:
    def _apply(
        self, runner: TerraformRunner, provider: MagicMock, **kwargs: Any
    ) -> tuple[Any, MagicMock, MagicMock]:
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen", return_value=_apply_process()) as mock_popen,
            patch.object(runner, "state_list") as state_list,
            patch.object(runner, "_resolve_terraform_targets") as targets,
            patch.object(runner, "_sdn_change_args") as sdn,
        ):
            mock_run.return_value = _ok()
            result = runner.apply(provider, auto_approve=True, parallelism=1, **kwargs)
        state_list.assert_not_called()
        targets.assert_not_called()
        sdn.assert_not_called()
        return result, mock_popen, mock_run

    def test_applies_the_file_and_nothing_else(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        plan = str(tmp_path / "saved.tfplan")
        _, popen, run = self._apply(
            runner, provider, plan_file=plan, target_resources=["web-01"], resource_names=["web-01"]
        )
        args = popen.call_args[0][0]
        assert args[1] == "apply"
        assert args[-1] == plan
        assert "-json" in args
        assert "-parallelism=1" in args
        assert "-target" not in args
        assert "-replace" not in args
        assert [c[0][0][1] for c in run.call_args_list] == ["init"]

    def test_without_a_file_the_command_is_as_before(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", return_value=_ok()),
            patch("subprocess.Popen", return_value=_apply_process()) as popen,
        ):
            runner.apply(provider, auto_approve=True, parallelism=1)
        assert popen.call_args[0][0] == [
            "/usr/bin/terraform",
            "apply",
            "-input=false",
            "-auto-approve",
            "-parallelism=1",
            "-json",
        ]

    def test_a_stale_plan_gets_a_hint(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        process = _apply_process()
        process.returncode = 1
        process.stdout = iter(
            [
                json.dumps(
                    {
                        "type": "diagnostic",
                        "@level": "error",
                        "diagnostic": {"summary": "Saved plan is stale", "detail": "state moved"},
                    }
                )
            ]
        )
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", return_value=_ok()),
            patch("subprocess.Popen", return_value=process),
        ):
            result = runner.apply(provider, auto_approve=True, plan_file=str(tmp_path / "p"))
        assert not result["success"]
        assert "Saved plan is stale" in result["error"]
        assert "Nothing was applied by Terraform" in result["error"]

    def test_other_failures_get_no_stale_hint(
        self, runner: TerraformRunner, provider: MagicMock, tmp_path: Path
    ) -> None:
        process = _apply_process()
        process.returncode = 1
        process.stderr.__iter__ = MagicMock(return_value=iter(["boom"]))
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", return_value=_ok()),
            patch("subprocess.Popen", return_value=process),
        ):
            result = runner.apply(provider, auto_approve=True, plan_file=str(tmp_path / "p"))
        assert "Nothing was applied by Terraform" not in result["error"]


@pytest.mark.skipif(shutil.which("terraform") is None, reason="needs a terraform binary")
class TestRealTerraform:
    """End to end with a real binary and only the built-in terraform_data resource."""

    @pytest.fixture
    def real(self, tmp_path: Path) -> tuple[TerraformRunner, MagicMock, Path]:
        tf_dir = tmp_path / "env" / "terraform" / "demo"
        tf_dir.mkdir(parents=True)
        (tf_dir / "main.tf").write_text(
            'resource "terraform_data" "a" {\n  input = "one"\n}\n', encoding="utf-8"
        )
        provider = MagicMock(spec=ProviderBase)
        provider.terraform_dir = tf_dir
        provider.name = "demo"
        provider.get_terraform_env_vars.return_value = {}
        provider.get_terraform_output_refs.return_value = []
        provider.get_terraform_resource_types.return_value = {}
        plans = tmp_path / "plans"
        plans.mkdir()
        return TerraformRunner(), provider, plans

    def test_two_plans_of_the_same_state_match_and_the_plan_applies(
        self, real: tuple[TerraformRunner, MagicMock, Path]
    ) -> None:
        runner, provider, plans = real
        first = runner.plan(provider, plan_key=KEY, plan_out=str(plans / "a.tfplan"))
        second = runner.plan(provider, plan_key=KEY, plan_out=str(plans / "b.tfplan"))
        assert first["success"], first
        assert first["fingerprint"] == second["fingerprint"]
        assert first["plan_file"] == str(plans / "a.tfplan")

        # the configuration is edited after the plan: the saved plan is what is applied
        (provider.terraform_dir / "main.tf").write_text(
            'resource "terraform_data" "a" {\n  input = "two"\n}\n', encoding="utf-8"
        )
        applied = runner.apply(provider, auto_approve=True, plan_file=first["plan_file"])
        assert applied["success"], applied
        state = json.loads((provider.terraform_dir / "terraform.tfstate").read_text())
        assert state["resources"][0]["instances"][0]["attributes"]["input"]["value"] == "one"

        # the same plan cannot be applied twice: its state moved
        again = runner.apply(provider, auto_approve=True, plan_file=second["plan_file"])
        assert not again["success"]
        assert "stale" in again["error"].lower()

        # a plan of the new state differs from the old one
        third = runner.plan(provider, plan_key=KEY, plan_out=str(plans / "c.tfplan"))
        assert third["fingerprint"] != first["fingerprint"]
        # a different key gives a different fingerprint for the same plan
        other = runner.plan(provider, plan_key=b"o" * 32, plan_out=str(plans / "d.tfplan"))
        assert other["fingerprint"] != third["fingerprint"]
