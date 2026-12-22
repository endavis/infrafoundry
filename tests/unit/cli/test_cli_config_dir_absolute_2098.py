"""The foundry group makes a relative config directory absolute once (#2098)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import foundry


@pytest.fixture
def probe_output(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[object]]:
    """Register a throwaway subcommand that records ``ctx.obj['config_dir']``."""
    seen: list[object] = []

    @click.command("probe-2098")
    @click.pass_context
    def probe(ctx: click.Context) -> None:
        seen.append(ctx.obj["config_dir"])

    monkeypatch.setitem(foundry.commands, "probe-2098", probe)
    yield seen


def _invoke(*args: str) -> None:
    result = CliRunner().invoke(foundry, [*args, "probe-2098"])
    assert result.exit_code == 0, result.output


def test_relative_flag_becomes_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, probe_output: list[object]
) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "cfg").mkdir()
    monkeypatch.delenv("INFRAFOUNDRY_CONFIG_REPO", raising=False)
    monkeypatch.chdir(tmp_path / "work")

    _invoke("-c", str(Path("..") / "cfg"))

    assert probe_output == [Path(os.path.abspath(tmp_path / "cfg"))]


def test_absolute_flag_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, probe_output: list[object]
) -> None:
    (tmp_path / "cfg").mkdir()
    monkeypatch.delenv("INFRAFOUNDRY_CONFIG_REPO", raising=False)

    _invoke("-c", str(tmp_path / "cfg"))

    assert probe_output == [tmp_path / "cfg"]


def test_relative_env_var_becomes_absolute_and_is_rewritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, probe_output: list[object]
) -> None:
    (tmp_path / "cfg").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INFRAFOUNDRY_CONFIG_REPO", "cfg")

    _invoke()

    expected = Path(os.path.abspath(tmp_path / "cfg"))
    assert probe_output == [expected]
    assert os.environ["INFRAFOUNDRY_CONFIG_REPO"] == str(expected)


def test_absolute_env_var_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, probe_output: list[object]
) -> None:
    value = str(tmp_path / "cfg")
    monkeypatch.setenv("INFRAFOUNDRY_CONFIG_REPO", value)

    _invoke()

    assert probe_output == [Path(value)]
    assert os.environ["INFRAFOUNDRY_CONFIG_REPO"] == value
