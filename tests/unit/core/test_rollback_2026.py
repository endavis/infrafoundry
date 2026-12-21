"""``infra rollback to`` checks the commit, plans, asks and applies under the lock (#2026).

The orchestrator, state database and configuration repository are real and live in
``tmp_path``; only the provider work (plan and apply of the providers) is stubbed.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import LockAcquisitionError, RollbackError
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.state import DeploymentStatus, StateManager


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


@dataclass
class World:
    """A configuration repository, a state database and an orchestrator over both."""

    repo: Path
    envs: Path
    orchestrator: Orchestrator
    first_sha: str
    second_sha: str
    deployment_id: int
    calls: list[str] = field(default_factory=list)

    @property
    def state(self) -> StateManager:
        return self.orchestrator.state_manager

    def rows(self) -> list[Any]:
        return self.state.get_deployment_history(environment="dev", command="apply")

    def checkout(self, sha: str) -> None:
        _git(self.repo, "checkout", "-q", sha)


def _commit_all(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _make_world(tmp_path: Path, *, record_commit: bool = True) -> World:
    repo = tmp_path / "config-repo"
    envs = repo / "envs"
    (envs / "dev").mkdir(parents=True)
    (envs / "prod").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (envs / "dev" / "resources.yaml").write_text("size: 1\n")
    (envs / "prod" / "resources.yaml").write_text("size: 1\n")
    first_sha = _commit_all(repo, "first")
    (envs / "dev" / "resources.yaml").write_text("size: 2\n")
    second_sha = _commit_all(repo, "second")

    config_manager = Mock(spec=ConfigManager)
    config_manager.base_dir = envs
    config_manager.list_package_manifests.return_value = []
    config_manager.load_environment.return_value = EnvironmentConfig(name="dev")
    state = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
    state.initialize()
    orchestrator = Orchestrator(config_manager=config_manager, state_manager=state)

    deployment_id = state.create_deployment(
        environment="dev",
        command="apply",
        user="tester",
        commit_sha=first_sha if record_commit else None,
    )
    state.update_deployment_rollback_data(
        deployment_id, {"environment": "dev", "timestamp": "2026-01-01T00:00:00", "resources": []}
    )
    state.update_deployment_status(deployment_id, DeploymentStatus.COMPLETED)

    world = World(repo, envs, orchestrator, first_sha, second_sha, deployment_id)

    def plan(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        world.calls.append("plan")
        assert world.state.get_lock("dev") is not None, "plan ran without the lock"
        return {}

    def apply_serial(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        world.calls.append("apply")
        assert world.state.get_lock("dev") is not None, "apply ran without the lock"
        return {}

    orchestrator.plan_orchestrator = Mock()
    orchestrator.plan_orchestrator.plan = Mock(side_effect=plan)
    orchestrator.apply_orchestrator._load_resources = Mock(return_value=([], {}))
    orchestrator.apply_orchestrator._apply_serial = Mock(side_effect=apply_serial)
    return world


@pytest.fixture
def world(tmp_path: Path) -> World:
    return _make_world(tmp_path)


def _confirm(world: World, answer: bool = True) -> Any:
    def callback() -> bool:
        world.calls.append("confirm")
        return answer

    return callback


def test_rollback_refuses_config_at_another_commit(world: World) -> None:
    """The reproduction: the checked-out configuration is not the deployment's commit."""
    # HEAD is the second commit; the deployment was applied at the first.
    with pytest.raises(RollbackError) as excinfo:
        world.orchestrator.rollback(
            world.deployment_id, auto_approve=True, confirm_callback=_confirm(world)
        )

    message = str(excinfo.value)
    assert world.first_sha in message
    assert f"git checkout {world.first_sha}" in message
    assert world.calls == []
    assert len(world.rows()) == 1  # only the deployment rolled back to
    assert world.state.get_lock("dev") is None


def test_rollback_plans_confirms_then_applies_under_the_lock(world: World) -> None:
    world.checkout(world.first_sha)

    results = world.orchestrator.rollback(
        world.deployment_id, auto_approve=False, confirm_callback=_confirm(world)
    )

    assert results == {}
    assert world.calls == ["plan", "confirm", "apply"]
    assert world.state.get_lock("dev") is None


def test_rollback_records_one_row_with_commit_and_origin(world: World) -> None:
    world.checkout(world.first_sha)

    world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    new_rows = [r for r in world.rows() if r.id != world.deployment_id]
    assert len(new_rows) == 1
    row = new_rows[0]
    assert row.status == DeploymentStatus.COMPLETED
    assert row.commit_sha == world.first_sha
    assert row.extra_data["rollback_from"] == world.deployment_id
    assert row.extra_data["rollback"] is True


def test_auto_approve_skips_the_question_when_a_commit_is_recorded(world: World) -> None:
    world.checkout(world.first_sha)

    world.orchestrator.rollback(
        world.deployment_id, auto_approve=True, confirm_callback=_confirm(world)
    )

    assert world.calls == ["plan", "apply"]


def test_declined_confirmation_cancels_without_applying_or_a_row(world: World) -> None:
    world.checkout(world.first_sha)

    results = world.orchestrator.rollback(
        world.deployment_id, auto_approve=False, confirm_callback=_confirm(world, False)
    )

    assert results == {}
    assert world.calls == ["plan", "confirm"]
    assert len(world.rows()) == 1
    assert world.state.get_lock("dev") is None


def test_no_callback_without_auto_approve_cancels(world: World) -> None:
    world.checkout(world.first_sha)

    assert world.orchestrator.rollback(world.deployment_id, auto_approve=False) == {}
    assert "apply" not in world.calls


def test_dirty_tracked_change_is_refused(world: World) -> None:
    world.checkout(world.first_sha)
    (world.envs / "dev" / "resources.yaml").write_text("size: 99\n")

    with pytest.raises(RollbackError, match="uncommitted") as excinfo:
        world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    assert world.first_sha in str(excinfo.value)
    assert world.calls == []
    assert len(world.rows()) == 1


def test_untracked_file_under_the_env_is_refused_and_listed(world: World) -> None:
    world.checkout(world.first_sha)
    (world.envs / "dev" / "scratch.yaml").write_text("x: 1\n")

    with pytest.raises(RollbackError, match="uncommitted") as excinfo:
        world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    assert "envs/dev/scratch.yaml" in str(excinfo.value)
    assert world.calls == []
    assert len(world.rows()) == 1


def test_git_ignored_file_and_other_env_changes_are_allowed(world: World) -> None:
    world.checkout(world.first_sha)
    (world.repo / ".git" / "info" / "exclude").write_text("*.bak\n")
    (world.envs / "dev" / "scratch.bak").write_text("x: 1\n")
    (world.envs / "prod" / "resources.yaml").write_text("size: 99\n")
    (world.envs / "prod" / "new.yaml").write_text("x: 1\n")

    world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    assert world.calls == ["plan", "apply"]


def test_change_made_while_the_plan_is_read_is_refused_after_the_question(world: World) -> None:
    world.checkout(world.first_sha)

    def edit_then_confirm() -> bool:
        world.calls.append("confirm")
        (world.envs / "dev" / "resources.yaml").write_text("size: 99\n")
        return True

    with pytest.raises(RollbackError, match="uncommitted"):
        world.orchestrator.rollback(
            world.deployment_id, auto_approve=False, confirm_callback=edit_then_confirm
        )

    assert world.calls == ["plan", "confirm"]
    assert len(world.rows()) == 1


def test_no_recorded_commit_asks_even_with_auto_approve(tmp_path: Path) -> None:
    world = _make_world(tmp_path, record_commit=False)

    world.orchestrator.rollback(
        world.deployment_id, auto_approve=True, confirm_callback=_confirm(world)
    )

    assert world.calls == ["plan", "confirm", "apply"]


def test_no_recorded_commit_declined_does_not_apply(tmp_path: Path) -> None:
    world = _make_world(tmp_path, record_commit=False)

    results = world.orchestrator.rollback(
        world.deployment_id, auto_approve=True, confirm_callback=_confirm(world, False)
    )

    assert results == {}
    assert world.calls == ["plan", "confirm"]


def test_no_recorded_commit_without_callback_is_refused_before_the_lock(tmp_path: Path) -> None:
    world = _make_world(tmp_path, record_commit=False)

    with pytest.raises(RollbackError, match="no recorded"):
        world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    assert world.calls == []
    assert len(world.rows()) == 1


def test_lock_held_by_another_run_fails_before_the_plan(world: World) -> None:
    world.checkout(world.first_sha)
    world.state.acquire_lock("dev", 600, "someone-else")

    with pytest.raises(LockAcquisitionError):
        world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    assert world.calls == []
    assert len(world.rows()) == 1


def test_plan_failure_leaves_no_new_row_and_releases_the_lock(world: World) -> None:
    world.checkout(world.first_sha)
    plan = Mock(side_effect=RuntimeError("plan boom"))
    world.orchestrator.plan_orchestrator.plan = plan  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="plan boom"):
        world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    assert len(world.rows()) == 1
    assert world.state.get_lock("dev") is None


def test_apply_failure_records_one_failed_row_with_origin(world: World) -> None:
    world.checkout(world.first_sha)
    world.orchestrator.apply_orchestrator._apply_serial = Mock(
        side_effect=RuntimeError("apply boom")
    )

    with pytest.raises(RuntimeError, match="apply boom"):
        world.orchestrator.rollback(world.deployment_id, auto_approve=True)

    new_rows = [r for r in world.rows() if r.id != world.deployment_id]
    assert [r.status for r in new_rows] == [DeploymentStatus.FAILED]
    assert new_rows[0].extra_data["rollback_from"] == world.deployment_id
    assert world.state.get_lock("dev") is None


def test_missing_deployment_and_missing_rollback_data_still_raise_value_error(
    world: World,
) -> None:
    with pytest.raises(ValueError, match="not found"):
        world.orchestrator.rollback(9999, auto_approve=True)
    bare = world.state.create_deployment(environment="dev", command="apply", user="tester")
    with pytest.raises(ValueError, match="no rollback data"):
        world.orchestrator.rollback(bare, auto_approve=True)


def test_apply_records_the_configuration_commit(world: World) -> None:
    world.orchestrator.apply("dev", auto_approve=True)

    new_rows = [r for r in world.rows() if r.id != world.deployment_id]
    assert [r.commit_sha for r in new_rows] == [world.second_sha]
    assert "rollback_from" not in (new_rows[0].extra_data or {})


def test_apply_records_no_commit_with_uncommitted_tracked_changes(world: World) -> None:
    (world.envs / "dev" / "resources.yaml").write_text("size: 99\n")

    world.orchestrator.apply("dev", auto_approve=True)

    new_rows = [r for r in world.rows() if r.id != world.deployment_id]
    assert [r.commit_sha for r in new_rows] == [None]


def test_apply_records_no_commit_without_a_repository(world: World) -> None:
    _git(world.repo, "config", "--unset", "user.name")  # keep the repo, then hide it
    (world.repo / ".git").rename(world.repo / ".git-hidden")
    try:
        world.orchestrator.apply("dev", auto_approve=True)
    finally:
        (world.repo / ".git-hidden").rename(world.repo / ".git")

    new_rows = [r for r in world.rows() if r.id != world.deployment_id]
    assert [r.commit_sha for r in new_rows] == [None]


def test_rollback_stops_when_the_plan_refuses_an_empty_terraform_state(world: World) -> None:
    """A provider whose Terraform state is empty stops a rollback before it applies (#2028)."""
    from infrafoundry.core.exceptions import EmptyTerraformStateError

    world.checkout(world.first_sha)
    plan_orchestrator: Mock = world.orchestrator.plan_orchestrator  # type: ignore[assignment]
    plan_orchestrator.plan.side_effect = EmptyTerraformStateError("terraform state is empty")

    with pytest.raises(EmptyTerraformStateError):
        world.orchestrator.rollback(
            world.deployment_id, auto_approve=True, confirm_callback=_confirm(world)
        )

    assert world.calls == []  # neither the question nor the apply ran
    assert len(world.rows()) == 1  # no rollback row was recorded
    assert world.state.get_lock("dev") is None
