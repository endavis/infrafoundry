"""Offline validation of a ``restore:`` block with ``helm_release`` (#2161)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.kubernetes.restore.spec import restore_spec, restore_spec_errors

from .restore_fake import backup_resources, helm_resources

pytestmark = pytest.mark.unit


def errors(resources: list[ResourceConfig]) -> str:
    return "\n".join(restore_spec_errors(resources[0], resources))


@pytest.mark.parametrize("kind", ["Deployment", "StatefulSet"])
def test_a_chart_block_needs_nothing_else_declared(kind: str) -> None:
    resources = helm_resources(workload={"kind": kind, "name": "app"}, claim="data-app-0")
    assert errors(resources) == ""
    spec = restore_spec(resources[0], resources)
    assert spec.helm_release == "app" and spec.declared_replicas is None


@pytest.mark.parametrize("replicas", [0, 3])
def test_replicas_of_the_block_are_the_declared_replicas(replicas: int) -> None:
    resources = helm_resources(replicas=replicas)
    assert restore_spec(resources[0], resources).declared_replicas == replicas


def test_a_declared_workload_gives_the_replicas_the_block_leaves_out() -> None:
    resources = backup_resources()
    resources[0].config["restore"]["helm_release"] = "app"
    resources.append(helm_resources()[1])
    assert restore_spec(resources[0], resources).declared_replicas == 1


def test_without_helm_release_replicas_and_undeclared_objects_are_as_before() -> None:
    resources = backup_resources(replicas=5)
    spec = restore_spec(resources[0], resources)
    assert spec.helm_release is None and spec.declared_replicas == 1
    message = errors(resources[:1])
    assert "unknown secret" in message and "claim 'app-data' is not declared" in message
    assert "Deployment 'app' is not declared" in message


@pytest.mark.parametrize(
    ("release", "expected"),
    [
        ("nope", "helm_release 'nope' is not declared in the package"),
        ("", "helm_release must be the name"),
        (7, "helm_release must be the name"),
    ],
)
def test_a_bad_release_is_the_only_error(release: Any, expected: str) -> None:
    message = errors(helm_resources(helm_release=release))
    assert expected in message and len(message.splitlines()) == 1


def test_a_release_of_another_package_is_not_found() -> None:
    resources = helm_resources()
    resources[1] = resources[1].model_copy(update={"package_path": "kubernetes/other"})
    assert "is not declared in the package" in errors(resources)


def test_a_release_in_another_namespace_is_an_error() -> None:
    assert "is in another namespace" in errors(helm_resources(release_namespace="other"))


@pytest.mark.parametrize("replicas", [-1, "2", True, 1.5])
def test_bad_replicas_are_an_error(replicas: Any) -> None:
    assert "replicas must be an integer" in errors(helm_resources(replicas=replicas))


def test_declared_objects_are_still_checked() -> None:
    resources = backup_resources()
    resources[0].config["restore"]["helm_release"] = "app"
    resources.append(helm_resources()[1])
    resources[1].config["string_data_secrets"] = {"other": "package.other"}
    resources[2].config["namespace"] = "other"
    resources[3].config["volumes"] = []
    message = errors(resources)
    assert "that secret 'app-backup' does not declare" in message
    assert "claim 'app-data' is in another namespace" in message
    assert "does not mount claim" in message


def test_other_checks_remain() -> None:
    resources = helm_resources(target="relative", claim="")
    resources[0].config["containers"][0]["env"] = []
    message = errors(resources)
    assert "target must be an absolute path" in message
    assert "claim is required" in message and "lacks RESTIC_PASSWORD" in message
