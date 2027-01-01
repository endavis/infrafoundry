"""Tests for the CI GitHub Actions workflow configuration.

These tests are structural asserts on the parsed YAML. They do not execute the
workflow -- they only verify its shape.

Scope is intentionally minimal: we guard the three invariants that matter for
pyproject-template#424:

1. ``labeled`` is NOT in the ``pull_request`` event type list. Keeping it
   there would cause every auto-applied label on a dependabot PR to spawn a
   duplicate CI run (the motivation for the split introduced in #424).
2. A workflow-level ``concurrency`` block exists with ``cancel-in-progress:
   true`` and a key built from the pull request number, with ``github.ref`` as the fallback.
   This ensures a new push to a PR cancels the in-flight run on the prior
   commit, and that PRs from two forks with same-named branches do not cancel
   each other (#1522).
3. The ``workflow_call`` trigger exposes a ``full_matrix`` boolean input
   (default ``false``) so the sibling ``ci-full-matrix.yml`` workflow can
   dispatch the full-matrix run via ``uses: ./.github/workflows/ci.yml``.

A fourth was added for issue #952: the ``lint`` job runs every check
``doit code_check`` runs (``test`` aside), and each runs even when one before it
failed, so a PR shows every failing check at once.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

WORKFLOW_PATH = Path(__file__).parent.parent / ".github" / "workflows" / "ci.yml"


def _load_workflow() -> dict[Any, Any]:
    """Load and parse the CI workflow YAML.

    Return type is ``dict[Any, Any]`` (not ``dict[str, Any]``) because
    PyYAML parses the ``on`` key as the boolean ``True`` (YAML 1.1 alias).

    The explicit ``encoding="utf-8"`` is required for Windows, where the
    default ``locale.getpreferredencoding()`` is cp1252 and chokes on any
    non-ASCII content in the workflow file (lesson from pyproject-template#430).
    """
    return cast("dict[Any, Any]", yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8")))


class TestWorkflowFile:
    """The workflow file exists and parses as YAML."""

    def test_workflow_file_exists(self) -> None:
        """The CI workflow YAML file should exist."""
        assert WORKFLOW_PATH.exists(), f"Workflow not found: {WORKFLOW_PATH}"

    def test_workflow_parses_as_yaml(self) -> None:
        """The workflow file should be valid YAML with a jobs dict."""
        workflow = _load_workflow()
        assert isinstance(workflow, dict)
        assert "jobs" in workflow
        assert isinstance(workflow["jobs"], dict)

    def test_workflow_name(self) -> None:
        """The workflow name is ``CI`` -- the required check-run in branch
        protection and the name referenced by ``ci-full-matrix.yml``."""
        workflow = _load_workflow()
        assert workflow.get("name") == "CI"


class TestPullRequestTriggerHasNoLabeledType:
    """The main CI workflow should no longer fire on label events.

    Label-driven full-matrix runs are handled by ``ci-full-matrix.yml``, which
    calls this workflow via ``workflow_call``. Leaving ``labeled`` in the
    trigger list here would re-introduce the duplicate-run problem
    (pyproject-template#424).
    """

    def test_labeled_not_in_pull_request_types(self) -> None:
        """The ``labeled`` event type must NOT appear in ``pull_request.types``."""
        workflow = _load_workflow()
        triggers = workflow.get("on") or workflow.get(True)
        assert triggers is not None, "workflow has no triggers block"
        pr = triggers["pull_request"]
        types = pr["types"]
        assert "labeled" not in types, (
            f"'labeled' must not be in pull_request.types; got {types}. "
            "Label-driven runs are handled by ci-full-matrix.yml "
            "(pyproject-template#424)."
        )

    def test_pull_request_types_cover_core_lifecycle(self) -> None:
        """The PR trigger must still cover the core lifecycle events.

        We keep ``opened``, ``synchronize``, and ``reopened`` so that CI runs
        on every push and on reopened PRs. Removing any of these would leave
        a PR without CI coverage.
        """
        workflow = _load_workflow()
        triggers = workflow.get("on") or workflow.get(True)
        assert triggers is not None
        types = triggers["pull_request"]["types"]
        for required in ("opened", "synchronize", "reopened"):
            assert required in types, f"pull_request.types missing '{required}': {types}"


class TestConcurrency:
    """Workflow-level concurrency block cancels stale runs on new pushes."""

    def test_concurrency_block_exists(self) -> None:
        """The workflow must declare a top-level ``concurrency`` block."""
        workflow = _load_workflow()
        assert "concurrency" in workflow, "workflow must declare a concurrency block"

    def test_concurrency_group_keyed_on_pr_number_or_ref(self) -> None:
        """The group key must be the PR number, falling back to ``github.ref``.

        ``github.event.pull_request.number`` is unique per PR, unlike
        ``github.head_ref``, which two forks can share (#1522). ``github.ref``
        is the fallback for push/schedule/dispatch events and for callers of
        this reusable workflow that are not pull request events.
        """
        workflow = _load_workflow()
        group: str = workflow["concurrency"]["group"]
        assert "github.event.pull_request.number" in group
        assert "github.ref" in group
        assert "github.head_ref" not in group

    def test_concurrency_cancel_in_progress(self) -> None:
        """``cancel-in-progress: true`` supersedes stale runs on a new push."""
        workflow = _load_workflow()
        assert workflow["concurrency"]["cancel-in-progress"] is True


class TestWorkflowCallInputs:
    """``workflow_call`` exposes a ``full_matrix`` boolean input."""

    def test_workflow_call_present(self) -> None:
        """The workflow must be callable as a reusable workflow.

        ``ci-full-matrix.yml`` invokes this workflow via
        ``uses: ./.github/workflows/ci.yml``; removing ``workflow_call``
        here breaks the full-matrix dispatch path.
        """
        workflow = _load_workflow()
        triggers = workflow.get("on") or workflow.get(True)
        assert triggers is not None
        assert "workflow_call" in triggers

    def test_workflow_call_has_full_matrix_input(self) -> None:
        """``workflow_call.inputs.full_matrix`` must be declared."""
        workflow = _load_workflow()
        triggers = workflow.get("on") or workflow.get(True)
        assert triggers is not None
        wc = triggers["workflow_call"]
        assert wc is not None, "workflow_call must declare an inputs block"
        assert "inputs" in wc
        assert "full_matrix" in wc["inputs"]

    def test_full_matrix_input_is_boolean(self) -> None:
        """The ``full_matrix`` input must be declared as a boolean."""
        workflow = _load_workflow()
        triggers = workflow.get("on") or workflow.get(True)
        assert triggers is not None
        fm = triggers["workflow_call"]["inputs"]["full_matrix"]
        assert fm["type"] == "boolean"

    def test_full_matrix_input_defaults_false(self) -> None:
        """The default must be ``false`` so plain ``workflow_call`` runs
        the bookend matrix, matching the pre-#424 behavior."""
        workflow = _load_workflow()
        triggers = workflow.get("on") or workflow.get(True)
        assert triggers is not None
        fm = triggers["workflow_call"]["inputs"]["full_matrix"]
        assert fm["default"] is False


def _lint_steps() -> list[dict[str, Any]]:
    """Return the steps of the ``lint`` job."""
    steps: list[dict[str, Any]] = _load_workflow()["jobs"]["lint"]["steps"]
    return steps


def _lint_check_steps() -> list[dict[str, Any]]:
    """Return the ``lint`` job's steps that run a ``doit`` task."""
    return [step for step in _lint_steps() if "doit " in step.get("run", "")]


class TestLintJob:
    """The lint job runs each check and reports every failing one (#952)."""

    def test_lint_runs_every_check_but_test(self) -> None:
        """Every ``doit code_check`` task runs in CI; ``code_test``, ``docs_build`` have own jobs.

        ``code_deadcode`` was in ``task_code_check`` but in no CI job, so a PR could add
        dead code that only the daily check caught.
        """
        from tools.doit.quality import task_code_check

        expected = set(task_code_check()["task_dep"]) - {"code_test", "docs_build"}
        run = {step["run"].split("doit ", 1)[1].split()[0] for step in _lint_check_steps()}
        assert run == expected

    def test_docs_job_runs_docs_build(self) -> None:
        """``docs_build`` is left out of the lint job only because the docs job runs it (#974)."""
        steps: list[dict[str, Any]] = _load_workflow()["jobs"]["docs"]["steps"]
        assert any("doit docs_build" in step.get("run", "") for step in steps)

    def test_each_check_runs_after_an_earlier_failure(self) -> None:
        """A failing check must not skip the checks after it."""
        for step in _lint_check_steps():
            condition = step.get("if", "")
            assert "!cancelled()" in condition, f"{step['name']!r} is skipped after a failure"

    def test_no_check_runs_without_dependencies(self) -> None:
        """When the install fails, the checks are skipped, not each failed on its own."""
        install = next(s for s in _lint_steps() if s.get("name") == "Install dependencies")
        assert install.get("id") == "install"
        for step in _lint_check_steps():
            assert "steps.install.outcome == 'success'" in step.get("if", ""), step["name"]


# GitHub runs the step as `bash -e {0}` on ubuntu-latest. The
# Windows runner's `bash` resolves to wsl.exe with no distribution installed
# (see tests/test_daily_check_workflow.py).
_needs_bash = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the Check CI status step runs under bash; the Windows runner has none that works",
)


def _ci_complete_script() -> str:
    """Return the shell script of the ``ci-complete`` Check CI status step."""
    steps: list[dict[str, Any]] = _load_workflow()["jobs"]["ci-complete"]["steps"]
    return str(next(s for s in steps if s["name"] == "Check CI status")["run"])


def _run_ci_complete(*, full_matrix: str, has_tests: str | None = "", **results: str) -> int:
    """Run the ci-complete script with each job's result and return its exit code."""
    script = _ci_complete_script()
    for job, result in results.items():
        script = script.replace(f'"${{{{ needs.{job}.result }}}}"', f'"{result}"')
    env = {**os.environ, "FULL_MATRIX": full_matrix}
    env.pop("HAS_TESTS", None)
    if has_tests is not None:
        env["HAS_TESTS"] = has_tests
    return subprocess.run(
        ["bash", "-e", "-c", script],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    ).returncode


_JOBS = ("setup", "test", "coverage-part", "coverage", "lint", "docs")


def _ci_complete_code(job: str, result: str, full_matrix: str) -> int:
    results = dict.fromkeys(_JOBS, "success")
    results[job] = result
    return _run_ci_complete(full_matrix=full_matrix, **results)


@_needs_bash
class TestCiCompleteScript:
    """Run the real ci-complete script for each job result (#1515)."""

    @pytest.mark.parametrize("full_matrix", ["true", "false", ""])
    def test_all_success_passes(self, full_matrix: str) -> None:
        assert _run_ci_complete(full_matrix=full_matrix, **dict.fromkeys(_JOBS, "success")) == 0

    @pytest.mark.parametrize("full_matrix", ["true", "false", ""])
    @pytest.mark.parametrize("job", _JOBS)
    @pytest.mark.parametrize("result", ["failure", "cancelled"])
    def test_failed_or_cancelled_job_fails(self, job: str, result: str, full_matrix: str) -> None:
        assert _ci_complete_code(job, result, full_matrix) != 0

    @pytest.mark.parametrize("full_matrix", ["true", "false", ""])
    @pytest.mark.parametrize("job", ["setup", "test", "coverage-part", "lint", "docs"])
    def test_skipped_job_other_than_coverage_fails(self, job: str, full_matrix: str) -> None:
        assert _ci_complete_code(job, "skipped", full_matrix) != 0

    def test_skipped_coverage_passes_on_full_matrix(self) -> None:
        assert _ci_complete_code("coverage", "skipped", "true") == 0

    @pytest.mark.parametrize("full_matrix", ["false", ""])
    def test_skipped_coverage_fails_otherwise(self, full_matrix: str) -> None:
        assert _ci_complete_code("coverage", "skipped", full_matrix) != 0

    @staticmethod
    def _code(full_matrix: str, has_tests: str | None, **changed: str) -> int:
        results = {**dict.fromkeys(_JOBS, "success"), **changed}
        return _run_ci_complete(full_matrix=full_matrix, has_tests=has_tests, **results)

    @pytest.mark.parametrize("full_matrix", ["false", ""])
    def test_skipped_test_passes_when_the_coverage_jobs_ran_the_tests(
        self, full_matrix: str
    ) -> None:
        assert self._code(full_matrix, "false", test="skipped") == 0

    @pytest.mark.parametrize("has_tests", ["true", "", None])
    def test_skipped_test_fails_unless_setup_left_it_no_version(
        self, has_tests: str | None
    ) -> None:
        assert self._code("", has_tests, test="skipped") != 0

    @pytest.mark.parametrize("full_matrix", ["true", ""])
    @pytest.mark.parametrize("job", ["coverage-part", "coverage"])
    @pytest.mark.parametrize("result", ["skipped", "failure", "cancelled"])
    def test_skipped_test_fails_without_both_coverage_jobs(
        self, job: str, result: str, full_matrix: str
    ) -> None:
        assert self._code(full_matrix, "false", test="skipped", **{job: result}) != 0

    def test_skipped_coverage_jobs_pass_on_full_matrix(self) -> None:
        skipped = {"coverage-part": "skipped", "coverage": "skipped"}
        assert self._code("true", "true", **skipped) == 0

    @pytest.mark.parametrize("full_matrix", ["false", ""])
    def test_skipped_coverage_jobs_fail_otherwise(self, full_matrix: str) -> None:
        skipped = {"coverage-part": "skipped", "coverage": "skipped"}
        assert self._code(full_matrix, "true", **skipped) != 0


class TestCodecovOptIn:
    """The Codecov upload is opt-in, OIDC-authenticated and uploads one file (#1218).

    It lives in the separate ``coverage`` job, not the ``test`` matrix (#1260).
    """

    @staticmethod
    def _step() -> dict[str, Any]:
        steps: list[dict[str, Any]] = _load_workflow()["jobs"]["coverage"]["steps"]
        return next(s for s in steps if s.get("name") == "Upload coverage to Codecov")

    def test_gated_on_repository_variable(self) -> None:
        condition = self._step()["if"]
        assert "vars.CODECOV_ENABLED == 'true'" in condition

    def test_authenticates_with_oidc_not_a_token(self) -> None:
        step = self._step()
        assert step["with"]["use_oidc"] is True
        assert "CODECOV_TOKEN" not in yaml.safe_dump(step)

    def test_uploads_only_the_produced_report(self) -> None:
        with_ = self._step()["with"]
        assert with_["disable_search"] is True
        assert with_["files"] == "./tmp/coverage.xml"

    def test_job_can_request_an_oidc_token(self) -> None:
        perms = _load_workflow()["jobs"]["coverage"]["permissions"]
        assert perms == {"contents": "read", "id-token": "write"}

    def test_callers_grant_id_token(self) -> None:
        """A called job cannot hold more than its caller grants."""
        workflows = Path(__file__).parent.parent / ".github" / "workflows"
        for name, job in (
            ("release.yml", "test"),
            ("testpypi.yml", "test"),
            ("ci-full-matrix.yml", "dispatch"),
        ):
            data = yaml.safe_load((workflows / name).read_text(encoding="utf-8"))
            granted = [data.get("permissions"), data["jobs"][job].get("permissions")]
            assert any(p and p.get("id-token") == "write" for p in granted), name


def _needs(job: dict[str, Any]) -> list[str]:
    """Return a job's ``needs`` as a list (GitHub accepts a string or a list)."""
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


class TestNeedsHelper:
    def test_string_becomes_list(self) -> None:
        assert _needs({"needs": "setup"}) == ["setup"]

    def test_list_stays_list(self) -> None:
        assert _needs({"needs": ["setup", "extra"]}) == ["setup", "extra"]

    def test_absent_is_empty(self) -> None:
        assert _needs({}) == []


def _coverage_needs_unreported(jobs: dict[str, Any]) -> list[str]:
    """Return coverage prerequisites that ci-complete does not also need."""
    return [n for n in _needs(jobs["coverage"]) if n not in _needs(jobs["ci-complete"])]


class TestCoverageJob:
    """Coverage runs in its own job, not in the test matrix (#1260)."""

    @staticmethod
    def _jobs() -> dict[str, Any]:
        jobs: dict[str, Any] = _load_workflow()["jobs"]
        return jobs

    def test_test_matrix_has_no_coverage_or_oidc(self) -> None:
        test = self._jobs()["test"]
        text = yaml.safe_dump(test)
        for forbidden in ("--cov", "codecov", "id-token", "permissions"):
            assert forbidden not in text, forbidden

    def test_test_matrix_runs_plain_tests_unconditionally(self) -> None:
        runs = [s for s in self._jobs()["test"]["steps"] if s.get("name") == "Run tests"]
        assert len(runs) == 1
        assert "if" not in runs[0]
        assert runs[0]["run"].startswith("uv run pytest")

    @pytest.mark.parametrize("name", ["coverage-part", "coverage"])
    def test_coverage_job_runs_on_newest_linux(self, name: str) -> None:
        job = self._jobs()[name]
        assert job["runs-on"] == "ubuntu-latest"
        assert "setup" in _needs(job)
        assert job["env"]["UV_PYTHON"] == "${{ needs.setup.outputs.newest }}"
        setup_py = next(s for s in job["steps"] if "setup-python" in str(s.get("uses")))
        assert setup_py["with"]["python-version"] == "${{ needs.setup.outputs.newest }}"

    def test_coverage_job_measures_coverage_and_reports_core(self) -> None:
        job = self._jobs()["coverage-part"]
        measured = next(s for s in job["steps"] if s.get("name") == "Run tests with coverage")
        assert "--cov" in measured["run"]
        # Without the explicit 0 pytest-cov would apply fail_under to one part's data.
        assert "--cov-fail-under=0" in measured["run"]
        assert measured["env"]["COVERAGE_DEBUG"] == "core"
        assert measured["env"]["COVERAGE_DEBUG_FILE"].startswith("tmp/")
        show = next(s for s in job["steps"] if s.get("name") == "Show the coverage core")
        assert show["if"] == "always()"
        assert "Using core=" in show["run"]

    def test_both_pytest_steps_print_durations(self) -> None:
        jobs = self._jobs()
        coverage_name = "Run tests with coverage"
        steps = [
            next(s for s in jobs["test"]["steps"] if s.get("name") == "Run tests"),
            next(s for s in jobs["coverage-part"]["steps"] if s.get("name") == coverage_name),
        ]
        for step in steps:
            assert "--durations=0" in step["run"], step["name"]
            assert "--durations-min=0.05" in step["run"], step["name"]

    @pytest.mark.parametrize("name", ["coverage-part", "coverage"])
    def test_coverage_job_skipped_on_full_matrix(self, name: str) -> None:
        assert "inputs.full_matrix" in self._jobs()[name]["if"]

    def test_coverage_needs_the_parts(self) -> None:
        assert "coverage-part" in _needs(self._jobs()["coverage"])

    def test_test_is_gated_on_has_tests(self) -> None:
        jobs = self._jobs()
        assert jobs["test"]["if"] == "${{ needs.setup.outputs.has_tests == 'true' }}"
        has_tests = jobs["setup"]["outputs"]["has_tests"]
        assert has_tests == "${{ steps.set-matrix.outputs.has_tests }}"

    def test_lint_runs_the_parts_guard(self) -> None:
        guard = next(s for s in _lint_steps() if s.get("name") == "Check the coverage parts")
        assert guard["run"] == "uv run pytest tests/test_coverage_parts.py"
        assert "!cancelled()" in guard["if"]

    def test_combine_names_exactly_the_matrix_parts(self) -> None:
        jobs = self._jobs()
        parts = jobs["coverage-part"]["strategy"]["matrix"]["part"]
        combine = next(
            s for s in jobs["coverage"]["steps"] if s.get("name") == "Combine the coverage data"
        )
        files = [f"tmp/coverage-parts/coverage-data-{part}/.coverage" for part in parts]
        assert combine["run"].split() == ["uv", "run", "coverage", "combine", *files]

    def test_coverage_data_upload_includes_the_hidden_file_and_requires_it(self) -> None:
        steps = self._jobs()["coverage-part"]["steps"]
        upload = next(s for s in steps if s.get("name") == "Upload the coverage data")
        assert upload["with"]["name"] == "coverage-data-${{ matrix.part }}"
        assert upload["with"]["path"] == ".coverage"
        assert upload["with"]["include-hidden-files"] is True
        assert upload["with"]["if-no-files-found"] == "error"

    def test_ci_complete_needs_coverage_and_accepts_skipped(self) -> None:
        job = self._jobs()["ci-complete"]
        assert "coverage" in job["needs"]
        script = job["steps"][0]["run"]
        assert 'coverage_result="${{ needs.coverage.result }}"' in script
        assert '"$coverage_result" != "skipped"' in script

    def test_every_coverage_need_is_a_ci_complete_need(self) -> None:
        assert _coverage_needs_unreported(self._jobs()) == []

    def test_extra_coverage_need_accepted_when_ci_complete_needs_it(self) -> None:
        jobs = {
            "coverage": {"needs": ["setup", "extra"]},
            "ci-complete": {"needs": ["setup", "coverage", "extra"]},
        }
        assert _coverage_needs_unreported(jobs) == []

    def test_coverage_need_missing_from_ci_complete_is_rejected(self) -> None:
        jobs = {
            "coverage": {"needs": ["setup", "extra"]},
            "ci-complete": {"needs": ["setup", "coverage"]},
        }
        assert _coverage_needs_unreported(jobs) == ["extra"]


class TestRunDiagnostics:
    """Timeouts, JUnit artifacts, a run summary and cache logging (#1329)."""

    @staticmethod
    def _jobs() -> dict[str, Any]:
        jobs: dict[str, Any] = _load_workflow()["jobs"]
        return jobs

    @staticmethod
    def _index(steps: list[dict[str, Any]], needle: str) -> int:
        return next(
            i
            for i, s in enumerate(steps)
            if needle in s.get("run", "") or needle in s.get("uses", "")
        )

    def test_every_job_has_a_timeout(self) -> None:
        for name, job in self._jobs().items():
            assert 1 <= job["timeout-minutes"] <= 60, name

    def test_junit_path_matches_across_steps(self) -> None:
        for name in ("test", "coverage-part"):
            steps = self._jobs()[name]["steps"]
            pytest_step = steps[self._index(steps, "uv run pytest")]
            summary = steps[self._index(steps, "junit_summary.py")]
            upload = steps[self._index(steps, "upload-artifact")]
            assert "--junitxml=tmp/junit.xml" in pytest_step["run"], name
            assert "tmp/junit.xml" in summary["run"], name
            assert upload["with"]["path"] == "tmp/junit.xml", name

    def test_upload_runs_after_failure_and_expires(self) -> None:
        for name in ("test", "coverage-part"):
            steps = self._jobs()[name]["steps"]
            upload = steps[self._index(steps, "upload-artifact")]
            assert upload["if"] == "always()", name
            assert "retention-days" in upload["with"], name
            assert upload["with"]["if-no-files-found"] == "warn", name

    def test_every_setup_uv_step_logs_its_cache_result(self) -> None:
        for name, job in self._jobs().items():
            steps = job["steps"]
            for i, step in enumerate(steps):
                if "setup-uv" not in step.get("uses", ""):
                    continue
                assert step["id"] == "setup-uv", name
                log = steps[i + 1]
                assert "steps.setup-uv.outputs.cache-hit" in log["env"]["CACHE_HIT"], name
                assert "uv cache hit:" in log["run"], name
                assert "uv run" not in log["run"], name
