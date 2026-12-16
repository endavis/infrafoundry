"""A successful restore deletes the restore Jobs a failed run kept (#1982)."""

from __future__ import annotations

import pytest

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.providers.kubernetes.restore.jobs import snapshots_job
from infrafoundry.providers.kubernetes.restore.restorer import ResticRestorer
from infrafoundry.providers.kubernetes.restore.spec import RestoreError, restore_spec

from .restore_fake import FakeClock, FakeKube, backup_resources, make_snapshot

pytestmark = pytest.mark.unit


def run(kube: FakeKube, stamp: str, lines: list[str] | None = None) -> None:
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
    restorer.restore(make_snapshot())


def fail_first(kube: FakeKube) -> None:
    kube.restore_outcome = "failed"
    with pytest.raises(RestoreError):
        run(kube, "1")
    kube.restore_outcome = "succeeded"


def test_failed_restore_keeps_its_job() -> None:
    kube = FakeKube()
    fail_first(kube)
    assert list(kube.jobs) == ["app-backup-restore-1"]


def test_later_success_deletes_the_earlier_failed_restore_job() -> None:
    kube = FakeKube()
    fail_first(kube)
    lines: list[str] = []
    run(kube, "2", lines)
    assert kube.jobs == {}
    assert any("app-backup-restore-1" in line for line in lines)


def test_listing_jobs_are_not_deleted() -> None:
    kube = FakeKube()
    resources = backup_resources()
    spec = restore_spec(resources[0], resources)
    kube.create_job("app", snapshots_job(spec, "app-backup-snapshots-9"))
    run(kube, "2")
    assert list(kube.jobs) == ["app-backup-snapshots-9"]


def test_legacy_restore_job_without_the_kind_label_is_deleted() -> None:
    kube = FakeKube()
    fail_first(kube)
    del kube.jobs["app-backup-restore-1"]["metadata"]["labels"]["infrafoundry/restore-kind"]
    run(kube, "2")
    assert kube.jobs == {}


def test_a_deletion_error_does_not_fail_the_restore() -> None:
    kube = FakeKube()
    fail_first(kube)
    original = kube.delete_job

    def refuse(namespace: str, name: str) -> None:
        if name == "app-backup-restore-1":
            raise InfraFoundryError("refused")
        original(namespace, name)

    kube.delete_job = refuse  # type: ignore[method-assign]
    run(kube, "2")
    assert list(kube.jobs) == ["app-backup-restore-1"]
    assert kube.replicas == 1 and kube.suspended is False
