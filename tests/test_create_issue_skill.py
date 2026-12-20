"""The `create-issue` skill searches, reads the template and then files (#1385).

The command hook blocks `gh issue create`, and `doit issue_create` validates the body.
`test_skill_structure.py` checks the steps, commands and pointers.
"""

from __future__ import annotations

import re

from skill_doc import REPO_ROOT, code_spans, position, section, shell_lines, skill_text

NAME = "create-issue"


def test_the_search_and_the_template_come_before_filing() -> None:
    commands = shell_lines(skill_text(NAME))
    search = position(commands, "gh issue list --search")
    template = position(commands, "--print-template")
    file_it = position(commands, "--body-file=")
    assert search < template < file_it
    assert "--state all" in commands[search]


def test_a_security_finding_is_not_filed() -> None:
    """Nothing else enforces this: `doit issue_create` refuses it only with `--upstream`."""
    step2 = section(skill_text(NAME), "### Step 2:")
    assert ".github/SECURITY.md" in code_spans(step2)
    assert re.search(r"\bnever\b[^.]*\bpublic", step2)


def test_no_command_files_an_advisory() -> None:
    """The private route is in SECURITY.md; a copy here could go out of date."""
    assert [c for c in shell_lines(skill_text(NAME)) if "security-advisories" in c] == []


def test_agents_md_names_the_skill() -> None:
    assert "`create-issue`" in (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
