"""AiqumRestRunner: plan, apply, destroy, drift counts, managed dispatch and deferral (#1378)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from rich.console import Console

from infrafoundry.core.runners.aiqum_rest_runner import AiqumRestRunner
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.aiqum import AiqumProvider
from infrafoundry.providers.aiqum.components.datasource import CREATE, DELETE, Change
from infrafoundry.providers.aiqum.components.manager import AiqumApplyResult, AiqumPlan, Step
from infrafoundry.providers.mikrotik import MikroTikProvider

pytestmark = pytest.mark.unit

TYPE = "admin.datasources.cluster"


def _provider(tmp_path: Path) -> AiqumProvider:
    provider = AiqumProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def _runner() -> tuple[AiqumRestRunner, io.StringIO]:
    out = io.StringIO()
    return AiqumRestRunner(Console(file=out, width=200, no_color=True)), out


def _plan(*kinds: str) -> AiqumPlan:
    plan = AiqumPlan()
    plan.diff.changes = [Change(k, "cluster1-aiqum", "192.0.2.80") for k in kinds]
    return plan


def _run(runner: AiqumRestRunner, method: str, provider: AiqumProvider, **kwargs: Any) -> Any:
    with patch.object(AiqumRestRunner, "_load_resources", return_value=[]):
        return getattr(runner, method)(provider, **kwargs)


def _applied(**fields: Any) -> AiqumApplyResult:
    result = AiqumApplyResult(**fields)
    result.counts = {"create": 0, "update": 0, "delete": 0, **result.counts}
    return result


def test_runner_identity(tmp_path: Path) -> None:
    runner = AiqumRestRunner()
    assert runner.tool_name == "aiqum_rest" and runner.is_iac_runner and runner.priority == -10
    assert runner.is_available()
    assert runner.initialize(tmp_path)["success"]
    assert callable(AiqumProvider.generate_aiqum_rest)


def test_other_providers_are_ignored(tmp_path: Path) -> None:
    runner = AiqumRestRunner()
    other = MikroTikProvider(tmp_path, tmp_path / "generated")
    assert not runner._supports(other)
    assert runner.plan(other)["has_changes"] is False
    assert runner.apply(other)["success"] and runner.destroy(other)["success"]
    assert runner.get_resource_ids(other) == {}
    assert not runner.needs_managed_dispatch(other, {TYPE: [object()]})  # type: ignore[list-item]


def test_the_ontap_runner_ignores_the_aiqum_provider(tmp_path: Path) -> None:
    from infrafoundry.core.runners.ontap_rest_runner import OntapRestRunner

    assert not OntapRestRunner._supports(_provider(tmp_path))


def test_plan_prints_the_summary_and_reports_the_counts(tmp_path: Path) -> None:
    runner, out = _runner()
    plan = _plan(CREATE, DELETE)
    plan.diff.unmanaged = ["other"]
    with patch.object(AiqumProvider, "rest_plan", return_value=plan):
        result = _run(runner, "plan", _provider(tmp_path))
    assert result["success"] and result["has_changes"]
    assert json.loads(result["output"]) == {"create": 1, "update": 0, "delete": 1}
    assert "1 to create, 1 to delete, 1 unmanaged (kept)" in result["changes_summary"]
    assert f"{TYPE}: unmanaged (kept): other" in out.getvalue()


def test_plan_lists_a_deferred_create_without_counting_a_change(tmp_path: Path) -> None:
    runner, out = _runner()
    plan = AiqumPlan()
    plan.diff.deferred = [Change(CREATE, "cluster1-aiqum", "192.0.2.80")]
    with patch.object(AiqumProvider, "rest_plan", return_value=plan):
        result = _run(runner, "plan", _provider(tmp_path))
    assert result["success"] and not result["has_changes"]
    assert "deferred until the cluster answers (retried after on_create)" in out.getvalue()


def test_plan_failure_is_reported_with_the_error(tmp_path: Path) -> None:
    runner, _ = _runner()
    with patch.object(AiqumProvider, "rest_plan", side_effect=RuntimeError("no settings")):
        result = _run(runner, "plan", _provider(tmp_path))
    assert not result["success"] and "no settings" in result["error"]


def test_drift_counts_come_from_the_structured_output(tmp_path: Path) -> None:
    runner, _ = _runner()
    with patch.object(AiqumProvider, "rest_plan", return_value=_plan(CREATE)):
        result = _run(runner, "plan", _provider(tmp_path), add_only=True)
    drift = runner.parse_plan_for_drift(result)
    assert (drift["has_changes"], drift["to_add"], drift["to_change"], drift["to_destroy"]) == (
        True,
        1,
        0,
        0,
    )
    failed = runner.parse_plan_for_drift({"success": False, "error": "x"})
    assert not failed["has_changes"]


def test_apply_reports_counts_outcomes_and_releases(tmp_path: Path) -> None:
    runner, out = _runner()
    outcome = ResourceOutcome("aiqum_admin_datasources_cluster.x", "create", "x")
    applied = _applied(
        completed=[Step(CREATE, "x", "192.0.2.80")],
        outcomes=[outcome],
        counts={"create": 1},
        released=[{"resource_type": TYPE, "name": "old"}],
    )
    with patch.object(AiqumProvider, "rest_apply", return_value=applied) as rest_apply:
        result = _run(runner, "apply", _provider(tmp_path), add_only=True, retry_deferred=True)
    assert result["success"] and result["resources_created"] == 1
    assert result["resource_outcomes"] == [outcome]
    assert result["released_resources"] == [{"resource_type": TYPE, "name": "old"}]
    assert "deferred_resources" not in result
    assert rest_apply.call_args.kwargs["retry_deferred"] is True
    assert rest_apply.call_args.kwargs["add_only"] is True
    assert "applied 1 step(s)" in out.getvalue()


def test_apply_reports_deferred_resources_and_prints_the_note(tmp_path: Path) -> None:
    runner, out = _runner()
    applied = _applied(
        deferred=["cluster1-aiqum"],
        warnings=[
            "cluster1-aiqum: the cluster does not answer yet; deferred until after on_create"
        ],
    )
    with patch.object(AiqumProvider, "rest_apply", return_value=applied) as rest_apply:
        result = _run(runner, "apply", _provider(tmp_path))
    assert result["success"] and result["deferred_resources"] == ["cluster1-aiqum"]
    assert rest_apply.call_args.kwargs["retry_deferred"] is False
    assert "deferred until after on_create" in out.getvalue()


def test_the_retry_pass_prints_the_create_retry_progress_as_it_happens(tmp_path: Path) -> None:
    runner, out = _runner()

    def fake_apply(*_args: Any, progress: Any = None, **_kwargs: Any) -> AiqumApplyResult:
        progress("AIQUM answered HTTP 503 for cluster1-aiqum; retrying in 10 s")
        return _applied()

    with patch.object(AiqumProvider, "rest_apply", side_effect=fake_apply):
        _run(runner, "apply", _provider(tmp_path), retry_deferred=True)
    assert "AIQUM answered HTTP 503 for cluster1-aiqum" in out.getvalue()


def test_a_first_pass_apply_passes_no_progress_callback(tmp_path: Path) -> None:
    runner, _ = _runner()
    with patch.object(AiqumProvider, "rest_apply", return_value=_applied()) as rest_apply:
        _run(runner, "apply", _provider(tmp_path))
    assert "progress" not in rest_apply.call_args.kwargs


def test_apply_failure_returns_the_error_and_no_deferral(tmp_path: Path) -> None:
    runner, _ = _runner()
    applied = _applied(
        failed=Step(CREATE, "x", "k"), error="aiqum apply failed at step 1", deferred=["y"]
    )
    with patch.object(AiqumProvider, "rest_apply", return_value=applied):
        result = _run(runner, "apply", _provider(tmp_path))
    assert not result["success"] and "step 1" in result["error"]
    assert "deferred_resources" not in result


def test_apply_exception_is_returned_as_a_failed_result(tmp_path: Path) -> None:
    runner, _ = _runner()
    with patch.object(AiqumProvider, "rest_apply", side_effect=RuntimeError("settings missing")):
        result = _run(runner, "apply", _provider(tmp_path))
    assert not result["success"] and "settings missing" in result["error"]


def test_destroy_reports_the_deleted_count(tmp_path: Path) -> None:
    runner, _ = _runner()
    with patch.object(AiqumProvider, "rest_destroy", return_value=_applied(counts={"delete": 1})):
        result = _run(runner, "destroy", _provider(tmp_path))
    assert result["success"] and result["resources_destroyed"] == 1


def test_destroy_failure_carries_the_error(tmp_path: Path) -> None:
    runner, _ = _runner()
    failed = _applied(failed=Step(DELETE, "x", "k"), error="still deleting")
    with patch.object(AiqumProvider, "rest_destroy", return_value=failed):
        result = _run(runner, "destroy", _provider(tmp_path))
    assert not result["success"] and result["error"] == "still deleting"


LEFTOVER = {"name": "cluster1-aiqum", "message": "[cluster1] stays in AIQUM"}


def test_the_leftover_flag_reaches_the_provider_and_defaults_to_false(tmp_path: Path) -> None:
    runner, _ = _runner()
    with patch.object(AiqumProvider, "rest_destroy", return_value=_applied()) as destroy:
        _run(runner, "destroy", _provider(tmp_path))
        _run(runner, "destroy", _provider(tmp_path), allow_aiqum_leftover=True)
    assert [c.kwargs["allow_leftover"] for c in destroy.call_args_list] == [False, True]


def test_destroy_reports_and_prints_a_leftover(tmp_path: Path) -> None:
    runner, out = _runner()
    done = _applied(leftovers=[LEFTOVER])
    with patch.object(AiqumProvider, "rest_destroy", return_value=done):
        result = _run(runner, "destroy", _provider(tmp_path), allow_aiqum_leftover=True)
    assert result["success"] and result["leftover_resources"] == [LEFTOVER]
    assert "[cluster1] stays in AIQUM" in out.getvalue()  # escaped, not read as markup


def test_a_leftover_is_reported_when_a_later_step_failed(tmp_path: Path) -> None:
    runner, _ = _runner()
    failed = _applied(failed=Step(DELETE, "x", "k"), error="boom", leftovers=[LEFTOVER])
    with patch.object(AiqumProvider, "rest_destroy", return_value=failed):
        result = _run(runner, "destroy", _provider(tmp_path), allow_aiqum_leftover=True)
    assert not result["success"] and result["leftover_resources"] == [LEFTOVER]


def test_no_leftover_key_without_a_leftover(tmp_path: Path) -> None:
    runner, _ = _runner()
    with patch.object(AiqumProvider, "rest_destroy", return_value=_applied()):
        result = _run(runner, "destroy", _provider(tmp_path))
    assert "leftover_resources" not in result


def test_managed_dispatch_follows_the_deletable_types(tmp_path: Path) -> None:
    runner, _ = _runner()
    provider = _provider(tmp_path)
    assert runner.needs_managed_dispatch(provider, {TYPE: [object()]})  # type: ignore[list-item]
    assert not runner.needs_managed_dispatch(provider, {TYPE: [], "other": [object()]})  # type: ignore[list-item]


def test_resource_ids_come_from_the_provider_and_failures_are_swallowed(tmp_path: Path) -> None:
    runner, _ = _runner()
    provider = _provider(tmp_path)
    with (
        patch.object(AiqumRestRunner, "_load_resources", return_value=[]),
        patch.object(AiqumProvider, "rest_resource_ids", return_value={"x": "k1"}),
    ):
        assert runner.get_resource_ids(provider) == {"x": "k1"}
    with (
        patch.object(AiqumRestRunner, "_load_resources", return_value=[]),
        patch.object(AiqumProvider, "rest_resource_ids", side_effect=RuntimeError("down")),
    ):
        assert runner.get_resource_ids(provider) == {}
