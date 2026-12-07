"""Tests for the SOPS age key default block in ``.envrc`` (#1802).

The block is cut out of the real ``.envrc`` between its marker lines and run in
bash, so the test checks the block that actually ships.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="the .envrc block is POSIX shell run by direnv; it needs bash",
)

ENVRC = Path(__file__).resolve().parent.parent / ".envrc"
START = "# >>> sops age key default"
END = "# <<< sops age key default"
UNSET = "<unset>"


def _block() -> str:
    """Return the age key block from ``.envrc``, markers included."""
    lines = ENVRC.read_text(encoding="utf-8").splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith(START)]
    ends = [i for i, line in enumerate(lines) if line.startswith(END)]
    assert len(starts) == 1, f"expected one '{START}' line in .envrc"
    assert len(ends) == 1, f"expected one '{END}' line in .envrc"
    assert starts[0] < ends[0]
    return "\n".join(lines[starts[0] : ends[0] + 1])


def _key_after(config_repo: Path | None, preset: str | None) -> str:
    """Run the block and return ``SOPS_AGE_KEY_FILE`` afterwards.

    Args:
        config_repo: Directory to use as ``INFRAFOUNDRY_CONFIG_REPO``, or ``None``
            to leave it unset.
        preset: Value of ``SOPS_AGE_KEY_FILE`` before the block runs, or ``None``
            to leave it unset.

    Returns:
        The variable's value, or ``<unset>``.
    """
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    if config_repo is not None:
        env["INFRAFOUNDRY_CONFIG_REPO"] = str(config_repo)
    if preset is not None:
        env["SOPS_AGE_KEY_FILE"] = preset
    script = f'{_block()}\nprintf "%s" "${{SOPS_AGE_KEY_FILE-{UNSET}}}"\n'
    result = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        check=True,
        env=env,
        text=True,
    )
    return result.stdout


def _make_key(config_repo: Path) -> Path:
    key = config_repo / "secrets" / "age.key"
    key.parent.mkdir(parents=True)
    key.write_text("# placeholder, not a real key\n", encoding="utf-8")
    return key


def test_defaults_to_the_config_repo_key(tmp_path: Path) -> None:
    key = _make_key(tmp_path)
    assert _key_after(tmp_path, None) == str(key)


def test_value_already_set_wins(tmp_path: Path) -> None:
    _make_key(tmp_path)
    other = str(tmp_path / "elsewhere" / "age.key")
    assert _key_after(tmp_path, other) == other


def test_empty_value_counts_as_unset(tmp_path: Path) -> None:
    key = _make_key(tmp_path)
    assert _key_after(tmp_path, "") == str(key)


def test_missing_key_file_leaves_it_unset(tmp_path: Path) -> None:
    assert _key_after(tmp_path, None) == UNSET


def test_unset_config_repo_leaves_it_unset() -> None:
    assert _key_after(None, None) == UNSET
