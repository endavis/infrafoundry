"""A destroy deletes the kept backup and restore Jobs that hold a claim (#1992)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.kubernetes import KubernetesProvider
from infrafoundry.providers.kubernetes.restore.cleanup import (
    delete_kept_jobs,
    destroyed_claims,
    destroyed_namespaces,
    warn_pods_using_claims,
)
from infrafoundry.providers.kubernetes.restore.client import KubeApiError
from infrafoundry.providers.kubernetes.restore.jobs import KIND_LABEL, MANAGED_LABEL, MANAGED_VALUE

pytestmark = pytest.mark.unit


def _res(name: str, rtype: str, config: dict[str, Any]) -> ResourceConfig:
    return ResourceConfig(name=name, type=rtype, provider="kubernetes", config=config)


def _job(name: str, labelled: bool = True, kind: str = "restore") -> dict[str, Any]:
    labels = {MANAGED_LABEL: MANAGED_VALUE, KIND_LABEL: kind} if labelled else {}
    return {"metadata": {"name": name, "labels": labels}}


class Cluster:
    """Jobs per namespace; ``list_jobs`` honours the kind-label existence selector."""

    def __init__(self, jobs: dict[str, list[dict[str, Any]]]) -> None:
        self.jobs = jobs
        self.deleted: list[tuple[str, str]] = []
        self.fail_list: set[str] = set()
        self.fail_delete: set[str] = set()
        self.pods: dict[str, list[dict[str, Any]]] = {}
        self.fail_pods: set[str] = set()

    def list_pod_objects(self, namespace: str) -> list[dict[str, Any]]:
        if namespace in self.fail_pods:
            raise KubeApiError("nope")
        return self.pods.get(namespace, [])

    def list_jobs(self, namespace: str, selector: str) -> list[dict[str, Any]]:
        if namespace in self.fail_list:
            raise KubeApiError("boom")
        assert selector.endswith(KIND_LABEL)
        return [j for j in self.jobs.get(namespace, []) if KIND_LABEL in j["metadata"]["labels"]]

    def close(self) -> None:
        """Nothing to release."""

    def delete_job(self, namespace: str, name: str) -> None:
        if name in self.fail_delete:
            raise KubeApiError("denied")
        self.deleted.append((namespace, name))


def test_destroyed_namespaces_from_namespaces_and_claims() -> None:
    resources = [
        _res("a", "namespaces", {"name": "ns-a"}),
        _res("data", "persistentvolumeclaims", {"namespace": "ns-b"}),
        _res("data2", "persistentvolumeclaims", {}),
        _res("dep", "deployments", {"namespace": "ns-c"}),
        _res("dup", "persistentvolumeclaims", {"namespace": "ns-b"}),
    ]
    assert destroyed_namespaces(resources) == ["default", "ns-a", "ns-b"]


def test_deletes_only_labelled_jobs_in_the_given_namespaces() -> None:
    cluster = Cluster(
        {
            "app": [
                _job("app-backup-restore-1"),
                _job("app-backup-backup-2", kind="backup"),
                _job("by-hand", labelled=False),
            ],
            "other": [_job("other-restore-1")],
        }
    )
    lines: list[str] = []
    result = delete_kept_jobs(cluster, ["app"], lines.append)  # type: ignore[arg-type]
    assert cluster.deleted == [("app", "app-backup-restore-1"), ("app", "app-backup-backup-2")]
    assert result == ["app/app-backup-restore-1", "app/app-backup-backup-2"]
    assert any("app/app-backup-restore-1" in line for line in lines)


def test_list_failure_is_reported_and_other_namespaces_go_on() -> None:
    cluster = Cluster({"a": [_job("a-restore-1")], "b": [_job("b-restore-1")]})
    cluster.fail_list = {"a"}
    lines: list[str] = []
    delete_kept_jobs(cluster, ["a", "b"], lines.append)  # type: ignore[arg-type]
    assert cluster.deleted == [("b", "b-restore-1")]
    assert any("could not list" in line for line in lines)


def test_delete_failure_is_reported_and_the_next_job_goes_on() -> None:
    cluster = Cluster({"a": [_job("one"), _job("two")]})
    cluster.fail_delete = {"one"}
    lines: list[str] = []
    delete_kept_jobs(cluster, ["a"], lines.append)  # type: ignore[arg-type]
    assert cluster.deleted == [("a", "two")]
    assert any("could not delete" in line for line in lines)


def test_provider_hook_connects_to_its_own_cluster_and_closes(tmp_path: Path) -> None:
    provider = KubernetesProvider(tmp_path, tmp_path, cluster="cluster1")
    cluster = Cluster({"app": [_job("app-backup-restore-1")]})
    kube = MagicMock(wraps=cluster)
    env_config = MagicMock()
    resources = [_res("data", "persistentvolumeclaims", {"namespace": "app"})]
    with patch(
        "infrafoundry.providers.kubernetes.restore.client.connect", return_value=kube
    ) as connect:
        lines = provider.prepare_destroy(resources, env_config)
    connect.assert_called_once_with(env_config, "kubernetes@cluster1")
    kube.close.assert_called_once()
    assert cluster.deleted == [("app", "app-backup-restore-1")]
    assert lines == ["deleted the kept restore Job app/app-backup-restore-1"]


def test_provider_hook_does_nothing_without_claims_or_config(tmp_path: Path) -> None:
    provider = KubernetesProvider(tmp_path, tmp_path)
    with patch("infrafoundry.providers.kubernetes.restore.client.connect") as connect:
        assert provider.prepare_destroy([_res("d", "deployments", {})], MagicMock()) == []
        claims = [_res("c", "persistentvolumeclaims", {})]
        assert provider.prepare_destroy(claims, None) == []
    connect.assert_not_called()


def _pod(name: str, claims: list[str], labels: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "metadata": {"name": name, "labels": labels or {}},
        "spec": {
            "volumes": [{"persistentVolumeClaim": {"claimName": c}} for c in claims]
            + [{"emptyDir": {}}]
        },
    }


def test_destroyed_claims_per_namespace() -> None:
    resources = [
        _res("data", "persistentvolumeclaims", {"namespace": "app"}),
        _res("x", "persistentvolumeclaims", {"namespace": "app", "name": "named"}),
        _res("d", "persistentvolumeclaims", {}),
        _res("ns", "namespaces", {"name": "app"}),
    ]
    assert destroyed_claims(resources) == {"app": {"data", "named"}, "default": {"d"}}


def test_pods_mounting_destroyed_claims_are_named_and_nothing_is_deleted() -> None:
    cluster = Cluster({})
    cluster.pods = {
        "app": [
            _pod("manual-x", ["data"]),
            _pod("other-claim", ["keep"]),
            _pod("no-volume", []),
        ],
        "elsewhere": [_pod("far", ["data"])],
    }
    lines: list[str] = []
    found = warn_pods_using_claims(cluster, {"app": {"data"}}, [], lines.append)  # type: ignore[arg-type]
    assert found == ["app/data/manual-x"]
    assert lines == [
        "PVC 'data' in namespace 'app' is still used by pod 'manual-x' "
        "(not created by InfraFoundry); the destroy will wait until it is deleted."
    ]
    assert cluster.deleted == []


def test_pods_of_deleted_jobs_are_not_named() -> None:
    cluster = Cluster({})
    by_label = _pod("j1-abc", ["data"], {"job-name": "j1"})
    by_owner = _pod("j2-abc", ["data"])
    by_owner["metadata"]["ownerReferences"] = [{"kind": "Job", "name": "j2"}]
    other_job = _pod("j3-abc", ["data"], {"job-name": "j3"})
    cluster.pods = {"app": [by_label, by_owner, other_job]}
    lines: list[str] = []
    found = warn_pods_using_claims(
        cluster,  # type: ignore[arg-type]
        {"app": {"data"}},
        ["app/j1", "app/j2"],
        lines.append,
    )
    assert found == ["app/data/j3-abc"]


def test_pod_list_failure_is_reported_and_other_namespaces_go_on() -> None:
    cluster = Cluster({})
    cluster.fail_pods = {"a"}
    cluster.pods = {"b": [_pod("p", ["data"])]}
    lines: list[str] = []
    found = warn_pods_using_claims(cluster, {"a": {"data"}, "b": {"data"}}, [], lines.append)  # type: ignore[arg-type]
    assert found == ["b/data/p"]
    assert any("could not list pods in namespace a" in line for line in lines)


def test_provider_hook_warns_about_foreign_pods_and_survives_list_failure(tmp_path: Path) -> None:
    provider = KubernetesProvider(tmp_path, tmp_path, cluster="cluster1")
    cluster = Cluster({"app": [_job("app-backup-restore-1")]})
    cluster.pods = {
        "app": [
            _pod("manual-x", ["data"]),
            _pod("app-backup-restore-1-z", ["data"], {"job-name": "app-backup-restore-1"}),
        ]
    }
    resources = [_res("data", "persistentvolumeclaims", {"namespace": "app"})]
    with patch(
        "infrafoundry.providers.kubernetes.restore.client.connect",
        return_value=MagicMock(wraps=cluster),
    ):
        lines = provider.prepare_destroy(resources, MagicMock())
    assert len(lines) == 2
    assert "pod 'manual-x'" in lines[1]
    cluster.fail_pods = {"app"}
    with patch(
        "infrafoundry.providers.kubernetes.restore.client.connect",
        return_value=MagicMock(wraps=cluster),
    ):
        lines = provider.prepare_destroy(resources, MagicMock())
    assert any("could not list pods" in line for line in lines)
