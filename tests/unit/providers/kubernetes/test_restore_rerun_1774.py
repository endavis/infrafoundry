"""A rerun after a failed restore uses the declared replicas and suspend (#1774)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.kubernetes.restore.restorer import ResticRestorer, RestoreOutcome
from infrafoundry.providers.kubernetes.restore.spec import RestoreSpec, restore_spec

from .restore_fake import FakeClock, FakeKube, backup_resources, make_snapshot
from .test_restore_cli_1749 import Harness

pytestmark = pytest.mark.unit

MARK = "using the declared values"


def _spec(replicas: Any = None, cronjob_suspend: Any = None, **restore: Any) -> RestoreSpec:
    resources = backup_resources(**restore)
    if replicas is not None:
        resources[3].config["replicas"] = replicas
    if cronjob_suspend is not None:
        resources[0].config["suspend"] = cronjob_suspend
    return restore_spec(resources[0], resources)


def _restore(kube: FakeKube, spec: RestoreSpec) -> tuple[RestoreOutcome, list[str]]:
    clock = FakeClock()
    lines: list[str] = []
    restorer = ResticRestorer(
        kube, spec, sleep=clock.sleep, clock=clock.clock, progress=lines.append, stamp=lambda: "1"
    )
    return restorer.restore(make_snapshot()), lines


def test_spec_declared_values_default_to_one_and_not_suspended() -> None:
    spec = _spec()
    assert spec.declared_replicas == 1 and spec.declared_suspend is False


def test_spec_reads_explicit_deployment_replicas_and_cronjob_suspend() -> None:
    spec = _spec(replicas=3, cronjob_suspend=True)
    assert spec.declared_replicas == 3 and spec.declared_suspend is True


def test_spec_declared_values_are_none_when_not_int_or_bool() -> None:
    spec = _spec(replicas="two", cronjob_suspend="yes")
    assert spec.declared_replicas is None and spec.declared_suspend is None
    assert _spec(replicas=True).declared_replicas is None


def _statefulset(replicas: Any) -> ResourceConfig:
    manifest: dict[str, Any] = {
        "kind": "StatefulSet",
        "metadata": {"name": "app", "namespace": "app"},
    }
    if replicas is not None:
        manifest["spec"] = {"replicas": replicas}
    return ResourceConfig(
        name="app-sts",
        type="manifests",
        provider="kubernetes",
        package_path="kubernetes/app",
        config={"manifest": manifest},
    )


@pytest.mark.parametrize(("declared", "expected"), [(None, 1), (4, 4)])
def test_spec_reads_statefulset_manifest_replicas(declared: int | None, expected: int) -> None:
    resources = backup_resources(workload={"kind": "StatefulSet", "name": "app"})
    resources.append(_statefulset(declared))
    assert restore_spec(resources[0], resources).declared_replicas == expected


def test_rerun_after_a_failed_restore_uses_the_declared_values() -> None:
    kube = FakeKube(replicas=0, suspended=True)
    outcome, lines = _restore(kube, _spec(replicas=2))
    assert outcome == RestoreOutcome(2, False)
    assert kube.replicas == 2 and kube.suspended is False
    assert any(MARK in line and "replicas=2" in line for line in lines)


def test_declared_zero_replicas_stays_at_zero() -> None:
    kube = FakeKube(replicas=0, suspended=True)
    kube.never_ready = True
    outcome, lines = _restore(kube, _spec(replicas=0))
    assert outcome == RestoreOutcome(0, True)
    assert kube.replicas == 0 and kube.suspended is True
    assert not any(MARK in line for line in lines)


def test_zero_replicas_without_suspend_is_left_unchanged() -> None:
    kube = FakeKube(replicas=0, suspended=False)
    kube.never_ready = True
    outcome, lines = _restore(kube, _spec(replicas=2))
    assert outcome == RestoreOutcome(0, False)
    assert kube.replicas == 0
    assert not any(MARK in line for line in lines)


def test_a_normal_run_returns_what_it_found() -> None:
    kube = FakeKube(replicas=3, suspended=True)
    outcome, _ = _restore(kube, _spec(replicas=1))
    assert outcome == RestoreOutcome(3, True)


def test_cli_says_running_again_when_replicas_are_back() -> None:
    harness = Harness(FakeKube(replicas=0, suspended=True))
    harness.resources[3].config["replicas"] = 2
    result = harness.run("--yes")
    assert result.exit_code == 0, result.output
    assert "is running again" in result.output and "left at 0 replicas" not in result.output


def test_cli_says_left_at_zero_when_the_workload_stays_down() -> None:
    kube = FakeKube(replicas=0)
    kube.never_ready = True
    harness = Harness(kube)
    result = harness.run("--yes")
    assert result.exit_code == 0, result.output
    assert "was left at 0 replicas" in result.output and "is running again" not in result.output
