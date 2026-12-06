#!/usr/bin/env python3
"""Split the package's mutants into shards for the weekly mutation run (#1786).

One ``mutmut run`` over the whole package outgrew a single job's time limit.
``.github/workflows/mutation.yml`` runs a matrix of jobs instead, and each job
asks this script which mutants are its own. The answer is a list of fnmatch
patterns for ``mutmut run``, matched against mutant keys such as
``infrafoundry.core.state.x_foo__mutmut_1`` (a class method is
``infrafoundry.core.state.xǁClassǁmeth__mutmut_1``; a package ``__init__``
function loses the ``__init__`` part: ``infrafoundry.core.x_foo__mutmut_1``).

Modules are grouped by directory. A subtree that fits the per-shard budget
becomes one ``pkg.*`` pattern; a bigger one is split into its ``__init__``
(``pkg.x_*`` and ``pkg.xǁ*``, since ``pkg.*`` would also match the children),
its modules and its subdirectories. The units are then packed into the shards
largest first. The weight of a module is its line count; modules without a
``def`` and the ones in ``[tool.mutmut].do_not_mutate`` hold no mutants.

Exits 0 and prints the shard's patterns separated by spaces. Exits 1 when the
shard index is out of range or the shard would hold no pattern, since mutmut
asserts that its patterns match at least one mutant.

Usage:
    python tools/mutation_shards.py --shard 0 --shards 8
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEF_RE = re.compile(r"^\s*(async\s+)?def\s", re.MULTILINE)


@dataclass(frozen=True)
class Unit:
    """Patterns that are scheduled together, and what they cost to run."""

    patterns: tuple[str, ...]
    weight: int


def load_excluded(pyproject: Path) -> set[Path]:
    """Return the files ``[tool.mutmut].do_not_mutate`` names.

    Args:
        pyproject: Path to the project's ``pyproject.toml``.

    Returns:
        Absolute paths of the excluded files; globs are expanded.
    """
    with pyproject.open("rb") as handle:
        data = tomllib.load(handle)
    entries: list[str] = data.get("tool", {}).get("mutmut", {}).get("do_not_mutate", [])
    root = pyproject.parent
    excluded: set[Path] = set()
    for entry in entries:
        excluded.update(path.resolve() for path in root.glob(entry))
    return excluded


def module_key(path: Path, src_root: Path) -> str:
    """Return the dotted key mutmut gives the mutants of *path*.

    Args:
        path: A ``.py`` file under *src_root*.
        src_root: The directory that holds the top-level package.

    Returns:
        The dotted module name, with a trailing ``__init__`` collapsed.
    """
    parts = list(path.relative_to(src_root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def mutatable_modules(src_root: Path, excluded: set[Path]) -> dict[Path, int]:
    """Return the modules that hold at least one function, with their line counts.

    Args:
        src_root: The directory that holds the top-level package.
        excluded: Files mutmut must not mutate.

    Returns:
        Map of file path to line count.
    """
    modules: dict[Path, int] = {}
    for path in sorted(src_root.rglob("*.py")):
        if path.resolve() in excluded:
            continue
        text = path.read_text(encoding="utf-8")
        if DEF_RE.search(text):
            modules[path] = max(1, len(text.splitlines()))
    return modules


def build_units(pkg_dir: Path, budget: int, modules: dict[Path, int], src_root: Path) -> list[Unit]:
    """Cut the subtree at *pkg_dir* into units no heavier than *budget* where possible.

    Args:
        pkg_dir: A directory under *src_root*.
        budget: The weight a subtree may have to stay one pattern.
        modules: The result of :func:`mutatable_modules`.
        src_root: The directory that holds the top-level package.

    Returns:
        The units; a single module heavier than *budget* stays whole.
    """
    inside = {path: weight for path, weight in modules.items() if pkg_dir in path.parents}
    total = sum(inside.values())
    if total == 0:
        return []
    key = ".".join(pkg_dir.relative_to(src_root).parts)
    if total <= budget:
        return [Unit((f"{key}.*",), total)]
    units: list[Unit] = []
    subdirs: set[Path] = set()
    for path, weight in sorted(inside.items()):
        if path.parent != pkg_dir:
            subdirs.add(pkg_dir / path.relative_to(pkg_dir).parts[0])
        elif path.name == "__init__.py":
            units.append(Unit((f"{key}.x_*", f"{key}.xǁ*"), weight))
        else:
            units.append(Unit((f"{module_key(path, src_root)}.*",), weight))
    for subdir in sorted(subdirs):
        units.extend(build_units(subdir, budget, modules, src_root))
    return units


def pack(units: list[Unit], shards: int) -> list[list[Unit]]:
    """Pack *units* into *shards* bins, heaviest first into the lightest bin.

    Args:
        units: The units to place.
        shards: Number of bins.

    Returns:
        The bins; the result depends only on the units.
    """
    bins: list[list[Unit]] = [[] for _ in range(shards)]
    loads = [0] * shards
    for unit in sorted(units, key=lambda u: (-u.weight, u.patterns[0])):
        target = loads.index(min(loads))
        bins[target].append(unit)
        loads[target] += unit.weight
    return bins


def shard_patterns(root: Path, shards: int) -> list[list[str]]:
    """Return the mutmut patterns of every shard.

    Args:
        root: The repository root, holding ``pyproject.toml`` and ``src/``.
        shards: Number of shards.

    Returns:
        One sorted pattern list per shard.
    """
    src_root = root / "src"
    modules = mutatable_modules(src_root, load_excluded(root / "pyproject.toml"))
    budget = max(1, sum(modules.values()) // shards)
    units: list[Unit] = []
    for pkg_dir in sorted(p for p in src_root.iterdir() if p.is_dir()):
        units.extend(build_units(pkg_dir, budget, modules, src_root))
    return [sorted(p for unit in shard for p in unit.patterns) for shard in pack(units, shards)]


def main(argv: list[str] | None = None) -> int:
    """Print the patterns of one shard.

    Args:
        argv: Command-line arguments; defaults to ``sys.argv``.

    Returns:
        0 when the shard has patterns, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--shard", type=int, required=True, help="0-based shard index")
    parser.add_argument("--shards", type=int, required=True, help="number of shards")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    if args.shards < 1 or not 0 <= args.shard < args.shards:
        print(f"shard {args.shard} is out of range for {args.shards} shards", file=sys.stderr)
        return 1
    patterns = shard_patterns(args.root, args.shards)[args.shard]
    if not patterns:
        print(f"shard {args.shard} of {args.shards} holds no mutants", file=sys.stderr)
        return 1
    print(" ".join(patterns))
    return 0


if __name__ == "__main__":
    sys.exit(main())
