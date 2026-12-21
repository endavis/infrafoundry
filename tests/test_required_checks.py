"""The managed ruleset requires the merge gate and the CI result (#2084)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]

# Each required check is a job id; the value is the workflow that must define it.
REQUIRED = {"require-label": "merge-gate.yml", "ci-complete": "ci.yml"}


def _status_check_parameters() -> dict[str, Any]:
    """Return the parameters of the required-status-checks rule for ``main``."""
    settings = tomllib.loads(
        (REPO_ROOT / ".github" / "repo-settings.toml").read_text(encoding="utf-8")
    )
    main = next(r for r in settings["rulesets"] if r["name"] == "main")
    rule = next(r for r in main["rules"] if r["type"] == "required_status_checks")
    parameters: dict[str, Any] = rule["parameters"]
    return parameters


def test_main_requires_the_merge_gate_and_ci() -> None:
    """Without ``ci-complete`` a labelled pull request with failing CI could be merged."""
    checks = _status_check_parameters()["required_status_checks"]
    assert {check["context"] for check in checks} == set(REQUIRED)


def test_required_checks_are_existing_jobs() -> None:
    """A required check that no job reports would block every pull request."""
    for job, workflow in REQUIRED.items():
        path = REPO_ROOT / ".github" / "workflows" / workflow
        jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
        assert job in jobs, f"{workflow} has no job {job!r}"
        assert jobs[job].get("name", job) == job
