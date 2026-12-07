"""Tests for the doit task naming rule in tools/doit/naming.py (#1370)."""

import pytest

from tools.doit import discover_tasks
from tools.doit.naming import NAMING_EXCEPTIONS, NAMING_TARGETS, name_follows_rule

# The names the tasks had before they were renamed to ``<target>_<action>``.
OLD_TASK_NAMES = (
    "issue",
    "pr",
    "adr",
    "labels_sync",
    "env_create",
    "env_list",
    "publish_setup",
    "update_deps",
    "audit",
    "licenses",
    "sbom",
    "env_check",
    "release",
    "bump",
    "changelog",
    "build",
    "publish",
    "wheel_check",
    "completions",
    "completions_install",
    "check",
    "test",
    "coverage",
    "mutate",
    "lint",
    "format",
    "format_check",
    "type_check",
    "spell_check",
    "deadcode",
    "complexity",
    "maintainability",
    "security",
    "commit",
    "cleanup",
    "delegation_context",
    "skills_sync",
    "worktree",
    "fmt_pyproject",
    "install",
    "benchmark",
)


def _task_names() -> list[str]:
    return sorted(key.removeprefix("task_") for key in discover_tasks() if key.startswith("task_"))


class TestDiscoveredTasks:
    """Every task doit loads follows the rule."""

    def test_every_discovered_task_follows_rule(self) -> None:
        """Each ``task_*`` function is named ``<target>_<action>`` or is ``default``."""
        offenders = [name for name in _task_names() if not name_follows_rule(name)]
        assert not offenders, f"tasks that break the naming rule: {offenders}"

    def test_no_old_task_name_survives(self) -> None:
        """The old names are gone, with no alias left behind."""
        survivors = sorted(set(OLD_TASK_NAMES) & set(_task_names()))
        assert not survivors, f"old task names still defined: {survivors}"

    def test_default_is_the_only_exception(self) -> None:
        """``default`` is the one exception, and it is the task doit runs by default."""
        assert frozenset({"default"}) == NAMING_EXCEPTIONS
        assert discover_tasks()["DOIT_CONFIG"]["default_tasks"] == ["default"]


class TestNameFollowsRule:
    """``name_follows_rule`` accepts and rejects the right names."""

    @pytest.mark.parametrize(
        "name",
        [
            "default",
            "install_project",
            "benchmark_run",
            "code_check",
            "code_format_check",
            "pre_commit_run",
            "repo_actions_policy",
            "deps_sbom",
        ],
    )
    def test_accepts(self, name: str) -> None:
        """Names that lead with a target and carry an action pass."""
        assert name_follows_rule(name)

    @pytest.mark.parametrize(
        "name",
        [
            "check",
            "pr",
            "issue",
            "install",
            "benchmark",
            "update_deps",
            "labels_sync",
            "fmt_pyproject",
            "code",
            "code_",
            "foo_bar",
            "Code_Check",
        ],
    )
    def test_rejects(self, name: str) -> None:
        """Bare names, verb-first names, a lone target and unknown targets fail."""
        assert not name_follows_rule(name)


def test_targets_are_unique_and_lowercase() -> None:
    """The target list has no duplicates and no uppercase letters."""
    assert len(set(NAMING_TARGETS)) == len(NAMING_TARGETS)
    assert all(target == target.lower() for target in NAMING_TARGETS)
