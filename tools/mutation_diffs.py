#!/usr/bin/env python3
"""Write the diffs of all surviving mutants in one process (#2164).

``tools/mutation_issue.py`` matches each survivor's diff against the accepted
ones (#2003). ``uv run mutmut show`` once per survivor took longer than the
mutation run's own setup many times over: each call starts Python, imports
mutmut and searches the mutant files again. This script loads them once.

The output is what those calls would print, one record per mutant with status
``survived`` or ``no tests``, in the order of the listing: ``# name: status``
and the diff. A mutant whose diff fails gets a ``::warning::`` and no record, so
it is never accepted. A missing results file gives an empty output.

Run it from the project directory, which holds ``mutants/``.

Usage:
    python tools/mutation_diffs.py tmp/mutmut-results.txt tmp/mutmut-diffs.txt
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO

SURVIVOR_RE = re.compile(r"^\s*(.*): (?:survived|no tests)$")

# Takes a mutant name; returns the record ``mutmut show`` prints for it.
Show = Callable[[str], str]


def parse_survivors(listing: str) -> list[str]:
    """Return the names of the mutants not killed in a ``mutmut results`` listing.

    Args:
        listing: ``name: status`` lines.

    Returns:
        The names with status ``survived`` or ``no tests``, in listing order.
    """
    matches = (SURVIVOR_RE.match(line) for line in listing.splitlines())
    return [match.group(1) for match in matches if match]


def load_show() -> Show:
    """Load every mutant file of the project in the working directory once.

    Returns:
        A function that gives the record of a mutant, and raises for a name that
        is in no file.
    """
    # Imported here, once and outside the per-mutant error handling: a renamed
    # mutmut function fails the run instead of giving a warning per mutant.
    from mutmut.mutation.data import SourceFileMutationData
    from mutmut.mutation.diff_apply import get_diff_for_mutant
    from mutmut.stats import status_by_exit_code
    from mutmut.utils.file_utils import walk_mutatable_files

    data_by_name: dict[str, SourceFileMutationData] = {}
    for path in walk_mutatable_files():
        data = SourceFileMutationData(path=path)
        data.load()
        data_by_name.update(dict.fromkeys(data.exit_code_by_key, data))

    def show(name: str) -> str:
        data = data_by_name[name]
        status = status_by_exit_code[data.exit_code_by_key[name]]
        return f"# {name}: {status}\n{get_diff_for_mutant(name, path=data.path)}\n"

    return show


def write_diffs(names: Sequence[str], show: Show, output: TextIO) -> int:
    """Write the record of each mutant in *names* to *output*.

    Args:
        names: Mutant names.
        show: The result of :func:`load_show`.
        output: Where to write the records.

    Returns:
        The number of records written.
    """
    written = 0
    for name in names:
        try:
            record = show(name)
        except Exception as error:
            print(f"::warning::mutmut show failed for {name}")
            print(f"{type(error).__name__}: {error}", file=sys.stderr)
            continue
        output.write(record)
        written += 1
    return written


def main(argv: Sequence[str] | None = None) -> int:
    """Write the diffs of the survivors in a results file.

    Args:
        argv: Command-line arguments; defaults to ``sys.argv``.

    Returns:
        0; a mutant without a diff is a warning, not a failure.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("results", type=Path, help="the `mutmut results` listing")
    parser.add_argument("output", type=Path, help="the file to write the diffs to")
    args = parser.parse_args(argv)
    results: Path = args.results
    target: Path = args.output
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as output:
        if not results.is_file():
            return 0
        names = parse_survivors(results.read_text(encoding="utf-8"))
        written = write_diffs(names, load_show(), output)
    print(f"{written} of {len(names)} diffs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
