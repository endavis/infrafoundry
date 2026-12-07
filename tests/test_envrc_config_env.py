"""Tests for the infrafoundry.env loader block in ``.envrc`` (#1798).

The loader is cut out of the real ``.envrc`` between its marker lines and run in
bash with direnv's ``watch_file`` stubbed, so the test checks the block that
actually ships rather than a copy of it.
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
    reason="the .envrc loader is POSIX shell run by direnv; it needs bash",
)

ENVRC = Path(__file__).resolve().parent.parent / ".envrc"
START = "# >>> infrafoundry.env loader"
END = "# <<< infrafoundry.env loader"


def _loader_block() -> str:
    """Return the loader block from ``.envrc``, markers included."""
    lines = ENVRC.read_text(encoding="utf-8").splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith(START)]
    ends = [i for i, line in enumerate(lines) if line.startswith(END)]
    assert len(starts) == 1, f"expected one '{START}' line in .envrc"
    assert len(ends) == 1, f"expected one '{END}' line in .envrc"
    assert starts[0] < ends[0]
    return "\n".join(lines[starts[0] : ends[0] + 1])


def _run(config_repo: Path | None, env_file: str | None, preset: dict[str, str]) -> dict[str, str]:
    """Run the loader block in bash and return the resulting environment.

    Args:
        config_repo: Directory to use as ``INFRAFOUNDRY_CONFIG_REPO``, or ``None``
            to leave it unset.
        env_file: Content of ``infrafoundry.env`` to write, or ``None`` for no file.
        preset: Variables already set before the loader runs.

    Returns:
        The environment after the loader ran.
    """
    if config_repo is not None and env_file is not None:
        (config_repo / "infrafoundry.env").write_text(env_file, encoding="utf-8")
    script = f"watch_file() {{ :; }}\n{_loader_block()}\nenv -0\n"
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **preset}
    if config_repo is not None:
        env["INFRAFOUNDRY_CONFIG_REPO"] = str(config_repo)
    result = subprocess.run(  # nosec B603  # fixed argv; the script comes from the repo's own .envrc
        ["bash", "-c", script],
        capture_output=True,
        check=True,
        env=env,
        text=True,
    )
    pairs = (item.split("=", 1) for item in result.stdout.split("\0") if "=" in item)
    return dict(pairs)


def test_loads_keys_from_the_config_repo(tmp_path: Path) -> None:
    env = _run(tmp_path, "INFRAFOUNDRY_LOG_LEVEL=DEBUG\nOPNSENSE_VERIFY_SSL=false\n", {})
    assert env["INFRAFOUNDRY_LOG_LEVEL"] == "DEBUG"
    assert env["OPNSENSE_VERIFY_SSL"] == "false"


def test_keys_already_set_win(tmp_path: Path) -> None:
    env = _run(
        tmp_path,
        "INFRAFOUNDRY_LOG_LEVEL=DEBUG\nINFRAFOUNDRY_STATE_BACKEND=postgresql\n",
        {"INFRAFOUNDRY_LOG_LEVEL": "WARNING"},
    )
    assert env["INFRAFOUNDRY_LOG_LEVEL"] == "WARNING"
    assert env["INFRAFOUNDRY_STATE_BACKEND"] == "postgresql"


def test_empty_preset_value_still_wins(tmp_path: Path) -> None:
    env = _run(tmp_path, "INFRAFOUNDRY_LOG_LEVEL=DEBUG\n", {"INFRAFOUNDRY_LOG_LEVEL": ""})
    assert env["INFRAFOUNDRY_LOG_LEVEL"] == ""


def test_comments_blank_and_malformed_lines_are_skipped(tmp_path: Path) -> None:
    content = (
        "# a comment\n"
        "\n"
        "   \n"
        "lower_case=1\n"
        "1LEADING_DIGIT=1\n"
        "NO_EQUALS_SIGN\n"
        "BAD-KEY=1\n"
        " INDENTED=1\n"
        "GOOD_KEY=ok\n"
    )
    env = _run(tmp_path, content, {})
    assert env["GOOD_KEY"] == "ok"
    for key in ("lower_case", "1LEADING_DIGIT", "BAD-KEY", "INDENTED", " INDENTED"):
        assert key not in env
    assert "NO_EQUALS_SIGN" not in env


def test_quoted_values_are_unquoted(tmp_path: Path) -> None:
    content = 'INFRAFOUNDRY_STATE_CONNECTION="postgresql+psycopg://app@db.example.com:5432/app"\n'
    env = _run(tmp_path, content, {})
    assert (
        env["INFRAFOUNDRY_STATE_CONNECTION"] == "postgresql+psycopg://app@db.example.com:5432/app"
    )


def test_value_keeps_equals_signs(tmp_path: Path) -> None:
    env = _run(tmp_path, "OPTS=a=1,b=2\n", {})
    assert env["OPTS"] == "a=1,b=2"


def test_command_substitution_stays_literal(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    content = f"A_DOLLAR=$(touch {marker})\nA_BACKTICK=`touch {marker}`\nA_VAR=$HOME\n"
    env = _run(tmp_path, content, {})
    assert env["A_DOLLAR"] == f"$(touch {marker})"
    assert env["A_BACKTICK"] == f"`touch {marker}`"
    assert env["A_VAR"] == "$HOME"
    assert not marker.exists()


def test_last_line_without_newline_is_read(tmp_path: Path) -> None:
    env = _run(tmp_path, "FIRST=1\nLAST=2", {})
    assert env["FIRST"] == "1"
    assert env["LAST"] == "2"


def test_missing_file_changes_nothing(tmp_path: Path) -> None:
    env = _run(tmp_path, None, {})
    assert "INFRAFOUNDRY_LOG_LEVEL" not in env


def test_unset_config_repo_changes_nothing() -> None:
    env = _run(None, None, {})
    assert "INFRAFOUNDRY_CONFIG_REPO" not in env
    assert "cfg_env" not in env


def test_helper_variables_are_not_left_behind(tmp_path: Path) -> None:
    env = _run(tmp_path, "GOOD_KEY=ok\n", {})
    for name in ("cfg_env", "line", "key", "value"):
        assert name not in env
