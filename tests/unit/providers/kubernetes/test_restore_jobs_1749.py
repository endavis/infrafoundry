"""Job manifests for the restore (#1749)."""

from __future__ import annotations

import re
import shlex

import pytest

from infrafoundry.providers.kubernetes.restore.jobs import (
    job_name,
    restore_job,
    restore_script,
    snapshots_job,
)
from infrafoundry.providers.kubernetes.restore.spec import RestoreSpec, restore_spec

from .restore_fake import REPOSITORY, SNAPSHOT_ID, backup_resources

pytestmark = pytest.mark.unit


def spec_for(**restore: object) -> RestoreSpec:
    resources = backup_resources(**restore)
    return restore_spec(resources[0], resources)


def test_job_names_are_dns_safe_and_short() -> None:
    name = job_name("My_Backup." + "x" * 80, "restore", "1700000000")
    assert len(name) <= 63 and re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", name)
    assert name.endswith("-restore-1700000000")
    assert job_name("app-backup", "snapshots", "5") == "app-backup-snapshots-5"


def test_snapshots_job_is_read_only_and_has_no_claim() -> None:
    job = snapshots_job(spec_for(), "app-backup-snapshots-1")
    pod = job["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert container["command"] == ["restic"]
    assert container["args"] == [
        "snapshots",
        "--json",
        "--no-lock",
        "--host",
        "app-host",
        "--tag",
        "nightly",
    ]
    assert "volumes" not in pod and "volumeMounts" not in container
    assert job["spec"]["backoffLimit"] == 0 and pod["restartPolicy"] == "Never"


def test_snapshots_job_without_filters() -> None:
    job = snapshots_job(spec_for(host=None, tags=None), "j")
    assert job["spec"]["template"]["spec"]["containers"][0]["args"] == [
        "snapshots",
        "--json",
        "--no-lock",
    ]


def test_env_is_copied_with_api_key_names() -> None:
    env = restore_job(spec_for(), "j", SNAPSHOT_ID)["spec"]["template"]["spec"]["containers"][0][
        "env"
    ]
    assert env[0] == {"name": "RESTIC_REPOSITORY", "value": REPOSITORY}
    assert env[1]["valueFrom"]["secretKeyRef"] == {"name": "app-backup", "key": "password"}


def test_restore_job_mounts_the_claim_read_write_with_a_deadline() -> None:
    spec = spec_for()
    job = restore_job(spec, "app-backup-restore-1", SNAPSHOT_ID)
    pod = job["spec"]["template"]["spec"]
    assert pod["volumes"] == [{"name": "data", "persistentVolumeClaim": {"claimName": "app-data"}}]
    assert pod["containers"][0]["volumeMounts"] == [
        {"name": "data", "mountPath": "/data", "readOnly": False}
    ]
    assert job["spec"]["activeDeadlineSeconds"] == 120 and job["spec"]["backoffLimit"] == 0
    assert job["metadata"]["namespace"] == "app"
    assert pod["containers"][0]["image"] == spec.image


def test_script_cleans_before_restoring_then_chowns() -> None:
    lines = restore_script(spec_for(), SNAPSHOT_ID).splitlines()
    assert lines[0] == "set -eu"
    assert lines[1].startswith(f"if restic ls {SNAPSHOT_ID} /tmp/snap --no-lock | grep -q")
    assert lines[1].endswith(f"src={SNAPSHOT_ID}:/tmp/snap")
    assert lines[-4].startswith("else ") and lines[-4].endswith("exit 1; fi")
    assert lines[-3] == "find /data -mindepth 1 -delete"
    assert lines[-2] == ('restic restore "$src" --target /data --exclude-xattr security.selinux')
    assert lines[-1] == "chown -R 1000:1000 /data"


def test_script_without_owner_has_no_chown() -> None:
    assert "chown" not in restore_script(spec_for(owner=None), SNAPSHOT_ID)


def test_script_quotes_every_interpolated_value() -> None:
    script = restore_script(spec_for(target="/data dir; rm -rf x"), SNAPSHOT_ID)
    for line in script.splitlines():
        if line.startswith(("find", "restic restore", "chown")):
            assert "/data dir; rm -rf x" in shlex.split(line) or "chown" in line
    assert shlex.quote("/data dir; rm -rf x") in script
    assert "find '/data dir; rm -rf x' -mindepth 1 -delete" in script
