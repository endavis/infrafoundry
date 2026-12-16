"""``ResticRestorer.run_backup`` against a fake cluster (#1986)."""

from __future__ import annotations

import pytest

from infrafoundry.providers.kubernetes.restore.restorer import ResticRestorer
from infrafoundry.providers.kubernetes.restore.spec import RestoreError, restore_spec

from .restore_fake import (
    NEW_ID,
    OLDER_ID,
    SNAPSHOT_ID,
    FakeClock,
    FakeKube,
    backup_resources,
    make_snapshot,
)

pytestmark = pytest.mark.unit

KNOWN = [make_snapshot(OLDER_ID), make_snapshot(SNAPSHOT_ID)]


def run(kube: FakeKube, stamp: str = "1", lines: list[str] | None = None):  # type: ignore[no-untyped-def]
    resources = backup_resources()
    spec = restore_spec(resources[0], resources)
    clock = FakeClock()
    restorer = ResticRestorer(
        kube,
        spec,
        sleep=clock.sleep,
        clock=clock.clock,
        progress=(lines if lines is not None else []).append,
        stamp=lambda: stamp,
    )
    return restorer.run_backup(KNOWN)


def test_success_returns_the_new_snapshot_and_changes_nothing_else() -> None:
    kube = FakeKube(replicas=2, suspended=True)
    lines: list[str] = []
    snap = run(kube, lines=lines)
    assert snap.id == NEW_ID
    assert kube.events == ["job:backup", "delete:backup", "job:snapshots", "delete:snapshots"]
    assert kube.replicas == 2 and kube.suspended is True
    assert kube.jobs == {}
    assert any("app-backup-backup-1" in line for line in lines)


def test_active_backup_is_refused() -> None:
    kube = FakeKube()
    kube.active_jobs = 1
    with pytest.raises(RestoreError, match="running now") as err:
        run(kube)
    assert err.value.step == "check-backup-idle"
    assert kube.events == []


def test_missing_job_template_is_refused() -> None:
    kube = FakeKube()
    kube.job_template = None
    with pytest.raises(RestoreError, match="no job template"):
        run(kube)
    assert kube.events == []


def test_failed_job_is_kept_with_a_log_tail() -> None:
    kube = FakeKube()
    kube.backup_outcome = "failed"
    with pytest.raises(RestoreError) as err:
        run(kube)
    assert err.value.step == "backup-job"
    assert "kept for inspection" in err.value.reason
    assert len(err.value.log_tail.splitlines()) == 40
    assert err.value.log_tail.endswith("backup line 99")
    assert err.value.state == "the workload and the CronJob were not changed"
    assert list(kube.jobs) == ["app-backup-backup-1"]


def test_failed_job_error_carries_the_condition_message() -> None:
    kube = FakeKube()
    kube.backup_outcome = "failed"
    kube.job_conditions = [
        {"type": "Failed", "reason": "BackoffLimitExceeded", "message": "Job has reached the limit"}
    ]
    with pytest.raises(RestoreError) as err:
        run(kube)
    assert "Job has reached the limit" in err.value.reason
    assert err.value.log_tail.endswith("backup line 99")


def test_failed_job_without_a_readable_log_says_so() -> None:
    kube = FakeKube()
    kube.backup_outcome = "failed"
    kube.logs_gone = True
    kube.job_conditions = [{"type": "Failed", "message": "Job has reached the limit"}]
    with pytest.raises(RestoreError) as err:
        run(kube)
    assert "the log could not be read" in err.value.reason
    assert "Job has reached the limit" in err.value.reason
    assert err.value.log_tail == ""


def test_pending_job_times_out() -> None:
    kube = FakeKube()
    kube.backup_outcome = "pending"
    with pytest.raises(RestoreError, match="timed out") as err:
        run(kube)
    assert err.value.step == "backup-job"


def test_no_new_snapshot_fails_at_find_snapshot() -> None:
    kube = FakeKube()
    kube.backup_makes_snapshot = False
    with pytest.raises(RestoreError, match="no new snapshot") as err:
        run(kube)
    assert err.value.step == "find-snapshot"
    assert err.value.state == "the workload and the CronJob were not changed"


def test_api_error_is_wrapped_with_its_step() -> None:
    kube = FakeKube()
    kube.fail_on = {"create_job"}
    with pytest.raises(RestoreError) as err:
        run(kube)
    assert err.value.step == "backup-job"


def test_later_success_deletes_the_earlier_failed_backup_job() -> None:
    kube = FakeKube()
    kube.backup_outcome = "failed"
    with pytest.raises(RestoreError):
        run(kube, "1")
    kube.backup_outcome = "succeeded"
    lines: list[str] = []
    run(kube, "2", lines)
    assert kube.jobs == {}
    assert any("earlier backup Job app-backup-backup-1" in line for line in lines)


def test_restore_and_listing_jobs_are_not_deleted() -> None:
    kube = FakeKube()
    kube.restore_outcome = "failed"
    resources = backup_resources()
    spec = restore_spec(resources[0], resources)
    from infrafoundry.providers.kubernetes.restore.jobs import restore_job, snapshots_job

    kube.create_job("app", restore_job(spec, "app-backup-restore-1", SNAPSHOT_ID))
    kube.create_job("app", snapshots_job(spec, "app-backup-snapshots-9"))
    run(kube)
    assert sorted(kube.jobs) == ["app-backup-restore-1", "app-backup-snapshots-9"]
