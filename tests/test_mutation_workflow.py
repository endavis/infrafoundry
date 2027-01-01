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

import fnmatch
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


def _upload_paths(step: dict[str, Any]) -> list[str]:
    """Return the files an upload step names, one per line of its ``path``."""
    return [line.strip() for line in step["with"]["path"].splitlines() if line.strip()]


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

    uploaded = tmp_path / next(p for p in _upload_paths(upload) if p.endswith("mutmut-results.txt"))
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
    result = _run_results_step(tmp_path, [])

    assert result.returncode != 0
    assert "::error::No mutant was checked" in result.stdout
    assert "%" not in result.stdout.partition("=== Summary ===")[2]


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
    assert any(p.endswith("mutmut-results.txt") for p in _upload_paths(upload))
    assert {"GH_TOKEN", "GH_REPO", "RUN_URL", "OWNER"} <= set(run["env"])


@needs_bash
def test_the_gather_step_calls_the_diff_script(tmp_path: Path) -> None:
    """What the script does is tested in tests/test_mutation_diffs.py."""
    args = tmp_path / "args.txt"
    stub = f'#!/bin/bash\nprintf "%s\\n" "$@" > "{args}"\n'
    result = _run_script(tmp_path, _step_index("mutation_diffs.py"), stub)

    assert result.returncode == 0, result.stdout + result.stderr
    assert args.read_text(encoding="utf-8").split() == [
        "run",
        "python",
        "tools/mutation_diffs.py",
        "tmp/mutmut-results.txt",
        "tmp/mutmut-diffs.txt",
    ]
    assert (tmp_path / "tmp").is_dir()


def test_the_gather_step_runs_after_the_results_and_always() -> None:
    index = _step_index("mutation_diffs.py")

    assert index > _step_index("mutmut results")
    assert "always()" in str(_steps()[index].get("if", ""))


def test_both_files_are_uploaded() -> None:
    (upload,) = [s for s in _steps() if "upload-artifact" in s.get("uses", "")]

    assert _upload_paths(upload) == ["tmp/mutmut-results.txt", "tmp/mutmut-diffs.txt"]


def test_report_installs_nothing_and_pins_setup_uv_like_mutate() -> None:
    mutate_uv = next(s for s in _steps() if "setup-uv" in s.get("uses", ""))
    steps = _jobs()["report"]["steps"]
    (uv,) = [s for s in steps if "setup-uv" in s.get("uses", "")]
    (run,) = [s for s in steps if "mutation_issue.py" in s.get("run", "")]

    assert uv["uses"] == mutate_uv["uses"]
    assert uv["with"]["enable-cache"] is True
    assert run["run"].startswith("uv run --no-project python tools/mutation_issue.py")
    assert "--diffs tmp/mutmut-diffs.txt" in run["run"]
    assert "--accepted .config/mutation-accepted.toml" in run["run"]
    assert not any("uv sync" in s.get("run", "") for s in steps)


# `uv run mutmut results --all true` that lists $STUB_RESULTS, writes
# $STUB_STDERR to stderr and exits with $STUB_STATUS (#1518).
_FAILING_RESULTS_STUB = """\
#!/bin/bash
cat "$STUB_RESULTS"
cat "$STUB_STDERR" >&2
exit "$STUB_STATUS"
"""


def _run_results_with(
    tmp_path: Path,
    lines: list[str],
    *,
    status: int = 0,
    stderr: str = "",
    mutmut_outcome: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the results step with a mutmut that lists *lines*, then exits *status* after *stderr*."""
    (tmp_path / "listing.txt").write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    (tmp_path / "stderr.txt").write_text(stderr, encoding="utf-8")
    env = {
        "STUB_RESULTS": str(tmp_path / "listing.txt"),
        "STUB_STDERR": str(tmp_path / "stderr.txt"),
        "STUB_STATUS": str(status),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "step-summary.md"),
    }
    if mutmut_outcome is not None:
        env["MUTMUT_OUTCOME"] = mutmut_outcome
    return _run_script(tmp_path, _step_index("mutmut results"), _FAILING_RESULTS_STUB, env)


@needs_bash
@pytest.mark.parametrize(
    "counts",
    [
        pytest.param({}, id="nothing-listed"),
        pytest.param({"not checked": 10}, id="all-not-checked"),
        pytest.param({"no tests": 3, "skipped": 2}, id="no-test-ran"),
        pytest.param({"suspicious": 2, "segfault": 1, "not checked": 4}, id="no-verdict"),
    ],
)
def test_a_run_that_checked_no_mutant_fails_the_step(
    tmp_path: Path, counts: dict[str, int]
) -> None:
    """The step fails after it wrote the log and the summary, and says why (#1518)."""
    result = _run_results_with(tmp_path, _results_lines(counts))

    assert result.returncode != 0
    assert "::error::No mutant was checked" in result.stdout
    assert "Mutation score:" in result.stdout
    assert "Mutation score:" in (tmp_path / "step-summary.md").read_text(encoding="utf-8")


@needs_bash
@pytest.mark.parametrize(
    "counts",
    [
        pytest.param({"killed": 10}, id="every-mutant-killed"),
        pytest.param({"killed": 1, "not checked": 9}, id="cut-short"),
        pytest.param({"survived": 1, "not checked": 9}, id="one-survived"),
        pytest.param({"timeout": 1, "not checked": 9}, id="one-timed-out"),
    ],
)
def test_a_run_that_checked_some_mutant_passes_the_step(
    tmp_path: Path, counts: dict[str, int]
) -> None:
    result = _run_results_with(tmp_path, _results_lines(counts))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "::error::" not in result.stdout


@needs_bash
def test_a_crash_of_mutmut_results_fails_the_step_and_shows_its_error(tmp_path: Path) -> None:
    """Its exit status and error are kept, not thrown away with `|| true`."""
    result = _run_results_with(
        tmp_path, [], status=1, stderr="Traceback: cannot read mutants/mutmut-stats.json\n"
    )

    assert result.returncode != 0
    assert "::error::mutmut results failed with exit status 1" in result.stdout
    assert "cannot read mutants/mutmut-stats.json" in result.stdout
    assert "No mutant was checked" not in result.stdout


@needs_bash
def test_a_crash_after_a_partial_listing_still_fails_the_step(tmp_path: Path) -> None:
    result = _run_results_with(tmp_path, _results_lines({"killed": 5}), status=1, stderr="boom\n")

    assert result.returncode != 0
    assert "mutmut results failed" in result.stdout


@needs_bash
@pytest.mark.parametrize("outcome", ["failure", "cancelled", "skipped"])
def test_the_step_adds_no_error_when_the_run_step_did_not_succeed(
    tmp_path: Path, outcome: str
) -> None:
    """The run step has failed the job already; this step still prints the log and summary."""
    result = _run_results_with(tmp_path, [], mutmut_outcome=outcome)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "::error::" not in result.stdout
    assert "=== Summary ===" in result.stdout


def test_the_results_step_is_told_the_outcome_of_the_run_step() -> None:
    run = _steps()[_mutmut_run_index()]
    results = _steps()[_step_index("mutmut results")]

    assert run["id"] == "mutmut"
    assert results["env"]["MUTMUT_OUTCOME"] == "${{ steps.mutmut.outcome }}"
    assert results["if"] == "always()"


# --- The prepare job (#2164) ------------------------------------------------


def _named_step(name: str) -> int:
    (index,) = [i for i, step in enumerate(_steps()) if step.get("name") == name]
    return index


def test_the_shards_wait_for_the_prepared_mutants() -> None:
    assert _job()["needs"] == "prepare"


def test_the_split_is_made_for_the_length_of_the_matrix() -> None:
    (step,) = [s for s in _jobs()["prepare"]["steps"] if "mutation_shards.py" in s.get("run", "")]
    (count,) = re.findall(r"--shards (\d+)", step["run"])

    assert int(count) == len(_job()["strategy"]["matrix"]["shard"])


def test_the_mutants_are_unpacked_before_they_are_selected_and_run() -> None:
    index = _named_step("Unpack the mutants")

    assert index < _step_index("mutation_shards.py") < _mutmut_run_index()


def test_the_mutants_artifact_is_not_taken_for_a_shard_result() -> None:
    (upload,) = [s for s in _jobs()["prepare"]["steps"] if "upload-artifact" in s.get("uses", "")]
    (download,) = [s for s in _steps() if "download-artifact" in s.get("uses", "")]
    (merged,) = [s for s in _merge_steps() if "download-artifact" in s.get("uses", "")]

    assert download["with"]["name"] == upload["with"]["name"]
    assert not fnmatch.fnmatch(upload["with"]["name"], merged["with"]["pattern"])


def test_prepare_runs_the_tests_as_the_shards_do_with_read_only_permissions() -> None:
    prepare = _jobs()["prepare"]

    assert prepare["env"]["HYPOTHESIS_PROFILE"] == "ci"
    assert "permissions" not in prepare


def test_a_failed_prepare_publishes_no_combined_result() -> None:
    assert "needs.mutate.result != 'skipped'" in _merge_job()["if"]


def test_only_a_run_on_main_reports() -> None:
    assert "github.ref == 'refs/heads/main'" in _jobs()["report"]["if"]
