"""The stage-progress callback the firmware upgraders report through.

An upgrader calls it once per stage boundary with a plain message, never a timestamp and
never a ``click`` call; the CLI supplies a callback that stamps and prints each line.
"""

from __future__ import annotations

from collections.abc import Callable

StageProgress = Callable[[str], None]
"""Receives one message per stage boundary reached."""


def ignore_progress(message: str) -> None:
    """Discard a stage message; the default when no one is watching."""


__all__ = ["StageProgress", "ignore_progress"]
