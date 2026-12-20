"""The `create-pr` skill keeps its order, and the other skills use it (#1386).

PR creation was restated in `implement-issue` and `implement-issues`; the skill holds it once.
`test_skill_structure.py` checks its commands against the command hook.
"""

from __future__ import annotations

import pytest
from skill_doc import REPO_ROOT, section, skill_text


def test_commands_come_in_order() -> None:
    text = skill_text("create-pr")
    needles = (
        "git branch --show-current",
        "git merge-base --is-ancestor origin/main HEAD",
        "git push -u origin",
        "doit pr_create --print-template",
        "doit pr_create --title",
        "rm tmp/agents/",
    )
    positions = [text.index(n) for n in needles]
    assert positions == sorted(positions)


def test_body_carries_the_issue_reference() -> None:
    """`doit pr_merge` and the PR check both find the issue by this form."""
    assert "Addresses #<n>" in skill_text("create-pr")


def test_never_section_names_the_guarded_actions() -> None:
    """The flags and the label themselves, whatever the sentence around them says."""
    never = section(skill_text("create-pr"), "## Never")
    for token in ("ready-to-merge", "--admin", "--no-verify", "--force"):
        assert token in never, token


@pytest.mark.parametrize("name", ["implement-issue", "implement-issues"])
def test_implement_skills_delegate_to_create_pr(name: str) -> None:
    text = skill_text(name)
    assert "../create-pr/SKILL.md" in text
    assert "pull_request_template" not in text


def test_agents_md_points_at_the_skill() -> None:
    assert "slash-commands.md#create-pr" in (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
