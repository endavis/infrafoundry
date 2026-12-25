"""Diff of the declared guest backups against the live backup jobs (pure) (#2103).

The plan only changes what InfraFoundry owns or was told to change: its own jobs
(``infrafoundry-<vmid>``) and the ``exclude`` list of hand-made "all guests" jobs, where it adds
or removes the VMID of a guest and nothing else.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.providers.proxmox.backup.spec import (
    JOB_PREFIX,
    BackupSpec,
    GuestBackup,
    build_comment,
    own_job_id,
    parse_comment,
)

Prune = tuple[tuple[str, int], ...]


def split_vmid_list(value: Any) -> list[str]:
    """Split a ``vmid`` or ``exclude`` value into its entries, as Proxmox does.

    Proxmox accepts commas, semicolons and whitespace between the entries.
    """
    if value is None or isinstance(value, bool):
        return []
    return [part for part in re.split(r"[,;\s]+", str(value)) if part]


def parse_vmid_list(value: Any) -> frozenset[int]:
    """Parse a ``vmid`` or ``exclude`` value such as ``"101,102"`` (or a single integer)."""
    return frozenset(int(part) for part in split_vmid_list(value) if part.isdigit())


def parse_prune(value: Any) -> Prune:
    """Parse ``prune-backups``, given as ``"keep-last=3,keep-daily=7"`` or as a mapping.

    Zero counts are left out, since zero and absent mean the same.
    """
    pairs: list[tuple[str, Any]] = []
    if isinstance(value, Mapping):
        pairs = [(str(k), v) for k, v in value.items()]
    elif isinstance(value, str):
        for part in value.split(","):
            key, _, count = part.partition("=")
            pairs.append((key.strip(), count.strip()))
    result: list[tuple[str, int]] = []
    for key, count in pairs:
        try:
            number = int(count)
        except (TypeError, ValueError):
            continue
        if key and number > 0:
            result.append((key, number))
    return tuple(sorted(result))


def _truthy(value: Any, default: bool) -> bool:
    if value is None:
        return default
    try:
        return bool(int(value))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class LiveJob:
    """One backup job as the cluster reports it."""

    id: str
    vmids: frozenset[int] = frozenset()
    all: bool = False
    exclude: frozenset[int] = frozenset()
    node: str | None = None
    pool: str | None = None
    storage: str = ""
    schedule: str = ""
    mode: str = "snapshot"
    prune: Prune = ()
    enabled: bool = True
    comment: str = ""

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> LiveJob | None:
        """Read a job from ``cluster/backup``; None when it has no ID."""
        job_id = raw.get("id")
        if not job_id:
            return None
        return cls(
            id=str(job_id),
            vmids=parse_vmid_list(raw.get("vmid")),
            all=_truthy(raw.get("all"), False),
            exclude=parse_vmid_list(raw.get("exclude")),
            node=str(raw["node"]) if raw.get("node") else None,
            pool=str(raw["pool"]) if raw.get("pool") else None,
            storage=str(raw.get("storage") or ""),
            schedule=" ".join(str(raw.get("schedule") or "").split()),
            mode=str(raw.get("mode") or "snapshot"),
            prune=parse_prune(raw.get("prune-backups")),
            enabled=_truthy(raw.get("enabled"), True),
            comment=str(raw.get("comment") or ""),
        )


@dataclass(frozen=True)
class LiveGuest:
    """One guest of the cluster, from ``cluster/resources``."""

    vmid: int
    node: str
    name: str = ""


@dataclass(frozen=True)
class JobCreate:
    """A job to create."""

    job_id: str
    guest: str
    vmid: int
    spec: BackupSpec
    comment: str


@dataclass(frozen=True)
class JobUpdate:
    """An own job whose settings differ; ``fields`` names what to change."""

    job_id: str
    guest: str
    vmid: int
    spec: BackupSpec
    comment: str
    fields: tuple[str, ...]


@dataclass(frozen=True)
class JobDelete:
    """An own job to delete."""

    job_id: str
    guest: str


@dataclass(frozen=True)
class ExcludeChange:
    """VMIDs to add to, and to remove from, the ``exclude`` list of a hand-made job."""

    job_id: str
    add: tuple[int, ...] = ()
    remove: tuple[int, ...] = ()


def create_params(job: JobCreate) -> dict[str, str]:
    """Return the form fields that create *job*."""
    params = {
        "id": job.job_id,
        "vmid": str(job.vmid),
        "storage": job.spec.storage,
        "schedule": job.spec.schedule,
        "mode": job.spec.mode,
        "enabled": "1",
        "compress": "zstd",
        "comment": job.comment,
    }
    if job.spec.retention:
        params["prune-backups"] = job.spec.prune_backups
    return params


def update_params(job: JobUpdate) -> dict[str, str]:
    """Return the form fields that bring an own job back to the declared state."""
    params: dict[str, str] = {}
    deletes: list[str] = []
    for name in job.fields:
        match name:
            case "vmid":
                params["vmid"] = str(job.vmid)
            case "storage":
                params["storage"] = job.spec.storage
            case "schedule":
                params["schedule"] = job.spec.schedule
            case "mode":
                params["mode"] = job.spec.mode
            case "enabled":
                params["enabled"] = "1"
            case "comment":
                params["comment"] = job.comment
            case "all":
                params["all"] = "0"
            case "retention":
                if job.spec.retention:
                    params["prune-backups"] = job.spec.prune_backups
                else:
                    deletes.append("prune-backups")
            case "node" | "pool":
                deletes.append(name)
    if deletes:
        params["delete"] = ",".join(deletes)
    return params


@dataclass
class BackupPlan:
    """The changes a run would make, and the reasons it refuses to make them."""

    creates: list[JobCreate] = field(default_factory=list)
    updates: list[JobUpdate] = field(default_factory=list)
    deletes: list[JobDelete] = field(default_factory=list)
    excludes: list[ExcludeChange] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def changes(self) -> list[Any]:
        """Every change, as the material of the plan fingerprint."""
        return [*self.excludes, *self.creates, *self.updates, *self.deletes]

    @property
    def has_changes(self) -> bool:
        """True when a job or an exclusion would change."""
        return bool(self.changes)

    @property
    def counts(self) -> dict[str, int]:
        """Creates, updates (an exclusion change counts as one) and deletes."""
        return {
            "create": len(self.creates),
            "update": len(self.updates) + len(self.excludes),
            "delete": len(self.deletes),
        }

    def summary_lines(self) -> list[str]:
        """One line per change."""
        lines: list[str] = []
        for exclude in self.excludes:
            if exclude.add:
                lines.append(f"exclude {_ids(exclude.add)} from job {exclude.job_id}")
            if exclude.remove:
                lines.append(f"stop excluding {_ids(exclude.remove)} from job {exclude.job_id}")
        for create in self.creates:
            spec = create.spec
            lines.append(
                f"create job {create.job_id} for {create.guest}: "
                f"{spec.storage}, {spec.schedule}, {spec.mode}"
            )
        for update in self.updates:
            lines.append(f"update job {update.job_id} ({', '.join(update.fields)})")
        for delete in self.deletes:
            lines.append(f"delete job {delete.job_id}")
        return lines


def _ids(ids: Collection[int]) -> str:
    return ", ".join(str(i) for i in sorted(ids))


def _node_matches(job: LiveJob, node: str | None) -> bool:
    return job.node is None or node is None or job.node == node


def _diff_fields(job: LiveJob, vmid: int, spec: BackupSpec, comment: str) -> tuple[str, ...]:
    """Name what differs between a live own job and the declared one."""
    fields: list[str] = []
    checks = (
        ("vmid", job.vmids != frozenset({vmid})),
        ("all", job.all),
        ("pool", job.pool is not None),
        ("storage", job.storage != spec.storage),
        ("schedule", job.schedule != spec.schedule),
        ("mode", job.mode != spec.mode),
        ("retention", job.prune != spec.retention),
        ("enabled", not job.enabled),
        ("node", job.node is not None),
        ("comment", job.comment != comment),
    )
    for name, differs in checks:
        if differs:
            fields.append(name)
    return tuple(fields)


class _Builder:
    """Collects the changes of one plan."""

    def __init__(
        self,
        env: str,
        jobs: list[LiveJob],
        live_guests: Mapping[int, LiveGuest],
        pool_members: Mapping[str, frozenset[int] | None],
        add_only: bool,
    ) -> None:
        self.env = env
        self.jobs = jobs
        self.live_guests = live_guests
        self.pool_members = pool_members
        self.add_only = add_only
        self.plan = BackupPlan()
        self.by_id = {j.id: j for j in jobs}
        self.own = [j for j in jobs if j.id.startswith(JOB_PREFIX)]
        self.hand_made = [j for j in jobs if not j.id.startswith(JOB_PREFIX)]
        self.desired: set[str] = set()
        self.deleted: dict[str, JobDelete] = {}
        self.exclude_add: dict[str, set[int]] = {}
        self.exclude_remove: dict[str, set[int]] = {}
        self.warned: set[str] = set()

    def warn(self, message: str) -> None:
        if message not in self.warned:
            self.warned.add(message)
            self.plan.warnings.append(message)

    def delete_job(self, job: LiveJob) -> None:
        if self.add_only or job.id in self.deleted:
            return
        parsed = parse_comment(job.comment)
        self.deleted[job.id] = JobDelete(job.id, parsed.guest if parsed else "")

    def unexclude(self, vmid: int | None) -> None:
        """Take *vmid* out of the exclude list of every hand-made job that names it."""
        if self.add_only or vmid is None:
            return
        for job in self.hand_made:
            if job.all and vmid in job.exclude:
                self.exclude_remove.setdefault(job.id, set()).add(vmid)

    def _owned_by(self, job: LiveJob, guest: GuestBackup) -> bool:
        parsed = parse_comment(job.comment)
        return parsed is not None and parsed.env == self.env and parsed.guest == guest.ref

    def guest_without_key(self, guest: GuestBackup, previous: GuestBackup | None) -> None:
        """A guest that declares no ``backup``: undo what an earlier apply did for it."""
        for job in self.own:
            if self._owned_by(job, guest):
                self.delete_job(job)
        if previous is None:
            return
        if isinstance(previous.backup, BackupSpec) and (vmid := guest.vmid or previous.vmid):
            existing = self.by_id.get(own_job_id(vmid))
            parsed = parse_comment(existing.comment) if existing else None
            if existing is not None and (parsed is None or parsed.env == self.env):
                self.delete_job(existing)
        if previous.backup is False:
            self.unexclude(previous.vmid)

    def guest_excluded(
        self, guest: GuestBackup, node: str | None, previous: GuestBackup | None
    ) -> None:
        """A guest with ``backup: false``."""
        vmid = guest.vmid
        if vmid is None:
            return
        for job in self.hand_made:
            if job.all:
                if _node_matches(job, node) and vmid not in job.exclude:
                    self.exclude_add.setdefault(job.id, set()).add(vmid)
            elif job.enabled and self._covers(job, vmid, explicit=True):
                self.warn(
                    f"{guest.ref} cannot be kept out of job '{job.id}', which names it "
                    "or covers it through a pool; edit that job by hand"
                )
        for job in self.own:
            if self._owned_by(job, guest) or job.id == own_job_id(vmid):
                parsed = parse_comment(job.comment)
                if parsed is None or parsed.env == self.env:
                    self.delete_job(job)
        if previous is not None and previous.backup is False and previous.vmid != vmid:
            self.unexclude(previous.vmid)

    def _covers(self, job: LiveJob, vmid: int, *, explicit: bool = False) -> bool:
        """Whether an enabled job that is not "all" names *vmid*, directly or by pool."""
        if vmid in job.vmids:
            return True
        if job.pool is None:
            return False
        if job.id not in self.pool_members:
            return False
        members = self.pool_members[job.id]
        if members is None:
            return explicit  # unknown: say so for an exclusion, stay quiet for a double check
        return vmid in members

    def guest_with_job(
        self, guest: GuestBackup, spec: BackupSpec, node: str | None, previous: GuestBackup | None
    ) -> None:
        """A guest that declares its own job."""
        vmid = guest.vmid
        if vmid is None:
            return
        job_id = own_job_id(vmid)
        self.desired.add(job_id)
        comment = build_comment(self.env, guest)
        job = self.by_id.get(job_id)
        if job is None:
            self.plan.creates.append(JobCreate(job_id, guest.ref, vmid, spec, comment))
        else:
            parsed = parse_comment(job.comment)
            if parsed is not None and parsed.env != self.env:
                self.plan.refusals.append(
                    f"job '{job_id}' belongs to environment '{parsed.env}', not to '{self.env}'"
                )
            else:
                fields = _diff_fields(job, vmid, spec, comment)
                if fields:
                    self.plan.updates.append(
                        JobUpdate(job_id, guest.ref, vmid, spec, comment, fields)
                    )
        for stale in self.own:
            if stale.id != job_id and self._owned_by(stale, guest):
                self.delete_job(stale)
        if previous is not None and previous.backup is False:
            self.unexclude(previous.vmid)
        self._warn_double_cover(guest, vmid, node, job_id)

    def _warn_double_cover(
        self, guest: GuestBackup, vmid: int, node: str | None, job_id: str
    ) -> None:
        for job in self.jobs:
            if job.id == job_id or job.id in self.deleted or not job.enabled:
                continue
            if job.id.startswith(JOB_PREFIX):
                continue
            covered = (
                job.all and vmid not in job.exclude and _node_matches(job, node)
                if job.all
                else self._covers(job, vmid)
            )
            if covered:
                self.warn(
                    f"{guest.ref} has its own backup job and is also covered by job "
                    f"'{job.id}'; it is backed up twice"
                )

    def sweep(self, managed: list[GuestBackup], declared: set[tuple[str, str]]) -> None:
        """Remove what a guest no longer declared in the configuration left behind."""
        for job in self.own:
            if job.id in self.desired or job.id in self.deleted:
                continue
            parsed = parse_comment(job.comment)
            if parsed is None:
                self.warn(
                    f"job '{job.id}' uses the reserved prefix '{JOB_PREFIX}' without an "
                    "InfraFoundry comment; it is left alone"
                )
            elif parsed.env == self.env:
                self.delete_job(job)
        for previous in managed:
            gone = previous.vmid is not None and previous.vmid not in self.live_guests
            if (previous.kind, previous.name) not in declared and previous.backup is False and gone:
                self.unexclude(previous.vmid)

    def finish(self) -> BackupPlan:
        plan = self.plan
        plan.deletes = sorted(self.deleted.values(), key=lambda d: d.job_id)
        for job_id in sorted(set(self.exclude_add) | set(self.exclude_remove)):
            job = self.by_id[job_id]
            add = self.exclude_add.get(job_id, set()) - job.exclude
            remove = (self.exclude_remove.get(job_id, set()) & job.exclude) - add
            if add or remove:
                plan.excludes.append(
                    ExcludeChange(job_id, tuple(sorted(add)), tuple(sorted(remove)))
                )
        plan.creates.sort(key=lambda c: c.job_id)
        plan.updates.sort(key=lambda u: u.job_id)
        plan.refusals = sorted(set(plan.refusals))
        return plan


def build_backup_plan(
    env: str,
    guests: list[GuestBackup],
    managed: list[GuestBackup],
    jobs: list[LiveJob],
    live_guests: Mapping[int, LiveGuest],
    pool_members: Mapping[str, frozenset[int] | None] | None = None,
    *,
    scoped: bool = False,
    add_only: bool = False,
    require_live: bool = False,
) -> BackupPlan:
    """Compare the declared guest backups with the live jobs.

    Args:
        env: Environment name; marks the jobs this environment owns.
        guests: The guests in scope, with their declared ``backup``.
        managed: The guests as the last apply recorded them (the state rows).
        jobs: The cluster's backup jobs.
        live_guests: Every guest of the cluster, by VMID.
        pool_members: For each job that names a pool, the VMIDs it covers; None when unread.
        scoped: The run is filtered to named guests: only those are touched, and no orphan
            sweep runs.
        add_only: Suppress job deletes and exclusion removals (drift and remediation).
        require_live: Skip, with a warning, a guest that is not in the cluster (apply after
            Terraform); a plan lets a guest that is not created yet through.

    Returns:
        The plan.
    """
    builder = _Builder(env, jobs, live_guests, pool_members or {}, add_only)
    previous_by_key = {(g.kind, g.name): g for g in managed}
    seen_ids: dict[int, str] = {}
    for guest in sorted(guests, key=lambda g: g.ref):
        previous = previous_by_key.get((guest.kind, guest.name))
        live = live_guests.get(guest.vmid) if guest.vmid is not None else None
        if guest.backup is not None and guest.vmid is not None:
            other = seen_ids.setdefault(guest.vmid, guest.ref)
            if other != guest.ref:
                builder.plan.refusals.append(
                    f"{other} and {guest.ref} both use ID {guest.vmid}; backup needs a unique ID"
                )
                continue
        if require_live and guest.backup is not None and live is None:
            builder.warn(
                f"{guest.ref} (ID {guest.vmid}) is not in the cluster; its backup setting "
                "was skipped"
            )
            continue
        node = live.node if live is not None else guest.node
        if guest.backup is None:
            builder.guest_without_key(guest, previous)
        elif guest.backup is False:
            builder.guest_excluded(guest, node, previous)
        else:
            builder.guest_with_job(guest, guest.backup, node, previous)
    if not scoped:
        builder.sweep(managed, {(g.kind, g.name) for g in guests})
    return builder.finish()
