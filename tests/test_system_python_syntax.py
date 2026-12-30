"""Scripts run by the system ``python3`` must not need this project's Python.

Blueprint scripts, the AI and commit hooks, and the template tools are started
with ``python3``, not through the project's venv, so the interpreter can be older
than ``requires-python``. ``[tool.ruff.per-file-target-version]`` keeps ruff from
rewriting them to newer syntax; these tests check the result (#2156).
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SYSTEM_PYTHON = (3, 13)
PATTERNS = (
    "blueprints/**/*.py",
    "bootstrap.py",
    "tools/hooks/**/*.py",
    "tools/pyproject_template/**/*.py",
)


@pytest.mark.parametrize("pattern", PATTERNS)
def test_system_python_scripts_parse_on_older_python(pattern: str) -> None:
    """Every script a pattern matches parses with the older grammar."""
    scripts = sorted(REPO_ROOT.glob(pattern))
    assert scripts, f"{pattern} matches no file"
    for script in scripts:
        source = script.read_text(encoding="utf-8")
        ast.parse(source, filename=str(script), feature_version=SYSTEM_PYTHON)


def test_older_grammar_rejects_unparenthesized_except() -> None:
    """The check above can fail: it rejects the syntax ruff would introduce."""
    source = "try:\n    pass\nexcept OSError, ValueError:\n    pass\n"
    with pytest.raises(SyntaxError):
        ast.parse(source, feature_version=SYSTEM_PYTHON)


def test_ruff_targets_the_older_python_for_these_scripts() -> None:
    """Ruff's per-file targets cover exactly the patterns checked here."""
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    major, minor = SYSTEM_PYTHON
    assert config["tool"]["ruff"]["per-file-target-version"] == dict.fromkeys(
        PATTERNS, f"py{major}{minor}"
    )
