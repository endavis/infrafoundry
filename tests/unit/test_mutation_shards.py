"""Tests for tools/mutation_shards.py (#1786, #2164).

The script splits the package's mutants over the weekly run's matrix jobs, by
the times in mutmut's stats. The tests check, against synthetic costs, that
every mutant key falls into exactly one shard and that the shards are balanced,
and, against the real mutmut in a scratch project, that a shard can reuse the
``mutants/`` the split was made from.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import pytest
import yaml

import tools.mutation_shards as shards_tool
from tools.mutation_shards import (
    OVERHEAD_SECONDS,
    SPLIT_FILE,
    check_split,
    main,
    module_patterns,
    pack,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "mutation_shards.py"
SHARDS = 8


def _keys(module: str) -> list[str]:
    """Return a function key and a method key of *module*."""
    return [f"{module}.x_f__mutmut_1", f"{module}.xǁCǁm__mutmut_1"]


def _matching_shards(split: list[list[str]], mutant: str) -> list[int]:
    return [
        index
        for index, patterns in enumerate(split)
        if any(fnmatchcase(mutant, pattern) for pattern in patterns)
    ]


def _module_costs() -> dict[str, float]:
    """Skewed costs for a package with functions, subpackages and plain modules."""
    modules = ["pkg", "pkg.big", "pkg.sub", "pkg.sub.a", "pkg.sub.b", "pkg.subx"]
    modules += [f"pkg.other.m{n}" for n in range(60)]
    return {module: float(1 + (index * 37) % 101) for index, module in enumerate(modules)}


def _split(costs: dict[str, float], count: int) -> list[list[str]]:
    return [
        [pattern for module in modules for pattern in module_patterns(module, costs)]
        for modules in pack(costs, count)
    ]


def test_every_module_is_in_exactly_one_shard() -> None:
    costs = _module_costs()
    split = _split(costs, SHARDS)

    for module in costs:
        for mutant in _keys(module):
            assert len(_matching_shards(split, mutant)) == 1, mutant


def test_shards_are_deterministic_and_non_empty() -> None:
    costs = _module_costs()
    split = _split(costs, SHARDS)

    assert _split(dict(reversed(list(costs.items()))), SHARDS) == split
    assert all(split)


def test_shards_are_balanced() -> None:
    costs = _module_costs()
    loads = [sum(costs[module] for module in modules) for modules in pack(costs, SHARDS)]

    assert max(loads) <= 1.2 * (sum(loads) / SHARDS)


def test_modules_that_cost_nothing_leave_no_shard_empty() -> None:
    assert all(pack({"a": 0.0, "b": 0.0, "c": 0.0}, 3))


def test_pack_beats_a_split_by_mutant_count_on_skewed_costs() -> None:
    # Four modules of equal mutant count, two of them slow to test.
    costs = {"a": 100.0, "b": 100.0, "c": 1.0, "d": 1.0}
    by_count = [["a", "b"], ["c", "d"]]

    def slowest(bins: list[list[str]]) -> float:
        return max(sum(costs[module] for module in modules) for modules in bins)

    assert slowest(pack(costs, 2)) < slowest(by_count)


def test_split_package_init_gets_prefix_patterns() -> None:
    modules = ["pkg", "pkg.big", "pkg.small"]
    split = _split(dict.fromkeys(modules, 1.0), 2)
    flat = [p for patterns in split for p in patterns]

    assert "pkg.x_*" in flat
    assert "pkg.xǁ*" in flat
    assert "pkg.*" not in flat
    for module in modules:
        for mutant in _keys(module):
            assert len(_matching_shards(split, mutant)) == 1, mutant


def test_check_split_accepts_a_complete_and_disjoint_split() -> None:
    assert check_split(["a.x_f", "b.xǁCǁm"], [["a.*"], ["b.*"]]) == []


@pytest.mark.parametrize(
    ("split", "matches"),
    [
        pytest.param([["b.*"], ["c.*"]], 0, id="in-no-shard"),
        pytest.param([["a.*"], ["a.x_*"]], 2, id="in-two-shards"),
    ],
)
def test_check_split_names_a_function_not_in_exactly_one_shard(
    split: list[list[str]], matches: int
) -> None:
    assert check_split(["a.x_f"], split) == [f"a.x_f matches {matches} shards, not 1"]


def _fake_costs(monkeypatch: pytest.MonkeyPatch, costs: dict[str, float]) -> None:
    monkeypatch.setattr(shards_tool, "read_costs", lambda root: costs)


def _written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int = 2) -> Path:
    """Write the split of a package with a child module under *tmp_path*."""
    _fake_costs(monkeypatch, {key: 5.0 for module in ("pkg", "pkg.big") for key in _keys(module)})
    (tmp_path / "mutants").mkdir()
    assert main(["--shards", str(count), "--write", "--root", str(tmp_path)]) == 0
    return tmp_path


def test_main_prints_space_separated_patterns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _written(tmp_path, monkeypatch)
    expected = json.loads((root / SPLIT_FILE).read_text(encoding="utf-8"))[0]
    capsys.readouterr()

    assert main(["--shard", "0", "--shards", "2", "--root", str(root)]) == 0
    assert capsys.readouterr().out.split() == expected


def test_main_fails_for_an_index_out_of_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _written(tmp_path, monkeypatch)

    assert main(["--shard", "2", "--shards", "2", "--root", str(root)]) == 1
    assert main(["--shard", "-1", "--shards", "2", "--root", str(root)]) == 1


def test_main_fails_for_an_empty_shard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_costs(monkeypatch, {"pkg.only.x_f__mutmut_1": 5.0})
    (tmp_path / "mutants").mkdir()

    assert main(["--shards", "2", "--write", "--root", str(tmp_path)]) == 1
    assert "would hold no mutants" in capsys.readouterr().err
    assert not (tmp_path / SPLIT_FILE).exists()

    (tmp_path / SPLIT_FILE).write_text('[["pkg.only.*"], []]', encoding="utf-8")
    assert main(["--shard", "1", "--shards", "2", "--root", str(tmp_path)]) == 1
    assert "holds no mutants" in capsys.readouterr().err


def test_write_fails_without_mutants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_costs(monkeypatch, {})

    assert main(["--shards", "2", "--write", "--root", str(tmp_path)]) == 1


def test_write_fails_when_the_check_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A child module named like a function is also matched by its package's `pkg.x_*`.
    _fake_costs(monkeypatch, {"pkg.x_f__mutmut_1": 9.0, "pkg.x_child.x_g__mutmut_1": 5.0})
    (tmp_path / "mutants").mkdir()

    assert main(["--shards", "2", "--write", "--root", str(tmp_path)]) == 1
    assert "pkg.x_child.x_g matches 2 shards" in capsys.readouterr().err
    assert not (tmp_path / SPLIT_FILE).exists()


def test_write_warns_about_a_module_above_an_even_share(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_costs(monkeypatch, {"a.x_f__mutmut_1": 90.0, "b.x_f__mutmut_1": 10.0})
    (tmp_path / "mutants").mkdir()

    assert main(["--shards", "2", "--write", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "::warning::a costs" in out
    assert "::warning::b costs" not in out


def test_reading_fails_for_another_number_of_shards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _written(tmp_path, monkeypatch)

    assert main(["--shard", "0", "--shards", "3", "--root", str(root)]) == 1
    assert "2 shards, not 3" in capsys.readouterr().err


def test_reading_fails_without_a_split_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--shard", "0", "--shards", "2", "--root", str(tmp_path)]) == 1
    assert "cannot read the split" in capsys.readouterr().err


# Real mutmut, in a scratch project.
real_mutmut = pytest.mark.skipif(
    sys.platform != "linux",
    reason="runs the real mutmut and the workflow's bash, which run on Linux only",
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

SOURCES = {
    "src/demo_app/__init__.py": "def start(x: int) -> int:\n    return x + 1\n",
    "src/demo_app/core.py": (
        "class Calc:\n    def double(self, x: int) -> int:\n        return x * 2\n"
    ),
    "src/demo_app/unused.py": "def never(x: int) -> int:\n    return x - 3\n",
    "tests/test_core.py": (
        "from demo_app import start\nfrom demo_app.core import Calc\n\n\n"
        "def test_start() -> None:\n    assert start(1) == 2\n\n\n"
        "def test_double() -> None:\n    assert Calc().double(2) == 4\n"
    ),
}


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
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=120,
    )
    # `mutmut run` with a name that matches nothing stops with an error by design.
    assert done.returncode == 0 or "matches_no_mutant" in args, done.stdout
    return done.stdout


def _step_script(job: str, name: str) -> str:
    """Return the script of the step *name* of *job* in the mutation workflow."""
    path = ROOT / ".github" / "workflows" / "mutation.yml"
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    (script,) = [s["run"] for s in data["jobs"][job]["steps"] if s.get("name") == name]
    return str(script)


def _statuses(root: Path) -> dict[str, str]:
    listing = _run(root, "-m", "mutmut", "results", "--all", "true")
    pairs = (line.strip().rpartition(": ") for line in listing.splitlines() if ": " in line)
    return {name: status for name, _, status in pairs}


def _stats_time(root: Path) -> object:
    stats = json.loads((root / "mutants" / "mutmut-stats.json").read_text(encoding="utf-8"))
    return stats["stats_time"]


@real_mutmut
def test_real_the_shards_reuse_the_mutants_and_test_each_once(tmp_path: Path) -> None:
    """The mutants packed by ``prepare`` are neither regenerated nor rerun for stats."""
    prepared = tmp_path / "prepare"
    for name, text in {"pyproject.toml": PYPROJECT, **SOURCES}.items():
        target = prepared / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    generated = _run(prepared, "-m", "mutmut", "run", "matches_no_mutant")
    assert "Running stats" in generated
    stats_time = _stats_time(prepared)
    every_key = set(_statuses(prepared))
    assert every_key
    # A mutant no test reaches costs nothing; any other at least the overhead.
    costs = json.loads(
        _run(
            prepared,
            "-c",
            "import json, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
            "from tools.mutation_shards import read_costs; "
            "print(json.dumps(read_costs(Path.cwd())))",
            str(ROOT),
        )
    )
    assert set(costs) == every_key
    for key, cost in costs.items():
        if key.startswith("demo_app.unused."):
            assert cost == 0, key
        else:
            assert cost > OVERHEAD_SECONDS, key
    _run(prepared, str(SCRIPT), "--shards", "2", "--write", "--root", str(prepared))
    subprocess.run(
        ["bash", "-e", "-c", _step_script("prepare", "Pack the mutants")],
        cwd=prepared,
        check=True,
        timeout=60,
    )

    tested: list[set[str]] = []
    for shard in range(2):
        copy = tmp_path / f"shard{shard}"
        # A checkout: the project files only, all newer than the packed mutants.
        for name in ["pyproject.toml", *SOURCES]:
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(prepared / name, copy / name)
        (copy / "tmp").mkdir()
        shutil.copyfile(prepared / "tmp" / "mutants.tar.gz", copy / "tmp" / "mutants.tar.gz")
        subprocess.run(
            ["bash", "-e", "-c", _step_script("mutate", "Unpack the mutants")],
            cwd=copy,
            check=True,
            timeout=60,
        )
        patterns = _run(
            copy, str(SCRIPT), "--shard", str(shard), "--shards", "2", "--root", str(copy)
        ).split()

        output = _run(copy, "-m", "mutmut", "run", *patterns)

        assert "0 files mutated" in output, output
        assert "Running stats" not in output, output
        assert "rerunning stats" not in output, output
        assert _stats_time(copy) == stats_time
        statuses = _statuses(copy)
        tested.append({name for name, status in statuses.items() if status != "not checked"})

    assert tested[0].isdisjoint(tested[1])
    assert tested[0] | tested[1] == every_key
