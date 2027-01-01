"""``restore`` and ``backup`` check a chart workload's objects before anything else (#2161)."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from click.testing import CliRunner, Result

from infrafoundry.providers.kubernetes import cli as kube_cli

from .restore_fake import FakeKube, helm_resources, pod_volume_spec
from .test_restore_cli_1749 import Harness

pytestmark = pytest.mark.unit


def harness(kube: FakeKube) -> Harness:
    built = Harness(kube)
    built.resources = helm_resources()
    return built


def run(built: Harness, command: str, *args: str) -> Result:
    deps = kube_cli._RestoreDeps(connect=built.connect, restorer=built.restorer)
    with (
        patch.object(kube_cli, "_DEPS", deps),
        patch("infrafoundry.cli.main._get_orchestrator", return_value=built.orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
    ):
        return CliRunner().invoke(
            kube_cli.kubernetes, [command, "--env", "dev", "--backup", "app-backup", *args]
        )


@pytest.mark.parametrize("command", ["restore", "backup"])
@pytest.mark.parametrize("args", [("--dry-run",), ("--yes",)])
def test_a_failed_check_changes_nothing(command: str, args: tuple[str, ...]) -> None:
    kube = FakeKube()
    kube.claims = set()
    result = run(harness(kube), command, *args)
    assert result.exit_code != 0
    assert "at step 'check-references'" in result.output
    assert "claim 'app-data' does not exist" in result.output
    assert "State left: nothing was changed." in result.output
    assert kube.events == [] and kube.closed == 1


@pytest.mark.parametrize("command", ["restore", "backup"])
def test_passing_checks_continue_to_the_listing(command: str) -> None:
    kube = FakeKube()
    kube.workload_spec = pod_volume_spec()
    result = run(harness(kube), command, "--dry-run")
    assert result.exit_code == 0, result.output
    assert kube.events == ["job:snapshots", "delete:snapshots"]
    assert "claim:app-data" in kube.reads
