"""``foundry provider kubernetes backup`` with a fake cluster and orchestrator (#1986)."""

from __future__ import annotations

from unittest.mock import patch

import click
import pytest
from click.testing import CliRunner, Result

from infrafoundry.core.config.host_key_scope import HostKeyScope, active_host_key_scope
from infrafoundry.providers.kubernetes import cli as kube_cli
from infrafoundry.providers.kubernetes import register_cli

from .restore_fake import NEW_ID, FakeKube
from .test_restore_cli_1749 import Harness

pytestmark = pytest.mark.unit


class BackupHarness(Harness):
    def run(self, *args: str, input: str | None = None, backup: str = "app-backup") -> Result:
        deps = kube_cli._RestoreDeps(connect=self.connect, restorer=self.restorer)
        with (
            patch.object(kube_cli, "_DEPS", deps),
            patch("infrafoundry.cli.main._get_orchestrator", return_value=self.orchestrator),
            patch("infrafoundry.cli.main._load_env_credentials"),
        ):
            return CliRunner().invoke(
                kube_cli.kubernetes,
                ["backup", "--env", "dev", "--backup", backup, *args],
                input=input,
            )


def test_register_cli_attaches_backup_next_to_restore() -> None:
    group = click.Group("kubernetes")
    register_cli(group)
    assert {"backup", "restore"} <= set(group.commands)


def test_backup_prints_the_new_snapshot_id() -> None:
    harness = BackupHarness()
    result = harness.run("--yes", "--lock-timeout", "5")
    assert result.exit_code == 0, result.output
    assert harness.events == ["lock:5", "connect", "unlock"]
    assert "Backup finished: new snapshot c9d0e1f2" in result.output
    assert f"Snapshot id: {NEW_ID}" in result.output
    assert harness.kube.closed == 1


def test_dry_run_lists_only() -> None:
    harness = BackupHarness()
    result = harness.run("--dry-run")
    assert result.exit_code == 0, result.output
    assert harness.kube.events == ["job:snapshots", "delete:snapshots"]
    assert "a1b2c3d4" in result.output and "nothing was changed" in result.output


def test_dry_run_with_an_empty_repository() -> None:
    kube = FakeKube()
    kube.snapshots_log = "[]"
    harness = BackupHarness(kube)
    result = harness.run("--dry-run")
    assert result.exit_code == 0, result.output
    assert "no snapshot yet" in result.output


def test_declined_prompt_runs_no_backup() -> None:
    harness = BackupHarness()
    result = harness.run(input="n\n")
    assert result.exit_code == 0, result.output
    assert "Aborted; nothing was changed." in result.output
    assert "job:backup" not in harness.kube.events
    assert harness.kube.closed == 1


def test_failure_reports_the_step_and_log_tail() -> None:
    kube = FakeKube()
    kube.backup_outcome = "failed"
    harness = BackupHarness(kube)
    result = harness.run("--yes")
    assert result.exit_code != 0
    assert "Backup failed at step 'backup-job'" in result.output
    assert "Last log lines:" in result.output and "backup line 99" in result.output
    assert kube.closed == 1


def test_unknown_backup_and_cluster_are_usage_errors() -> None:
    harness = BackupHarness()
    result = harness.run(backup="nope")
    assert result.exit_code != 0 and "No kubernetes cronjobs resource 'nope'" in result.output
    result = harness.run("--cluster", "edge")
    assert result.exit_code != 0 and "Unknown cluster 'edge'" in result.output
    assert harness.events == []


def test_backup_on_two_clusters_needs_cluster() -> None:
    harness = BackupHarness()
    other = harness.resources[0].model_copy(update={"provider": "kubernetes@edge"})
    harness.resources.append(other)
    result = harness.run()
    assert result.exit_code != 0 and "use --cluster" in result.output


def test_cluster_selects_the_provider_instance() -> None:
    harness = BackupHarness()
    harness.settings = {"kubernetes": {"primary": "main", "clusters": {"main": {}, "edge": {}}}}
    harness.resources = [
        r.model_copy(update={"provider": "kubernetes@edge"}) for r in harness.resources
    ]
    result = harness.run("--cluster", "edge", "--yes")
    assert result.exit_code == 0, result.output
    assert harness.connected == ["kubernetes@edge"]


def test_spec_errors_come_before_connecting() -> None:
    harness = BackupHarness(claim="missing")
    result = harness.run("--yes")
    assert result.exit_code != 0 and "Invalid restore settings" in result.output
    assert harness.events == []


def test_backup_loads_resources_under_a_kubernetes_scope() -> None:
    harness = BackupHarness()
    seen: list[HostKeyScope | None] = []
    resources = harness.resources

    def load(env: str) -> list[object]:
        seen.append(active_host_key_scope())
        return list(resources)

    harness.orchestrator.config_manager.get_all_resources_all_providers.side_effect = load
    result = harness.run("--dry-run")
    assert result.exit_code == 0, result.output
    assert seen
    assert all(scope == HostKeyScope(providers=frozenset({"kubernetes"})) for scope in seen)
    assert active_host_key_scope() is None
