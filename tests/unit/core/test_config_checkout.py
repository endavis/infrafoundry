"""Tests for reading and requiring the configuration checkout (#2026)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from infrafoundry.core.config_checkout import (
    ConfigCheckout,
    read_checkout,
    recordable_commit,
    require_checkout,
)
from infrafoundry.core.config_edit.errors import ConfigEditError
from infrafoundry.core.config_edit.git import ConfigRepoGit
from infrafoundry.core.exceptions import RollbackError

SHA_A = "a" * 40
SHA_B = "b" * 40


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)


@pytest.fixture
def envs(tmp_path: Path) -> Path:
    repo = tmp_path / "cfg"
    (repo / "envs" / "dev").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "envs" / "dev" / "a.yaml").write_text("k: 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo / "envs"


def test_read_checkout_clean(envs: Path) -> None:
    checkout = read_checkout(envs, "dev")
    assert checkout.head is not None
    assert len(checkout.head) == 40
    assert checkout.dirty is False


def test_read_checkout_dirty_only_for_the_environment(envs: Path) -> None:
    (envs / "dev" / "a.yaml").write_text("k: 2\n")
    assert read_checkout(envs, "dev").dirty is True
    assert read_checkout(envs, "prod").dirty is False


def test_read_checkout_counts_untracked_files_and_lists_them(envs: Path) -> None:
    (envs / "dev" / "scratch.yaml").write_text("x: 1\n")
    checkout = read_checkout(envs, "dev")
    assert checkout.dirty is True
    assert checkout.dirty_paths == ("envs/dev/scratch.yaml",)
    assert read_checkout(envs, "prod").dirty is False


def test_read_checkout_ignores_git_ignored_files(envs: Path) -> None:
    (envs.parent / ".gitignore").write_text("*.bak\n")
    (envs / "dev" / "a.bak").write_text("x\n")
    _git(envs.parent, "add", ".gitignore")
    _git(envs.parent, "commit", "-q", "-m", "ignore")
    assert read_checkout(envs, "dev").dirty is False


def test_read_checkout_without_a_repository(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    if ConfigRepoGit().toplevel(plain) is not None:
        pytest.skip("tmp_path is inside a git repository")
    assert read_checkout(plain, "dev") == ConfigCheckout(head=None, dirty=False)


def test_read_checkout_survives_a_git_failure(tmp_path: Path) -> None:
    def boom(*_a: object, **_k: object) -> subprocess.CompletedProcess[str]:
        raise OSError("no git")

    assert read_checkout(tmp_path, "dev", ConfigRepoGit(run=boom)) == ConfigCheckout(None, False)


def test_read_checkout_survives_a_status_failure(tmp_path: Path) -> None:
    calls: list[str] = []

    def run(cmd: list[str], **_k: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd[3])
        if cmd[3] == "rev-parse":
            return subprocess.CompletedProcess(cmd, 0, stdout=SHA_A + "\n", stderr="")
        raise ConfigEditError("status failed")

    assert read_checkout(tmp_path, "dev", ConfigRepoGit(run=run)) == ConfigCheckout(None, False)


def test_recordable_commit_is_head_when_clean(envs: Path) -> None:
    assert recordable_commit(envs, "dev") == read_checkout(envs, "dev").head


def test_recordable_commit_is_none_when_dirty(envs: Path) -> None:
    (envs / "dev" / "a.yaml").write_text("k: 2\n")
    assert recordable_commit(envs, "dev") is None


def test_recordable_commit_is_none_with_an_untracked_file(envs: Path) -> None:
    (envs / "dev" / "scratch.yaml").write_text("x: 1\n")
    assert recordable_commit(envs, "dev") is None


def test_recordable_commit_ignores_a_git_ignored_file(envs: Path) -> None:
    (envs.parent / ".git" / "info" / "exclude").write_text("*.bak\n")
    (envs / "dev" / "a.bak").write_text("x\n")
    assert recordable_commit(envs, "dev") == read_checkout(envs, "dev").head


def test_recordable_commit_allows_a_change_under_another_environment(envs: Path) -> None:
    (envs / "prod").mkdir()
    (envs / "prod" / "new.yaml").write_text("x: 1\n")
    assert recordable_commit(envs, "dev") == read_checkout(envs, "dev").head


def test_recordable_commit_is_none_for_a_missing_directory(tmp_path: Path) -> None:
    assert recordable_commit(tmp_path / "does-not-exist", "dev") is None


def test_recordable_commit_never_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def boom(*_a: object, **_k: object) -> ConfigCheckout:
        raise RuntimeError("unexpected")

    monkeypatch.setattr("infrafoundry.core.config_checkout.read_checkout", boom)
    assert recordable_commit(tmp_path, "dev") is None


def test_require_passes_without_a_recorded_commit() -> None:
    require_checkout(None, ConfigCheckout(None, True), "dev", 1)


def test_require_passes_at_the_recorded_commit() -> None:
    require_checkout(SHA_A, ConfigCheckout(SHA_A, False), "dev", 1)


def test_require_refuses_another_commit_naming_both() -> None:
    with pytest.raises(RollbackError) as excinfo:
        require_checkout(SHA_A, ConfigCheckout(SHA_B, False), "dev", 7)
    message = str(excinfo.value)
    assert SHA_A in message
    assert SHA_B in message
    assert f"git checkout {SHA_A}" in message
    assert "7" in message


def test_require_refuses_uncommitted_changes() -> None:
    with pytest.raises(RollbackError, match="uncommitted") as excinfo:
        require_checkout(SHA_A, ConfigCheckout(SHA_A, True), "dev", 7)
    assert f"git checkout {SHA_A}" in str(excinfo.value)


def test_require_refuses_an_unreadable_checkout_naming_the_commit() -> None:
    with pytest.raises(RollbackError, match="Cannot read") as excinfo:
        require_checkout(SHA_A, ConfigCheckout(None, False), "dev", 7)
    assert f"git checkout {SHA_A}" in str(excinfo.value)


def test_require_lists_the_offending_files() -> None:
    paths = ("envs/dev/a.yaml", "envs/dev/b.yaml")
    with pytest.raises(RollbackError) as excinfo:
        require_checkout(SHA_A, ConfigCheckout(SHA_A, True, paths), "dev", 7)
    message = str(excinfo.value)
    assert "envs/dev/a.yaml, envs/dev/b.yaml" in message
    assert "more" not in message
    assert "commit, move or discard" in message.lower()


def test_require_caps_the_listed_files_with_an_and_n_more_note() -> None:
    paths = tuple(f"envs/dev/f{i}.yaml" for i in range(8))
    with pytest.raises(RollbackError) as excinfo:
        require_checkout(SHA_A, ConfigCheckout(SHA_A, True, paths), "dev", 7)
    message = str(excinfo.value)
    assert "envs/dev/f4.yaml" in message
    assert "envs/dev/f5.yaml" not in message
    assert "and 3 more" in message
