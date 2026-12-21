"""``OPNsenseDirectRunner.plan`` prints what a plan changes below the count line (#2080)."""

from __future__ import annotations

import io
import json
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner
from infrafoundry.providers.opnsense.services.vlan import Diff, LiveVlan, VlanConfig

TYPE = "interfaces.vlans"


def _vlan(name: str, tag: int = 10, description: str = "d", priority: int = 0) -> VlanConfig:
    return VlanConfig(name=name, device="igb0", tag=tag, description=description, priority=priority)


def _live(tag: int, description: str = "old", priority: int = 0) -> LiveVlan:
    return LiveVlan(
        uuid=f"u{tag}", device="igb0", tag=tag, description=description, priority=priority
    )


def _plan(diff: Any, **kwargs: Any) -> tuple[Any, str]:
    buffer = io.StringIO()
    runner = OPNsenseDirectRunner(Console(file=buffer, width=200, force_terminal=False))
    provider = MagicMock()
    provider._current_environment = "test-env"
    provider.name = "opnsense"
    manager = MagicMock()
    manager.plan.return_value = diff
    provider.get_direct_api_resource_types.return_value = {TYPE: MagicMock(return_value=manager)}
    resources = [ResourceConfig(name="v", type=TYPE, provider="opnsense", config={})]
    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
        result = runner.plan(provider, **kwargs)
    return result, buffer.getvalue()


SUMMARY = "interfaces.vlans: 1 to add, 1 to update, 1 to delete, 0 locked."


def _mixed() -> Diff:
    return Diff(
        adds=[_vlan("new", 30)],
        updates=[(_live(10), _vlan("changed", 10, description="new"))],
        deletes=[_live(20)],
    )


def test_details_follow_the_count_line() -> None:
    result, text = _plan(_mixed())
    assert text.splitlines() == [
        f"  opnsense_direct: {SUMMARY}",
        "    + new",
        "    ~ changed",
        "        description: old -> new",
        "    - igb0.20",
    ]
    assert result["changes_summary"] == SUMMARY


def test_an_empty_diff_prints_exactly_the_count_line() -> None:
    result, text = _plan(Diff())
    count = "interfaces.vlans: 0 to add, 0 to update, 0 to delete, 0 locked."
    assert text == f"  opnsense_direct: {count}\n"
    assert result["has_changes"] is False


def test_a_read_only_diff_prints_no_details() -> None:
    class ReadOnly:
        read_only = True
        message = "read-only; nothing to plan"
        is_empty = False
        adds: ClassVar[list[Any]] = [_vlan("x")]
        updates: ClassVar[list[Any]] = []
        deletes: ClassVar[list[Any]] = []
        locked: ClassVar[list[Any]] = []

    _, text = _plan(ReadOnly())
    assert text == f"  opnsense_direct: {TYPE}: read-only; nothing to plan\n"


def test_counts_json_and_summary_are_unchanged_by_the_details() -> None:
    result, _ = _plan(_mixed(), verbose=True)
    assert json.loads(result["output"]) == {"create": 1, "update": 1, "delete": 1}
    assert result["has_changes"] is True
    assert result["changes_summary"] == SUMMARY


def test_warnings_come_after_the_details() -> None:
    diff = _mixed()
    diff.warnings = ["a warning"]  # type: ignore[attr-defined]
    _, text = _plan(diff)
    lines = text.splitlines()
    assert lines[0].startswith("  opnsense_direct: interfaces.vlans:")
    assert lines[-1] == "  opnsense_direct: a warning"
    assert lines.index("    - igb0.20") == len(lines) - 2


def test_at_most_twenty_resources_per_action_without_verbose() -> None:
    diff = Diff(adds=[_vlan(f"v{i}", i + 1) for i in range(21)])
    _, text = _plan(diff)
    adds = [line for line in text.splitlines() if line.startswith("    +")]
    assert len(adds) == 21
    assert adds[-1] == "    + and 1 more: v20"
    assert "    + v19" in adds and "    + v20" not in adds


def test_verbose_lists_every_resource() -> None:
    diff = Diff(adds=[_vlan(f"v{i}", i + 1) for i in range(21)])
    _, text = _plan(diff, verbose=True)
    assert "    + v20" in text.splitlines()
    assert "more" not in text


def test_names_are_printed_literally_and_cleaned() -> None:
    diff = Diff(adds=[_vlan("[bold red]boom[/bold red]\x1b[31m", 5)])
    _, text = _plan(diff)
    assert "    + [bold red]boom[/bold red][31m" in text.splitlines()


def test_warnings_are_escaped_and_cleaned() -> None:
    diff = Diff(adds=[_vlan("a")])
    diff.warnings = ["[red]look[/red] \x1b[31mhere\u202e"]  # type: ignore[attr-defined]
    _, text = _plan(diff)
    assert "opnsense_direct: [red]look[/red] [31mhere" in text
    assert "\x1b" not in text and "\u202e" not in text


@pytest.mark.parametrize("flag", [{}, {"verbose": False}])
def test_default_is_not_verbose(flag: dict[str, bool]) -> None:
    diff = Diff(adds=[_vlan(f"v{i}", i + 1) for i in range(21)])
    _, text = _plan(diff, **flag)
    assert "and 1 more" in text
