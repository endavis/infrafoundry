"""The ``restore:`` block of a backup cronjob (#1749)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.kubernetes.restore.spec import (
    RestoreSpecError,
    restore_spec,
    restore_spec_errors,
)

from .restore_fake import PACKAGE, REPOSITORY, backup_resources

pytestmark = pytest.mark.unit


def errors(**restore: Any) -> list[str]:
    resources = backup_resources(**restore)
    return restore_spec_errors(resources[0], resources)


def test_valid_block_parses() -> None:
    resources = backup_resources()
    spec = restore_spec(resources[0], resources)
    assert (spec.backup, spec.namespace, spec.workload_kind) == ("app-backup", "app", "Deployment")
    assert (spec.claim, spec.target, spec.snapshot_path) == ("app-data", "/data", "/tmp/snap")
    assert spec.owner == (1000, 1000) and spec.tags == ("nightly",) and spec.host == "app-host"
    assert (spec.job_timeout, spec.wait_timeout) == (120, 60)
    assert spec.image == "restic/restic:0.17.0"
    assert spec.env[0] == {"name": "RESTIC_REPOSITORY", "value": REPOSITORY}


def test_defaults_when_optional_keys_are_absent() -> None:
    resources = backup_resources(
        owner=None, host=None, tags=None, job_timeout=None, wait_timeout=None
    )
    spec = restore_spec(resources[0], resources)
    assert spec.owner is None and spec.host is None and spec.tags == ()
    assert (spec.job_timeout, spec.wait_timeout) == (3600, 600)


def test_no_block_means_no_errors_but_no_spec() -> None:
    resources = backup_resources()
    del resources[0].config["restore"]
    assert restore_spec_errors(resources[0], resources) == []
    with pytest.raises(RestoreSpecError, match="no restore block"):
        restore_spec(resources[0], resources)


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"workload": {"name": "app", "kind": "DaemonSet"}}, "workload kind"),
        ({"workload": {"kind": "Deployment"}}, "workload needs a name"),
        ({"claim": None}, "claim is required"),
        ({"snapshot_path": "tmp/snap"}, "snapshot_path must be an absolute path"),
        ({"snapshot_path": "/"}, "snapshot_path must be an absolute path"),
        ({"target": "/data/../etc"}, "target must be an absolute path"),
        ({"target": None}, "target must be an absolute path"),
        ({"owner": {"uid": "x", "gid": 1}}, "owner needs integer"),
        ({"owner": {"uid": True, "gid": 1}}, "owner needs integer"),
        ({"tags": "nightly"}, "tags must be a list"),
        ({"host": 5}, "host must be a string"),
        ({"job_timeout": 0}, "job_timeout must be a positive"),
        ({"wait_timeout": "x"}, "wait_timeout must be a positive"),
        ({"container": "other"}, "container 'other' is not a container"),
        ({"claim": "missing-claim"}, "claim 'missing-claim' is not declared"),
        ({"workload": {"name": "other"}}, "Deployment 'other' is not declared"),
    ],
)
def test_each_problem_is_reported(override: dict[str, Any], fragment: str) -> None:
    found = errors(**override)
    assert any(fragment in message for message in found), found
    assert all(message.startswith("CronJob 'app-backup' restore: ") for message in found)


def test_block_must_be_a_mapping() -> None:
    resources = backup_resources()
    resources[0].config["restore"] = "yes"
    assert "must be a mapping" in restore_spec_errors(resources[0], resources)[0]


def test_missing_restic_env_is_reported() -> None:
    resources = backup_resources()
    resources[0].config["containers"][0]["env"] = []
    found = restore_spec_errors(resources[0], resources)
    assert any("lacks RESTIC_REPOSITORY" in m for m in found)
    assert any("lacks RESTIC_PASSWORD" in m for m in found)


def test_unknown_secret_and_key_are_reported() -> None:
    resources = backup_resources()
    env = resources[0].config["containers"][0]["env"]
    env[1]["value_from"]["secret_key_ref"]["key"] = "nope"
    assert any("does not declare" in m for m in restore_spec_errors(resources[0], resources))
    env[1]["value_from"]["secret_key_ref"]["name"] = "elsewhere"
    assert any(
        "unknown secret 'elsewhere'" in m for m in restore_spec_errors(resources[0], resources)
    )


def test_secret_in_another_package_does_not_count() -> None:
    resources = backup_resources()
    resources[1] = resources[1].model_copy(update={"package_path": "kubernetes/other"})
    assert any("unknown secret" in m for m in restore_spec_errors(resources[0], resources))


def test_workload_must_mount_the_claim() -> None:
    resources = backup_resources()
    resources[3].config["volumes"] = []
    assert any("does not mount claim" in m for m in restore_spec_errors(resources[0], resources))


def test_namespace_mismatch_is_reported() -> None:
    resources = backup_resources()
    resources[2].config["namespace"] = "other"
    resources[3].config["namespace"] = "other"
    found = restore_spec_errors(resources[0], resources)
    assert any("claim 'app-data' is in another namespace" in m for m in found)
    assert any("Deployment 'app' is in another namespace" in m for m in found)


def statefulset(namespace: str = "app") -> ResourceConfig:
    return ResourceConfig(
        name="app-sts",
        type="manifests",
        provider="kubernetes",
        package_path=PACKAGE,
        config={
            "manifest": {
                "apiVersion": "apps/v1",
                "kind": "StatefulSet",
                "metadata": {"name": "app", "namespace": namespace},
            }
        },
    )


def test_statefulset_needs_a_manifest_in_the_package() -> None:
    resources = backup_resources(workload={"kind": "StatefulSet", "name": "app"})
    assert any(
        "not declared in a manifests" in m for m in restore_spec_errors(resources[0], resources)
    )
    resources.append(statefulset())
    assert restore_spec_errors(resources[0], resources) == []
    assert restore_spec(resources[0], resources).workload_kind == "StatefulSet"


def test_statefulset_namespace_must_match() -> None:
    resources = backup_resources(workload={"kind": "StatefulSet", "name": "app"})
    resources.append(statefulset("other"))
    assert any("another namespace" in m for m in restore_spec_errors(resources[0], resources))


def test_named_container_is_used() -> None:
    resources = backup_resources(container="second")
    base = resources[0].config["containers"][0]
    resources[0].config["containers"].append(
        {**base, "name": "second", "image": "restic/restic:0.18"}
    )
    assert restore_spec(resources[0], resources).image == "restic/restic:0.18"


def test_invalid_spec_error_lists_every_problem() -> None:
    resources = backup_resources(claim=None, target="x")
    with pytest.raises(RestoreSpecError) as info:
        restore_spec(resources[0], resources)
    assert len(info.value.errors) >= 2


def test_validator_reports_restore_errors_offline() -> None:
    from infrafoundry.core.validation import ValidationReport
    from infrafoundry.providers.kubernetes.validator import KubernetesValidator
    from tests.helpers.env import make_env_config

    resources = backup_resources(claim="missing")
    report = ValidationReport()
    KubernetesValidator(make_env_config(name="dev"), report).validate_offline(resources, resources)
    failed = [r for r in report.results if not r.passed and "restore" in r.check_name]
    assert {r.check_name for r in failed} == {"kubernetes_restore_app-backup"}
    assert any("claim 'missing' is not declared" in r.message for r in failed)


def test_validator_accepts_a_valid_restore_block() -> None:
    from infrafoundry.core.validation import ValidationReport
    from infrafoundry.providers.kubernetes.validator import KubernetesValidator
    from tests.helpers.env import make_env_config

    resources = backup_resources()
    report = ValidationReport()
    KubernetesValidator(make_env_config(name="dev"), report).validate_offline(resources, resources)
    assert not [r for r in report.results if not r.passed and "restore" in r.check_name]
