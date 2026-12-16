"""Restore of snapshots stored from inside the directory (#1773)."""

from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path

import pytest

from infrafoundry.providers.kubernetes.restore.jobs import restore_script
from infrafoundry.providers.kubernetes.restore.restorer import ResticRestorer
from infrafoundry.providers.kubernetes.restore.snapshots import rooted_path
from infrafoundry.providers.kubernetes.restore.spec import RestoreSpec, restore_spec

from .restore_fake import SNAPSHOT_ID, FakeClock, FakeKube, backup_resources, make_snapshot

pytestmark = pytest.mark.unit

POSIX_ONLY = pytest.mark.skipif(
    sys.platform == "win32", reason="runs the generated POSIX shell script"
)


def spec_for(**restore: object) -> RestoreSpec:
    resources = backup_resources(**restore)
    return restore_spec(resources[0], resources)


@pytest.mark.parametrize(
    ("held", "path", "expected"),
    [
        ("/tmp/snap", "/tmp/snap", "/"),
        ("/tmp/snap/", "/tmp/snap", "/"),
        ("/tmp", "/tmp/snap", "/snap"),
        ("/tmp/", "/tmp/snap/sub", "/snap/sub"),
        ("/other", "/tmp/snap", None),
        ("/tmp/snapshot", "/tmp/snap", None),
    ],
)
def test_rooted_path(held: str, path: str, expected: str | None) -> None:
    assert rooted_path(make_snapshot(paths=(held,)), path) == expected


def test_rooted_path_uses_the_first_matching_held_path() -> None:
    snap = make_snapshot(paths=("/other", "/tmp"))
    assert rooted_path(snap, "/tmp/snap") == "/snap"


def test_script_with_rooted_tries_both_layouts_before_deleting() -> None:
    script = restore_script(spec_for(), SNAPSHOT_ID, "/sub")
    lines = script.splitlines()
    assert lines[1].startswith(
        f"if restic ls {SNAPSHOT_ID} /tmp/snap --no-lock | grep -q '^/'; then "
    )
    assert lines[1].endswith(f"src={SNAPSHOT_ID}:/tmp/snap")
    assert lines[2].startswith(f"elif restic ls {SNAPSHOT_ID} /sub --no-lock | grep -q '^/'; then ")
    assert lines[2].endswith(f"src={SNAPSHOT_ID}:/sub")
    assert "exit 1; fi" in lines[3]
    assert "/tmp/snap or /sub" in lines[3]
    assert script.index("exit 1") < script.index("find ")


@pytest.mark.parametrize("rooted", [None, "/tmp/snap"])
def test_script_without_distinct_rooted_has_no_elif(rooted: str | None) -> None:
    assert "elif" not in restore_script(spec_for(), SNAPSHOT_ID, rooted)


def test_restorer_passes_the_rooted_path_into_the_job() -> None:
    kube = FakeKube()
    spec = spec_for()
    clock = FakeClock()
    restorer = ResticRestorer(
        kube,
        spec,
        sleep=clock.sleep,
        clock=clock.clock,
        progress=lambda _line: None,
        stamp=lambda: "1",
    )
    seen: list[str] = []
    original = kube.create_job

    def spy(namespace: str, manifest: dict) -> None:  # type: ignore[type-arg]
        seen.append(manifest["spec"]["template"]["spec"]["containers"][0]["command"][2])
        original(namespace, manifest)

    kube.create_job = spy  # type: ignore[method-assign]
    restorer.restore(make_snapshot(paths=("/tmp",)))
    (command,) = seen
    assert f"elif restic ls {SNAPSHOT_ID} /snap " in command


def _run(tmp_path: Path, ls_outputs: dict[str, str], script: str) -> tuple[int, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    cases = "".join(f"    {p}) printf '{out}';;\n" for p, out in ls_outputs.items())
    fake_restic = (
        f'#!/bin/sh\necho "restic $*" >> {log}\n'
        f'if [ "$1" = ls ]; then\n  case "$3" in\n{cases}  esac\nfi\n'
    )
    (bin_dir / "restic").write_text(fake_restic)
    (bin_dir / "find").write_text(f'#!/bin/sh\necho "find $*" >> {log}\n')
    for exe in bin_dir.iterdir():
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin"}
    result = subprocess.run(["/bin/sh", "-c", script], env=env, capture_output=True, text=True)
    return result.returncode, log.read_text() if log.exists() else ""


@POSIX_ONLY
def test_shell_neither_layout_exits_before_find(tmp_path: Path) -> None:
    script = restore_script(spec_for(owner=None), SNAPSHOT_ID, "/")
    code, calls = _run(tmp_path, {}, script)
    assert code == 1
    assert "find" not in calls and "restic restore" not in calls


@POSIX_ONLY
def test_shell_rooted_layout_restores_from_the_root(tmp_path: Path) -> None:
    script = restore_script(spec_for(owner=None), SNAPSHOT_ID, "/")
    code, calls = _run(tmp_path, {"/": "snapshot x\\n/db.sqlite3\\n"}, script)
    assert code == 0
    assert f"restic restore {SNAPSHOT_ID}:/ --target /data" in calls
    assert calls.index("find") < calls.index("restic restore")


@POSIX_ONLY
def test_shell_full_layout_restores_from_the_full_path(tmp_path: Path) -> None:
    script = restore_script(spec_for(owner=None), SNAPSHOT_ID, "/")
    code, calls = _run(tmp_path, {"/tmp/snap": "/tmp/snap/a\\n"}, script)
    assert code == 0
    assert f"restic restore {SNAPSHOT_ID}:/tmp/snap --target /data" in calls


def test_every_restic_ls_in_the_script_takes_no_lock() -> None:
    """A piped `restic ls` exits early and would leave a stale lock (#1990)."""
    script = restore_script(spec_for(), SNAPSHOT_ID, "/sub")
    ls_calls = script.split("restic ls")[1:]
    assert len(ls_calls) == 2
    assert all(call.split("|")[0].endswith(" --no-lock ") for call in ls_calls)
