"""``foundry provider kubernetes restore`` with a fake cluster and orchestrator (#1749)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock, patch

import click
import pytest
from click.testing import CliRunner, Result

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import LockAcquisitionError
from infrafoundry.providers.kubernetes import cli as kube_cli
from infrafoundry.providers.kubernetes import register, register_cli
from infrafoundry.providers.kubernetes.restore.client import KubeApiError
from infrafoundry.providers.kubernetes.restore.restorer import ResticRestorer

from .restore_fake import FakeClock, FakeKube, backup_resources

pytestmark = pytest.mark.unit


class Harness:
    def __init__(self, kube: FakeKube | None = None, **restore: Any) -> None:
        self.kube = kube or FakeKube()
        self.events: list[str] = []
        self.lock_error: Exception | None = None
        self.connect_error: Exception | None = None
        self.connected: list[str] = []
        self.resources = backup_resources(**restore)
        self.settings: dict[str, Any] = {}
        self.orchestrator = MagicMock()
        manager = self.orchestrator.config_manager
        manager.get_all_resources_all_providers.side_effect = lambda env: self.resources
        manager.load_environment.side_effect = lambda env: EnvironmentConfig(
            name=env, provider_settings=self.settings
        )

        @contextmanager
        def lock(env_name: str, *, timeout: int = 0) -> Iterator[None]:
            if self.lock_error:
                raise self.lock_error
            self.events.append(f"lock:{timeout}")
            yield
            self.events.append("unlock")

        self.orchestrator.environment_lock.side_effect = lock

    def connect(self, env_config: EnvironmentConfig, provider_id: str) -> FakeKube:
        if self.connect_error:
            raise self.connect_error
        self.connected.append(provider_id)
        self.events.append("connect")
        return self.kube

    def restorer(self, kube: Any, spec: Any, progress: Any = None) -> ResticRestorer:
        clock = FakeClock()
        return ResticRestorer(
            kube, spec, sleep=clock.sleep, clock=clock.clock, progress=progress, stamp=lambda: "1"
        )

    def run(self, *args: str, input: str | None = None, backup: str = "app-backup") -> Result:
        deps = kube_cli._RestoreDeps(connect=self.connect, restorer=self.restorer)
        with (
            patch.object(kube_cli, "_DEPS", deps),
            patch("infrafoundry.cli.main._get_orchestrator", return_value=self.orchestrator),
            patch("infrafoundry.cli.main._load_env_credentials"),
        ):
            return CliRunner().invoke(
                kube_cli.kubernetes,
                ["restore", "--env", "dev", "--backup", backup, *args],
                input=input,
            )


def test_register_cli_lists_restore_and_register_names_the_provider() -> None:
    group = click.Group("kubernetes")
    register_cli(group)
    assert "restore" in group.commands
    metadata = register()
    assert metadata.name == "kubernetes" and "cronjobs" in metadata.resource_types
    assert metadata.cli_registration is register_cli


def test_unknown_backup_is_a_usage_error_before_connecting() -> None:
    harness = Harness()
    result = harness.run(backup="nope")
    assert result.exit_code != 0 and "No kubernetes cronjobs resource 'nope'" in result.output
    assert harness.events == []


def test_unknown_cluster_is_a_usage_error() -> None:
    harness = Harness()
    result = harness.run("--cluster", "edge")
    assert result.exit_code != 0 and "Unknown cluster 'edge'" in result.output


def test_backup_on_two_clusters_needs_cluster() -> None:
    harness = Harness()
    other = harness.resources[0].model_copy(update={"provider": "kubernetes@edge"})
    harness.resources.append(other)
    result = harness.run()
    assert result.exit_code != 0 and "use --cluster" in result.output


def test_cluster_selects_the_provider_instance() -> None:
    harness = Harness()
    harness.settings = {"kubernetes": {"primary": "main", "clusters": {"main": {}, "edge": {}}}}
    harness.resources = [
        r.model_copy(update={"provider": "kubernetes@edge"}) for r in harness.resources
    ]
    result = harness.run("--cluster", "edge", "--yes")
    assert result.exit_code == 0, result.output
    assert harness.connected == ["kubernetes@edge"]


def test_spec_errors_are_reported_before_connecting() -> None:
    harness = Harness(claim="missing")
    result = harness.run("--yes")
    assert result.exit_code != 0 and "Invalid restore settings" in result.output
    assert "claim 'missing' is not declared" in result.output
    assert harness.events == []


def test_unknown_snapshot_changes_nothing() -> None:
    harness = Harness()
    result = harness.run("--snapshot", "ffff0000", "--yes")
    assert result.exit_code != 0 and "select-snapshot" in result.output
    assert harness.kube.events == ["job:snapshots", "delete:snapshots"]
    assert harness.kube.closed == 1


def test_snapshot_without_the_path_changes_nothing() -> None:
    harness = Harness(snapshot_path="/other/path")
    result = harness.run("--yes")
    assert result.exit_code != 0 and "does not contain /other/path" in result.output
    assert "suspend:true" not in harness.kube.events


def test_dry_run_lists_snapshots_and_changes_nothing_else() -> None:
    harness = Harness()
    result = harness.run("--dry-run")
    assert result.exit_code == 0, result.output
    assert "Dry run: would restore a1b2c3d4" in result.output
    assert harness.kube.events == ["job:snapshots", "delete:snapshots"]
    assert harness.kube.replicas == 1 and harness.kube.suspended is False
    assert harness.kube.closed == 1


def test_declined_prompt_changes_nothing_and_says_what_is_deleted() -> None:
    harness = Harness()
    result = harness.run(input="n\n")
    assert result.exit_code == 0 and "Aborted; nothing was changed" in result.output
    assert "The contents of /data are DELETED first" in result.output
    assert harness.kube.events == ["job:snapshots", "delete:snapshots"]


def test_yes_restores_under_the_lock() -> None:
    harness = Harness()
    result = harness.run("--yes", "--lock-timeout", "5")
    assert result.exit_code == 0, result.output
    assert harness.events == ["lock:5", "connect", "unlock"]
    assert "job:restore" in harness.kube.events and harness.kube.suspended is False
    assert "Restored snapshot a1b2c3d4" in result.output
    assert harness.kube.closed == 1


def test_a_named_snapshot_is_restored() -> None:
    harness = Harness()
    result = harness.run("--snapshot", "e5f6a7b8", "--yes")
    assert result.exit_code == 0, result.output
    assert "Restored snapshot e5f6a7b8" in result.output


def test_lock_failure_surfaces_without_connecting() -> None:
    harness = Harness()
    harness.lock_error = LockAcquisitionError("dev", "someone", "now", "later")
    result = harness.run("--yes")
    assert result.exit_code != 0 and harness.kube.events == [] and harness.connected == []


def test_connection_failure_is_reported() -> None:
    harness = Harness()
    harness.connect_error = KubeApiError("down")
    result = harness.run("--yes")
    assert result.exit_code != 0 and "Cannot reach the cluster: down" in result.output


def test_restore_failure_names_step_state_and_log() -> None:
    kube = FakeKube(replicas=2)
    kube.restore_outcome = "failed"
    harness = Harness(kube)
    result = harness.run("--yes")
    assert result.exit_code != 0
    assert "Restore failed at step 'restore-job'" in result.output
    assert "State left: Deployment app is at 0 replicas (it ran 2)" in result.output
    assert "Last log lines:" in result.output and "line 99" in result.output
    assert kube.closed == 1
