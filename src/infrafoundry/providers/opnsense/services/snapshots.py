"""Snapshot (boot environment) service for the OPNsense major upgrade (#2107, ADR-0059).

A snapshot is the rollback point taken before a major release upgrade. The
``core/snapshots/*`` controller is in the bundled 26.1 and 26.7 specs, but the specs do
do not describe two shapes this module relies on:

- ``POST core/snapshots/add`` takes ``{"name": <name>}`` (INFERRED, not verified live);
- ``POST core/snapshots/isSupported`` answers ``{"supported": <bool>}`` (verified live).

Both fail closed. A missing or unknown ``supported`` key means "not supported", and a
created snapshot is only trusted once ``search`` lists it by name.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from infrafoundry.core.exceptions import APIError

from ..api_client import OPNsenseClient, SystemClient
from .base import BaseService, raise_on_failed_write

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_TRUTHY = ("1", "true", "yes")


class SnapshotService(BaseService):
    """Create and list OPNsense snapshots.

    Args:
        client: Configured ``OPNsenseClient`` instance.
    """

    def __init__(self, client: OPNsenseClient) -> None:
        """Initialize the service with a SystemClient wrapper."""
        super().__init__(client)
        self.system_client = SystemClient(client)

    def supported(self) -> bool:
        """Return whether the box supports snapshots.

        The ``supported`` key is verified live (``{"supported": <bool>}``). A missing key,
        a non-object reply or any value other than a true-like one counts as unsupported.
        """
        response: Any = self.system_client.snapshots_supported()
        if not isinstance(response, dict):
            return False
        value = response.get("supported")
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in _TRUTHY if value is not None else False

    def names(self) -> list[str]:
        """Return the names of the snapshots the box lists."""
        response: Any = self.system_client.search_snapshots()
        rows = response.get("rows") if isinstance(response, dict) else None
        if not isinstance(rows, list):
            return []
        return [str(row["name"]) for row in rows if isinstance(row, dict) and "name" in row]

    def create(self, name: str) -> str:
        """Create a snapshot and confirm it through ``search``.

        The ``{"name": ...}`` payload is INFERRED, so a reply of success is not trusted
        until the snapshot is listed.

        Args:
            name: Snapshot name.

        Returns:
            The snapshot name.

        Raises:
            APIError: If the add is rejected or the snapshot is not listed afterwards.
        """
        response = self.system_client.add_snapshot(name)
        raise_on_failed_write(response, f"create snapshot {name}")
        if name not in self.names():
            raise APIError(
                f"OPNsense accepted the snapshot request but does not list snapshot {name}",
                provider="opnsense",
            )
        return name


def snapshot_name(series: str, now: datetime) -> str:
    """Build the pre-upgrade snapshot name ``infrafoundry-pre-<X_Y>-<YYYYmmddTHHMMSSZ>``.

    Args:
        series: Target series, e.g. ``"26.7"``.
        now: Time of the snapshot; converted to UTC.

    Returns:
        A name of letters, digits, dots, dashes and underscores only.
    """
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe = _UNSAFE.sub("_", series.replace(".", "_"))
    return f"infrafoundry-pre-{safe}-{stamp}"
