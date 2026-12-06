"""Restic snapshot listing, selection and checks (#1749). Pure functions, no I/O."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from .spec import RestoreError

MIN_PREFIX = 4


@dataclass(frozen=True)
class Snapshot:
    """One restic snapshot.

    Attributes:
        id: Full snapshot id.
        time: Snapshot time as restic prints it (ISO 8601, sortable).
        hostname: Host the backup ran on.
        paths: Top-level paths the snapshot holds.
        tags: Snapshot tags.
        size: Bytes processed, or ``None`` when restic did not report it.
    """

    id: str
    time: str
    hostname: str
    paths: tuple[str, ...]
    tags: tuple[str, ...]
    size: int | None

    @property
    def short_id(self) -> str:
        """The first eight characters of the id."""
        return self.id[:8]


def _json_payload(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for line in text.splitlines():
        if line.startswith("["):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    raise RestoreError("list-snapshots", "restic printed no readable snapshot list")


def _size(entry: dict[str, Any]) -> int | None:
    summary = entry.get("summary")
    value = summary.get("total_bytes_processed") if isinstance(summary, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_snapshots(text: str) -> list[Snapshot]:
    """Parse the output of ``restic snapshots --json``.

    Args:
        text: The Job's log.

    Returns:
        The snapshots, oldest first.

    Raises:
        RestoreError: If the text holds no JSON list.
    """
    payload = _json_payload(text)
    if not isinstance(payload, list):
        raise RestoreError("list-snapshots", "restic printed no snapshot list")
    snapshots = [
        Snapshot(
            id=str(e["id"]),
            time=str(e.get("time", "")),
            hostname=str(e.get("hostname", "")),
            paths=tuple(str(p) for p in e.get("paths") or []),
            tags=tuple(str(t) for t in e.get("tags") or []),
            size=_size(e),
        )
        for e in payload
        if isinstance(e, dict) and "id" in e
    ]
    return sorted(snapshots, key=lambda s: s.time)


def select_snapshot(snapshots: list[Snapshot], wanted: str) -> Snapshot:
    """Pick a snapshot by ``latest``, a full id or a unique id prefix.

    Args:
        snapshots: Snapshots from :func:`parse_snapshots`.
        wanted: ``latest``, an id or an id prefix of at least four characters.

    Returns:
        The chosen snapshot.

    Raises:
        RestoreError: If there are no snapshots, or the id is unknown or ambiguous.
    """
    if not snapshots:
        raise RestoreError("select-snapshot", "the repository has no matching snapshot")
    if wanted == "latest":
        return snapshots[-1]
    exact = [s for s in snapshots if s.id == wanted]
    if exact:
        return exact[0]
    matches = [s for s in snapshots if len(wanted) >= MIN_PREFIX and s.id.startswith(wanted)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise RestoreError(
            "select-snapshot",
            f"snapshot id '{wanted}' is ambiguous: {', '.join(s.short_id for s in matches)}",
        )
    raise RestoreError("select-snapshot", f"no snapshot matches '{wanted}'")


def check_snapshot_path(snapshot: Snapshot, path: str) -> None:
    """Check that a snapshot holds ``path``.

    Args:
        snapshot: The chosen snapshot.
        path: ``snapshot_path`` of the restore spec.

    Raises:
        RestoreError: If no top-level path of the snapshot is ``path`` or a parent of it.
    """
    for held in snapshot.paths:
        root = held.rstrip("/")
        if path == held or path.startswith(root + "/"):
            return
    raise RestoreError(
        "select-snapshot",
        f"snapshot {snapshot.short_id} does not contain {path} (it holds: "
        f"{', '.join(snapshot.paths) or 'nothing'})",
    )


def rooted_path(snapshot: Snapshot, path: str) -> str | None:
    """Return ``path`` as restic stores it when the backup ran from inside the directory.

    ``cd /tmp/snap && restic backup .`` records ``/tmp/snap`` as the snapshot path but
    stores the files at the snapshot root, so the files of ``/tmp/snap`` sit at ``/``.

    Args:
        snapshot: The chosen snapshot.
        path: ``snapshot_path`` of the restore spec.

    Returns:
        ``path`` relative to the first held path that is ``path`` or a parent of it, rooted
        at ``/`` (held ``/tmp``, path ``/tmp/snap`` gives ``/snap``); ``None`` if none matches.
    """
    target = PurePosixPath(path)
    for held in snapshot.paths:
        base = PurePosixPath(held)
        if target == base or base in target.parents:
            relative = target.relative_to(base).as_posix()
            return "/" if relative == "." else "/" + relative
    return None
