"""``[tool.hatch.version] tag-pattern`` accepts the project's tag format only (#1526).

The pattern once also accepted a tag starting with ``d``. Nothing in the release flow makes
such a tag, so a stray one could have set the version of a build. The accepted tag is derived
from ``[tool.commitizen] tag_format`` so a project that sets another format keeps passing.

A project with a static version has no ``[tool.hatch.version]`` (see "Downstream opt-ins" in
``docs/development/release-and-automation.md``); the test skips there.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

_PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
_VERSION = "1.2.3"


def _load() -> dict[str, Any]:
    with _PYPROJECT.open("rb") as handle:
        return tomllib.load(handle)


def _tag_pattern(data: dict[str, Any]) -> str:
    version_table = data.get("tool", {}).get("hatch", {}).get("version", {})
    pattern = version_table.get("tag-pattern")
    if not isinstance(pattern, str):
        pytest.skip("no [tool.hatch.version] tag-pattern: the project has a static version")
    return pattern


def _tag(tag_format: str, version: str) -> str:
    return tag_format.replace("${version}", version).replace("$version", version)


def test_pattern_accepts_the_commitizen_tag_format() -> None:
    data = _load()
    pattern = _tag_pattern(data)
    tag_format = data.get("tool", {}).get("commitizen", {}).get("tag_format", "$version")
    match = re.match(pattern, _tag(tag_format, _VERSION))
    assert match is not None
    assert match.group("version") == _VERSION


def test_pattern_rejects_a_d_tag() -> None:
    data = _load()
    pattern = _tag_pattern(data)
    tag_format = data.get("tool", {}).get("commitizen", {}).get("tag_format", "$version")
    d_tag = _tag("d$version", _VERSION)
    if d_tag == _tag(tag_format, _VERSION):
        pytest.skip("the project's own tag_format starts with d")
    assert re.match(pattern, d_tag) is None
