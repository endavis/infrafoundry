#!/usr/bin/env python3
"""Split the package's mutants into shards for the weekly mutation run (#1786, #2164).

One ``mutmut run`` over the whole package outgrew a single job's time limit.
``.github/workflows/mutation.yml`` runs a matrix of jobs instead. Its ``prepare``
job generates the mutants and runs mutmut's stats once, then this script writes
the split into ``mutants/`` (``--write``). Every shard gets that directory and
asks the script which mutants are its own (``--shard``), so all of them read the
same split.

The answer is a list of patterns for ``mutmut run``, matched against mutant keys
such as ``infrafoundry.core.state.x_foo__mutmut_1`` (a class method is
``infrafoundry.core.state.xǁClassǁmeth__mutmut_1``; a package ``__init__``
function loses the ``__init__`` part: ``infrafoundry.core.x_foo__mutmut_1``).
mutmut matches them with ``fnmatch`` and the workflow with bash ``[[ == ]]``;
the only wildcard used is ``*``, which both let span dots.

A module stays whole in one shard. A module with no package below it is ``M.*``.
A package with mutants in modules below it is ``M.x_*`` and ``M.xǁ*``, since
``M.*`` would also match those. Modules are packed heaviest first into the
lightest shard. The weight of a mutant is what mutmut's own stats say it costs:
``OVERHEAD_SECONDS`` plus the durations of the tests that reach its function, or
nothing when no test does.

``--write`` exits 1 when there is no mutant, a shard would be empty (mutmut
asserts that its patterns match at least one mutant) or a function would not
match exactly one shard. ``--shard`` exits 1 when the split file is missing, was
made for another number of shards, the index is out of range or the shard is
empty.

Usage:
    python tools/mutation_shards.py --shards 10 --write
    python tools/mutation_shards.py --shard 0 --shards 10
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from collections.abc import Collection, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path

# Seconds a tested mutant costs besides its tests. Fitted on the shard times of
# two weekly runs: about 2 seconds with test times measured locally, times about
# 1.5 for the slower CI runner (#2164).
OVERHEAD_SECONDS = 3.0
SPLIT_FILE = Path("mutants") / "mutation-split.json"


class SplitError(Exception):
    """The split cannot be made or read."""


def read_costs(root: Path) -> dict[str, float]:
    """Return the estimated seconds of every mutant in ``mutants/``.

    Args:
        root: The project directory, holding ``pyproject.toml`` and ``mutants/``.

    Returns:
        Map of mutant key to cost; 0 for a mutant no test reaches.

    Raises:
        SplitError: mutmut's stats are missing or unreadable.
    """
    # Lazy: a shard reads only the split file.
    from mutmut.mutation.data import SourceFileMutationData
    from mutmut.state import state
    from mutmut.stats import load_stats
    from mutmut.utils.file_utils import walk_mutatable_files
    from mutmut.utils.format_utils import mangled_name_from_mutant_name

    # mutmut reads its config and mutants/ relative to the working directory.
    with contextlib.chdir(root):
        if not load_stats():
            raise SplitError(f"{root / 'mutants'} holds no readable mutmut stats")
        costs: dict[str, float] = {}
        for path in walk_mutatable_files():
            data = SourceFileMutationData(path=path)
            data.load()
            for key in data.exit_code_by_key:
                tests = state().tests_by_mangled_function_name.get(
                    mangled_name_from_mutant_name(key), set()
                )
                seconds = sum(state().duration_by_test.get(test, 0.0) for test in tests)
                costs[key] = OVERHEAD_SECONDS + seconds if tests else 0.0
    return costs


def module_patterns(module: str, modules: Collection[str]) -> list[str]:
    """Return the patterns that match the mutants of *module* and of no other module.

    Args:
        module: A dotted module name, without a trailing ``__init__``.
        modules: Every module that has mutants.

    Returns:
        One pattern for a plain module, two for a package with mutants below it.
    """
    if any(other.startswith(f"{module}.") for other in modules):
        return [f"{module}.x_*", f"{module}.xǁ*"]
    return [f"{module}.*"]


def pack(costs: Mapping[str, float], shards: int) -> list[list[str]]:
    """Pack modules into *shards* bins, heaviest first into the lightest bin.

    Among equally light bins the one with the fewest modules is taken, so modules
    that cost nothing do not all land in one bin.

    Args:
        costs: Map of module name to cost.
        shards: Number of bins.

    Returns:
        The module names of each bin; the result depends only on the costs.
    """
    bins: list[list[str]] = [[] for _ in range(shards)]
    loads = [0.0] * shards
    for module, cost in sorted(costs.items(), key=lambda item: (-item[1], item[0])):
        target = min(range(shards), key=lambda i: (loads[i], len(bins[i]), i))
        bins[target].append(module)
        loads[target] += cost
    return bins


def check_split(functions: Collection[str], split: Sequence[Sequence[str]]) -> list[str]:
    """Return a message for each function that does not match exactly one shard.

    Args:
        functions: Mutant keys without their ``__mutmut_N`` suffix.
        split: The patterns of each shard.

    Returns:
        The problems, empty when the split is complete and disjoint.
    """
    problems: list[str] = []
    for function in sorted(functions):
        matches = sum(
            any(fnmatchcase(function, pattern) for pattern in patterns) for patterns in split
        )
        if matches != 1:
            problems.append(f"{function} matches {matches} shards, not 1")
    return problems


def write_split(root: Path, shards: int) -> None:
    """Split the mutants in ``mutants/`` and write the split file.

    Args:
        root: The project directory.
        shards: Number of shards.

    Raises:
        SplitError: There is no mutant, a shard is empty or the check fails.
    """
    costs = read_costs(root)
    if not costs:
        raise SplitError("mutants/ lists no mutant")
    module_costs: dict[str, float] = {}
    for key, cost in costs.items():
        # Neither a function name nor a class name holds a dot.
        module = key.partition("__mutmut_")[0].rpartition(".")[0]
        module_costs[module] = module_costs.get(module, 0.0) + cost
    bins = pack(module_costs, shards)
    split = [
        sorted(pattern for module in modules for pattern in module_patterns(module, module_costs))
        for modules in bins
    ]
    for index, patterns in enumerate(split):
        if not patterns:
            raise SplitError(f"shard {index} of {shards} would hold no mutants")
    problems = check_split({key.partition("__mutmut_")[0] for key in costs}, split)
    if problems:
        raise SplitError("\n".join(problems))
    (root / SPLIT_FILE).write_text(json.dumps(split, indent=2), encoding="utf-8")

    for index, patterns in enumerate(split):
        own = [
            cost
            for key, cost in costs.items()
            if any(fnmatchcase(key, pattern) for pattern in patterns)
        ]
        tested = sum(1 for cost in own if cost)
        print(
            f"Shard {index}: {len(own)} mutants, {tested} tested, {sum(own):.0f} estimated seconds"
        )
    print(f"{len(costs)} mutants in {shards} shards")
    heaviest = max(module_costs, key=lambda module: (module_costs[module], module))
    print(f"Heaviest module: {heaviest}, {module_costs[heaviest]:.0f} estimated seconds")
    share = sum(module_costs.values()) / shards
    for module, cost in sorted(module_costs.items()):
        if cost > share:
            print(
                f"::warning::{module} costs {cost:.0f} estimated seconds, "
                f"more than an even share of {share:.0f}"
            )


def read_split(root: Path, shards: int) -> list[list[str]]:
    """Return the patterns of every shard from the split file.

    Args:
        root: The project directory.
        shards: The number of shards the file must have been made for.

    Returns:
        One pattern list per shard.

    Raises:
        SplitError: The file is missing or was made for another number of shards.
    """
    try:
        split: list[list[str]] = json.loads((root / SPLIT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SplitError(f"cannot read the split: {error}") from error
    if len(split) != shards:
        raise SplitError(f"the split has {len(split)} shards, not {shards}")
    return split


def main(argv: list[str] | None = None) -> int:
    """Write the split, or print the patterns of one shard.

    Args:
        argv: Command-line arguments; defaults to ``sys.argv``.

    Returns:
        0 on success, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="split mutants/ and write the split")
    mode.add_argument("--shard", type=int, help="0-based shard index to print")
    parser.add_argument("--shards", type=int, required=True, help="number of shards")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    shards: int = args.shards
    shard: int | None = args.shard
    root: Path = args.root.resolve()
    if shards < 1 or (shard is not None and not 0 <= shard < shards):
        print(f"shard {shard} is out of range for {shards} shards", file=sys.stderr)
        return 1
    try:
        if shard is None:
            write_split(root, shards)
            return 0
        patterns = read_split(root, shards)[shard]
        if not patterns:
            raise SplitError(f"shard {shard} of {shards} holds no mutants")
    except SplitError as error:
        print(error, file=sys.stderr)
        return 1
    print(" ".join(patterns))
    return 0


if __name__ == "__main__":
    sys.exit(main())
