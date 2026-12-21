"""The parts of the `implement-issues` skill that make parallel runs work (#1097, ADR-9028).

The order of its commands, the prompt that each per-issue agent gets and the marker that stops
one issue. What the sentences say is not checked (#1486).
"""

from __future__ import annotations

import re

from agent_roster import agent_is_present
from skill_doc import REPO_ROOT, code_spans, frontmatter, section, shell_lines, skill_text

NAME = "implement-issues"


def _prompt() -> str:
    """Return the text that each per-issue agent gets: the quoted block in Step 3."""
    step3 = section(skill_text(NAME), "### Step 3:")
    return "\n".join(line[2:] for line in step3.splitlines() if line.startswith("> "))


def test_description_triggers_on_implement_issues() -> None:
    assert "implement issues" in str(frontmatter(skill_text(NAME))["description"])


def test_preflight_comes_before_worktree_creation() -> None:
    commands = shell_lines(skill_text(NAME))
    create = next(i for i, c in enumerate(commands) if "doit worktree_create" in c)
    assert any(c.startswith("gh issue view") for c in commands[:create])


def test_no_command_switches_or_moves_the_checkout() -> None:
    text = skill_text(NAME)
    for command in shell_lines(text) + code_spans(text):
        assert not re.match(r"git (checkout|switch|pull)\b", command), command
    assert "--active" not in text


def test_per_issue_prompt_works_in_its_worktree() -> None:
    prompt = _prompt()
    assert "<WORKTREE>/.claude/skills/implement-issue/SKILL.md" in prompt
    assert 'cd "<WORKTREE>" &&' in prompt
    for agent in ("implement-planner", "implement-worker"):
        assert agent in prompt


def test_per_issue_prompt_stops_after_the_push() -> None:
    """Only the orchestrator opens a PR (#1139).

    Nothing enforces this, so the prompt must name both: the push it ends with and the
    command it leaves out.
    """
    spans = code_spans(_prompt())
    assert "git push -u origin <branch>" in spans
    assert "doit pr_create" in spans


def test_ask_first_marker_is_the_same_on_both_sides() -> None:
    """The agent starts its last message with the marker; the orchestrator looks for it."""
    assert "ASK-FIRST:" in _prompt()
    assert "ASK-FIRST:" in section(skill_text(NAME), "### Step 4:")


def test_phase_2_commands_come_in_order() -> None:
    step4 = section(skill_text(NAME), "### Step 4:")
    spans = code_spans(step4)
    order = [
        "git fetch origin main",
        "git merge-base --is-ancestor origin/main HEAD",
        "git rebase origin/main",
        "git push --force-with-lease origin <branch>",
        "uv run doit pr_create",
    ]
    positions = [spans.index(c) for c in order]
    assert positions == sorted(positions)
    assert "git rebase --abort" in spans


def test_phase_2_starts_no_agent_of_its_own() -> None:
    """The orchestrator runs it, so there is no prompt and no background agent in Step 4."""
    step4 = section(skill_text(NAME), "### Step 4:")
    assert "run_in_background" not in step4
    assert not re.search(r"^> ", step4, re.MULTILINE)


def test_host_support_names_every_host() -> None:
    host = section(skill_text(NAME), "## Host support")
    names = {
        "claude": "Claude Code",
        "codex": "Codex",
        "copilot": "Copilot",
        "antigravity": "Antigravity",
    }
    for agent, name in names.items():
        assert name in host or not agent_is_present(agent), name


def test_other_files_point_at_the_skill() -> None:
    assert "../implement-issues/SKILL.md" in skill_text("implement-issue")
    agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "slash-commands.md#implement-issues-a-b" in agents_md
