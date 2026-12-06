"""The restore sequence against a fake cluster (#1749)."""

from __future__ import annotations

import pytest

from infrafoundry.providers.kubernetes.restore.restorer import ResticRestorer
from infrafoundry.providers.kubernetes.restore.spec import RestoreError, RestoreSpec, restore_spec

from .restore_fake import SNAPSHOT_ID, FakeClock, FakeKube, backup_resources, make_snapshot

pytestmark = pytest.mark.unit


def build(kube: FakeKube, **restore: object) -> tuple[ResticRestorer, RestoreSpec, list[str]]:
    resources = backup_resources(**restore)
    spec = restore_spec(resources[0], resources)
    clock = FakeClock()
    lines: list[str] = []
    restorer = ResticRestorer(
        kube,
        spec,
        sleep=clock.sleep,
        clock=clock.clock,
        progress=lines.append,
        stamp=lambda: "1",
    )
    return restorer, spec, lines


def test_list_snapshots_runs_and_deletes_the_job() -> None:
    kube = FakeKube()
    restorer, _, _ = build(kube)
    snapshots = restorer.list_snapshots()
    assert [s.id[:8] for s in snapshots] == ["e5f6a7b8", "a1b2c3d4"]
    assert kube.events == ["job:snapshots", "delete:snapshots"]
    assert kube.replicas == 1 and not kube.suspended


def test_list_snapshots_failure_deletes_the_job_and_names_the_step() -> None:
    kube = FakeKube()
    kube.snapshots_outcome = "failed"
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.list_snapshots()
    assert info.value.step == "list-snapshots"
    assert kube.events[-1] == "delete:snapshots"


def test_list_snapshots_timeout_deletes_the_job() -> None:
    kube = FakeKube()
    kube.snapshots_outcome = "pending"
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError, match="timed out"):
        restorer.list_snapshots()
    assert kube.events[-1] == "delete:snapshots"


def test_list_snapshots_api_error_becomes_a_restore_error() -> None:
    kube = FakeKube()
    kube.fail_on = {"create_job"}
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.list_snapshots()
    assert info.value.step == "list-snapshots"


def test_restore_runs_the_steps_in_order() -> None:
    kube = FakeKube(replicas=2)
    restorer, _, lines = build(kube)
    restorer.restore(make_snapshot())
    assert kube.events == [
        "suspend:true",
        "scale:0",
        "pods:app=app",
        "pods:app=app",
        "job:restore",
        "delete:restore",
        "scale:2",
        "suspend:false",
    ]
    assert kube.replicas == 2 and kube.suspended is False
    assert any("restoring a1b2c3d4" in line for line in lines)


def test_restore_job_uses_the_chosen_snapshot_and_target() -> None:
    kube = FakeKube()
    restorer, _, _ = build(kube)
    seen: list[str] = []
    original = kube.create_job

    def spy(namespace: str, manifest: dict) -> None:  # type: ignore[type-arg]
        seen.append(manifest["spec"]["template"]["spec"]["containers"][0]["command"][-1])
        original(namespace, manifest)

    kube.create_job = spy  # type: ignore[method-assign]
    restorer.restore(make_snapshot())
    assert f"src={SNAPSHOT_ID}:/tmp/snap" in seen[0]
    assert 'restic restore "$src" --target /data' in seen[0]


def test_an_already_suspended_cronjob_stays_suspended() -> None:
    kube = FakeKube(suspended=True)
    restorer, _, _ = build(kube)
    restorer.restore(make_snapshot())
    assert kube.events[0] == "suspend:true" and kube.events[-1] == "suspend:true"
    assert kube.suspended is True


def test_a_workload_at_zero_replicas_is_not_waited_for() -> None:
    kube = FakeKube(replicas=0)
    kube.never_ready = True
    restorer, _, _ = build(kube)
    restorer.restore(make_snapshot())
    assert kube.replicas == 0 and kube.events[-1] == "suspend:false"


def test_a_running_backup_stops_before_any_change() -> None:
    kube = FakeKube()
    kube.active_jobs = 1
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "check-backup-idle" and kube.events == []
    assert info.value.state == "nothing was changed"


def test_suspend_failure_leaves_the_workload_running() -> None:
    kube = FakeKube()
    kube.fail_on = {"suspend_cronjob"}
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "suspend-cronjob" and "nothing was changed" in info.value.state
    assert kube.replicas == 1


def test_scale_down_failure_says_the_cronjob_is_suspended() -> None:
    kube = FakeKube()
    kube.fail_on = {"scale_workload"}
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "scale-down"
    assert "CronJob app-backup is suspended" in info.value.state and kube.suspended


def test_pods_that_never_stop_time_out_with_the_workload_down() -> None:
    kube = FakeKube()
    kube.pods_polls_left = 10**6
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError, match="timed out") as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "wait-pods-gone"
    assert "0 replicas (it ran 1)" in info.value.state and "infra apply" in info.value.state
    assert "job:restore" not in kube.events


def test_failed_restore_job_is_kept_with_a_log_tail() -> None:
    kube = FakeKube(replicas=2)
    kube.restore_outcome = "failed"
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    error = info.value
    assert error.step == "restore-job" and "kept for inspection" in error.reason
    assert error.log_tail.splitlines()[0] == "line 60" and len(error.log_tail.splitlines()) == 40
    assert "delete:restore" not in kube.events and any(n for n in kube.jobs)
    assert kube.replicas == 0 and kube.suspended
    assert "0 replicas (it ran 2)" in error.state


def test_restore_job_timeout_keeps_the_job() -> None:
    kube = FakeKube()
    kube.restore_outcome = "pending"
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError, match="timed out") as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "restore-job" and kube.jobs


def test_workload_that_does_not_become_ready_leaves_the_cronjob_suspended() -> None:
    kube = FakeKube()
    kube.never_ready = True
    restorer, _, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "wait-ready"
    assert "the data is restored" in info.value.state and kube.suspended
    assert "suspend:false" not in kube.events
