"""Which storages a run replaces or removes (pure: no API and no SSH)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.stored_config import PACKAGE_SECRET_MARKER

MOUNTED_BACKENDS = ("nfs", "cifs")
REPLACEMENT_FIELDS: dict[str, tuple[str, ...]] = {
    "nfs": ("server", "export", "preallocation"),
    "cifs": ("server", "share", "username", "domain"),
}
"""The fields of each backend whose change makes Terraform replace the storage."""

_NOT_DECLARABLE = (
    "prune-backups",
    "max-protected-backups",
    "bwlimit",
    "content-dirs",
    "format",
    "mkdir",
    "create-base-path",
    "create-subdirs",
    "snapshot-as-volume-chain",
    "options",
)
"""Live settings, without secrets, that a storage added again may not have."""

Managed = Mapping[str, list[ResourceConfig]]


def storage_name(resource: ResourceConfig) -> str:
    """Return the Proxmox storage ID of a storage resource."""
    return str(resource.config.get("name") or resource.name)


def source_of(backend: str, values: Mapping[str, Any]) -> str:
    """Return the mount source of a storage, from its live entry or its config."""
    server = str(values.get("server") or "")
    if backend == "nfs":
        host = f"[{server}]" if ":" in server else server
        return f"{host}:{values.get('export') or ''}"
    subdir = str(values.get("subdir") or values.get("subdirectory") or "").strip("/")
    return f"//{server}/{values.get('share') or ''}" + (f"/{subdir}" if subdir else "")


def _value(values: Mapping[str, Any], key: str) -> str:
    raw = values.get(key)
    return "" if raw is None else str(raw)


def differing_fields(
    backend: str, wanted: Mapping[str, Any], current: Mapping[str, Any]
) -> list[str]:
    """Return the replacement fields that differ; a value hidden in a state row never does."""
    return [
        key
        for key in REPLACEMENT_FIELDS.get(backend, ())
        if _value(current, key) != PACKAGE_SECRET_MARKER
        and _value(wanted, key) != _value(current, key)
    ]


def _declared(resources: list[ResourceConfig]) -> dict[str, ResourceConfig]:
    return {storage_name(r): r for r in resources if r.type == "storage"}


def _in_scope(resource: ResourceConfig, targets: list[str] | None) -> bool:
    return not targets or resource.name in targets


def _rows(managed: Managed | None) -> dict[str, ResourceConfig]:
    return {storage_name(r): r for r in (managed or {}).get("storage", [])}


def needs_live(
    resources: list[ResourceConfig], targets: list[str] | None, managed: Managed | None
) -> bool:
    """Return True when the live cluster has to be read to plan the storages."""
    declared = _declared(resources)
    for name, row in _rows(managed).items():
        resource = declared.get(name)
        if targets and (resource is None or not _in_scope(resource, targets)):
            continue
        backends = {row.config.get("backend")}
        if resource is not None:
            backends.add(resource.config.get("backend"))
        if backends & set(MOUNTED_BACKENDS):
            return True
    return any(
        r.import_id and r.config.get("backend") == "nfs" and _in_scope(r, targets)
        for r in declared.values()
    )


def unverified(
    resources: list[ResourceConfig], targets: list[str] | None, managed: Managed | None
) -> list[ResourceConfig]:
    """Return declared storages whose state row still holds other server values.

    After a failed verification the old row stays, so the next apply checks the mounts again.
    """
    rows = _rows(managed)
    found: list[ResourceConfig] = []
    for name, resource in _declared(resources).items():
        row = rows.get(name)
        backend = str(resource.config.get("backend"))
        if row is None or not _in_scope(resource, targets) or backend not in MOUNTED_BACKENDS:
            continue
        if differing_fields(backend, resource.config, row.config):
            found.append(resource)
    return found


def lost_settings(live: Mapping[str, Any], config: Mapping[str, Any]) -> list[str]:
    """Return ``key=value`` for each live setting that the replacing entry will not have."""
    lost: list[str] = []
    for key in _NOT_DECLARABLE:
        value = _value(live, key)
        if (
            not value
            or (key == "options" and "options" in config)
            or (key == "prune-backups" and value == "keep-all=1")
            # bpg sets these on create
            or (key in ("create-base-path", "create-subdirs") and value == "1")
        ):
            continue
        lost.append(f"{key}={value}")
    return lost


@dataclass(frozen=True)
class StorageMove:
    """One storage that a run replaces (``new_source`` set) or removes."""

    name: str
    backend: str
    old_source: str
    new_source: str | None
    nodes: tuple[str, ...]
    path: str
    disabled: bool
    new_values: tuple[str, ...] = ()
    new_nodes: tuple[str, ...] = ()
    new_options: str = ""


@dataclass
class StorageMovePlan:
    """The storages a run would move or remove."""

    moves: list[StorageMove] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        """True when a storage would be moved or removed."""
        return bool(self.moves)

    @property
    def counts(self) -> dict[str, int]:
        """Number of moved and removed storages."""
        return {
            "update": sum(m.new_source is not None for m in self.moves),
            "delete": sum(m.new_source is None for m in self.moves),
        }

    def summary_lines(self) -> list[str]:
        """Human-readable lines, one per storage."""
        lines = []
        for move in self.moves:
            nodes = ", ".join(move.nodes)
            if move.new_source is None:
                head = f"remove {move.name}: {move.old_source} on {nodes}; the storage is removed"
            else:
                head = (
                    f"move {move.name}: {move.old_source} -> {move.new_source} on {nodes}; "
                    "the storage is removed and added again"
                )
            lines.append(f"{head}, files on the server are not touched")
        return lines or ["No changes"]


@dataclass(frozen=True)
class Change:
    """A live storage that a run replaces (``wanted`` set) or removes."""

    name: str
    live: Mapping[str, Any]
    wanted: ResourceConfig | None


def detect_changes(
    resources: list[ResourceConfig],
    targets: list[str] | None,
    managed: Managed | None,
    live: Mapping[str, Mapping[str, Any]],
) -> tuple[list[Change], list[str]]:
    """Compare declared and managed storages with the live entries.

    Removals are ignored with ``targets``: Terraform's ``-target`` does not delete an
    undeclared storage either.

    Returns:
        The changes, and the refusals.
    """
    declared = _declared(resources)
    rows = _rows(managed)
    changes: list[Change] = []
    refusals: list[str] = []
    for name, resource in declared.items():
        if not _in_scope(resource, targets):
            continue
        entry = live.get(name)
        backend = str(resource.config.get("backend"))
        if entry is None:
            if resource.import_id and backend == "nfs":
                refusals.append(
                    f"storage '{name}' has import_id but does not exist in the cluster: "
                    "remove import_id and apply to create it"
                )
            continue
        live_type = str(entry.get("type"))
        differs = differing_fields(backend, resource.config, entry)
        if name not in rows:
            if resource.import_id and backend == "nfs" and (live_type != backend or differs):
                refusals.append(
                    f"storage '{name}' differs from the live entry "
                    f"({', '.join(differs) or 'backend'}): import it with its current values, "
                    "apply, then change it"
                )
        elif live_type != backend:
            if {live_type, backend} & set(MOUNTED_BACKENDS):
                refusals.append(
                    f"storage '{name}': changing the backend from '{live_type}' to '{backend}' "
                    "is not supported; remove it, apply, then add it again"
                )
        elif differs:
            changes.append(Change(name, entry, resource))
    if not targets:
        for name in rows:
            entry = live.get(name)
            if name not in declared and entry and entry.get("type") in MOUNTED_BACKENDS:
                changes.append(Change(name, entry, None))
    return changes, refusals
