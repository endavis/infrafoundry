#!/usr/bin/env python3
"""List the test files of one part of the split CI coverage run (#2165).

The ``coverage-part`` jobs of ``.github/workflows/ci.yml`` each run one part of the suite
under coverage, and the ``coverage`` job combines their data. This prints the part's test
files, one POSIX path per line, which pytest reads as ``@<file>``.

Whole files are assigned, so module and class fixtures stay together. The files are taken
largest first (ties by path), each going to the part with the fewest bytes so far. Every job
of a run checks out the same commit, so each computes the same split. The benchmarks are
left out, as in every other CI test run.

Exits 0 and prints the files. Exits 1 for a part out of range, when no test file is found,
or when the part would hold none: an empty ``@file`` would make pytest run everything.

Usage:
    python tools/coverage_parts.py --part 1 --parts 3
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def discover(root: Path) -> dict[str, int]:
    """Return the test files under ``root`` with their sizes.

    Args:
        root: The repository root.

    Returns:
        ``{POSIX path relative to root: size in bytes}`` for ``tests/**/test_*.py``,
        without ``tests/benchmarks/``.
    """
    tests = root / "tests"
    benchmarks = tests / "benchmarks"
    return {
        path.relative_to(root).as_posix(): path.stat().st_size
        for path in tests.rglob("test_*.py")
        if path.is_file() and not path.is_relative_to(benchmarks)
    }


def split(files: dict[str, int], parts: int) -> list[list[str]]:
    """Split ``files`` into ``parts`` groups of similar total size.

    Args:
        files: ``{path: size}``.
        parts: The number of groups, at least 1.

    Returns:
        The groups, each sorted by path. A group is empty when there are fewer files
        than groups.
    """
    groups: list[list[str]] = [[] for _ in range(parts)]
    sizes = [0] * parts
    for path, size in sorted(files.items(), key=lambda item: (-item[1], item[0])):
        smallest = sizes.index(min(sizes))
        groups[smallest].append(path)
        sizes[smallest] += size
    return [sorted(group) for group in groups]


def main(argv: list[str] | None = None) -> int:
    """Print the test files of one part.

    Args:
        argv: Command-line arguments; defaults to ``sys.argv``.

    Returns:
        0 when the part has files, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--part", type=int, required=True, help="1-based part number")
    parser.add_argument("--parts", type=int, required=True, help="number of parts")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    if not 1 <= args.part <= args.parts:
        print(f"part {args.part} is out of range for {args.parts} parts", file=sys.stderr)
        return 1
    files = discover(args.root)
    if not files:
        print(f"no test files under {args.root / 'tests'}", file=sys.stderr)
        return 1
    group = split(files, args.parts)[args.part - 1]
    if not group:
        print(f"part {args.part} of {args.parts} holds no test files", file=sys.stderr)
        return 1
    print("\n".join(group))
    return 0


if __name__ == "__main__":
    sys.exit(main())
