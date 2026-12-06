"""Tests for tools/mutation_shards.py (#1786).

The script splits the package's mutants over the weekly run's matrix jobs. The
tests check, against the real ``src/`` and against small synthetic trees, that
every mutant key falls into exactly one shard and that the shards are balanced.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from tools.mutation_shards import (
    load_excluded,
    main,
    module_key,
    mutatable_modules,
    shard_patterns,
)

ROOT = Path(__file__).resolve().parents[2]
SHARDS = 8


def _keys(key: str) -> list[str]:
    """Return a function key and a method key of the module whose key is *key*."""
    prefix = f"{key}." if key else ""
    return [f"{prefix}x_f__mutmut_1", f"{prefix}xǁCǁm__mutmut_1"]


def _matching_shards(shards: list[list[str]], mutant: str) -> list[int]:
    return [
        index
        for index, patterns in enumerate(shards)
        if any(fnmatchcase(mutant, pattern) for pattern in patterns)
    ]


@pytest.fixture(scope="module")
def real_shards() -> list[list[str]]:
    return shard_patterns(ROOT, SHARDS)


def test_every_real_module_is_in_exactly_one_shard(real_shards: list[list[str]]) -> None:
    src_root = ROOT / "src"
    modules = mutatable_modules(src_root, load_excluded(ROOT / "pyproject.toml"))

    assert modules
    for path in modules:
        for mutant in _keys(module_key(path, src_root)):
            assert len(_matching_shards(real_shards, mutant)) == 1, mutant


def test_excluded_modules_are_in_no_shard(real_shards: list[list[str]]) -> None:
    for mutant in _keys("infrafoundry.core.protocols"):
        assert _matching_shards(real_shards, mutant) == []


def test_shards_are_deterministic_and_non_empty(real_shards: list[list[str]]) -> None:
    assert shard_patterns(ROOT, SHARDS) == real_shards
    assert all(real_shards)


def test_real_shards_are_balanced() -> None:
    src_root = ROOT / "src"
    modules = mutatable_modules(src_root, load_excluded(ROOT / "pyproject.toml"))
    shards = shard_patterns(ROOT, SHARDS)
    weights = [0] * SHARDS
    for path, weight in modules.items():
        mutant = _keys(module_key(path, src_root))[0]
        weights[_matching_shards(shards, mutant)[0]] += weight

    assert max(weights) <= 1.5 * (sum(weights) / SHARDS)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _tree(tmp_path: Path) -> Path:
    """Build a repository with a split package, a plain module and a def-less module."""
    body = "def f() -> None:\n    pass\n" * 20
    _write(tmp_path / "pyproject.toml", "[tool.mutmut]\ndo_not_mutate = []\n")
    _write(tmp_path / "src" / "pkg" / "__init__.py", body)
    _write(tmp_path / "src" / "pkg" / "big.py", body * 5)
    _write(tmp_path / "src" / "pkg" / "small.py", body)
    _write(tmp_path / "src" / "pkg" / "consts.py", "X = 1\n" * 50)
    return tmp_path


def test_split_package_init_gets_prefix_patterns(tmp_path: Path) -> None:
    shards = shard_patterns(_tree(tmp_path), 2)
    flat = [p for patterns in shards for p in patterns]

    assert "pkg.x_*" in flat
    assert "pkg.xǁ*" in flat
    assert "pkg.*" not in flat
    assert not any("consts" in p for p in flat)
    for mutant in [*_keys("pkg"), *_keys("pkg.big"), *_keys("pkg.small")]:
        assert len(_matching_shards(shards, mutant)) == 1, mutant


def test_main_prints_space_separated_patterns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _tree(tmp_path)
    expected = shard_patterns(root, 2)[0]

    assert main(["--shard", "0", "--shards", "2", "--root", str(root)]) == 0
    assert capsys.readouterr().out.split() == expected


def test_main_fails_for_an_index_out_of_range(tmp_path: Path) -> None:
    root = _tree(tmp_path)

    assert main(["--shard", "2", "--shards", "2", "--root", str(root)]) == 1
    assert main(["--shard", "-1", "--shards", "2", "--root", str(root)]) == 1


def test_main_fails_for_an_empty_shard(tmp_path: Path) -> None:
    _write(tmp_path / "pyproject.toml", "[tool.mutmut]\n")
    _write(tmp_path / "src" / "pkg" / "only.py", "def f() -> None:\n    pass\n")

    assert main(["--shard", "1", "--shards", "2", "--root", str(tmp_path)]) == 1
