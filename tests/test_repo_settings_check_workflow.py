"""Tests for the weekly repository settings check workflow (#1487).

The steps' scripts are run for real here, with ``uv`` and ``gh`` replaced by stubs.
The assertions are on what the steps do, not on how their scripts are spelled.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW_PATH = Path(__file__).parent.parent / ".github" / "workflows" / "repo-settings-check.yml"

pytestmark = [
    pytest.mark.skipif(
        sys.platform == "win32",
        reason="the steps run under bash on Linux; the Windows runner has no usable bash",
    ),
    pytest.mark.skipif(
        not WORKFLOW_PATH.exists(),
        reason="the project removed the repository settings check workflow",
    ),
]

_UV_STUB = """\
#!/bin/bash
echo "$*" > "$STUB_ARGS"
cat "$STUB_OUTPUT"
exit "$STUB_STATUS"
"""

_GH_STUB = """\
#!/bin/bash
printf '%s\\n' "$*" >> "$STUB_CALLS"
if [ "$1 $2" = "issue list" ]; then
  echo "$STUB_EXISTING"
fi
"""

_LOG = """\
different: repository.has_wiki: file False, live True
unknown: security.secret_scanning: file 'enabled', live None
1 same, 1 different, 1 unknown
"""

CHECK = "Run doit repo_settings_check"
REPORT = "Open or update failure issue"


def _workflow() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    return data


def _step(name: str) -> dict[str, Any]:
    steps: list[dict[str, Any]] = _workflow()["jobs"]["check"]["steps"]
    found = [step for step in steps if step.get("name") == name]
    assert len(found) == 1, f"expected one step named {name!r}, found {len(found)}"
    return found[0]


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _run(tmp_path: Path, step: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run *step*'s script with stubbed ``uv`` and ``gh`` and *env* added."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    _stub(bin_dir, "uv", _UV_STUB)
    _stub(bin_dir, "gh", _GH_STUB)
    (tmp_path / "runner-temp").mkdir(exist_ok=True)
    script = tmp_path / "step.sh"
    script.write_text(_step(step)["run"], encoding="utf-8")
    return subprocess.run(
        ["bash", "-e", str(script)],
        cwd=tmp_path,
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path / "runner-temp"),
            "RUN_URL": "https://example.invalid/runs/1",
            "OWNER": "someone",
            "STUB_CALLS": str(tmp_path / "gh-calls.txt"),
            "STUB_ARGS": str(tmp_path / "uv-args.txt"),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=10,
    )


def _run_check(tmp_path: Path, status: int, output: str = _LOG) -> None:
    out = tmp_path / "check-output.txt"
    out.write_text(output, encoding="utf-8")
    _run(tmp_path, CHECK, {"STUB_OUTPUT": str(out), "STUB_STATUS": str(status)})


def _report(tmp_path: Path, existing: str) -> str:
    result = _run(tmp_path, REPORT, {"STUB_EXISTING": existing})
    assert result.returncode == 0, result.stdout + result.stderr
    calls_file = tmp_path / "gh-calls.txt"
    return calls_file.read_text(encoding="utf-8") if calls_file.exists() else ""


def _body(tmp_path: Path) -> str:
    return (tmp_path / "runner-temp" / "issue-body.md").read_text(encoding="utf-8")


def test_permissions_are_exactly_contents_read_and_issues_write() -> None:
    assert _workflow()["permissions"] == {"contents": "read", "issues": "write"}


def test_the_check_runs_the_read_only_task(tmp_path: Path) -> None:
    _run_check(tmp_path, 0)
    args = (tmp_path / "uv-args.txt").read_text(encoding="utf-8").split()
    assert args == ["run", "doit", "repo_settings_check"]


def test_a_passing_check_passes_the_step_and_opens_no_issue(tmp_path: Path) -> None:
    out = tmp_path / "check-output.txt"
    out.write_text("0 same, 0 different, 3 unknown\n", encoding="utf-8")
    result = _run(tmp_path, CHECK, {"STUB_OUTPUT": str(out), "STUB_STATUS": "0"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (tmp_path / "gh-calls.txt").exists()
    assert _step(REPORT)["if"] == "failure()"


def test_a_failing_check_fails_the_step_and_keeps_the_log(tmp_path: Path) -> None:
    out = tmp_path / "check-output.txt"
    out.write_text(_LOG, encoding="utf-8")
    result = _run(tmp_path, CHECK, {"STUB_OUTPUT": str(out), "STUB_STATUS": "1"})
    assert result.returncode != 0
    assert (tmp_path / "runner-temp" / "repo-settings.log").read_text(encoding="utf-8") == _LOG


def test_a_new_issue_contains_the_log(tmp_path: Path) -> None:
    _run_check(tmp_path, 1)
    calls = _report(tmp_path, existing="")
    assert "issue create" in calls
    assert "--label automated" in calls
    assert _LOG in _body(tmp_path)


def test_an_existing_issue_gets_a_comment(tmp_path: Path) -> None:
    _run_check(tmp_path, 1)
    calls = _report(tmp_path, existing="42")
    comment = next(line for line in calls.splitlines() if line.startswith("issue comment"))
    assert comment.startswith("issue comment 42 ")
    assert "issue create" not in calls


def test_the_log_cannot_close_the_fence(tmp_path: Path) -> None:
    """The fence is longer than any run of backticks in the log."""
    log = "before\n````\nnot a close\n```` after\n"
    _run_check(tmp_path, 1, output=log)
    _report(tmp_path, existing="")
    lines = _body(tmp_path).splitlines()
    opening = next(line for line in lines if line.endswith("text") and set(line[:-4]) == {"`"})
    fence = opening[:-4]
    assert len(fence) > 4
    assert lines.count(fence) == 1
    longest_in_log = max(len(run) for run in re.findall(r"`+", log))
    assert len(fence) > longest_in_log


def test_no_log_still_reports(tmp_path: Path) -> None:
    """A failure before the check runs leaves no log to include."""
    calls = _report(tmp_path, existing="")
    assert "issue create" in calls
    assert _body(tmp_path).strip()


def test_the_job_runs_for_the_template_repository_only() -> None:
    assert "github.repository ==" in _workflow()["jobs"]["check"]["if"]
