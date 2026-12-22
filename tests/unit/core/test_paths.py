"""Tests for ``infrafoundry.core.paths.output_root`` (#1716)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from infrafoundry.core.paths import OUTPUT_DIR_ENV, absolute_path, output_root


def test_unset_is_generated_under_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(OUTPUT_DIR_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    assert output_root() == (tmp_path / "generated").resolve()


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_counts_as_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(OUTPUT_DIR_ENV, value)
    monkeypatch.chdir(tmp_path)
    assert output_root() == (tmp_path / "generated").resolve()


def test_relative_value_is_made_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(OUTPUT_DIR_ENV, "out/gen")
    monkeypatch.chdir(tmp_path)
    assert output_root() == (tmp_path / "out" / "gen").resolve()


def test_absolute_value_is_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(OUTPUT_DIR_ENV, str(tmp_path / "abs"))
    assert output_root() == (tmp_path / "abs").resolve()


def test_tilde_is_expanded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(OUTPUT_DIR_ENV, "~/gen")
    assert output_root() == (tmp_path / "gen").resolve()


def test_symlink_is_resolved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)
    monkeypatch.setenv(OUTPUT_DIR_ENV, str(link))
    assert output_root() == target.resolve()


def test_absolute_path_relative_joins_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = absolute_path("cfg/sub")
    assert result.is_absolute()
    assert result == Path(os.path.abspath(tmp_path / "cfg" / "sub"))


def test_absolute_path_folds_dotdot_for_relative_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inner = tmp_path / "inner"
    inner.mkdir()
    monkeypatch.chdir(inner)
    assert absolute_path(Path("..") / "other") == Path(os.path.abspath(tmp_path / "other"))
    assert ".." not in absolute_path(Path("..") / "other").parts


def test_absolute_path_keeps_absolute_input_unchanged(tmp_path: Path) -> None:
    plain = tmp_path / "abs"
    assert absolute_path(plain) == plain
    assert absolute_path(str(plain)) == plain
    with_dotdot = tmp_path / "a" / ".." / "b"
    assert absolute_path(with_dotdot) == with_dotdot
    assert str(absolute_path(with_dotdot)) == str(with_dotdot)


def test_absolute_path_expands_tilde(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert absolute_path("~/cfg") == Path(tmp_path / "cfg")


@pytest.mark.skipif(sys.platform == "win32", reason="symlink creation needs POSIX privileges")
def test_absolute_path_does_not_follow_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "real"
    target.mkdir()
    (tmp_path / "link").symlink_to(target, target_is_directory=True)
    monkeypatch.chdir(tmp_path)
    result = absolute_path("link")
    assert result.name == "link"
    assert result == Path(os.path.abspath(tmp_path / "link"))
