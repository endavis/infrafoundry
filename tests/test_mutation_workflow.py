"""Tests for the mutation-testing workflow (#873, #878, #1116).

The workflow ran ``uv run mutmut run > ... || true``. mutmut 3 exits non-zero
only when it cannot test the mutants at all, never for surviving mutants, so
``|| true`` masked exactly the failure worth seeing: for months the weekly run
stopped while collecting stats, checked no mutant, and reported success.

The step's script is run for real here, with ``uv`` replaced by a stub that
exits with the status under test. The assertions are on what the step does,
not on how its script is spelled.

The results step is run the same way, against a stub that lists canned
``mutmut results`` output. The run used to show only the surviving mutants,
so it gave neither the killed count nor a mutation score (#878).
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

WORKFLOW_PATH = Path(__file__).parent.parent / ".github" / "workflows" / "mutation.yml"

# GitHub runs a Linux step's script as `bash -e {0}` unless the step names a
# shell. The Windows runner's `bash` resolves to wsl.exe with no distribution
# installed (see tests/test_statusline_gh_user.py), and this workflow runs on
# ubuntu-latest only.
needs_bash = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the step runs under bash on Linux; the Windows runner has no usable bash",
)


def _job() -> dict[str, Any]:
    """Return the workflow's only job."""
    # yaml.safe_load returns Any; bind to an annotated local for warn_return_any.
    data: dict[str, Any] = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    job: dict[str, Any] = data["jobs"]["mutate"]
    return job


def _jobs() -> dict[str, Any]:
    """Return every job of the workflow, by name."""
    data: dict[str, Any] = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    jobs: dict[str, Any] = data["jobs"]
    return jobs


def _steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _job()["steps"]
    return steps


def _step_index(command: str) -> int:
    """Return the index of the one step whose script runs *command*."""
    indexes = [i for i, step in enumerate(_steps()) if command in step.get("run", "")]
    assert len(indexes) == 1, f"expected one step running `{command}`, found {len(indexes)}"
    return indexes[0]


def _mutmut_run_index() -> int:
    """Return the index of the one step that runs ``mutmut run``."""
    return _step_index("mutmut run")


def _run_script(
    tmp_path: Path, index: int, uv_stub: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run step *index*'s script with *uv_stub* as ``uv`` and *env* added to its environment."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(uv_stub, encoding="utf-8")
    uv.chmod(uv.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / "step.sh"
    script.write_text(_steps()[index]["run"], encoding="utf-8")
    return subprocess.run(
        ["bash", "-e", str(script)],
        cwd=tmp_path,
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", **(env or {})},
        capture_output=True,
        text=True,
        timeout=10,
    )


def _run_step(tmp_path: Path, *, mutmut_status: int) -> subprocess.CompletedProcess[str]:
    """Run the mutmut step's script with a ``uv`` stub that exits *mutmut_status*."""
    stub = f"#!/bin/bash\necho 'stub mutmut output'\nexit {mutmut_status}\n"
    return _run_script(tmp_path, _mutmut_run_index(), stub)


# `uv run mutmut results [--all BOOLEAN]`, answered as mutmut 3.8 does: killed
# mutants are left out unless --all is true.
_RESULTS_STUB = """\
#!/bin/bash
[ "$1 $2 $3" = "run mutmut results" ] || { echo "unexpected: uv $*" >&2; exit 2; }
shift 3
case " $* " in
  *" --all true "* | *" --all=true "*) cat "$STUB_RESULTS" ;;
  *) grep -v ': killed$' "$STUB_RESULTS" ;;
esac
"""

# 74 of 80 killed, as in #878's local run. Two of the rest have "no tests", a
# status with a space in it.
_MUTANTS = {"killed": 74, "survived": 4, "no tests": 2}


def _results_lines(counts: dict[str, int]) -> list[str]:
    """Return ``mutmut results --all true`` lines for *counts* mutants of each status."""
    statuses = [status for status, count in counts.items() for _ in range(count)]
    return [
        f"    package_name.core.x_greet__mutmut_{n}: {status}"
        for n, status in enumerate(statuses, start=1)
    ]


def _run_results_step(tmp_path: Path, lines: list[str]) -> subprocess.CompletedProcess[str]:
    """Run the results step's script with a ``uv`` stub whose mutmut lists *lines*."""
    listing = tmp_path / "listing.txt"
    listing.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    env = {
        "STUB_RESULTS": str(listing),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "step-summary.md"),
    }
    return _run_script(tmp_path, _step_index("mutmut results"), _RESULTS_STUB, env)


def _summary(result: subprocess.CompletedProcess[str]) -> str:
    """Return the log from the step's summary heading on."""
    assert result.returncode == 0, result.stdout + result.stderr
    _, found, summary = result.stdout.partition("=== Summary ===")
    assert found, f"no summary in the log:\n{result.stdout}"
    return summary


@needs_bash
def test_a_mutmut_failure_fails_the_step(tmp_path: Path) -> None:
    """mutmut exits 1 when its stats run fails, and the step must fail with it."""
    result = _run_step(tmp_path, mutmut_status=1)

    assert result.returncode != 0
    assert "::error::" in result.stdout


@needs_bash
def test_a_completed_run_passes_the_step(tmp_path: Path) -> None:
    """Surviving mutants leave mutmut's exit status at 0; the run stays informational."""
    result = _run_step(tmp_path, mutmut_status=0)

    assert result.returncode == 0, result.stdout + result.stderr
    log = tmp_path / "tmp" / "mutmut-run-raw.log"
    assert "stub mutmut output" in log.read_text(encoding="utf-8")


def test_nothing_turns_a_failed_step_green() -> None:
    """``continue-on-error`` would undo the step's failure at the job level."""
    assert not _steps()[_mutmut_run_index()].get("continue-on-error")
    assert not _job().get("continue-on-error")


def test_results_are_shown_and_uploaded_after_a_failure() -> None:
    """The steps after the run print its log and upload its results even when it fails."""
    later = _steps()[_mutmut_run_index() + 1 :]

    assert later, "no step prints or uploads the mutation results"
    assert all("always()" in str(step.get("if", "")) for step in later)


def test_property_tests_run_without_a_deadline() -> None:
    """The ``ci`` profile in tests/conftest.py has no deadline, as ci.yml relies on."""
    assert _job().get("env", {}).get("HYPOTHESIS_PROFILE") == "ci"


@needs_bash
def test_the_summary_counts_the_killed_mutants_and_gives_the_score(tmp_path: Path) -> None:
    """Run 36314365254 summarized its results as `6 survived`, with no killed count (#878)."""
    summary = _summary(_run_results_step(tmp_path, _results_lines(_MUTANTS)))

    assert re.search(r"^\s*74 killed$", summary, re.MULTILINE), summary
    assert re.search(r"^\s*4 survived$", summary, re.MULTILINE), summary
    assert re.search(r"^\s*2 no tests$", summary, re.MULTILINE), summary
    assert re.search(r"Mutation score: 92\.5%", summary), summary


@needs_bash
def test_the_uploaded_results_list_every_mutant(tmp_path: Path) -> None:
    """The artifact used to hold only the mutants the tests did not kill."""
    lines = _results_lines(_MUTANTS)
    _summary(_run_results_step(tmp_path, lines))
    (upload,) = [step for step in _steps() if "upload-artifact" in step.get("uses", "")]

    uploaded = tmp_path / upload["with"]["path"]
    assert uploaded.read_text(encoding="utf-8").splitlines() == lines


@needs_bash
def test_the_log_lists_only_the_mutants_not_killed(tmp_path: Path) -> None:
    """Triage works from the survivors (#830), and 74 killed lines would bury them."""
    lines = _results_lines(_MUTANTS)
    result = _run_results_step(tmp_path, lines)

    assert result.returncode == 0, result.stdout + result.stderr
    printed = set(result.stdout.splitlines())
    assert {line for line in lines if not line.endswith(": killed")} <= printed
    assert not {line for line in lines if line.endswith(": killed")} & printed


@needs_bash
def test_the_run_page_shows_the_score_and_the_counts(tmp_path: Path) -> None:
    """The step summary carries them, so a reader need not open the log."""
    _summary(_run_results_step(tmp_path, _results_lines(_MUTANTS)))
    page = (tmp_path / "step-summary.md").read_text(encoding="utf-8")

    rows = dict(re.findall(r"^\|\s*([a-z ]+?)\s*\|\s*(\d+)\s*\|$", page, re.MULTILINE))
    assert rows == {"killed": "74", "survived": "4", "no tests": "2"}
    assert re.search(r"Mutation score: 92\.5%", page), page


@needs_bash
def test_no_mutants_gives_no_score(tmp_path: Path) -> None:
    """A run that lists no mutants must neither divide by zero nor report a percentage."""
    summary = _summary(_run_results_step(tmp_path, []))

    assert "%" not in summary


def test_the_run_has_time_to_check_every_mutant() -> None:
    """Run 40372371911 was stopped at 120 minutes with 273 of 48,611 mutants unchecked (#1116)."""
    step_limit = _steps()[_mutmut_run_index()]["timeout-minutes"]

    assert step_limit >= 180
    # A job limit below the step's would stop the run first; unset means 360.
    assert _job().get("timeout-minutes", 360) > step_limit


# --- Sharding (#1786) -------------------------------------------------------


def _merge_job() -> dict[str, Any]:
    """Return the job that combines the shards' results."""
    data: dict[str, Any] = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    job: dict[str, Any] = data["jobs"]["merge"]
    return job


def _merge_steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _merge_job()["steps"]
    return steps


def test_the_run_is_split_over_a_matrix_that_does_not_fail_fast() -> None:
    """One job over every mutant outgrew its time limit (#1786)."""
    strategy = _job()["strategy"]

    assert strategy["fail-fast"] is False
    assert len(strategy["matrix"]["shard"]) > 1


def test_the_shard_is_selected_from_the_job_index_and_total() -> None:
    (step,) = [s for s in _steps() if "mutation_shards.py" in s.get("run", "")]

    assert "strategy.job-index" in str(step["env"].values())
    assert "strategy.job-total" in str(step["env"].values())
    assert "MUTANT_PATTERNS" in step["run"]
    assert _steps().index(step) < _mutmut_run_index()
    assert "MUTANT_PATTERNS" in _steps()[_mutmut_run_index()]["run"]


def test_each_shard_uploads_under_its_own_name() -> None:
    (upload,) = [step for step in _steps() if "upload-artifact" in step.get("uses", "")]

    assert "strategy.job-index" in upload["with"]["name"]


def test_the_merge_job_combines_and_uploads_every_shard() -> None:
    job = _merge_job()
    (download,) = [s for s in _merge_steps() if "download-artifact" in s.get("uses", "")]
    (upload,) = [s for s in _merge_steps() if "upload-artifact" in s.get("uses", "")]

    assert job["needs"] == "mutate"
    assert "always()" in str(job["if"])
    assert download["with"]["pattern"] == "mutation-results-*"
    assert upload["with"]["name"] == "mutation-results"
    assert "always()" in str(upload["if"])


@needs_bash
def test_the_run_step_passes_each_pattern_as_one_unexpanded_argument(tmp_path: Path) -> None:
    """The patterns hold `*`; a file in the working directory must not expand them."""
    (tmp_path / "a.txt").write_text("", encoding="utf-8")
    args = tmp_path / "args.txt"
    stub = f'#!/bin/bash\nprintf "%s\\n" "$@" > "{args}"\n'
    result = _run_script(
        tmp_path,
        _mutmut_run_index(),
        stub,
        {"MUTANT_PATTERNS": "a.* b.*"},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert args.read_text(encoding="utf-8").split() == ["run", "mutmut", "run", "a.*", "b.*"]


@needs_bash
def test_a_shard_scores_only_its_own_mutants(tmp_path: Path) -> None:
    """Other shards' `not checked` lines are dropped; the shard's own stay but do not count."""
    mine = [
        "    pkg.mod.x_a__mutmut_1: killed",
        "    pkg.mod.x_a__mutmut_2: survived",
        "    pkg.mod.xǁCǁm__mutmut_1: not checked",
    ]
    others = ["    other.x_b__mutmut_1: not checked", "    other.x_b__mutmut_2: not checked"]
    listing = tmp_path / "listing.txt"
    listing.write_text("".join(f"{line}\n" for line in [*mine, *others]), encoding="utf-8")
    env = {
        "STUB_RESULTS": str(listing),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "step-summary.md"),
        "MUTANT_PATTERNS": "pkg.mod.*",
    }
    result = _run_script(tmp_path, _step_index("mutmut results"), _RESULTS_STUB, env)
    summary = _summary(result)

    assert (tmp_path / "tmp" / "mutmut-results.txt").read_text(
        encoding="utf-8"
    ).splitlines() == mine
    assert re.search(r"^\s*1 not checked$", summary, re.MULTILINE), summary
    assert "other." not in result.stdout
    assert "Mutation score: 50.0% (1 of 2 mutants killed)" in summary


def _run_merge(
    tmp_path: Path, shard_files: dict[str, list[str]]
) -> subprocess.CompletedProcess[str]:
    for name, lines in shard_files.items():
        shard = tmp_path / "tmp" / "shards" / name
        shard.mkdir(parents=True)
        (shard / "mutmut-results.txt").write_text(
            "".join(f"{line}\n" for line in lines), encoding="utf-8"
        )
    (step,) = [s for s in _merge_steps() if "run" in s]
    script = tmp_path / "merge.sh"
    script.write_text(step["run"], encoding="utf-8")
    return subprocess.run(
        ["bash", "-e", str(script)],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "GITHUB_STEP_SUMMARY": str(tmp_path / "step-summary.md"),
        },
        capture_output=True,
        text=True,
        timeout=10,
    )


@needs_bash
def test_the_merge_combines_the_shards_counts_and_score(tmp_path: Path) -> None:
    first = ["    a.x_f__mutmut_1: killed", "    a.x_f__mutmut_2: survived"]
    second = ["    b.x_g__mutmut_1: killed", "    b.x_g__mutmut_2: not checked"]
    result = _run_merge(tmp_path, {"mutation-results-0": first, "mutation-results-1": second})

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Combined the results of 2 shards" in result.stdout
    assert re.search(r"^\s*2 killed$", result.stdout, re.MULTILINE), result.stdout
    assert "Mutation score: 66.7% (2 of 3 mutants killed)" in result.stdout
    combined = (tmp_path / "tmp" / "mutmut-results.txt").read_text(encoding="utf-8")
    assert sorted(combined.splitlines()) == sorted(first + second)


@needs_bash
def test_the_merge_without_shard_files_gives_no_score(tmp_path: Path) -> None:
    result = _run_merge(tmp_path, {})

    assert result.returncode == 0, result.stdout + result.stderr
    assert "%" not in result.stdout


def test_report_runs_only_after_a_successful_mutate_job() -> None:
    """A failed mutmut run must leave the tracking issue alone (#1352).

    The run is sharded here, so ``report`` also waits for ``merge``, which uploads
    the combined results, and needs it to succeed (#1807).
    """
    report = _jobs()["report"]

    assert report["needs"] == ["mutate", "merge"]
    assert "needs.mutate.result == 'success'" in report["if"]
    assert "needs.merge.result == 'success'" in report["if"]
    assert "always()" not in report["if"]


def test_only_report_can_write_issues() -> None:
    """``mutate`` runs project code, so it keeps read-only permissions."""
    data: dict[str, Any] = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert data["permissions"] == {"contents": "read"}
    writers = [n for n, j in _jobs().items() if "issues" in j.get("permissions", {})]
    assert writers == ["report"]
    assert _jobs()["report"]["permissions"]["issues"] == "write"
    assert "permissions" not in _jobs()["mutate"]


def test_report_reads_the_uploaded_artifact() -> None:
    """The download names the merge job's artifact, and the script gets the file inside it."""
    (upload,) = [s for s in _merge_steps() if "upload-artifact" in s.get("uses", "")]
    steps = _jobs()["report"]["steps"]
    (download,) = [s for s in steps if "download-artifact" in s.get("uses", "")]
    (run,) = [s for s in steps if "mutation_issue.py" in s.get("run", "")]

    assert download["with"]["name"] == upload["with"]["name"]
    assert f"{download['with']['path']}/mutmut-results.txt" in run["run"]
    assert upload["with"]["path"].endswith("mutmut-results.txt")
    assert {"GH_TOKEN", "GH_REPO", "RUN_URL", "OWNER"} <= set(run["env"])
