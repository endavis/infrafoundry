"""Plan, apply and destroy the backup jobs of Proxmox guests through the API (#2103).

Every run reads the cluster's jobs, guests and storages first and computes its changes from
that live state, never from an earlier plan: Proxmox itself removes a guest's VMID from a job
when the guest is destroyed, so a rebuilt guest must get its job or exclusion back in the same
apply. The manager never calls a storage content endpoint: backups are kept.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.backup.plan import (
    BackupPlan,
    ExcludeChange,
    JobCreate,
    JobUpdate,
    LiveGuest,
    LiveJob,
    build_backup_plan,
    create_params,
    split_vmid_list,
    update_params,
)
from infrafoundry.providers.proxmox.backup.spec import (
    JOB_PREFIX,
    BackupSpec,
    GuestBackup,
    own_job_id,
    parse_comment,
)

logger = logging.getLogger(__name__)


@dataclass
class BackupApplyResult:
    """What an apply or destroy did."""

    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    counts: dict[str, int] = field(default_factory=lambda: {"create": 0, "update": 0, "delete": 0})
    completed: list[str] = field(default_factory=list)
    outcomes: list[Any] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """True when nothing was refused and no step failed."""
        return not self.refusals and self.error is None


@dataclass
class _Live:
    """What one run read from the cluster."""

    jobs: list[LiveJob]
    guests: dict[int, LiveGuest]
    storages: dict[str, dict[str, Any]]
    pool_members: dict[str, frozenset[int] | None]


def covered_vmids(data: Any) -> frozenset[int] | None:
    """Read the guests a job covers from ``included_volumes``.

    The response is a tree whose top-level children are the guests. Returns None when the
    shape is not recognised, so the caller can say so instead of guessing.
    """
    if not isinstance(data, Mapping):
        return None
    tree = data.get("data")
    if not isinstance(tree, Mapping) or not isinstance(tree.get("children"), list):
        return None
    ids: set[int] = set()
    for child in tree["children"]:
        raw = child.get("id") if isinstance(child, Mapping) else None
        text = str(raw).rsplit("/", 1)[-1]
        if text.isdigit():
            ids.add(int(text))
        else:
            return None
    return frozenset(ids)


def _listing(response: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    data = response.get("data")
    return [item for item in data if isinstance(item, Mapping)] if isinstance(data, list) else []


class BackupManager:
    """Reads and writes the cluster's backup jobs."""

    def __init__(self, client: ProxmoxClient) -> None:
        """Wire the API client."""
        self._client = client

    # -- reading -----------------------------------------------------------------------

    def _read(self, *, need_storages: bool) -> _Live:
        jobs = [
            job
            for raw in _listing(self._client.get_json("cluster/backup"))
            if (job := LiveJob.from_api(raw)) is not None
        ]
        guests: dict[int, LiveGuest] = {}
        resources = self._client.get_json("cluster/resources", params={"type": "vm"})
        for raw in _listing(resources):
            vmid, node = raw.get("vmid"), raw.get("node")
            if isinstance(vmid, int) and isinstance(node, str):
                guests[vmid] = LiveGuest(vmid, node, str(raw.get("name") or ""))
        storages: dict[str, dict[str, Any]] = {}
        if need_storages:
            for raw in _listing(self._client.get_json("storage")):
                if raw.get("storage"):
                    storages[str(raw["storage"])] = dict(raw)
        members: dict[str, frozenset[int] | None] = {}
        for job in jobs:
            if job.pool is None:
                continue
            try:
                members[job.id] = covered_vmids(
                    self._client.get_json(f"cluster/backup/{job.id}/included_volumes")
                )
            except APIError as exc:
                if exc.status_code in (401, 403):
                    raise
                members[job.id] = None
        return _Live(jobs, guests, storages, members)

    def _storage_refusals(
        self,
        guests: list[GuestBackup],
        live: _Live,
        accepted: Collection[str],
    ) -> list[str]:
        refusals: list[str] = []
        for guest in guests:
            spec = guest.backup
            if not isinstance(spec, BackupSpec):
                continue
            info = live.storages.get(spec.storage)
            if info is None:
                if spec.storage not in accepted:
                    refusals.append(f"{guest.ref}: backup storage '{spec.storage}' does not exist")
                continue
            content = {c.strip() for c in str(info.get("content") or "").split(",")}
            if "backup" not in content:
                refusals.append(
                    f"{guest.ref}: storage '{spec.storage}' does not allow backup content"
                )
                continue
            nodes = {n.strip() for n in str(info.get("nodes") or "").split(",") if n.strip()}
            live_guest = live.guests.get(guest.vmid) if guest.vmid is not None else None
            node = live_guest.node if live_guest is not None else guest.node
            if nodes and node is not None and node not in nodes:
                refusals.append(
                    f"{guest.ref}: storage '{spec.storage}' is not available on node '{node}'"
                )
        return refusals

    def _plan_from(
        self,
        env: str,
        guests: list[GuestBackup],
        managed: list[GuestBackup],
        live: _Live,
        *,
        scoped: bool,
        add_only: bool,
        require_live: bool,
        accepted_storages: Collection[str],
    ) -> BackupPlan:
        plan = build_backup_plan(
            env,
            guests,
            managed,
            live.jobs,
            live.guests,
            live.pool_members,
            scoped=scoped,
            add_only=add_only,
            require_live=require_live,
        )
        in_plan = {c.guest for c in plan.creates} | {u.guest for u in plan.updates}
        plan.refusals = sorted(
            {
                *plan.refusals,
                *self._storage_refusals(
                    [g for g in guests if g.ref in in_plan], live, accepted_storages
                ),
            }
        )
        return plan

    # -- plan --------------------------------------------------------------------------

    def plan(
        self,
        env: str,
        guests: list[GuestBackup],
        managed: list[GuestBackup],
        *,
        scoped: bool = False,
        add_only: bool = False,
        accepted_storages: Collection[str] = (),
    ) -> BackupPlan:
        """Diff the declared backups against the live cluster; writes nothing.

        Args:
            env: Environment name.
            guests: The guests in scope.
            managed: The guests as the last apply recorded them.
            scoped: The run names guests; touch only those and skip the orphan sweep.
            add_only: Suppress deletes and exclusion removals.
            accepted_storages: Storages declared in the same configuration with backup content;
                a plan accepts them before they exist.

        Raises:
            APIError: If the cluster cannot be read.
        """
        live = self._read(need_storages=any(isinstance(g.backup, BackupSpec) for g in guests))
        return self._plan_from(
            env,
            guests,
            managed,
            live,
            scoped=scoped,
            add_only=add_only,
            require_live=False,
            accepted_storages=accepted_storages,
        )

    # -- apply -------------------------------------------------------------------------

    def apply(
        self,
        env: str,
        guests: list[GuestBackup],
        managed: list[GuestBackup],
        *,
        scoped: bool = False,
        add_only: bool = False,
    ) -> BackupApplyResult:
        """Write the difference between the declared backups and the live cluster.

        Order: exclusions, then creates and updates, then deletes. The plan is built again from
        the live state, so a guest rebuilt in this apply gets its job or exclusion back.
        """
        result = BackupApplyResult()
        try:
            live = self._read(need_storages=any(isinstance(g.backup, BackupSpec) for g in guests))
            plan = self._plan_from(
                env,
                guests,
                managed,
                live,
                scoped=scoped,
                add_only=add_only,
                require_live=True,
                accepted_storages=(),
            )
        except APIError as exc:
            result.error = f"cannot read the Proxmox backup jobs: {exc.message}"
            return result
        result.warnings.extend(plan.warnings)
        if plan.refusals:
            result.refusals = list(plan.refusals)
            return result
        try:
            self._write_all(plan, result)
            if result.error is None:
                self._verify(plan, guests, live, result)
        except APIError as exc:
            result.error = f"a Proxmox backup job request failed: {exc.message}"
        return result

    def _write_all(self, plan: BackupPlan, result: BackupApplyResult) -> None:
        for exclude in plan.excludes:
            if self._write_exclude(exclude, result):
                result.counts["update"] += 1
                result.completed.append(f"exclusion in job {exclude.job_id}")
        for create in plan.creates:
            self._client.post_json("cluster/backup", create_params(create))
            result.counts["create"] += 1
            result.completed.append(f"create job {create.job_id}")
        for update in plan.updates:
            self._client.put_json(f"cluster/backup/{update.job_id}", update_params(update))
            result.counts["update"] += 1
            result.completed.append(f"update job {update.job_id}")
        for delete in plan.deletes:
            self._delete_job(delete.job_id)
            result.counts["delete"] += 1
            result.completed.append(f"delete job {delete.job_id}")

    def _write_exclude(self, change: ExcludeChange, result: BackupApplyResult) -> bool:
        """Edit the exclude list of a hand-made job; True when something was written.

        The job is read again just before the write, so an entry somebody else added since the
        plan is kept. Only ``exclude`` (or ``delete=exclude``) is sent.
        """
        data = self._client.get_json(f"cluster/backup/{change.job_id}").get("data")
        raw: Mapping[str, Any] = data if isinstance(data, Mapping) else {}
        job = LiveJob.from_api({"id": change.job_id, **raw})
        if job is None or not job.all:
            result.warnings.append(
                f"job '{change.job_id}' changed since it was read and no longer covers all "
                "guests; its exclusions were left alone"
            )
            return False
        new = (job.exclude | set(change.add)) - set(change.remove)
        if new == job.exclude:
            return False
        # An entry that is not a plain ID is somebody else's: keep it as it is.
        others = [e for e in split_vmid_list(raw.get("exclude")) if not e.isdigit()]
        listed = ",".join([*(str(v) for v in sorted(new)), *others])
        body = {"exclude": listed} if listed else {"delete": "exclude"}
        self._client.put_json(f"cluster/backup/{change.job_id}", body)
        return True

    def _delete_job(self, job_id: str) -> None:
        """Delete a job. A failed request is fine when a second read shows the job gone."""
        try:
            self._client.delete_json(f"cluster/backup/{job_id}")
        except APIError as exc:
            if exc.status_code in (401, 403):
                raise
            remaining = [
                j.id
                for raw in _listing(self._client.get_json("cluster/backup"))
                if (j := LiveJob.from_api(raw)) is not None
            ]
            if job_id in remaining:
                raise

    def _verify(
        self,
        plan: BackupPlan,
        guests: list[GuestBackup],
        live: _Live,
        result: BackupApplyResult,
    ) -> None:
        """Check with ``included_volumes`` that the writes did what they were meant to."""
        by_vmid = {g.vmid: g for g in guests if g.vmid is not None}
        unverified: list[str] = []
        for exclude in plan.excludes:
            if not exclude.add:
                continue
            covered = self._covered(exclude.job_id)
            if covered is None:
                unverified.append(exclude.job_id)
                continue
            still = sorted(set(exclude.add) & covered)
            if still:
                result.error = (
                    f"job '{exclude.job_id}' still covers ID {still[0]} after it was excluded"
                )
                return
        items: list[JobCreate | JobUpdate] = [*plan.creates, *plan.updates]
        for item in items:
            covered = self._covered(item.job_id)
            if covered is None:
                unverified.append(item.job_id)
            elif covered != frozenset({item.vmid}):
                guest = by_vmid.get(item.vmid)
                result.error = (
                    f"job '{item.job_id}' covers IDs {sorted(covered)} instead of only "
                    f"{item.vmid}" + (f" ({guest.ref})" if guest else "")
                )
                return
        for job_id in sorted(set(unverified)):
            result.warnings.append(
                f"could not verify what job '{job_id}' covers: unexpected response"
            )

    def _covered(self, job_id: str) -> frozenset[int] | None:
        return covered_vmids(self._client.get_json(f"cluster/backup/{job_id}/included_volumes"))

    # -- destroy -----------------------------------------------------------------------

    def destroy(self, env: str, guests: list[GuestBackup]) -> BackupApplyResult:
        """Delete the own jobs of the destroyed guests and clear their leftover exclusions.

        Runs after the guest is gone. Backups on the storage are never touched. An exclusion is
        removed only when its ID is no longer in the cluster, so a later guest that reuses the
        ID is backed up.
        """
        result = BackupApplyResult()
        try:
            live = self._read(need_storages=False)
        except APIError as exc:
            result.error = f"cannot read the Proxmox backup jobs: {exc.message}"
            return result
        try:
            for guest in sorted(guests, key=lambda g: g.ref):
                self._destroy_guest(env, guest, live, result)
        except APIError as exc:
            result.error = f"a Proxmox backup job request failed: {exc.message}"
        return result

    def _destroy_guest(
        self, env: str, guest: GuestBackup, live: _Live, result: BackupApplyResult
    ) -> None:
        if guest.backup is None or guest.vmid is None:
            return
        for job in live.jobs:
            if not job.id.startswith(JOB_PREFIX):
                continue
            parsed = parse_comment(job.comment)
            if parsed is not None and parsed.env != env:
                continue
            if job.id == own_job_id(guest.vmid) or (parsed and parsed.guest == guest.ref):
                self._delete_job(job.id)
                result.counts["delete"] += 1
                result.completed.append(f"delete job {job.id}")
        if guest.backup is not False or guest.vmid in live.guests:
            return
        for job in live.jobs:
            if job.id.startswith(JOB_PREFIX) or not job.all or guest.vmid not in job.exclude:
                continue
            change = ExcludeChange(job.id, remove=(guest.vmid,))
            if self._write_exclude(change, result):
                result.counts["update"] += 1
                result.completed.append(f"exclusion in job {job.id}")
