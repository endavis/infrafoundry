"""Tests for the deprecated ``notifications:`` block scanner (#1895)."""

from __future__ import annotations

from pathlib import Path

from infrafoundry.core.config.deprecated_settings import find_deprecated_notifications


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_top_level_notifications_key_is_listed(tmp_path: Path) -> None:
    _write(tmp_path, "envs/test/settings.yaml", "name: test\nnotifications:\n  channels: []\n")
    assert find_deprecated_notifications(tmp_path) == [
        Path("envs", "test", "settings.yaml").as_posix()
    ]


def test_clean_file_is_not_listed(tmp_path: Path) -> None:
    _write(tmp_path, "envs/test/settings.yaml", "name: test\n")
    assert find_deprecated_notifications(tmp_path) == []


def test_nested_notifications_key_is_not_listed(tmp_path: Path) -> None:
    _write(tmp_path, "envs/test/settings.yaml", "secrets:\n  notifications: x\n")
    assert find_deprecated_notifications(tmp_path) == []


def test_invalid_yaml_is_skipped(tmp_path: Path) -> None:
    _write(tmp_path, "envs/bad/settings.yaml", "a: [unclosed\n")
    _write(tmp_path, "envs/ok/settings.yaml", "notifications: {}\n")
    assert find_deprecated_notifications(tmp_path) == [
        Path("envs", "ok", "settings.yaml").as_posix()
    ]


def test_no_envs_directory(tmp_path: Path) -> None:
    assert find_deprecated_notifications(tmp_path) == []


def test_result_is_sorted(tmp_path: Path) -> None:
    _write(tmp_path, "envs/b/settings.yaml", "notifications: {}\n")
    _write(tmp_path, "envs/a/settings.yaml", "notifications: {}\n")
    assert find_deprecated_notifications(tmp_path) == [
        Path("envs", "a", "settings.yaml").as_posix(),
        Path("envs", "b", "settings.yaml").as_posix(),
    ]
