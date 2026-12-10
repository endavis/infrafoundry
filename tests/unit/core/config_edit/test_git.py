"""Tests for the config-edit git helper, against a real repository in ``tmp_path``."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from infrafoundry.core.config_edit import ConfigEditError
from infrafoundry.core.config_edit.git import ConfigRepoGit


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test User")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "a.yaml").write_text("k: 1\n")
    (root / "b.yaml").write_text("k: 1\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")
    return root


def test_toplevel_is_none_outside_a_repo(tmp_path: Path) -> None:
    outside = tmp_path / "plain"
    outside.mkdir()
    # tmp_path sits outside any repository unless the system temp dir is inside one.
    if ConfigRepoGit().toplevel(outside) is not None:
        pytest.skip("tmp_path is inside a git repository")
    assert ConfigRepoGit().toplevel(outside) is None


def test_toplevel_finds_the_repo(repo: Path) -> None:
    assert ConfigRepoGit().toplevel(repo / "a.yaml") == repo.resolve()


def test_is_clean_detects_modified_staged_and_untracked(repo: Path) -> None:
    git = ConfigRepoGit()
    assert git.is_clean(repo, "a.yaml")
    (repo / "a.yaml").write_text("k: 2\n")
    assert not git.is_clean(repo, "a.yaml")
    _git(repo, "add", "a.yaml")
    assert not git.is_clean(repo, "a.yaml")
    (repo / "new.yaml").write_text("x: 1\n")
    assert not git.is_clean(repo, "new.yaml")


def test_commit_file_commits_only_the_target(repo: Path) -> None:
    (repo / "a.yaml").write_text("k: 2\n")
    (repo / "b.yaml").write_text("k: 3\n")
    _git(repo, "add", "b.yaml")
    ConfigRepoGit().commit_file(repo, "a.yaml", "chore(test): set k in a.yaml")
    assert _git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["a.yaml"]
    assert _git(repo, "diff", "--cached", "--name-only").split() == ["b.yaml"]
    assert _git(repo, "log", "-1", "--format=%an <%ae>").strip() == "Test User <test@example.com>"


def test_commit_file_uses_the_given_author(repo: Path) -> None:
    (repo / "a.yaml").write_text("k: 2\n")
    ConfigRepoGit().commit_file(repo, "a.yaml", "m", author="Other Person <other@example.com>")
    assert (
        _git(repo, "log", "-1", "--format=%an <%ae>").strip() == "Other Person <other@example.com>"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="the failing hook is a POSIX shell script")
def test_a_rejecting_hook_raises_config_edit_error(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho rejected by hook >&2\nexit 1\n")
    hook.chmod(0o755)
    (repo / "a.yaml").write_text("k: 2\n")
    with pytest.raises(ConfigEditError, match="git commit failed"):
        ConfigRepoGit().commit_file(repo, "a.yaml", "m")
