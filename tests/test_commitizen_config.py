"""The template's `[tool.commitizen]` carries no keys the installed commitizen ignores (#1460).

`bump_pattern` and `bump_map` were set there but changed nothing: with and without them the
same commits gave the same next version and the same generated changelog, so they only
suggested a rule that was not in force. The bump rules in force are commitizen's defaults.

A project made from the template owns its own `pyproject.toml` and may set these keys on
purpose, so the check applies to the template's own file only (its project name is still
the placeholder `infrafoundry`).
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest

_PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _load() -> dict[str, Any]:
    with _PYPROJECT.open("rb") as handle:
        return tomllib.load(handle)


def test_unused_bump_keys_are_not_configured() -> None:
    data = _load()
    if data["project"]["name"] != "infrafoundry":
        pytest.skip("only the template's own pyproject.toml is checked")

    commitizen = data["tool"]["commitizen"]

    assert {"bump_pattern", "bump_map"} & commitizen.keys() == set()
