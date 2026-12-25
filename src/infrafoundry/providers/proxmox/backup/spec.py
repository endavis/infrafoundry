"""The declared ``backup`` of a guest, and the job ID and comment that mark an own job (#2103)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from infrafoundry.core.provider import ResourceConfig

MODES = ("snapshot", "suspend", "stop")
"""Backup modes the API accepts."""

RETENTION_KEYS = (
    "keep_last",
    "keep_hourly",
    "keep_daily",
    "keep_weekly",
    "keep_monthly",
    "keep_yearly",
)
"""Keys of ``retention``; each maps to the API's ``keep-*`` option."""

BLOCK_KEYS = frozenset({"storage", "schedule", "mode", "retention"})
JOB_PREFIX = "infrafoundry-"
"""Reserved prefix of the IDs of the jobs InfraFoundry owns."""

GuestKind = Literal["vm", "container"]

_COMMENT_RE = re.compile(r"^managed-by=infrafoundry env=(\S+) guest=(vm|container)/(\S+)$")


@dataclass(frozen=True)
class BackupSpec:
    """The job a guest declares for itself."""

    storage: str
    schedule: str
    mode: str = "snapshot"
    retention: tuple[tuple[str, int], ...] = ()
    """``(api option, count)`` pairs such as ``("keep-last", 3)``, sorted, zero counts left out."""

    @property
    def prune_backups(self) -> str:
        """The ``prune-backups`` value, or an empty string without retention."""
        return ",".join(f"{key}={count}" for key, count in self.retention)


@dataclass(frozen=True)
class GuestBackup:
    """One guest and what it declares about backups."""

    name: str
    kind: GuestKind
    vmid: int | None
    node: str | None
    backup: BackupSpec | Literal[False] | None

    @property
    def ref(self) -> str:
        """``vm/<name>`` or ``container/<name>``, as written in a job comment."""
        return f"{self.kind}/{self.name}"


@dataclass(frozen=True)
class JobComment:
    """What a job comment says about who owns the job."""

    env: str
    guest: str


def own_job_id(vmid: int) -> str:
    """Return the ID of the job that backs up *vmid*."""
    return f"{JOB_PREFIX}{vmid}"


def build_comment(env: str, guest: GuestBackup) -> str:
    """Return the comment of an own job."""
    return f"managed-by=infrafoundry env={env} guest={guest.ref}"


def parse_comment(comment: str | None) -> JobComment | None:
    """Parse a job comment; None when it is not an InfraFoundry comment (or is damaged)."""
    match = _COMMENT_RE.match((comment or "").strip())
    if match is None:
        return None
    return JobComment(env=match.group(1), guest=f"{match.group(2)}/{match.group(3)}")


def _vmid(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def backup_problems(config: dict[str, Any], kind: GuestKind) -> list[str]:
    """Return everything wrong with the ``backup`` key of a guest's configuration.

    Args:
        config: The guest's configuration.
        kind: ``vm`` or ``container``.

    Returns:
        One message per problem; empty when the key is absent, ``null`` or valid.
    """
    value = config.get("backup")
    if value is None:
        return []
    if value is True:
        return ["backup: true is not allowed; use false or a mapping with storage and schedule"]
    if value is not False and not isinstance(value, dict):
        return ["backup must be false or a mapping"]
    problems: list[str] = []
    id_key = "vmid" if kind == "vm" else "ctid"
    if _vmid(config.get(id_key)) is None:
        problems.append(f"backup needs {id_key}: a job or an exclusion names the guest ID")
    if value is False:
        return problems
    for unknown in sorted(set(map(str, value)) - BLOCK_KEYS):
        problems.append(f"unknown backup key '{unknown}'")
    for required in ("storage", "schedule"):
        entry = value.get(required)
        if not isinstance(entry, str) or not entry.strip():
            problems.append(f"backup.{required} is required and must be a non-empty string")
    mode = value.get("mode", "snapshot")
    if mode not in MODES:
        problems.append(f"backup.mode must be one of {', '.join(MODES)}, got {mode!r}")
    if "retention" in value and value["retention"] is not None:
        problems.extend(_retention_problems(value["retention"]))
    return problems


def _retention_problems(retention: Any) -> list[str]:
    if not isinstance(retention, dict) or not retention:
        return ["backup.retention must be a non-empty mapping"]
    problems: list[str] = []
    for key in sorted(set(map(str, retention)) - set(RETENTION_KEYS)):
        problems.append(f"unknown backup.retention key '{key}'")
    counts = {k: v for k, v in retention.items() if k in RETENTION_KEYS}
    for key, count in counts.items():
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            problems.append(f"backup.retention.{key} must be a non-negative integer")
    if not problems and not any(count > 0 for count in counts.values()):
        problems.append("backup.retention needs at least one count above zero")
    return problems


def guest_from_resource(resource: ResourceConfig) -> GuestBackup:
    """Read a ``vm`` or ``container`` resource.

    Args:
        resource: A resource of type ``vm`` or ``container``.

    Returns:
        The guest and its declared backup.

    Raises:
        ValueError: If the ``backup`` key is malformed (the validator reports this at plan
            time).
    """
    kind: GuestKind = "container" if resource.type == "container" else "vm"
    config: dict[str, Any] = resource.config or {}
    problems = backup_problems(config, kind)
    if problems:
        raise ValueError(f"{kind} '{resource.name}': " + "; ".join(problems))
    node = config.get("target_node")
    backup: BackupSpec | Literal[False] | None = None
    value = config.get("backup")
    if value is False:
        backup = False
    elif isinstance(value, dict):
        retention = value.get("retention") or {}
        backup = BackupSpec(
            storage=str(value["storage"]).strip(),
            schedule=" ".join(str(value["schedule"]).split()),
            mode=str(value.get("mode", "snapshot")),
            retention=tuple(
                sorted(
                    (key.replace("_", "-"), int(retention[key]))
                    for key in RETENTION_KEYS
                    if int(retention.get(key, 0)) > 0
                )
            ),
        )
    return GuestBackup(
        name=resource.name,
        kind=kind,
        vmid=_vmid(config.get("vmid" if kind == "vm" else "ctid")),
        node=node if isinstance(node, str) and node else None,
        backup=backup,
    )
