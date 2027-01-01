"""Tests for tools/coverage_parts.py, the split of the CI coverage run (#2165).

The ``lint`` job of ``ci.yml`` also runs this file, so a split that dropped it still fails.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.coverage_parts import discover, main, split

ROOT = Path(__file__).resolve().parents[1]

# Records each module pytest would collect and collects nothing from it, so nothing is imported.
RECORDER = """\
import os

import pytest


class _Empty(pytest.Module):
    def collect(self):
        return []


def pytest_pycollect_makemodule(module_path, parent):
    with open(os.environ["RECORD_FILE"], "a", encoding="utf-8") as handle:
        print(module_path, file=handle)
    return _Empty.from_parent(parent, path=module_path)
"""


def _collected_by_pytest(tmp_path: Path) -> set[str]:
    (tmp_path / "record_modules.py").write_text(RECORDER, encoding="utf-8")
    record = tmp_path / "modules.txt"
    env = {
        name: value
        for name, value in os.environ.items()
        if name != "PYTEST_ADDOPTS" and not name.startswith(("COV_", "COVERAGE_"))
    }
    env["PYTHONPATH"] = str(tmp_path)
    env["RECORD_FILE"] = str(record)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "record_modules",
            "-p",
            "no:cacheprovider",
            "--ignore=tests/benchmarks/",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    # 5 is pytest's "no tests collected", which empty modules give.
    assert result.returncode in (0, 5), result.stdout + result.stderr
    return {
        Path(line).relative_to(ROOT).as_posix()
        for line in record.read_text(encoding="utf-8").splitlines()
    }


def _tree(root: Path, files: dict[str, int]) -> None:
    for name, size in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#" * size, encoding="utf-8")


def _run(root: Path, part: int, parts: int, capsys: pytest.CaptureFixture[str]) -> list[str]:
    assert main(["--part", str(part), "--parts", str(parts), "--root", str(root)]) == 0
    return capsys.readouterr().out.splitlines()


def test_the_parts_are_disjoint_and_cover_what_pytest_collects(tmp_path: Path) -> None:
    groups = split(discover(ROOT), 3)
    listed = [path for group in groups for path in group]
    assert len(listed) == len(set(listed)), "a file is in two parts"
    assert set(listed) == _collected_by_pytest(tmp_path)


@pytest.mark.parametrize("parts", [1, 2, 3])
def test_split_is_independent_of_input_order_and_covers_every_file(parts: int) -> None:
    files = {"c": 5, "a": 5, "b": 9, "d": 1, "e": 5}
    groups = split(files, parts)
    assert groups == split(dict(reversed(list(files.items()))), parts)
    assert sorted(path for group in groups for path in group) == sorted(files)
    assert len(groups) == parts


def test_split_breaks_ties_by_path() -> None:
    assert split({"c": 5, "a": 5, "b": 5}, 3) == [["a"], ["b"], ["c"]]


def test_split_fills_the_lightest_part_first() -> None:
    assert split({"a": 10, "b": 6, "c": 5, "d": 1}, 2) == [["a", "d"], ["b", "c"]]


def test_a_new_file_lands_in_one_part_and_benchmarks_in_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _tree(
        tmp_path,
        {
            "tests/test_a.py": 30,
            "tests/unit/test_b.py": 20,
            "tests/unit/helper.py": 20,
            "tests/benchmarks/test_speed.py": 50,
        },
    )
    _tree(tmp_path, {"tests/unit/deep/test_new.py": 10})
    listed = [path for part in (1, 2) for path in _run(tmp_path, part, 2, capsys)]
    assert sorted(listed) == [
        "tests/test_a.py",
        "tests/unit/deep/test_new.py",
        "tests/unit/test_b.py",
    ]


@pytest.mark.parametrize(
    ("files", "part", "parts", "message"),
    [
        ({"tests/test_a.py": 1}, 0, 3, "out of range"),
        ({"tests/test_a.py": 1}, 4, 3, "out of range"),
        ({"tests/test_a.py": 1}, 1, 0, "out of range"),
        ({}, 1, 3, "no test files"),
        ({"tests/test_a.py": 1}, 2, 3, "holds no test files"),
    ],
)
def test_nothing_to_list_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    files: dict[str, int],
    part: int,
    parts: int,
    message: str,
) -> None:
    _tree(tmp_path, files)
    argv = ["--part", str(part), "--parts", str(parts), "--root", str(tmp_path)]
    assert main(argv) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err
