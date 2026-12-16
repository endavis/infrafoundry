"""The Job built from a backup CronJob's template (#1986)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from infrafoundry.providers.kubernetes.restore.jobs import backup_job
from infrafoundry.providers.kubernetes.restore.spec import RestoreError, restore_spec

from .restore_fake import backup_resources, cronjob_template

pytestmark = pytest.mark.unit


def build(template: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    resources = backup_resources()
    spec = restore_spec(resources[0], resources)
    cronjob: dict[str, Any] = {"spec": {"jobTemplate": template or cronjob_template()}}
    return cronjob, backup_job(spec, "app-backup-backup-1", cronjob)


def test_containers_are_copied_unchanged() -> None:
    _, job = build()
    template_pod = cronjob_template()["spec"]["template"]["spec"]
    assert job["spec"]["template"]["spec"]["containers"] == template_pod["containers"]
    assert job["kind"] == "Job" and job["apiVersion"] == "batch/v1"


def test_name_and_namespace_are_set() -> None:
    _, job = build()
    assert job["metadata"]["name"] == "app-backup-backup-1"
    assert job["metadata"]["namespace"] == "app"
    assert "ownerReferences" not in job["metadata"]


def test_labels_are_merged_into_job_and_pod_template() -> None:
    _, job = build()
    managed = {
        "app.kubernetes.io/managed-by": "infrafoundry-restore",
        "infrafoundry/backup": "app-backup",
        "infrafoundry/restore-kind": "backup",
    }
    assert job["metadata"]["labels"] == {"tier": "backup", **managed}
    assert job["spec"]["template"]["metadata"]["labels"] == {"pod": "yes", **managed}


def test_labels_are_added_when_the_template_has_none() -> None:
    template = cronjob_template()
    del template["metadata"]
    del template["spec"]["template"]["metadata"]
    _, job = build(template)
    assert job["metadata"]["labels"]["infrafoundry/restore-kind"] == "backup"
    assert job["spec"]["template"]["metadata"]["labels"]["infrafoundry/restore-kind"] == "backup"


def test_backoff_limit_is_zero() -> None:
    _, job = build()
    assert job["spec"]["backoffLimit"] == 0


def test_deadline_defaults_to_job_timeout_and_keeps_the_templates() -> None:
    _, job = build()
    assert job["spec"]["activeDeadlineSeconds"] == 120
    template = cronjob_template()
    template["spec"]["activeDeadlineSeconds"] = 77
    _, job = build(template)
    assert job["spec"]["activeDeadlineSeconds"] == 77


def test_the_cronjob_is_not_mutated() -> None:
    before = {"spec": {"jobTemplate": cronjob_template()}}
    cronjob, _ = build()
    assert cronjob == before
    assert copy.deepcopy(cronjob) == before


@pytest.mark.parametrize("cronjob", [{}, {"spec": {}}, {"spec": {"jobTemplate": "x"}}])
def test_missing_template_is_an_error(cronjob: dict[str, Any]) -> None:
    resources = backup_resources()
    spec = restore_spec(resources[0], resources)
    with pytest.raises(RestoreError, match="no job template") as err:
        backup_job(spec, "n", cronjob)
    assert err.value.step == "check-backup-idle"


def test_restart_policy_is_never_even_when_the_template_says_on_failure() -> None:
    template = cronjob_template()
    template["spec"]["template"]["spec"]["restartPolicy"] = "OnFailure"
    cronjob, job = build(template)
    assert job["spec"]["template"]["spec"]["restartPolicy"] == "Never"
    assert (
        cronjob["spec"]["jobTemplate"]["spec"]["template"]["spec"]["restartPolicy"] == "OnFailure"
    )


def test_restart_policy_is_set_when_the_template_has_none() -> None:
    template = cronjob_template()
    template["spec"]["template"]["spec"].pop("restartPolicy", None)
    _, job = build(template)
    assert job["spec"]["template"]["spec"]["restartPolicy"] == "Never"


def test_restore_and_listing_jobs_already_use_restart_policy_never() -> None:
    from infrafoundry.providers.kubernetes.restore.jobs import restore_job, snapshots_job

    resources = backup_resources()
    spec = restore_spec(resources[0], resources)
    for job in (snapshots_job(spec, "a-snapshots-1"), restore_job(spec, "a-restore-1", "abc")):
        assert job["spec"]["template"]["spec"]["restartPolicy"] == "Never"
