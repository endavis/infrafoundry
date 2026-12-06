"""Rendering of state database connection strings for display."""

from __future__ import annotations

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

UNPARSABLE_PLACEHOLDER = "<unparsable connection string>"


def display_url(connection: str | URL) -> str:
    """Render a connection string for display with the password masked.

    Args:
        connection: A SQLAlchemy URL or a connection string.

    Returns:
        The URL with any password replaced by ``***``, or a placeholder when the
        string cannot be parsed.
    """
    try:
        url = connection if isinstance(connection, URL) else make_url(connection)
        return url.render_as_string(hide_password=True)
    except (ArgumentError, ValueError, TypeError):
        return UNPARSABLE_PLACEHOLDER
