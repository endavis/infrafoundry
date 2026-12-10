"""Rendering shared by ``health check`` and ``health status``."""

from rich.markup import escape
from rich.table import Table

from infrafoundry.core.health.store import StoredResult
from infrafoundry.core.health.transitions import Transition

from ...utils import console

_STYLES = {"ok": "green", "skipped": "dim", "offline": "red"}


def render_table(rows: list[StoredResult], *, with_time: bool = False) -> None:
    """Print one row per result."""
    table = Table(show_header=True)
    table.add_column("Check", style="cyan")
    table.add_column("Provider", style="blue")
    table.add_column("Status")
    table.add_column("Message")
    if with_time:
        table.add_column("Checked at")
    for row in rows:
        style = _STYLES.get(row.status, "red")
        status = row.status + (" (expected)" if row.expected else "")
        if row.expected:
            style = "yellow"
        cells = [
            escape(row.check_name),
            escape(row.provider),
            f"[{style}]{escape(status)}[/{style}]",
            escape(row.message),
        ]
        if with_time:
            cells.append(row.checked_at.strftime("%Y-%m-%d %H:%M:%S"))
        table.add_row(*cells)
    console.print(table)


def render_transitions(transitions: list[Transition], muted: set[int]) -> None:
    """Print one line per status transition; ``muted`` holds the indexes that were not sent."""
    console.header("Status changes")
    for index, t in enumerate(transitions):
        old = t.old_status or "new"
        suffix = " [dim](muted)[/dim]" if index in muted else ""
        console.print(
            f"  {escape(t.check_name)} {escape(t.target)}: "
            f"{escape(old)} -> {escape(t.new_status)}{suffix}"
        )
