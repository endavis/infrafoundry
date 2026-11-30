"""A path named in the docs should exist, or be a declared placeholder.

`test_markdown_links.py` resolves link *targets* and `test_instruction_pointers.py`
resolves quoted section references and command names. Neither looks at a path
written in backticks in prose, which is how four stale references survived
long enough to be found by a manual sweep (#773):

- `.claude/claude.md` -- named four times, wrong case, and one of them an
  instruction to *verify* a file that does not exist under that name;
- `docs/installation.md`, `docs/usage.md`, `docs/api.md` in the migration guide,
  all three moved when the documentation was reorganised;
- `.github/workflows/tests.yml`, a workflow the reader was told to create;
- `.github/copilot/settings.json`, a settings file neither this repo nor the
  Copilot CLI has.

The allowlist below is the interesting half. A doc legitimately names paths that
do not exist -- placeholders substituted during setup, files created at runtime,
worked examples. Each entry states which, so the list stays a set of decisions
rather than a pile of suppressions.

The configurator rewrites `__PACKAGE_NAME__` in docs, so the literal
`src/__PACKAGE_NAME__/` entry stops matching in a configured project (#1179).
`ALLOWED_PATTERNS` exempts, for any package name, only the pure worked-example
modules; real package paths such as `cli.py` stay checked.

Discovery is `doc_scan.committed_markdown_files()` -- git-tracked plus untracked-
but-not-ignored markdown -- rather than `rglob()` minus a hardcoded skip set. A
downstream project can also silence a path it deliberately did not adopt via
`.config/pyproject_template/sync-exclude.toml` (ADR-9026); upstream has no such
file, so that skip is a no-op here.

The repo-root `CHANGELOG.md` is not scanned (#1316): a changelog records paths as they
were at each release, so a later rename or removal leaves it naming files that no
longer exist. That holds for a hand-written changelog and a generated one alike.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tests.doc_scan import (
    committed_markdown_files,
    is_excluded,
    is_historical_record,
    load_sync_excludes,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

# A backticked path with a directory component and a known extension. Bare
# filenames ("run `configure.py`") are shorthand, not location claims, and are
# deliberately not checked.
DOCUMENTED_PATH = re.compile(r"`([A-Za-z0-9_./-]+\.(?:py|md|toml|yaml|yml|json|cfg|txt|sh))`")

# Allowlist entries that exist on a developer's machine but are never committed.
# They are exempt from the obsolescence check below: finding one on disk says
# nothing about whether a fresh checkout has it, and the whole point of listing
# them is that it does not.
NEVER_COMMITTED = frozenset({".claude/settings.local.json", "tmp/"})

# Paths that are allowed not to exist, and why.
ALLOWED: dict[str, str] = {
    # Substituted by configure.py when a project is created.
    "src/__PACKAGE_NAME__/": "package-name placeholder, substituted during setup",
    # Created at runtime, deliberately not checked in.
    ".config/pyproject_template/": "written by the management suite on first run",
    # Illustrative names in worked examples and templates.
    "path/to/": "generic example path",
    "src/generated/": "worked example in the rule-file READMEs (a downstream project)",
    "codegen/SKILL.md": "worked example in the rule-file READMEs",
    ".github/instructions/NAME.instructions.md": "a naming pattern, not a file",
    "tests/test_file.py": "generic example path",
    "tests/test_cache.py": "worked example in the AI walkthrough",
    "tests/test_farewell.py": "worked example in the add-a-feature tutorial",
    "tests/test_cli_farewell.py": "worked example in the add-a-feature tutorial",
    # Shorthand for a path under the user's home.
    "gh/hosts.yml": "shorthand for ~/.config/gh/hosts.yml",
    # Never committed, by policy. `.claude/settings.local.json` is blocked by the
    # `no-local-config` pre-commit hook; `tmp/` is generated output. Both exist on
    # a developer's machine and in no fresh checkout -- which is precisely why the
    # resolution below must not be satisfied by whatever happens to be on disk.
    ".claude/settings.local.json": "local config; the no-local-config hook blocks committing it",
    "tmp/": "generated artifacts and agent scratch space, gitignored",
    # AGENTS.md's before/after illustration of the temp-file convention.
    "/tmp/pr-body.md": "the 'wrong' half of the temp-file example",
    # Declared as future work.
    ".agents/skills.json": "Antigravity-side suppression, documented as planned",
    # Removed by #976; named in the ADR and consumer notes as what no longer exists.
    ".claude/commands/ghi-finalize.md": "historical reference to a file removed by #976",
    # InfraFoundry divergence (#1057): paths in a user's configuration repository,
    # named in walkthroughs that tell the reader to create or edit them.
    "envs/dev/resources/vms.yaml": "the tailscale-exit-node walkthrough's VM file",
    "envs/prod/resources/vms.yaml": "the tailscale-exit-node walkthrough's VM file",
    "envs/staging/settings.yaml": "created in the separate-config-repo walkthrough",
    ".github/workflows/deploy-infrastructure.yml": "created in the user's config repository",
    ".github/workflows/deploy.yml": "created in the user's infrastructure repository",
    "roles/webserver/": "role layout illustrated in example-config/roles/README.md",
    "roles/docker/": "role layout illustrated in example-config/roles/README.md",
    "roles/webapp/": "role layout illustrated in example-config/roles/README.md",
    "pyinfra/web.py": "a user's deploy module in the PyInfra runner example",
    "scripts/setup.sh": "package-relative event script in the infrastructure-packages example",
    "scripts/cluster-setup.sh": "package-relative event script in the ontap-cluster example",
    "proxmox/ontap-cluster/scripts/": "rewritten event script path in the ontap-cluster example",
    "envs/dev/proxmox/ontap-cluster/scripts/": "resolved event script path in the example",
    "infra-config/": "a separate configuration repository named in ADR-0016",
    "tests/unit/providers/opnsense/test_dhcp_validator.py": "named in ADR-0014 as deleted",
    "tests/integration/test_opnsense_nested_plan.py": "planned in ADR-0016's test plan",
    "src/infrafoundry/providers/opnsense/validators/firewall_validator.py": (
        "ADR-0015's file list; the validator is now firewall_rule_validator.py"
    ),
    # Template-owned test (ADR-9017, TEMPLATE_OWNED_TEST_FILES): it lives in
    # pyproject-template and is never copied into a project made from it (#1208).
    "tests/template/test_utils.py": "template-owned test named in ADR-9017, absent here",
    "components/system_hostname.py": "named in ADR-0014 as removed (#1244)",
    "validators/_secrets.py": "named in ADR-0014 as removed (#1244)",
}

# Package-agnostic exemptions, as compiled regex -> reason. These are worked
# examples that exist in no project, whatever its package is named.
ALLOWED_PATTERNS: dict[re.Pattern[str], str] = {
    re.compile(r"src/[A-Za-z0-9_]+/(?:cache|farewell|provider)\.py"): (
        "worked-example modules in the tutorials, in any package name"
    ),
    # Built from two pieces: configuration rewrites the literal word, which would turn
    # this pattern into one for the new package while the skill still names the old one.
    re.compile(r"src/" + "package" + r"_name/(?:__init__|core)\.py"): (
        "the deprecate-api skill's example paths; configuration renames the package (#1269)"
    ),
    re.compile(r"tests/template/test_(?:utils|utils_properties|check_template_updates)\.py"): (
        "template-owned tests the ADRs name; configuration sheds them (ADR-9017, #1269)"
    ),
}


# InfraFoundry divergence (#1057): dated records and design proposals. They name
# paths as they stood when written (or as proposed), and rewriting them would
# falsify the record.
HISTORICAL: dict[str, str] = {
    "CHANGELOG.md": "release notes describe the tree at each release",
    "docs/validation/": "dated validation reports (2025-12-23)",
    "docs/testing/TESTING_MAINTENANCE_REPORT.md": "dated test maintenance report",
    "docs/plugin_system/": "plugin-system design proposals for packages not yet built",
    "docs/architecture/plans/": "refactor plans written against the pre-refactor layout",
    "docs/development/opnsense-spike-": "spike findings; the spike code was removed",
}

# InfraFoundry divergence (#1057): besides the repo root and the doc's own
# directory, a path may be written relative to the package (`core/events/`), to a
# provider package (`services/kea_dhcp.py` in OPNsense docs), or to the example
# config repository (`envs/oci-k3s/settings.yaml`).
_SHORTHAND_BASES = (
    REPO_ROOT / "src" / "infrafoundry",
    *sorted((REPO_ROOT / "src" / "infrafoundry" / "providers").glob("*/")),
    REPO_ROOT / "example-config",
)


def _is_historical(doc: Path, root: Path = REPO_ROOT) -> bool:
    """Whether *doc* is a dated record or proposal listed in HISTORICAL."""
    return doc.relative_to(root).as_posix().startswith(tuple(HISTORICAL))


def _resolves(doc: Path, raw: str, root: Path = REPO_ROOT) -> bool:
    """Whether *raw* names an existing path from any base it may be written against."""
    bases = (root, doc.parent, *_SHORTHAND_BASES)
    return any((base / raw).exists() for base in bases)


def _markdown_files(root: Path = REPO_ROOT) -> list[Path]:
    # The root CHANGELOG.md is a historical record of paths as they were at each
    # release, so it is never scanned (#1316).
    return [doc for doc in committed_markdown_files(root) if not is_historical_record(doc, root)]


def _is_allowed(raw: str) -> bool:
    return any(raw.startswith(prefix) or raw == prefix for prefix in ALLOWED) or any(
        pattern.fullmatch(raw) for pattern in ALLOWED_PATTERNS
    )


def _documented_paths(root: Path = REPO_ROOT) -> list[tuple[Path, str]]:
    """Return (doc, path) for every backticked path that claims a location."""
    found: list[tuple[Path, str]] = []
    for doc in _markdown_files(root):
        for match in DOCUMENTED_PATH.finditer(doc.read_text(encoding="utf-8", errors="replace")):
            raw = match.group(1)
            if "/" not in raw:
                continue  # bare filename: shorthand
            if raw.startswith(("http", "~", "{")) or "<" in raw or "*" in raw:
                continue
            found.append((doc, raw))
    return found


def _unallowed_missing(
    pairs: list[tuple[Path, str]], excludes: list[str], root: Path = REPO_ROOT
) -> set[str]:
    """Return "<doc>: <raw>" for every pair that is missing, unallowed and unexcluded."""
    return {
        f"{doc.relative_to(root)}: {raw}"
        for doc, raw in pairs
        if not _is_historical(doc, root)
        and not _is_allowed(raw)
        and not is_excluded(raw, excludes)
        and not _resolves(doc, raw, root)
    }


def test_documented_paths_exist() -> None:
    """A path in backticks should resolve, be a declared placeholder, or be excluded.

    A downstream project lists in `.config/pyproject_template/sync-exclude.toml`
    (ADR-9026) the upstream-only paths it did not adopt -- such a path is never
    committed there, so it would otherwise be reported as missing documentation
    forever. Upstream has no such file, so `load_sync_excludes` returns `[]` and
    this check is exactly as strict as before.
    """
    excludes = load_sync_excludes(REPO_ROOT)
    missing = sorted(_unallowed_missing(_documented_paths(), excludes))
    assert not missing, (
        "documentation names paths that do not exist:\n  "
        + "\n  ".join(missing)
        + "\nFix the path, or add it to ALLOWED with the reason it is not a real file."
    )


def test_excluded_missing_target_is_skipped(tmp_path: Path) -> None:
    """A missing target matching sync-exclude.toml must not be reported."""
    doc = tmp_path / "readme.md"
    pairs = [(doc, "docs/template/manage.md")]

    assert _unallowed_missing(pairs, ["docs/template/**"], root=tmp_path) == set()


def test_non_excluded_missing_target_still_fails(tmp_path: Path) -> None:
    """The same missing target, without a matching exclude, is still reported.

    Pins that the skip above fires *because* of the exclude pattern, not because
    the check stopped looking for missing targets altogether.
    """
    doc = tmp_path / "readme.md"
    pairs = [(doc, "docs/template/manage.md")]

    assert _unallowed_missing(pairs, [], root=tmp_path) == {"readme.md: docs/template/manage.md"}


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _init_repo(root: Path) -> None:
    _git(["init", "--quiet"], root)
    _git(["config", "user.email", "test@example.com"], root)
    _git(["config", "user.name", "Test"], root)


def test_the_scanner_skips_worktrees(tmp_path: Path) -> None:
    """Each worktree under `worktrees/` is a full copy of the repository (#854).

    Its docs name paths relative to itself, and a check run from the main
    checkout must not also judge every copy. `worktrees/` is gitignored
    (mirroring the real `.gitignore`), so the git-based scan drops it without
    a hardcoded skip list.
    """
    _init_repo(tmp_path)
    (tmp_path / ".gitignore").write_text("/worktrees/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "kept.md").write_text("# Kept\n", encoding="utf-8")
    copy = tmp_path / "worktrees" / "feat" / "42-add-export" / "docs"
    copy.mkdir(parents=True)
    (copy / "index.md").write_text("# Copy\n", encoding="utf-8")

    assert _markdown_files(tmp_path) == [tmp_path / "docs" / "kept.md"]


def test_changelog_naming_a_missing_path_is_not_reported(tmp_path: Path) -> None:
    """The root CHANGELOG.md is skipped, but the same text elsewhere is still reported (#1316)."""
    _init_repo(tmp_path)
    entry = "- moved `query/__init__.py` away\n"
    (tmp_path / "CHANGELOG.md").write_text(entry, encoding="utf-8")
    (tmp_path / "notes.md").write_text(entry, encoding="utf-8")

    pairs = _documented_paths(tmp_path)

    assert _unallowed_missing(pairs, [], root=tmp_path) == {"notes.md: query/__init__.py"}


def test_the_scanner_reads_something() -> None:
    """Guard against the assertion above passing on an empty scan.

    Deliberately not a threshold on the count: a downstream project has fewer
    docs than the template, and a test that fails because a project is smaller
    is the portability trap this repo warns adopters about. What matters is that
    the regex finds paths *and* that resolution works, so a scan of real files
    could report a real miss.
    """
    found = _documented_paths()
    assert found, "no documented paths found at all; the regex is not matching"
    resolved = [
        raw for doc, raw in found if (REPO_ROOT / raw).exists() or (doc.parent / raw).exists()
    ]
    assert resolved, "no documented path resolved; resolution is broken, not the docs"


def test_allowlist_entries_are_still_needed() -> None:
    """An allowlist entry for a path that now exists is a suppression to drop."""
    stale = sorted(
        prefix
        for prefix in ALLOWED
        if not prefix.endswith("/")
        and prefix not in NEVER_COMMITTED
        and (REPO_ROOT / prefix.lstrip("/")).exists()
    )
    assert not stale, (
        f"these paths exist now, so their allowlist entries are obsolete: {stale}. "
        "Remove them, so the list keeps meaning 'deliberately not a file'."
    )


def test_every_allowlist_entry_carries_a_reason() -> None:
    """The list is decisions, not suppressions."""
    for prefix, reason in ALLOWED.items():
        assert reason.strip(), f"{prefix} is allowlisted without a reason"
    for pattern, reason in ALLOWED_PATTERNS.items():
        assert reason.strip(), f"{pattern.pattern} is allowlisted without a reason"


def test_configured_package_worked_examples_are_allowed() -> None:
    """After configuration the placeholder is gone; worked examples stay exempt (#1179)."""
    for name in ("cache", "farewell", "provider"):
        assert _is_allowed(f"src/mypkg/{name}.py")


def test_configured_package_real_paths_are_still_checked(tmp_path: Path) -> None:
    """Only the worked-example modules are exempt, not the whole package."""
    doc = tmp_path / "readme.md"
    pairs = [(doc, "src/mypkg/cli.py"), (doc, "src/mypkg/cache.py")]

    assert _unallowed_missing(pairs, [], root=tmp_path) == {"readme.md: src/mypkg/cli.py"}


def test_never_committed_entries_are_allowlisted() -> None:
    """Every never-committed exemption must also carry a reason in ALLOWED.

    `NEVER_COMMITTED` only suppresses the obsolescence check. If an entry drifts
    out of `ALLOWED` it would stop being exempt from the existence check while
    still looking handled, so the two lists are held together.
    """
    for prefix in NEVER_COMMITTED:
        assert prefix in ALLOWED, f"{prefix} is exempt from staleness but not allowlisted"


def test_paths_shed_or_renamed_by_configuration_are_allowed() -> None:
    """A configured project lacks these, and the docs that ship still name them (#1269)."""
    for raw in (
        "src/package" + "_name/__init__.py",
        "src/package" + "_name/core.py",
        "tests/template/test_utils.py",
        "tests/template/test_utils_properties.py",
        "tests/template/test_check_template_updates.py",
    ):
        assert _is_allowed(raw), raw


def test_other_template_paths_are_still_checked() -> None:
    """The exemptions are exact, not a blanket over `tests/template/` or the placeholder package."""
    assert not _is_allowed("tests/template/test_other.py")
    assert not _is_allowed("src/package" + "_name/cli.py")
