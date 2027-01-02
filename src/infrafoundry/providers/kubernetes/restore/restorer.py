"""The restore sequence (#1749, ADR-0045).

Also runs a backup on demand (#1986): a Job built from the backup CronJob's template, with the
new snapshot found by comparing the repository's listing before and after.

Lists snapshots with a short read-only Job, then stops the backup CronJob and the workload,
restores with a Job that mounts the claim, and starts everything again. From the first
change on, a failure leaves the cluster as it is and says so: nothing is rolled back,
because starting the workload on a half-restored volume would be worse.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.exceptions import InfraFoundryError

from .client import KubeApiError, KubeOps
from .jobs import (
    KIND_LABEL,
    MANAGED_LABEL,
    MANAGED_VALUE,
    backup_job,
    job_name,
    restore_job,
    snapshots_job,
)
from .references import reference_problems
from .snapshots import Snapshot, parse_snapshots, rooted_path
from .spec import RestoreError, RestoreSpec

LOG_TAIL_LINES = 40
POLL_SECONDS = 5.0


@dataclass(frozen=True)
class RestoreOutcome:
    """What a restore put back.

    Attributes:
        replicas: Replicas the workload was scaled back to.
        suspend: ``suspend`` the backup CronJob was set back to.
    """

    replicas: int
    suspend: bool


def _tail(text: str) -> str:
    return "\n".join(text.splitlines()[-LOG_TAIL_LINES:])


class ResticRestorer:
    """Runs the restore steps against a cluster."""

    def __init__(
        self,
        kube: KubeOps,
        spec: RestoreSpec,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        progress: Callable[[str], None] | None = None,
        stamp: Callable[[], str] | None = None,
    ) -> None:
        """Create the restorer.

        Args:
            kube: Cluster operations.
            spec: The restore spec.
            sleep: Waits between polls; replaced in tests.
            clock: Monotonic seconds; replaced in tests.
            progress: Receives one line per step.
            stamp: Returns a unique suffix for Job names; defaults to the epoch seconds.
        """
        self._kube = kube
        self._spec = spec
        self._sleep = sleep
        self._clock = clock
        self._say = progress or (lambda _line: None)
        self._stamp = stamp or (lambda: str(int(time.time())))

    def _wait(self, step: str, what: str, done: Callable[[], bool], timeout: int) -> None:
        deadline = self._clock() + timeout
        while not done():
            if self._clock() >= deadline:
                raise RestoreError(step, f"timed out after {timeout}s waiting for {what}")
            self._sleep(POLL_SECONDS)

    def _job_failure(self, step: str, name: str, status: dict[str, Any]) -> RestoreError:
        """Build the error for a failed Job: its log tail, or why there is none (#1988)."""
        reason = f"Job {name} failed (kept for inspection)"
        for condition in status.get("conditions") or []:
            if condition.get("type") == "Failed" and condition.get("message"):
                reason += f": {condition['message']}"
                break
        try:
            logs = self._kube.job_logs(self._spec.namespace, name, LOG_TAIL_LINES)
        except KubeApiError as exc:
            return RestoreError(step, f"{reason}; the log could not be read: {exc}")
        if not logs.strip():
            return RestoreError(
                step, f"{reason}; the log could not be read: the Job has no pod or its log is empty"
            )
        return RestoreError(step, reason, _tail(logs))

    def _run_job(
        self, step: str, manifest: dict[str, Any], timeout: int, *, logs: bool = True
    ) -> str:
        """Create a Job, wait for it and return its full log.

        The Job is deleted on success and kept on failure so it can be inspected. With
        ``logs=False`` the log is not fetched and ``""`` is returned.
        """
        spec = self._spec
        name = str(manifest["metadata"]["name"])
        self._kube.create_job(spec.namespace, manifest)

        def finished() -> bool:
            status = self._kube.get_job(spec.namespace, name).get("status") or {}
            if status.get("failed"):
                raise self._job_failure(step, name, status)
            return bool(status.get("succeeded"))

        self._wait(step, f"Job {name}", finished, timeout + 30)
        text = self._kube.job_logs(spec.namespace, name) if logs else ""
        self._kube.delete_job(spec.namespace, name)
        return text

    def check_references(self, *, restoring: bool) -> None:
        """Check the live objects of a Helm chart workload; does nothing without one.

        Args:
            restoring: Also refuse what makes scaling the workload down and up again unsafe.

        Raises:
            RestoreError: If an object is missing or unsuitable, or cannot be read.
        """
        spec = self._spec
        if spec.helm_release is None:
            return
        step = "check-references"
        self._say(f"checking the objects of Helm release {spec.helm_release} ...")
        try:
            problems = reference_problems(self._kube, spec, restoring=restoring)
        except InfraFoundryError as exc:
            error = RestoreError(step, str(exc))
            error.state = "nothing was changed"
            raise error from exc
        if problems:
            error = RestoreError(step, "; ".join(problems))
            error.state = "nothing was changed"
            raise error

    def list_snapshots(self) -> list[Snapshot]:
        """List the repository's snapshots (host and tag filtered) with a read-only Job.

        Returns:
            The snapshots, oldest first.

        Raises:
            RestoreError: If the Job fails, times out or prints no snapshot list.
        """
        spec = self._spec
        name = job_name(spec.backup, "snapshots", self._stamp())
        self._say(f"listing snapshots with Job {name} ...")
        try:
            logs = self._run_job("list-snapshots", snapshots_job(spec, name), spec.wait_timeout)
        except RestoreError:
            self._cleanup(name)
            raise
        except InfraFoundryError as exc:
            self._cleanup(name)
            raise RestoreError("list-snapshots", str(exc)) from exc
        return parse_snapshots(logs)

    def _cleanup(self, name: str) -> None:
        """Delete the read-only listing Job even after a failure; it holds no data."""
        with contextlib.suppress(InfraFoundryError):
            self._kube.delete_job(self._spec.namespace, name)

    def _remove_stale_jobs(self, kind: str, current: str) -> None:
        """Delete the ``kind`` Jobs an earlier failed run kept, once this run has succeeded.

        Other kinds and the current Job are left alone; a Job without the kind label is of
        this kind when its name starts with the kind's prefix.
        """
        spec = self._spec
        selector = f"{MANAGED_LABEL}={MANAGED_VALUE},infrafoundry/backup={spec.backup[:63]}"
        prefix = job_name(spec.backup, kind, "") + "-"
        try:
            jobs = self._kube.list_jobs(spec.namespace, selector)
        except InfraFoundryError:
            return
        for job in jobs:
            meta = job.get("metadata") or {}
            name = str(meta.get("name") or "")
            kind_label = (meta.get("labels") or {}).get(KIND_LABEL)
            is_kind = kind_label == kind if kind_label else name.startswith(prefix)
            if not name or name == current or not is_kind:
                continue
            try:
                self._kube.delete_job(spec.namespace, name)
            except InfraFoundryError:
                continue
            self._say(f"deleted the earlier {kind} Job {name}")

    def run_backup(self, known: list[Snapshot]) -> Snapshot:
        """Run the backup CronJob once and return the snapshot it made.

        The workload and the CronJob are not changed. The new snapshot is the newest one
        that is not in ``known``.

        Args:
            known: The snapshots listed before the backup.

        Returns:
            The new snapshot.

        Raises:
            RestoreError: At the failing step; ``state`` says what the cluster was left in.
        """
        spec = self._spec
        state = "the workload and the CronJob were not changed"
        before = {snap.id for snap in known}
        name = job_name(spec.backup, "backup", self._stamp())

        def wrap(step: str, action: Callable[[], Any]) -> Any:
            try:
                return action()
            except InfraFoundryError as exc:
                error = exc if isinstance(exc, RestoreError) else RestoreError(step, str(exc))
                error.state = state
                if error is not exc:
                    raise error from exc
                raise

        def build() -> dict[str, Any]:
            self._say(f"checking that backup {spec.backup} is idle ...")
            cronjob = self._kube.get_cronjob(spec.namespace, spec.backup)
            if (cronjob.get("status") or {}).get("active"):
                raise RestoreError("check-backup-idle", f"backup {spec.backup} is running now")
            return backup_job(spec, name, cronjob)

        def run() -> None:
            self._say(f"running backup with Job {name} ...")
            self._run_job("backup-job", manifest, spec.job_timeout, logs=False)
            self._remove_stale_jobs("backup", name)

        manifest: dict[str, Any] = wrap("check-backup-idle", build)
        wrap("backup-job", run)

        def find() -> Snapshot:
            new = [s for s in self.list_snapshots() if s.id not in before]
            if not new:
                raise RestoreError(
                    "find-snapshot",
                    "the backup Job succeeded but no new snapshot matches the restore "
                    "block's host/tags filter",
                )
            return new[-1]

        found: Snapshot = wrap("find-snapshot", find)
        return found

    def restore(self, snapshot: Snapshot) -> RestoreOutcome:
        """Restore a snapshot into the claim.

        A workload found at 0 replicas with its backup CronJob suspended is what a failed
        restore leaves; then the declared replicas and ``suspend`` are restored instead.
        A Helm chart workload found at 0 returns to the declared replicas even when the
        CronJob is not suspended, because an apply can resume it and leave the workload at 0.

        Args:
            snapshot: The snapshot to restore.

        Returns:
            The replicas and ``suspend`` the cluster was put back to.

        Raises:
            RestoreError: At the failing step; ``state`` says what the cluster was left in.
        """
        self.check_references(restoring=True)
        spec = self._spec
        ns = spec.namespace
        kube = self._kube
        chart = spec.helm_release is not None
        original_suspend = False
        original_replicas = 1
        found_suspend = False
        state = "nothing was changed"

        def step(name: str, line: str, action: Callable[[], None]) -> None:
            nonlocal state
            self._say(line)
            try:
                action()
            except InfraFoundryError as exc:
                error = exc if isinstance(exc, RestoreError) else RestoreError(name, str(exc))
                error.state = state
                if error is not exc:
                    raise error from exc
                raise

        def check_idle() -> None:
            nonlocal found_suspend
            cronjob = kube.get_cronjob(ns, spec.backup)
            if (cronjob.get("status") or {}).get("active"):
                raise RestoreError("check-backup-idle", f"backup {spec.backup} is running now")
            found_suspend = bool((cronjob.get("spec") or {}).get("suspend", False))

        def read_workload() -> None:
            nonlocal original_replicas
            workload = kube.get_workload(spec.workload_kind, ns, spec.workload_name)
            original_replicas = int((workload.get("spec") or {}).get("replicas", 1))

        def use_declared() -> None:
            nonlocal original_replicas, original_suspend
            original_suspend = found_suspend
            declared = spec.declared_replicas
            if original_replicas != 0:
                return
            if chart and declared is None:
                error = RestoreError(
                    "read-workload",
                    f"{spec.workload_name} is at 0 replicas and the restore block sets no replicas",
                )
                error.state = "nothing was changed"
                raise error
            if not declared or declared <= 0 or not (chart or found_suspend):
                return
            original_replicas = declared
            if found_suspend and spec.declared_suspend is not None:
                original_suspend = spec.declared_suspend
            reason = (
                f"with CronJob {spec.backup} suspended, as a failed restore leaves them"
                if found_suspend
                else "and it is installed by a Helm chart"
            )
            self._say(
                f"found {spec.workload_name} at 0 replicas {reason}; using the declared values "
                f"(replicas={original_replicas}, suspend={str(original_suspend).lower()})"
            )

        step("check-backup-idle", f"checking that backup {spec.backup} is idle ...", check_idle)
        step(
            "read-workload", f"reading {spec.workload_kind} {spec.workload_name} ...", read_workload
        )
        found_replicas = original_replicas
        use_declared()
        state = (
            f"nothing was changed: {spec.workload_kind} {spec.workload_name} runs "
            f"{found_replicas} replica(s)"
        )
        apply_effect = (
            f"a later `infra apply` resets the CronJob's suspend, which resumes backups of a "
            f"half-restored volume, but may leave {spec.workload_name}'s replicas as they are; "
            "rerun the restore first"
            if chart
            else "a later `infra apply` reverts both to the declared values"
        )
        restored = (
            f"{spec.workload_kind} {spec.workload_name} is at 0 replicas "
            f"(it ran {original_replicas}) and CronJob {spec.backup} is suspended "
            f"(it was {'suspended' if original_suspend else 'not suspended'}); "
            f"{apply_effect}"
        )

        step(
            "suspend-cronjob",
            f"suspending CronJob {spec.backup} ...",
            lambda: kube.suspend_cronjob(ns, spec.backup, True),
        )
        state = (
            f"CronJob {spec.backup} is suspended (it was "
            f"{'suspended' if original_suspend else 'not suspended'}); the workload still runs"
        )
        step(
            "scale-down",
            f"scaling {spec.workload_name} to 0 ...",
            lambda: kube.scale_workload(spec.workload_kind, ns, spec.workload_name, 0),
        )
        state = restored

        def pods_gone() -> None:
            workload = kube.get_workload(spec.workload_kind, ns, spec.workload_name)
            labels = ((workload.get("spec") or {}).get("selector") or {}).get("matchLabels")
            if not labels:
                raise RestoreError("wait-pods-gone", "the workload has no matchLabels selector")
            selector = ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
            self._wait(
                "wait-pods-gone",
                f"the pods of {spec.workload_name} to stop",
                lambda: not kube.list_pods(ns, selector),
                spec.wait_timeout,
            )

        step("wait-pods-gone", "waiting for the pods to stop ...", pods_gone)

        def run_restore() -> None:
            name = job_name(spec.backup, "restore", self._stamp())
            self._say(f"restoring {snapshot.short_id} with Job {name} ...")
            rooted = rooted_path(snapshot, spec.snapshot_path)
            job = restore_job(spec, name, snapshot.id, rooted)
            self._run_job("restore-job", job, spec.job_timeout)
            self._remove_stale_jobs("restore", name)

        step("restore-job", "starting the restore Job ...", run_restore)
        step(
            "scale-up",
            f"scaling {spec.workload_name} back to {original_replicas} ...",
            lambda: kube.scale_workload(
                spec.workload_kind, ns, spec.workload_name, original_replicas
            ),
        )
        state = (
            f"the data is restored; {spec.workload_kind} {spec.workload_name} was scaled to "
            f"{original_replicas} but is not ready, and CronJob {spec.backup} is suspended"
        )
        if chart:
            state += (
                "; a later `infra apply` resets the CronJob's suspend but may leave the replicas"
            )

        def ready() -> None:
            def is_ready() -> bool:
                workload = kube.get_workload(spec.workload_kind, ns, spec.workload_name)
                return int((workload.get("status") or {}).get("readyReplicas", 0)) >= (
                    original_replicas
                )

            if original_replicas:
                self._wait("wait-ready", "the workload to be ready", is_ready, spec.wait_timeout)

        step("wait-ready", "waiting for the workload to be ready ...", ready)
        step(
            "resume-cronjob",
            f"setting CronJob {spec.backup} suspend={str(original_suspend).lower()} ...",
            lambda: kube.suspend_cronjob(ns, spec.backup, original_suspend),
        )
        if chart:
            self._say(
                f"{spec.workload_name} comes from Helm release {spec.helm_release}: a later "
                "`infra apply` resets the CronJob's suspend but may leave the replicas at "
                f"{original_replicas}"
            )
        return RestoreOutcome(original_replicas, original_suspend)
