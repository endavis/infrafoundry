"""The source distribution holds the package and its metadata, not the repository (#1525).

Without a ``[tool.hatch.build.targets.sdist]`` table hatchling packed nearly every
tracked file: tests, docs, ``tools/``, agent configuration, workflows and the lock
file. These tests build the real sdist and check its member names, then build a wheel
from that sdist and compare it with a wheel built from the tree, so a file the
include list drops cannot slip past unnoticed.

The build runs from a snapshot (``_snapshot_source_tree``), never in place, so the
version hook's write to ``src/<package>/_version.py`` stays out of the source tree
(#937). The build backend is fetched by ``uv build``; with no network and no cached
backend the tests skip rather than fail.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pytest

from tools.doit.build import _snapshot_source_tree

REPO_ROOT = Path(__file__).resolve().parents[1]

# Files hatchling adds to every sdist whatever the include list says.
ALWAYS_ADDED = {".gitignore", "PKG-INFO"}

_NETWORK_FAILURE = re.compile(
    r"failed to fetch|error sending request|dns error|could not connect|"
    r"network|connection (?:refused|reset|timed out)|offline",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Builds:
    """Where the builds landed and what the sdist holds."""

    package_path: str
    sdist_names: list[str]
    tree_wheel: Path
    sdist_wheel: Path


def _pyproject() -> dict[str, object]:
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)


def _hatch_target(name: str) -> dict[str, list[str]]:
    tool: dict[str, object] = _pyproject()["tool"]  # type: ignore[assignment]
    hatch: dict[str, object] = tool["hatch"]  # type: ignore[assignment]
    build: dict[str, object] = hatch["build"]  # type: ignore[assignment]
    targets: dict[str, dict[str, list[str]]] = build["targets"]  # type: ignore[assignment]
    return targets[name]


def _package_path() -> str:
    """The package directory, from the wheel target, e.g. ``src/infrafoundry``."""
    return str(_hatch_target("wheel")["packages"][0]).replace("\\", "/").rstrip("/")


def _build(args: list[str], cwd: Path, out: Path) -> Path:
    """Run `uv build`, return the one file it wrote; skip when the backend is unreachable."""
    result = subprocess.run(
        ["uv", "build", *args, "--out-dir", str(out)],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )
    output = result.stdout + result.stderr
    if result.returncode != 0:
        if _NETWORK_FAILURE.search(output):
            pytest.skip(f"the build backend could not be fetched (offline?):\n{output}")
        pytest.fail(f"`uv build {' '.join(args)}` failed:\n{output}")
    # uv also writes a .gitignore into the output directory.
    (built,) = (p for p in out.iterdir() if p.suffix in {".gz", ".whl"})
    return built


def _wheel_members(wheel: Path) -> list[str]:
    with zipfile.ZipFile(wheel) as zf:
        return sorted(zf.namelist())


def _wheel_version(wheel: Path) -> str:
    with zipfile.ZipFile(wheel) as zf:
        (metadata,) = (n for n in zf.namelist() if n.endswith(".dist-info/METADATA"))
        text = zf.read(metadata).decode()
    match = re.search(r"^Version: (.+)$", text, re.MULTILINE)
    assert match is not None
    return match.group(1)


@pytest.fixture(scope="module")
def builds(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Builds]:
    if shutil.which("uv") is None:
        pytest.skip("`uv` is not installed")
    work = tmp_path_factory.mktemp("sdist-contents")
    source = work / "source"
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(REPO_ROOT)
        try:
            _snapshot_source_tree(source)
        except ValueError as exc:
            pytest.skip(f"not a git checkout, so there is no tree to snapshot: {exc}")

    sdist = _build(["--sdist"], source, work / "sdist")
    with tarfile.open(sdist) as tf:
        # A "/" prefix-free, top-directory-free name: `<name>-<version>/README.md` -> `README.md`.
        names = sorted(
            str(PurePosixPath(*PurePosixPath(m.name).parts[1:]))
            for m in tf.getmembers()
            if m.isfile()
        )
        tf.extractall(work / "unpacked", filter="data")
    (unpacked,) = (work / "unpacked").iterdir()

    yield Builds(
        package_path=_package_path(),
        sdist_names=names,
        tree_wheel=_build(["--wheel"], source, work / "wheel-tree"),
        sdist_wheel=_build(["--wheel"], unpacked, work / "wheel-sdist"),
    )


def _listed(builds: Builds) -> list[str]:
    """What the project's own include list names (files or directories), plus the package."""
    entries = [i.replace("\\", "/").strip("/") for i in _hatch_target("sdist")["include"]]
    return [*entries, builds.package_path]


def _is_listed(name: str, listed: list[str]) -> bool:
    return any(name == entry or name.startswith(f"{entry}/") for entry in listed)


def test_sdist_holds_only_what_the_include_list_names(builds: Builds) -> None:
    """Nothing outside the project's include list gets in, bar the files hatchling always adds."""
    listed = _listed(builds)
    stray = [n for n in builds.sdist_names if n not in ALWAYS_ADDED and not _is_listed(n, listed)]
    assert stray == []


def test_sdist_holds_the_files_the_include_list_names(builds: Builds) -> None:
    expected = {
        include.lstrip("/")
        for include in _hatch_target("sdist")["include"]
        if (REPO_ROOT / include.lstrip("/")).is_file()
    }
    assert expected <= set(builds.sdist_names)
    assert "PKG-INFO" in builds.sdist_names


def test_sdist_holds_the_generated_version_file(builds: Builds) -> None:
    """``_version.py`` is gitignored and generated, so the include list alone would drop it."""
    assert f"{builds.package_path}/_version.py" in builds.sdist_names


def test_sdist_holds_no_tests_or_tooling_the_project_did_not_list(builds: Builds) -> None:
    """The template lists none of these; a project that lists one on purpose is exempt."""
    listed = _listed(builds)
    unlisted = {"tests", "tools", "docs", ".github", ".claude", ".agents", "uv.lock"} - {
        entry.split("/", 1)[0] for entry in listed
    }
    top_level = {n.split("/", 1)[0] for n in builds.sdist_names}
    assert top_level.isdisjoint(unlisted)


def test_wheel_built_from_the_sdist_matches_the_tree_wheel(builds: Builds) -> None:
    assert _wheel_members(builds.sdist_wheel) == _wheel_members(builds.tree_wheel)
    assert _wheel_version(builds.sdist_wheel) == _wheel_version(builds.tree_wheel)


def test_include_paths_are_anchored() -> None:
    """A bare ``README.md`` would also match one nested elsewhere in the tree."""
    includes = _hatch_target("sdist")["include"]
    assert includes
    assert all(i.startswith("/") for i in includes)
