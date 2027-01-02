"""The restore sequence for a Helm chart workload (#2161)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.providers.kubernetes.restore.restorer import ResticRestorer, RestoreOutcome
from infrafoundry.providers.kubernetes.restore.spec import RestoreError, restore_spec

from .restore_fake import FakeClock, FakeKube, helm_resources, make_snapshot, pod_volume_spec

pytestmark = pytest.mark.unit


def build(kube: FakeKube, **restore: Any) -> tuple[ResticRestorer, list[str]]:
    resources = helm_resources(**restore)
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
    return restorer, lines


def chart_kube(replicas: int = 1, suspended: bool = False) -> FakeKube:
    kube = FakeKube(replicas=replicas, suspended=suspended)
    kube.workload_spec = pod_volume_spec()
    return kube


@pytest.mark.parametrize("kind", ["Deployment", "StatefulSet"])
def test_a_full_restore_returns_to_the_count_found(kind: str) -> None:
    kube = chart_kube(replicas=2)
    claim = "app-data"
    if kind == "StatefulSet":
        claim = "data-app-0"
        kube.claims = {claim}
        kube.workload_spec = {"volumeClaimTemplates": [{"metadata": {"name": "data"}}]}
    restorer, lines = build(kube, claim=claim, replicas=1, workload={"kind": kind, "name": "app"})
    assert restorer.restore(make_snapshot()) == RestoreOutcome(2, False)
    assert kube.events[:2] == ["suspend:true", "scale:0"]
    assert kube.events[-2:] == ["scale:2", "suspend:false"]
    assert "may leave the replicas at 2" in lines[-1]


@pytest.mark.parametrize("suspended", [False, True])
def test_found_at_zero_scales_to_the_block_replicas(suspended: bool) -> None:
    kube = chart_kube(replicas=0, suspended=suspended)
    restorer, _ = build(kube, replicas=3)
    assert restorer.restore(make_snapshot()) == RestoreOutcome(3, False)
    assert kube.events[-2:] == ["scale:3", "suspend:false"]


def test_found_at_zero_without_replicas_changes_nothing() -> None:
    kube = chart_kube(replicas=0)
    restorer, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "check-references" and info.value.state == "nothing was changed"
    assert kube.events == []


def test_dropping_to_zero_after_the_check_still_changes_nothing() -> None:
    class Dropping(FakeKube):
        def get_cronjob(self, namespace: str, name: str) -> dict[str, Any]:
            self.replicas = 0
            return super().get_cronjob(namespace, name)

    kube = Dropping()
    kube.workload_spec = pod_volume_spec()
    restorer, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "read-workload" and info.value.state == "nothing was changed"
    assert kube.events == []


def test_zero_replicas_in_the_block_leaves_the_workload_stopped() -> None:
    kube = chart_kube(replicas=0)
    restorer, _ = build(kube, replicas=0)
    assert restorer.restore(make_snapshot()) == RestoreOutcome(0, False)
    assert kube.replicas == 0


def test_a_failed_restore_says_what_the_apply_does_and_a_rerun_returns() -> None:
    kube = chart_kube(replicas=2)
    kube.restore_outcome = "failed"
    restorer, _ = build(kube, replicas=2)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert "may leave app's replicas" in info.value.state
    assert "reverts both" not in info.value.state
    kube.suspended = False
    kube.restore_outcome = "succeeded"
    assert restorer.restore(make_snapshot()) == RestoreOutcome(2, False)
    assert kube.replicas == 2


def test_a_not_ready_workload_mentions_the_apply() -> None:
    kube = chart_kube()
    kube.never_ready = True
    restorer, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.restore(make_snapshot())
    assert info.value.step == "wait-ready" and "may leave the replicas" in info.value.state


def test_an_api_error_in_the_check_becomes_a_restore_error() -> None:
    kube = chart_kube()
    kube.fail_on = {"get_claim"}
    restorer, _ = build(kube)
    with pytest.raises(RestoreError) as info:
        restorer.check_references(restoring=False)
    assert info.value.step == "check-references" and "get_claim refused" in info.value.reason
    assert info.value.state == "nothing was changed"
