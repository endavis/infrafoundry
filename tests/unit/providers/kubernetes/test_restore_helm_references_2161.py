"""Live checks of a Helm chart workload's objects (#2161)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.providers.kubernetes.restore.client import KubeApiError
from infrafoundry.providers.kubernetes.restore.references import reference_problems
from infrafoundry.providers.kubernetes.restore.spec import RestoreSpec, restore_spec

from .restore_fake import FakeKube, backup_resources, helm_resources, pod_volume_spec

pytestmark = pytest.mark.unit


def build(claim: str = "app-data", kind: str = "Deployment", **restore: Any) -> RestoreSpec:
    resources = helm_resources(claim=claim, workload={"kind": kind, "name": "app"}, **restore)
    return restore_spec(resources[0], resources)


def statefulset(claim: str, **extra: Any) -> FakeKube:
    kube = FakeKube(replicas=2)
    kube.claims = {claim}
    kube.workload_spec = {"volumeClaimTemplates": [{"metadata": {"name": "data"}}], **extra}
    return kube


def test_without_helm_release_nothing_is_read() -> None:
    resources = backup_resources()
    kube = FakeKube()
    kube.fail_on = {"get_workload", "get_claim", "get_secret_keys"}
    spec = restore_spec(resources[0], resources)
    assert reference_problems(kube, spec, restoring=True) == []


def test_a_pod_volume_mounting_the_claim_is_accepted() -> None:
    kube = FakeKube()
    kube.workload_spec = pod_volume_spec()
    assert reference_problems(kube, build(), restoring=True) == []
    assert kube.events == []


@pytest.mark.parametrize("claim", ["data-app-0", "data-app-1"])
def test_a_claim_template_ordinal_in_range_is_accepted(claim: str) -> None:
    spec = build(claim, "StatefulSet")
    assert reference_problems(statefulset(claim), spec, restoring=True) == []


@pytest.mark.parametrize(
    "claim", ["data-app-2", "data-app-01", "data-app-x", "data-app-", "other-app-0", "data-app-0-1"]
)
def test_a_claim_name_the_templates_do_not_give_is_rejected(claim: str) -> None:
    problems = reference_problems(statefulset(claim), build(claim, "StatefulSet"), restoring=True)
    assert problems == [f"StatefulSet 'app' does not mount claim '{claim}'"]


def test_ordinals_start_moves_the_range() -> None:
    kube = statefulset("data-app-5", ordinals={"start": 4})
    assert reference_problems(kube, build("data-app-5", "StatefulSet"), restoring=True) == []
    kube.claims = {"data-app-0"}
    assert reference_problems(kube, build("data-app-0", "StatefulSet"), restoring=True)


def test_at_zero_replicas_the_declared_count_bounds_the_ordinals() -> None:
    kube = statefulset("data-app-2")
    kube.replicas = 0
    spec = build("data-app-2", "StatefulSet", replicas=2)
    assert reference_problems(kube, spec, restoring=False)
    spec = build("data-app-2", "StatefulSet", replicas=3)
    assert reference_problems(kube, spec, restoring=False) == []
    assert reference_problems(kube, build("data-app-2", "StatefulSet"), restoring=False) == []


def test_every_missing_object_is_reported_together() -> None:
    kube = FakeKube()
    kube.missing_workload = True
    kube.claims = set()
    kube.secrets = {}
    problems = reference_problems(kube, build(), restoring=True)
    assert problems == [
        "Deployment 'app' does not exist in namespace 'app'",
        "claim 'app-data' does not exist in namespace 'app'",
        "Secret 'app-backup' does not exist in namespace 'app'",
    ]


def test_a_missing_key_is_reported_without_any_value() -> None:
    kube = FakeKube()
    kube.workload_spec = pod_volume_spec()
    kube.secrets = {"app-backup": ["other"]}
    assert reference_problems(kube, build(), restoring=False) == [
        "Secret 'app-backup' has no key 'password'"
    ]


@pytest.mark.parametrize("op", ["get_workload", "get_claim", "get_secret_keys"])
def test_another_api_error_is_not_reported_as_missing(op: str) -> None:
    class Forbidden(FakeKube):
        def _maybe_fail(self, name: str) -> None:
            if name == op:
                raise KubeApiError("forbidden", 403)

    kube = Forbidden()
    kube.workload_spec = pod_volume_spec()
    with pytest.raises(KubeApiError, match="forbidden"):
        reference_problems(kube, build(), restoring=True)


def test_when_scaled_delete_is_refused_for_restore_only() -> None:
    retention = {"whenScaled": "Delete"}
    kube = statefulset("data-app-0", persistentVolumeClaimRetentionPolicy=retention)
    spec = build("data-app-0", "StatefulSet")
    assert reference_problems(kube, spec, restoring=False) == []
    (problem,) = reference_problems(kube, spec, restoring=True)
    assert "whenScaled 'Delete'" in problem


def test_zero_replicas_without_a_declared_count_is_refused_for_restore_only() -> None:
    kube = FakeKube(replicas=0)
    kube.workload_spec = pod_volume_spec()
    assert reference_problems(kube, build(), restoring=False) == []
    (problem,) = reference_problems(kube, build(), restoring=True)
    assert "restore.replicas" in problem
    assert reference_problems(kube, build(replicas=0), restoring=True) == []
