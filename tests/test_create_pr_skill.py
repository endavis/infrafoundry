"""The `create-pr` skill must keep its order and its limits (#1386).

PR creation was restated in `implement-issue` and `implement-issues`. The skill encodes it once:
refuse main, rebase only when behind, push, read the template, write the body by hand, open the
PR, delete the temp file. It never takes over the human merge gate.
"""

from __future__ import annotations

import re
from pathlib import Path

from tools.doit.skills import SHARED_SKILLS

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL = REPO_ROOT / ".agents" / "skills" / "create-pr" / "SKILL.md"
IMPLEMENT_ISSUE = REPO_ROOT / ".agents" / "skills" / "implement-issue" / "SKILL.md"
IMPLEMENT_ISSUES = REPO_ROOT / ".agents" / "skills" / "implement-issues" / "SKILL.md"
SLASH_COMMANDS = REPO_ROOT / "docs" / "development" / "ai" / "slash-commands.md"
AGENTS_MD = REPO_ROOT / "AGENTS.md"


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def _frontmatter() -> dict[str, str]:
    match = re.match(r"---\n(.*?)\n---\n", _text(), re.DOTALL)
    assert match, "SKILL.md has no frontmatter"
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def _never_section() -> str:
    match = re.search(r"^## Never\n(.*?)(?=^## )", _text(), re.DOTALL | re.MULTILINE)
    assert match, "SKILL.md has no '## Never' section"
    return match.group(1)


def test_frontmatter_name_and_description() -> None:
    fields = _frontmatter()
    assert fields["name"] == "create-pr"
    assert "ready-to-merge" in fields["description"]


def test_registered_as_a_shared_skill() -> None:
    assert "create-pr" in SHARED_SKILLS


def test_commands_come_in_order() -> None:
    text = _text()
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


def test_body_carries_issue_reference_and_banner_warning() -> None:
    text = _text()
    assert "Addresses #<n>" in text
    assert "banner" in text
    assert "never redirect" in text


def test_main_is_refused() -> None:
    assert "Stop if the branch is `main`" in _text()


def test_never_section_holds_the_gates() -> None:
    never = _never_section()
    assert "ready-to-merge" in never
    assert "--admin" in never
    assert "--no-verify" in never
    assert "--force-with-lease" in never


def test_force_flag_appears_only_with_lease_outside_never() -> None:
    text = _text().replace(_never_section(), "")
    assert not re.search(r"--force(?!-with-lease)", text)
    assert "--admin" not in text


def test_implement_skills_delegate_to_create_pr() -> None:
    for path in (IMPLEMENT_ISSUE, IMPLEMENT_ISSUES):
        text = path.read_text(encoding="utf-8")
        assert "../create-pr/SKILL.md" in text, path.name
        assert "pull_request_template" not in text, path.name


def test_slash_commands_and_agents_md_point_at_the_skill() -> None:
    slash = SLASH_COMMANDS.read_text(encoding="utf-8")
    assert "### `/create-pr`" in slash
    # The count itself is checked against SHARED_SKILLS in test_merge_pr_skill.py.
    shared_list = next(line for line in slash.splitlines() if "workflow skills —" in line)
    assert "`create-pr`" in shared_list
    assert "create-pr" in AGENTS_MD.read_text(encoding="utf-8")
