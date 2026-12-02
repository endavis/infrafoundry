"""Tests for the stage-progress callback type."""

from __future__ import annotations

import pytest

from infrafoundry.core.stage_progress import StageProgress, ignore_progress

pytestmark = pytest.mark.unit


def test_ignore_progress_accepts_a_message() -> None:
    ignore_progress("device down")


def test_a_list_append_is_a_stage_progress() -> None:
    events: list[str] = []
    progress: StageProgress = events.append
    progress("device down")
    assert events == ["device down"]
