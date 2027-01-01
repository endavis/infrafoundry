---
title: "pyproject-template Divergences"
description: "Which template files InfraFoundry never adopts, owns, hand-merges or has deferred"
audience:
  - contributors
tags:
  - development
---

# pyproject-template Divergences

InfraFoundry was bootstrapped from [pyproject-template](https://github.com/endavis/pyproject-template)
and periodically syncs from it. This document codifies the files InfraFoundry
intentionally does **not** adopt from upstream, so every sync PR does not
re-litigate the same decisions.

## When to consult this document

- **Reviewing a sync PR** (typically titled `chore: sync from pyproject-template …`):
  use the categories below to decide whether a changed file should be adopted
  verbatim, skipped, or hand-merged.
- **Proposing upstream changes**: if a divergence is permanent, record it here
  rather than in a PR comment that gets lost in history.

## How to update this document

Edit it in a **separate PR** with a `docs:` commit. Do not silently expand the
skip-list inside a sync PR — that hides the decision. The divergence list is a
deliberate policy artifact; additions deserve review on their own merits.

The programmatic skip-list lives at
`.config/pyproject_template/sync-exclude.toml` and is consumed by
`manage.py check` to silence Category 1 entries from the actionable drift
list. **Category 1 changes must land in both that toml file and this doc in
the same PR**, so the human-readable rationale stays in lockstep with the
machine-readable rules. (The mechanism uses a separate file from
`settings.toml` because `SettingsManager.save()` rewrites that one on every
sync and would clobber user-managed entries.)

> **Scope note:** by omission, every file not mentioned in one of the three
> categories below is adopted verbatim from upstream. There is no explicit
> "adopt" list — keeping the doc small is the point.

## 1. Template-skeleton files (never adopt)

These files exist upstream as part of the generic skeleton a new project would
start from. InfraFoundry is a real project with its own package structure,
tests, and documentation; upstream changes to these files should always be
skipped.

The entries below are encoded as glob patterns in
`.config/pyproject_template/sync-exclude.toml` so `manage.py check` reports
them on a separate "Skipped per project policy" summary line and does not
include them in actionable drift.

### Skeleton source code
- `src/package_name/` — skeleton package. InfraFoundry's package lives at
  `src/infrafoundry/`.
- `examples/api/` — skeleton FastAPI example.
- `examples/basic_usage.py`, `examples/advanced_usage.py`,
  `examples/cli_usage.py` — skeleton usage examples. InfraFoundry ships
  `blueprints/` instead.

### Skeleton tests
- `tests/test_cli.py`, `tests/test_core.py`, `tests/test_logging.py`,
  `tests/test_example.py` — skeleton tests for the placeholder package.
- `tests/benchmarks/test_bench_core.py`,
  `tests/benchmarks/test_bench_logging.py` — benchmarks for the skeleton
  package.
- `tests/template/test_properties.py` — property tests for the skeleton
  package's `greet`.
- `tests/template/test_check_template_updates.py` — template-owned (ADR-9017)
  and never adopted; excluded so the documented-path test accepts ADR-9026
  naming it (#1169).

> **Note on `tests/template/`:** this directory is **not** blanket-skipped.
> Upstream uses it for tests that exercise the `tools/pyproject_template/*`
> and `tools/doit/*` modules — modules we keep and use. Tests in this
> directory are evaluated per-file: skeleton-package tests (listed above)
> stay out of the tree; tests that cover modules we ship are adopted.
> Upstream additions to this directory surface as actionable drift in
> `manage.py check` and require an explicit per-file adopt-or-exclude
> decision.

### Skeleton documentation
- `docs/examples/api.md`, `docs/examples/add-a-feature.md` — skeleton example
  docs.
- `docs/usage/basics.md`, `docs/usage/cli.md` — skeleton usage docs. Superseded
  by InfraFoundry's `docs/usage/`.
- `docs/reference/api.md` — auto-generated API reference for the skeleton
  package.
- `docs/template/` — upstream documentation about the template project itself
  (bootstrap, migration, updates).
- `docs/deployment/development.md`, `docs/deployment/production.md` — generic
  deployment docs that do not apply to an infrastructure tool.
- `docs/getting-started/installation.md` — generic install doc. InfraFoundry's
  `docs/getting-started/setup-guide.md` is the real entry point.
- `docs/development/extensions.md`,
  `docs/development/install-tools-framework.md`,
  `docs/development/tooling-roles.md` — skeleton/meta docs about the
  template's own tooling choices.
  (`docs/development/dependabot-automerge.md` and `docs/development/github-repository-settings.md`
  were excluded here until #1054: adopted tests and docs now read or link them.)
- `docs/TABLE_OF_CONTENTS.md` — skeleton table of contents. Superseded by the
  mkdocs-generated nav.

### Opt-in AI hooks
- `tools/hooks/ai/cbm-*`, `tools/hooks/ai/context-mode-*` and their
  `tests/test_hook_cbm_*.py` / `tests/test_hook_context_mode_*.py` tests —
  opt-in token-efficiency hooks InfraFoundry does not use (#1169).

### Other
- `LICENSE` — InfraFoundry ships its own license; never overwrite.
- `README.template.md` — the README template for newly generated projects
  (#1169).
- `.github/workflows/nightly-matrix.yml` — upstream's nightly all-OS CI run;
  InfraFoundry CI is Linux-only per
  [ADR-0001](../decisions/0001-linux-only-ci-testing.md), and `all_os` adds
  no operating systems in `ci.yml`, so a nightly all-OS run would repeat the
  full-matrix label's Linux run (#1233).

## 2. Infrafoundry-specific files (upstream changes never apply)

These files exist only in InfraFoundry. They are listed here so reviewers know
not to ask "should we sync this?" — there is nothing to sync from.

- `src/infrafoundry/` — the actual framework code.
- `blueprints/` — infrastructure blueprints.
- `.github/actions/install-age-sops/` — composite action that installs pinned,
  checksum-verified age and sops for `ci.yml`, `mutation.yml` and
  `daily-check.yml` (#1105).
- `tools/lint_blueprint_portability.py` — custom linter enforcing the
  blueprint-script portability contract.
- `tools/mutation_shards.py` — splits the package's mutants into the shards
  of the weekly mutation run, by the times in mutmut's stats (#1786, #2164).
- `tools/mutation_diffs.py` and `tests/test_mutation_diffs.py` — write the
  diffs of all surviving mutants in one process (#2164).
- `tools/coverage_parts.py` and `tests/test_coverage_parts.py` — split the CI
  coverage run into parallel parts, and guard the split (#2165).
- `docs/development/blueprint-script-portability.md` — the contract the linter
  enforces.
- `docs/development/implementing-providers.md`,
  `docs/development/implementing-runners.md`,
  `docs/development/implementing-secret-providers.md`,
  `docs/development/manager-patterns.md`,
  `docs/development/event-system.md`,
  `docs/development/credential-loader-system.md`,
  `docs/development/runner-protocol-quick-reference.md` — framework-specific
  developer guides.
- InfraFoundry-authored ADRs under `docs/decisions/` (files numbered
  `0001–0012`). Upstream ships its own ADRs in the `9000-` series under the
  same directory; those are adopted verbatim. See ADR-9016 for the two-series
  convention.

Note: `tools/doit/quality.py` is an upstream file but contains an
infrafoundry-specific task (`task_code_lint_blueprints()`). See category 3.

## 3. Files that require hand-merge every sync

These files mix upstream skeleton content with InfraFoundry customization. They
cannot be adopted blindly and cannot be skipped blindly — each sync must
manually reconcile the two. For each, the "spot-check" column names the
customization a reviewer must verify survived the merge.

| File | Spot-check |
| :--- | :--- |
| `AGENTS.md` | Preserves InfraFoundry-specific CLI command tables, architecture sections, and the `foundry` CLI reference. In "Security Review Findings", an advisory for a package (`src/`) finding is closed after the release without publishing it; upstream publishes it (#2160). |
| `.github/SECURITY.md` | Upstream's text with these changes. Unlike upstream, an advisory for a package (`src/`) finding is closed after the release without publishing it: step 5 of "The package" and the matching line of the disclosure policy (#2160). Reports go only through private vulnerability reporting, with this repository's form link and no email address; reporters are credited in "Hall of Fame", not in published advisories; "Supported Versions" names the latest `main` instead of a version table (#2172). |
| `.claude/CLAUDE.md` | Preserves InfraFoundry TodoWrite rules, workflow mandates, and the `@../AGENTS.md` import. |
| `.claude/settings.json` | Preserves project-specific permissions, hooks, and environment variables. Matches upstream since #1169, which dropped the committed `bash-ban-raw-tools` wiring along with the hook (endavis/pyproject-template#1038). |
| `.github/CONTRIBUTING.md` | Preserves InfraFoundry branching/commit conventions and the issue-driven workflow description. |
| `.gitignore` | Preserves entries for `generated/` and `/generated` (the symlink `doit worktree_create` makes, #1716), state DB paths, `infra-config/`, and other InfraFoundry-specific artifacts. |
| `.envrc` | Preserves `INFRAFOUNDRY_*` environment variables and direnv layout specific to the framework. Like upstream since #1208, it no longer sets `UV_CACHE_DIR`: uv uses its shared default cache. After loading `.envrc.local` it loads the config repo's `infrafoundry.env` between `# >>> infrafoundry.env loader` and `# <<< infrafoundry.env loader` markers (#1798), and `tests/test_envrc_config_env.py` runs that block, so a sync that drops it fails `doit code_check`. A second marked block, `# >>> sops age key default`, defaults `SOPS_AGE_KEY_FILE` to the config repo's `secrets/age.key` (#1802), guarded the same way by `tests/test_envrc_age_key.py`. |
| `.pre-commit-config.yaml` | Preserves InfraFoundry-specific hooks (blueprint linter, commit-msg format) alongside upstream quality hooks, and the `check-yaml` `exclude` that skips Jinja2 blueprint resource templates (every `blueprints/**/*.yaml` except `blueprint.yaml`) (#1096). |
| `CHANGELOG.md` | InfraFoundry owns this — never replaced, only appended. |
| `README.md` | The user entry point: what InfraFoundry is, providers and features, quick start, core concepts, the everyday command flow and a map of `docs/`. The template's contributor sections (development setup, releases, tasks, tests, code quality, AI agents) live in `docs/development/` instead (#1582), so a sync must not restore them. |
| `dodo.py` | Preserves InfraFoundry-specific task imports. |
| `mkdocs.yml` | Preserves the InfraFoundry nav tree (Providers, Runners, Configuration, etc.). |
| `pyproject.toml` | Preserves the `[tool.pyproject-template.worktree] shared = ["generated"]` setting (#1716), the `[tool.pyproject-template.doit-naming] extra-targets = ["infra"]` setting for the local `infra_plan`, `infra_apply` and `infra_destroy` tasks (#2003; without it `tests/template/test_doit_naming.py` fails on them), project name, dependencies, CLI entry points, and mypy/ruff overrides specific to InfraFoundry: `disallow_any_generics = true` globally with an override that turns it off for template-owned tooling (as upstream has it), the `agent_roster` import override, the InfraFoundry vulture `ignore_names` entries, and the `[tool.mutmut]` `also_copy` (`blueprints/`, `docs/` (#1722), `example-config/`) and `do_not_mutate` (`src/infrafoundry/core/protocols.py`) keys and the `--deselect` of the two source-parsing OPNsense endpoint-literal guard tests in `pytest_add_cli_args` (#1722, #2160), checked by `tests/test_mutmut_project_paths.py` (#1108). Also the `[tool.ruff.per-file-target-version]` table, which keeps scripts run by the system `python3` parseable on Python older than 3.14 (#2156), checked by `tests/test_system_python_syntax.py`. Also `[tool.package_coverage] fail_under = 90` instead of upstream's 80 (#2160). |
| `tests/conftest.py` | Preserves InfraFoundry-specific fixtures (`mock_config_manager`, `mock_config_dir`, sample resource fixtures, etc.) alongside upstream's `mock_subprocess` fixture. |
| `tests/template/test_doit_quality.py` | Preserves the local-only `lint_blueprints` entry in the `task_check` dependency set and `TestTaskLintBlueprints`. The mypy scope assertions match upstream since #1056. |
| `tests/test_documented_paths.py` | Preserves the `HISTORICAL` exemptions for dated records (`_is_historical`), the package/provider/example-config shorthand bases (`_resolves`), the InfraFoundry `ALLOWED` entries for config-repo walkthrough paths (#1057), and an `ALLOWED` entry for the template-owned `tests/template/test_utils.py` that ADR-9017 names (#1208). The sync-exclude skip and committed-files-only scan come from upstream's `tests/doc_scan.py` since #1169 (ADR-9026). |
| `tests/test_markdown_links.py`, `tests/test_instruction_pointers.py`, `tests/test_doc_scan.py` (and `tests/test_documented_paths.py`) | Import `from tests.doc_scan import ...` instead of upstream's bare `from doc_scan import ...`: `tests/` is a package here, so mypy cannot resolve the bare name, and an `ignore_missing_imports` override would leave the `doc_scan` calls untyped (#1169). |
| `.github/workflows/mutation-start.yml` | Adds the Terraform and age/sops installs of `mutation.yml`, a 60-minute limit instead of 30 (#2160). Runs daily on `main` and by hand, and on a pull request only for a change to the check itself, cancelling a run in progress only there; adds a `report` job that opens or updates an issue when the check fails on `main` (#2166). Sets `MUTATION_MEMORY_LIMIT_MB: "4096"` in the `start` job's `env:`, since the selected suite runs close to the 2 GB default; `tests/test_mutmut_project_paths.py` keeps it equal to the one in `mutation.yml` (#2167). |
| `tests/test_docs_dev_sync.py`, `tests/test_doc_commands_and_imports.py`, `tests/test_hook_loader.py`, `tests/test_hook_block_dangerous_commands.py`, `tests/test_hook_dangerous_command_matrix.py`, `tests/test_implement_issues_skill.py`, `tests/test_doc_doit_commands.py` | Import `from tests.doc_scan`, `from tests.hook_loader` and `from tests.test_merge_pr_skill` instead of upstream's bare names, for the same reason as the `doc_scan` row above (#1736, #1807, #2160). Upstream's fix for endavis/pyproject-template#1351 keeps the bare names and relies on a global `ignore_missing_imports = true`, which InfraFoundry does not set, so the rewrite stays. |
| `tests/test_mutation_start_workflow.py` | Replaces upstream's comparison of the `paths:` filter with `[tool.mutmut]` (`missing_paths` and its tests) and its trigger and permission tests with tests of the three triggers, the concurrency rule and the `report` job, whose script runs with a stubbed `gh` (#2166). |
| `tests/test_hook_dangerous_command_matrix.py` | Preserves `dict[str, Any]` in the case-table annotations, which local `disallow_any_generics` requires. |
| `docs/development/doit-tasks-reference.md` | Upstream's text since #1208, with InfraFoundry's frontmatter, `lint_blueprints` in the `check` description, `src/infrafoundry/_version.py` for the placeholder, a local `[tool.vulture]` note in place of the link to upstream's coding-standards dead-code section (absent here), and an "InfraFoundry Tasks" section and category row for the tasks only this project has (`plan`, `apply`, `destroy`, `lint_blueprints`, `test_integration`, the `install_*` system-tool installers). |
| `docs/development/ci-cd-testing.md` | Upstream's text, localized: Linux-only platforms (ADR-0001), coverage of `infrafoundry`, the Terraform/OpenTofu/age/sops installs and Codecov upload, `doit code_lint_blueprints` in the `lint` row (checked by `tests/test_ci_jobs_doc.py`), the strict docs build, the `check-commit-issue-ref` hook row, no hook-skipping tip, and upstream issue numbers written as `endavis/pyproject-template#NNN` (#1057). |
| `tests/test_docs_frontmatter.py` | Preserves the `dict[str, Any]` return type on `_frontmatter`, which local `disallow_any_generics` requires (#1057). |
| `tools/doit/quality.py` | Preserves `task_code_lint_blueprints()` (named `lint_blueprints` before #1807) and its place in `code_check`'s dependencies. |
| `tools/doit/install_tools.py` | Preserves age/sops/terraform/opentofu installer tasks. |
| `tools/doit/git.py` | Adds `[tool.pyproject-template.worktree].shared` (#1716): `_read_worktree_names` (shared by `_project_rebuildable`), `_project_shared`, `_link_shared` in `doit worktree_create`, and the shared-link exemption in `_worktree_leftovers`. Upstream does not have it; a sync would drop the symlink to the main checkout's `generated/`. |
| `tests/template/test_doit_git.py` | Preserves `TestProjectShared`, `TestLinkShared` and the shared-link removal tests for the `tools/doit/git.py` change (#1716). Their `_commit_ignore` helper rebases the `git_template` branch onto the `.gitignore` commit, since upstream's session fixture creates the branch before the test runs (#1736). |
| `tests/test_ci_workflow.py` | Leaves out upstream's `TestOsMatrix` and `TestWindowsDoitTasks`, which assert Windows and macOS matrix entries and the Windows doit step order: CI is Linux-only (ADR-0001) (#1736, #2015). Adds the checks of the split coverage jobs: `coverage-part` in the job lists and the measuring, timeout and JUnit tests, the `has_tests` rules of `ci-complete`, the combine step, the data upload and the `lint` guard (#2165). |
| `tests/test_workflow_scripts.py` | Upstream's file, with the four `test_matrix_*` tests changed to expect Linux-only entries (ADR-0001, #2015): a single version gives one `ubuntu-latest` entry, two versions give two, many versions keep the bookends only (2 entries, not 3), and a single version with `full_matrix` and `all_os` gives one entry, not three (renamed `test_matrix_for_a_single_version_with_all_os_adds_no_other_os`). A comment above them says why. `_matrix` takes an optional event name, and two added tests cover which versions a pull request leaves to the coverage jobs (#2165). |
| `tests/test_workflow_gates.py` | Upstream's file, unchanged (#2015). |
| `tools/doit/testing.py` | Preserves `--cov=infrafoundry` coverage target. |
| `tools/doit/ci.py` and `tests/template/test_doit_ci.py` | `download_junit` merges the `-part-<n>` artifacts of a split run under one name, with a test for it (#2165). |
| `tools/package_coverage.py` | The module docstring says that CI runs it on the data combined from the `coverage-part` jobs (#2165). |
| `tests/test_package_coverage.py` | `test_ci_coverage_job_runs_the_package_check_after_the_tests` expects the tests in `coverage-part` and the package check right after the combined gate in `coverage` (#2165). |
| `tests/test_hypothesis_profiles.py` | Also requires the `ci` profile in the `coverage-part` job (#2165). |
| `.github/workflows/ci.yml` | Preserves the Linux-only `runs-on: ubuntu-latest` (ADR-0001), the Terraform/OpenTofu install steps, the age/sops install through `.github/actions/install-age-sops` (#1105), the `INFRAFOUNDRY_SKIP_SOPS_CHECK` and `HYPOTHESIS_PROFILE` env vars, the Codecov upload step, the sparse-checkout of `python-versions.json`, the `doit code_lint_blueprints` lint step, and no Windows doit steps. The `setup` matrix script, the `full_matrix` and `all_os` inputs, the `ci-complete` checks and the `junit-test-<os>-<python>` artifact name are upstream's (#2015), with one change: the matrix is Linux-only ([ADR-0001](../decisions/0001-linux-only-ci-testing.md)). Every `include` entry is `ubuntu-latest`, and the Windows entry on the newest version and the all-OS entries are gone. `all_os` keeps its upstream effect on the versions (with `full_matrix`, every version from oldest through newest instead of only the middle ones) so `ci-full-matrix.yml` passes `all_os: true` as upstream does, but adds no OS; the input descriptions say so. The `test` job keeps `runs-on: ubuntu-latest` instead of `${{ matrix.os }}`. The tool installs run in both the `test` and `coverage-part` jobs. The coverage run is split into `coverage-part` jobs whose data the `coverage` job combines; on a pull request `setup` drops the newest version from the `test` matrix and sets `has_tests`, which gates `test`; `lint` runs the split's guard; and `ci-complete` checks `coverage-part` and accepts a skipped `test` only as described in [CI/CD Testing](ci-cd-testing.md#how-the-coverage-run-is-split) (#2165). Verbatim adoption from upstream loses all of these — pulled forward from a sync miss in PR #836. |
| `.github/repo-settings.toml` | Holds this repository's live settings where they differ from upstream: no `[pages]` table (`[actions]` is upstream's), and repository admins may bypass the `main` ruleset always instead of on pull requests only (#2014, #2084). The required checks are upstream's; `tests/test_required_checks.py` keeps them. |
| `.github/workflows/daily-check.yml` | Preserves the Terraform/OpenTofu install steps and the age/sops install through `.github/actions/install-age-sops` before `doit code_check`, matching `ci.yml`. Upstream installs only Python and uv, so without them the scheduled check fails on the tests that run `terraform` and `age-keygen` (#1095). |
| `.github/workflows/mutation.yml` | Preserves the age/sops install through `.github/actions/install-age-sops`, which pins both versions and checks each download's SHA-256 (#1105). Gives the `Run mutmut` step 180 minutes instead of 120, since a full run outgrew the old limit (#1116), and each `mutate` job 210 minutes instead of 240 (#2164). The "No mutant was checked" failure looks at the shard's own mutants and names how many it lists (#2160). Splits the run into 10 matrix shards chosen by `tools/mutation_shards.py`, adds a `merge` job that combines their results, and scores killed mutants over the tested ones only, leaving out `not checked` (#1786). Upstream's `report` job, which keeps the surviving-mutants issue, reads the `mutation-results` artifact that only `merge` uploads here, so it needs `[mutate, merge]` and runs only when both succeed; `tests/test_mutation_workflow.py` checks that wiring instead of upstream's `needs: mutate` (#1807). Adds a `prepare` job that generates the mutants, runs the stats, writes the split and hands `mutants/` to the shards, and runs `report` on `main` only (#2164). Upstream's **Gather survivor diffs** step runs in each shard, calling `tools/mutation_diffs.py` instead of `mutmut show` per mutant (#2164), and `merge` concatenates the shards' `mutmut-diffs.txt` into the combined artifact that `report` passes to `--diffs` (#2003). Sets `MUTATION_MEMORY_LIMIT_MB: "4096"` in the `env:` of the `prepare` and `mutate` jobs, since the selected suite runs close to the 2 GB default; `tests/test_mutmut_project_paths.py` keeps it equal to the one in `mutation-start.yml` (#2167). |

When reviewing a sync PR that touches any of the above, scroll through the diff
with the spot-check note in mind. If the customization is missing from the
proposed change, the merge lost it — push back and ask for a rework.

## 4. Temporarily deferred files

Unlike the categories above, these files **will** be adopted — just not in the
current sync phase. Sync-tracker #673 completed in Phase E (issue #678); no
files are currently deferred. Future deferrals should be logged here with a
pointer to the follow-up issue.
