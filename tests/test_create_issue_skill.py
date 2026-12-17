"""The `create-issue` skill must keep its steps and never file by hand (#1385).

Agents get blocked by `doit issue_create` because they write a body without reading the issue
template. The skill's steps are the control: search for a duplicate, pick the type and stop on a
security finding, print the template skeleton, write the title, file with `--body-file`.

Scoped to the agents a project actually wires, per `tests/agent_roster.py` (#690).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from agent_roster import agent_is_present

REPO_ROOT = Path(__file__).resolve().parents[1]

CLAUDE_COPY = REPO_ROOT / ".claude" / "skills" / "create-issue" / "SKILL.md"
SHARED_SKILL = REPO_ROOT / ".agents" / "skills" / "create-issue" / "SKILL.md"
AGENTS_MD = REPO_ROOT / "AGENTS.md"
SLASH_COMMANDS = REPO_ROOT / "docs" / "development" / "ai" / "slash-commands.md"

STEPS: tuple[str, ...] = (
    "### Step 1: Search for a duplicate",
    "### Step 2: Pick the type and screen for security",
    "### Step 3: Fill in the template",
    "### Step 4: Write the title",
    "### Step 5: File it",
)

# (step index, label, substring) triples, each inside the step it belongs to.
CONTRACT: tuple[tuple[int, str, str], ...] = (
    (0, "the duplicate search", "gh issue list --search"),
    (0, "all states", "--state all"),
    (1, "the types", "`feat`, `fix`, `refactor`, `docs` or `chore`"),
    (1, "nothing public", "never file it publicly"),
    (1, "the security policy", ".github/SECURITY.md"),
    (2, "the template skeleton", "doit issue_create --type=<type> --print-template"),
    (2, "the temp file location", "tmp/agents/<agent>/issue-<context>.md"),
    (3, "the title format", "<type>(<scope>): <subject>"),
    (4, "the filing command", "doit issue_create --type=<type> --title="),
    (4, "the body file", "--body-file="),
    (4, "temp file cleanup", "delete the file you wrote"),
)

SHELL_FENCE = re.compile(r"```(?:bash|sh|shell|zsh|console)\s*$")
FORBIDDEN_IN_SHELL: tuple[str, ...] = ("gh issue create", "security-advisories")


def _bodies() -> list[tuple[str, Path]]:
    bodies: list[tuple[str, Path]] = []
    if agent_is_present("claude"):
        bodies.append(("claude", CLAUDE_COPY))
    if any(agent_is_present(a) for a in ("codex", "antigravity", "copilot")):
        bodies.append(("shared", SHARED_SKILL))
    return bodies


def _text(path: Path) -> str:
    """Return the body with wrapped lines joined, so a sentence that wraps still matches."""
    return re.sub(r"[ \t]*\n[ \t]*", " ", path.read_text(encoding="utf-8"))


def _step(text: str, number: int) -> str:
    start = text.find(STEPS[number])
    if start == -1:
        return ""
    end = text.find(STEPS[number + 1]) if number + 1 < len(STEPS) else len(text)
    return text[start:end]


def test_a_body_exists_on_every_wired_surface() -> None:
    if not _bodies():
        pytest.skip("no AI agent is wired in this project")
    missing = [s for s, p in _bodies() if not p.is_file()]
    assert not missing, f"create-issue is missing on: {missing}"


def test_steps_run_in_order() -> None:
    for surface, path in _bodies():
        text = path.read_text(encoding="utf-8")
        positions = [text.find(step) for step in STEPS]
        assert -1 not in positions, f"{surface} is missing a step: {positions}"
        assert positions == sorted(positions), f"{surface} steps are out of order"


def test_each_step_carries_its_contract() -> None:
    missing = []
    for surface, path in _bodies():
        text = _text(path)
        for number, label, needle in CONTRACT:
            if needle not in _step(text, number):
                missing.append(f"{surface}: step {number + 1} lacks the {label} ({needle!r})")
    assert not missing, "\n".join(missing)


def test_contract_scanner_detects_a_violation() -> None:
    assert _step("a body with no steps", 1) == ""


def test_no_shell_fence_files_by_hand() -> None:
    offenders = []
    for surface, path in _bodies():
        in_fence = in_shell = False
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("```"):
                in_shell = not in_fence and bool(SHELL_FENCE.match(stripped))
                in_fence = not in_fence
            elif in_shell:
                offenders += [
                    f"{surface}:{line_no}: {line.strip()}"
                    for token in FORBIDDEN_IN_SHELL
                    if token in line
                ]
    assert not offenders, "\n".join(offenders)


def test_frontmatter_names_the_skill_and_both_triggers() -> None:
    if not SHARED_SKILL.is_file():
        pytest.skip("shared skill not present")
    text = SHARED_SKILL.read_text(encoding="utf-8")
    match = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
    assert match is not None
    assert match.group(1) == "create-issue"
    assert "the user asks you to file" in match.group(2)
    assert "decide to file one yourself" in match.group(2)


def test_claude_copy_matches_the_shared_source() -> None:
    if not (CLAUDE_COPY.is_file() and SHARED_SKILL.is_file()):
        pytest.skip("both copies are not present")
    assert CLAUDE_COPY.read_bytes() == SHARED_SKILL.read_bytes()


def test_agents_md_and_slash_commands_reference_the_skill() -> None:
    assert "create-issue" in AGENTS_MD.read_text(encoding="utf-8")
    assert "create-issue" in SLASH_COMMANDS.read_text(encoding="utf-8")
