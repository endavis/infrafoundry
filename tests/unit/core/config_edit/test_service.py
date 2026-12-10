"""Tests for ``ConfigEditor``: real git repository, fake validation and fake sops."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.config_edit import (
    ConfigEditError,
    ConfigEditor,
    ConfigEditValidationError,
)
from infrafoundry.core.config_edit.git import ConfigRepoGit
from tests.unit.core.certs.fakes import FakeSopsRun

SENTINEL = "sentinel-secret-value-9876"
SOPS_MARKER = "sops: ENC[AES256_GCM,fake]"
HOOK_SKIP_FLAG = "--no-" + "verify"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


class _RecordingRun:
    """A ``subprocess.run`` stand-in that records argv and delegates."""

    def __init__(self) -> None:
        self.argv: list[list[str]] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> Any:
        self.argv.append(list(argv))
        return subprocess.run(argv, **kwargs)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "envs" / "test" / "pkg").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test User")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "envs" / "test" / "pkg" / "x.yaml").write_text("# c\na:\n  b: 1\n")
    (root / "envs" / "test" / "pkg" / "secrets.yaml").write_text(
        json.dumps({"note": SOPS_MARKER, "variables": {}})
    )
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")
    return root


@pytest.fixture
def env_dir(repo: Path) -> Path:
    return repo / "envs" / "test"


def _editor(
    env_dir: Path,
    errors: list[str] | None = None,
    git: ConfigRepoGit | None = None,
    run: Any = None,
) -> ConfigEditor:
    return ConfigEditor(
        env_dir, "test", lambda: list(errors or []), git=git, run=run or FakeSopsRun()
    )


def test_yaml_edit_writes_validates_and_commits_only_the_file(repo: Path, env_dir: Path) -> None:
    result = _editor(env_dir).set_yaml_value("pkg/x.yaml", "a.b", "3")
    assert result.committed and not result.dry_run
    assert (env_dir / "pkg" / "x.yaml").read_text() == "# c\na:\n  b: 3\n"
    assert _git(repo, "log", "-1", "--format=%s").strip() == "chore(test): set a.b in pkg/x.yaml"
    assert _git(repo, "show", "--name-only", "--format=", "HEAD").split() == [
        "envs/test/pkg/x.yaml"
    ]
    assert result.diff is not None and "+  b: 3" in result.diff


@pytest.mark.parametrize("file", ["../other/x.yaml", "pkg/missing.yaml", "pkg/notes.txt"])
def test_bad_files_are_refused(env_dir: Path, file: str) -> None:
    (env_dir.parent / "other").mkdir()
    (env_dir.parent / "other" / "x.yaml").write_text("a: 1\n")
    (env_dir / "pkg" / "notes.txt").write_text("hi")
    with pytest.raises(ConfigEditError):
        _editor(env_dir).set_yaml_value(file, "a", "1")


def test_absolute_path_outside_and_escaping_symlink_are_refused(
    tmp_path: Path, env_dir: Path
) -> None:
    outside = tmp_path / "outside.yaml"
    outside.write_text("a: 1\n")
    with pytest.raises(ConfigEditError, match="outside"):
        _editor(env_dir).set_yaml_value(outside, "a", "2")
    link = env_dir / "pkg" / "link.yaml"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are not available")
    with pytest.raises(ConfigEditError, match="outside"):
        _editor(env_dir).set_yaml_value("pkg/link.yaml", "a", "2")
    assert outside.read_text() == "a: 1\n"


def test_kind_mismatch_points_at_the_other_command(env_dir: Path) -> None:
    with pytest.raises(ConfigEditError, match="foundry secrets set"):
        _editor(env_dir).set_yaml_value("pkg/secrets.yaml", "variables.k", "1")
    with pytest.raises(ConfigEditError, match="foundry config set"):
        _editor(env_dir).set_secret_value("pkg/x.yaml", "a.b", SENTINEL)


def test_validation_failure_restores_yaml_and_does_not_commit(repo: Path, env_dir: Path) -> None:
    path = env_dir / "pkg" / "x.yaml"
    before = path.read_bytes()
    head = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(ConfigEditValidationError) as info:
        _editor(env_dir, ["proxmox: bad vmid"]).set_yaml_value("pkg/x.yaml", "a.b", "3")
    assert info.value.errors == ["proxmox: bad vmid"]
    assert path.read_bytes() == before
    assert _git(repo, "rev-parse", "HEAD") == head


def test_validation_failure_restores_encrypted_bytes(repo: Path, env_dir: Path) -> None:
    path = env_dir / "pkg" / "secrets.yaml"
    before = path.read_bytes()
    head = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(ConfigEditValidationError):
        _editor(env_dir, ["bad"]).set_secret_value("pkg/secrets.yaml", "variables.k", SENTINEL)
    assert path.read_bytes() == before
    assert _git(repo, "rev-parse", "HEAD") == head


@pytest.mark.skipif(sys.platform == "win32", reason="the failing hook is a POSIX shell script")
def test_commit_failure_restores_the_file(repo: Path, env_dir: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    path = env_dir / "pkg" / "x.yaml"
    before = path.read_bytes()
    with pytest.raises(ConfigEditError, match="git commit failed"):
        _editor(env_dir).set_yaml_value("pkg/x.yaml", "a.b", "3")
    assert path.read_bytes() == before


def test_dry_run_changes_nothing_and_returns_the_diff(repo: Path, env_dir: Path) -> None:
    head = _git(repo, "rev-parse", "HEAD")
    result = _editor(env_dir).set_yaml_value("pkg/x.yaml", "a.b", "3", dry_run=True)
    assert result.dry_run and not result.committed
    assert result.diff is not None and "+  b: 3" in result.diff
    assert (env_dir / "pkg" / "x.yaml").read_text() == "# c\na:\n  b: 1\n"
    assert _git(repo, "rev-parse", "HEAD") == head


def test_no_commit_changes_the_file_only(repo: Path, env_dir: Path) -> None:
    head = _git(repo, "rev-parse", "HEAD")
    result = _editor(env_dir).set_yaml_value("pkg/x.yaml", "a.b", "3", commit=False)
    assert not result.committed
    assert "b: 3" in (env_dir / "pkg" / "x.yaml").read_text()
    assert _git(repo, "rev-parse", "HEAD") == head


def test_non_git_directory_needs_no_commit(tmp_path: Path) -> None:
    plain = tmp_path / "plain" / "test"
    plain.mkdir(parents=True)
    (plain / "x.yaml").write_text("a: 1\n")
    if ConfigRepoGit().toplevel(plain) is not None:
        pytest.skip("tmp_path is inside a git repository")
    with pytest.raises(ConfigEditError, match="not in a git repository"):
        _editor(plain).set_yaml_value("x.yaml", "a", "2")
    _editor(plain).set_yaml_value("x.yaml", "a", "2", commit=False)
    assert (plain / "x.yaml").read_text() == "a: 2\n"


def test_dirty_target_is_refused_before_any_write(env_dir: Path) -> None:
    path = env_dir / "pkg" / "x.yaml"
    path.write_text("# c\na:\n  b: 9\n")
    with pytest.raises(ConfigEditError, match="uncommitted changes"):
        _editor(env_dir).set_yaml_value("pkg/x.yaml", "a.b", "3")
    assert path.read_text() == "# c\na:\n  b: 9\n"


def test_secret_value_never_leaks_and_nothing_is_pushed(repo: Path, env_dir: Path) -> None:
    git_run = _RecordingRun()
    sops_run = FakeSopsRun()
    editor = ConfigEditor(env_dir, "test", lambda: [], git=ConfigRepoGit(run=git_run), run=sops_run)
    result = editor.set_secret_value("pkg/secrets.yaml", "variables.token", SENTINEL)
    assert result.committed and result.diff is None
    assert SENTINEL not in repr(result)
    assert SENTINEL not in _git(repo, "log", "-1", "--format=%B")
    assert SENTINEL not in " ".join(" ".join(a) for a, _ in sops_run.calls)
    assert json.loads(sops_run.calls[0][1]["input"]) == SENTINEL
    assert git_run.argv
    assert all("push" not in argv and HOOK_SKIP_FLAG not in argv for argv in git_run.argv)


def test_empty_secret_is_refused_but_dry_run_needs_no_value(env_dir: Path) -> None:
    with pytest.raises(ConfigEditError, match="empty"):
        _editor(env_dir).set_secret_value("pkg/secrets.yaml", "variables.k", "")
    result = _editor(env_dir).set_secret_value(
        "pkg/secrets.yaml", "variables.k", None, dry_run=True
    )
    assert result.dry_run


def test_sops_failure_is_a_config_edit_error_without_the_value(env_dir: Path) -> None:
    run = FakeSopsRun(returncode=1, stderr="no key\n")
    with pytest.raises(ConfigEditError) as info:
        _editor(env_dir, run=run).set_secret_value("pkg/secrets.yaml", "variables.k", SENTINEL)
    assert SENTINEL not in str(info.value)
