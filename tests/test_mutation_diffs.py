"""Tests for tools/mutation_diffs.py (#2003, #2164).

The script replaces one ``mutmut show`` per survivor with one process. The last
test compares the two with the real mutmut, which guards against changes in the
mutmut internals the script uses.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import tools.mutation_diffs as diffs_tool
from tools.mutation_diffs import Show, main, parse_survivors
from tools.mutation_issue import parse_diffs

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "mutation_diffs.py"

LISTING = """\
    pkg.mod.x_a__mutmut_1: killed
    pkg.mod.x_a__mutmut_3: survived
    pkg.mod.xǁCǁm__mutmut_1: no tests
    pkg.mod.x_a__mutmut_2: survived
    pkg.mod.x_a__mutmut_4: not checked
    pkg.mod.x_a__mutmut_5: timeout
"""
SURVIVORS = [
    "pkg.mod.x_a__mutmut_3",
    "pkg.mod.xǁCǁm__mutmut_1",
    "pkg.mod.x_a__mutmut_2",
]


def _record(name: str) -> str:
    return f"# {name}: survived\n--- src/x.py\n+++ src/x.py\n-    a\n+    b\n"


def _fake_show(monkeypatch: pytest.MonkeyPatch, *failing: str) -> None:
    def show(name: str) -> str:
        if name in failing:
            raise KeyError(name)
        return _record(name)

    def load() -> Show:
        return show

    monkeypatch.setattr(diffs_tool, "load_show", load)


def _gather(tmp_path: Path, listing: str | None) -> tuple[int, str]:
    results = tmp_path / "results.txt"
    if listing is not None:
        results.write_text(listing, encoding="utf-8")
    output = tmp_path / "tmp" / "diffs.txt"
    return main([str(results), str(output)]), output.read_text(encoding="utf-8")


def test_only_the_survivors_are_named_in_listing_order() -> None:
    assert parse_survivors(LISTING) == SURVIVORS


def test_the_records_of_the_survivors_are_written_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_show(monkeypatch)

    assert _gather(tmp_path, LISTING) == (0, "".join(_record(name) for name in SURVIVORS))


def test_a_failing_mutant_warns_writes_no_record_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_show(monkeypatch, SURVIVORS[1])

    code, text = _gather(tmp_path, LISTING)

    assert code == 0
    assert text == _record(SURVIVORS[0]) + _record(SURVIVORS[2])
    out = capsys.readouterr().out
    assert f"::warning::mutmut show failed for {SURVIVORS[1]}" in out
    assert "2 of 3 diffs" in out


def test_missing_results_give_an_empty_file(tmp_path: Path) -> None:
    assert _gather(tmp_path, None) == (0, "")


# Real mutmut, in a scratch project.
real_mutmut = pytest.mark.skipif(
    sys.platform != "linux",
    reason="runs the real mutmut, which the weekly workflow runs on Linux only",
)

PYPROJECT = textwrap.dedent(
    """\
    [project]
    name = "demo-app"
    version = "0.0.0"

    [tool.mutmut]
    source_paths = ["src/"]
    pytest_add_cli_args_test_selection = ["tests/"]
    pytest_add_cli_args = ["--assert=plain"]

    [tool.pytest.ini_options]
    addopts = ["--disable-plugin-autoload"]
    """
)

CORE = textwrap.dedent(
    """\
    def double(x: int) -> int:
        return x * 2


    class Calc:
        def add(self, x: int) -> int:
            return x + 1

        def unused(self, x: int) -> int:
            return x - 3
    """
)

# Weak on purpose, so that mutants survive.
TEST = textwrap.dedent(
    """\
    from demo_app.core import Calc, double


    def test_weak() -> None:
        double(2)
        Calc().add(2)
    """
)


def _run(root: Path, *args: str) -> str:
    """Run Python with *args* in *root*, keeping coverage data out of the developer's files."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COV_CORE_", "COVERAGE_"))
    }
    env["COVERAGE_FILE"] = str(root / ".coverage")
    done = subprocess.run(
        [sys.executable, *args],
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


@real_mutmut
def test_real_the_output_equals_what_mutmut_show_prints(tmp_path: Path) -> None:
    (tmp_path / "src" / "demo_app").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (tmp_path / "src" / "demo_app" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "demo_app" / "core.py").write_text(CORE, encoding="utf-8")
    (tmp_path / "tests" / "test_core.py").write_text(TEST, encoding="utf-8")
    _run(tmp_path, "-m", "mutmut", "run")
    listing = _run(tmp_path, "-m", "mutmut", "results", "--all", "true")
    (tmp_path / "results.txt").write_text(listing, encoding="utf-8")
    survivors = parse_survivors(listing)
    assert any(line.endswith(": survived") for line in listing.splitlines())
    assert any(line.endswith(": no tests") for line in listing.splitlines())
    assert any("xǁCalcǁ" in name for name in survivors)

    _run(tmp_path, str(SCRIPT), "results.txt", "diffs.txt")

    text = (tmp_path / "diffs.txt").read_text(encoding="utf-8")
    assert text == "".join(_run(tmp_path, "-m", "mutmut", "show", name) for name in survivors)
    assert list(parse_diffs(text)) == survivors
    assert all(parse_diffs(text).values())
