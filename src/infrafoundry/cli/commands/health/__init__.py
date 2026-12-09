"""Read-only health check commands (check, status)."""

import click

from .check import check
from .status import status


@click.group()
def health() -> None:
    """Health checks (check, status)."""
    pass


health.add_command(check)
health.add_command(status)


__all__ = ["health"]
