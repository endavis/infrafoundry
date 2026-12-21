"""Tests for the breaking-change detection workflow's footer check (issue #1404).

The workflow decides whether a breaking change is documented by looking for a
``BREAKING CHANGE:`` footer in the PR's commit messages, the same place commitizen
reads it. These tests extract the footer regex from the workflow script and check it
in Python, and assert the script's shape.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "breaking-change-detection.yml"
PR_TEMPLATE_PATH = ROOT / ".github" / "pull_request_template.md"
STEP_NAME = "Report breaking changes"
REGEX_LINE = re.compile(r"const BREAKING_CHANGE_FOOTER = /(.+)/([a-z]*);")


def _load_script() -> str:
    """Return the ``with.script`` of the report step."""
    data: dict[Any, Any] = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = data["jobs"]["detect-breaking-changes"]["steps"]
    for step in steps:
        if step.get("name") == STEP_NAME:
            script: str = step["with"]["script"]
            return script
    msg = f"step {STEP_NAME!r} not found"
    raise AssertionError(msg)


def _footer_regex() -> re.Pattern[str]:
    """Extract the footer regex from the script and compile it."""
    match = REGEX_LINE.search(_load_script())
    assert match is not None, "BREAKING_CHANGE_FOOTER regex not found on one line"
    assert match.group(2) == "m"
    return re.compile(match.group(1), re.MULTILINE)


def test_unmodified_pr_template_does_not_match() -> None:
    text = PR_TEMPLATE_PATH.read_text(encoding="utf-8")
    assert _footer_regex().search(text) is None


def test_ticked_breaking_change_box_does_not_match() -> None:
    text = PR_TEMPLATE_PATH.read_text(encoding="utf-8")
    ticked = text.replace("- [ ] Breaking change", "- [x] Breaking change")
    assert ticked != text
    assert _footer_regex().search(ticked) is None


@pytest.mark.parametrize(
    "message",
    [
        "feat: x\n\nBREAKING CHANGE: y",
        "* feat: x\n\nBREAKING CHANGE: y",
        "feat: x\n\nBREAKING CHANGE: y\nmore detail",
    ],
)
def test_footer_matches(message: str) -> None:
    assert _footer_regex().search(message) is not None


@pytest.mark.parametrize(
    "message",
    [
        "feat: x\n\nThis is a breaking change for users.",
        "feat: x\n\nbreaking change: x",
        "feat: x\n\nsee BREAKING CHANGE: x",
        "feat: x\n\nBREAKING-CHANGE: x",
        "feat: x\n\nBREAKING CHANGE:",
        "feat!: x",
    ],
)
def test_non_footers_do_not_match(message: str) -> None:
    assert _footer_regex().search(message) is None


def test_script_reads_commit_messages() -> None:
    script = _load_script()
    assert "github.paginate(github.rest.pulls.listCommits" in script
    assert "c.commit.message" in script


def test_script_does_not_read_pr_body() -> None:
    script = _load_script()
    assert "pr.body" not in script
    assert not re.search(r"\bbody\s*=", script.replace("body: report", ""))
    assert "/breaking change/i" not in script


def test_failure_still_guarded_by_missing_doc() -> None:
    script = _load_script()
    guard = script.rindex("if (!hasBreakingChangeDoc)")
    assert "core.setFailed" in script[guard:]
