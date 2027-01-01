"""Tests for the mutation start check workflow (#1547).

The check runs daily on ``main`` and by hand, and on a pull request only when that changes the
check itself (#2166). A failure on ``main`` is reported in an issue by the ``report`` job, whose
script is run for real here, with ``gh`` replaced by a stub.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "mutation-start.yml"
SCRIPT = "tools/mutation_start_check.py"

needs_bash = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the step runs under bash on Linux; the Windows runner has no usable bash",
)

# Answers `gh issue list` with $STUB_EXISTING and records every call.
_GH_STUB = """\
#!/bin/bash
printf '%s\\n' "$*" >> "$STUB_CALLS"
if [ "$1 $2" = "issue list" ]; then
  echo "$STUB_EXISTING"
fi
"""


def _workflow() -> dict[Any, Any]:
    # PyYAML reads the key `on` as the boolean True.
    data: dict[Any, Any] = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    return data


def _report_job() -> dict[str, Any]:
    job: dict[str, Any] = _workflow()["jobs"]["report"]
    return job


def _report(tmp_path: Path, existing: str) -> str:
    """Run the report step against open issue *existing* and return its ``gh`` calls."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(_GH_STUB, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / "step.sh"
    script.write_text(_report_job()["steps"][0]["run"], encoding="utf-8")
    result = subprocess.run(
        ["bash", "-e", str(script)],
        cwd=tmp_path,
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "RUN_URL": "https://example.invalid/runs/1",
            "OWNER": "someone",
            "STUB_CALLS": str(tmp_path / "gh-calls.txt"),
            "STUB_EXISTING": existing,
        },
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return (tmp_path / "gh-calls.txt").read_text(encoding="utf-8")


def test_the_three_triggers() -> None:
    triggers = _workflow()[True]
    assert set(triggers) == {"schedule", "workflow_dispatch", "pull_request"}
    assert triggers["pull_request"] == {
        "branches": ["main"],
        "types": ["opened", "synchronize", "reopened"],
        "paths": [SCRIPT, ".github/workflows/mutation-start.yml"],
    }


def test_the_schedule_is_daily() -> None:
    (entry,) = _workflow()[True]["schedule"]
    minute, hour, *rest = entry["cron"].split()
    assert minute.isdigit()
    assert hour.isdigit()
    assert rest == ["*", "*", "*"]


def test_only_a_pull_request_cancels_a_run_in_progress() -> None:
    cancel = _workflow()["concurrency"]["cancel-in-progress"]
    assert cancel == "${{ github.event_name == 'pull_request' }}"


def test_only_the_report_job_can_write() -> None:
    workflow = _workflow()
    assert workflow["permissions"] == {"contents": "read"}
    assert "permissions" not in workflow["jobs"]["start"]
    report = _report_job()
    assert report["permissions"] == {"issues": "write"}
    assert not any("uses" in step for step in report["steps"])


def test_the_report_runs_only_for_a_failed_start_on_main() -> None:
    report = _report_job()
    assert report["needs"] == "start"
    assert {part.strip() for part in report["if"].split("&&")} == {
        "always()",
        "github.ref == 'refs/heads/main'",
        "github.event_name != 'pull_request'",
        "(needs.start.result == 'failure' || needs.start.result == 'cancelled')",
    }


@needs_bash
def test_a_new_issue_is_created_when_none_is_open(tmp_path: Path) -> None:
    calls = _report(tmp_path, existing="")
    assert "issue create --title 🚨 Mutation run cannot start on main" in calls
    assert "--label automated --label needs-triage --assignee someone" in calls
    assert "issue comment" not in calls
    body = (tmp_path / "issue-body.md").read_text(encoding="utf-8")
    assert "- Run: https://example.invalid/runs/1\n" in body
    assert "`uv run python tools/mutation_start_check.py`" in body
    assert "Close this issue once the check passes again." in body


@needs_bash
def test_the_open_issue_gets_a_comment_and_no_second_one(tmp_path: Path) -> None:
    calls = _report(tmp_path, existing="42")
    assert "issue comment 42 " in calls
    assert "https://example.invalid/runs/1" in calls
    assert "issue create" not in calls


def test_runs_the_script_and_checks_out_without_credentials() -> None:
    steps = next(iter(_workflow()["jobs"].values()))["steps"]
    assert any(SCRIPT in step.get("run", "") for step in steps)
    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["persist-credentials"] is False


def test_no_secrets_and_no_expression_in_a_run_script() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "secrets." not in text
    assert "pull_request_target" not in text
    for job in _workflow()["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step


def _required_checks(settings: dict[str, Any]) -> set[str]:
    required: set[str] = set()
    for ruleset in settings.get("rulesets", []):
        for rule in ruleset.get("rules", []):
            if rule.get("type") == "required_status_checks":
                checks = rule["parameters"]["required_status_checks"]
                required |= {check["context"] for check in checks}
    return required


def test_required_checks_are_read_from_the_rulesets() -> None:
    rule = {
        "type": "required_status_checks",
        "parameters": {"required_status_checks": [{"context": "a"}, {"context": "b"}]},
    }
    assert _required_checks({"rulesets": [{"rules": [{"type": "deletion"}, rule]}]}) == {"a", "b"}
    assert _required_checks({}) == set()


def test_the_job_is_not_a_required_status_check() -> None:
    path = ROOT / ".github" / "repo-settings.toml"
    if not path.is_file():
        pytest.skip("the settings file was removed")
    settings = tomllib.loads(path.read_text(encoding="utf-8"))
    required = _required_checks(settings)
    for job_id, job in _workflow()["jobs"].items():
        assert job_id not in required
        assert job["name"] not in required
