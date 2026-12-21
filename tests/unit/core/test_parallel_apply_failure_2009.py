"""A provider failure in a parallel apply fails the deployment and the command (#2009)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from click.testing import CliRunner
from rich.console import Console

from infrafoundry.cli import main as cli
from infrafoundry.core.deployment_executor import DeploymentExecutor
from infrafoundry.core.exceptions import DeploymentError
from infrafoundry.core.orchestrator_workflows import ApplyOrchestrator
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.state import DeploymentStatus


def _resource(name: str, provider: str) -> ResourceConfig:
    return ResourceConfig(name=name, provider=provider, type="vm", config={"id": name})


def _build() -> tuple[ApplyOrchestrator, MagicMock, list[str]]:
    """Real executor and orchestrator; opnsense fails, proxmox sits in a later batch."""
    applied: list[str] = []
    providers: dict[str, ProviderBase] = {"opnsense": MagicMock(), "proxmox": MagicMock()}
    names = {id(p): n for n, p in providers.items()}

    def runner_apply(provider: Any, auto_approve: Any = True, **kwargs: Any) -> dict[str, Any]:
        applied.append(names[id(provider)])
        if provider is providers["opnsense"]:
            raise RuntimeError("terraform apply failed")
        return {"success": True, "resource_outcomes": []}

    tf_runner = MagicMock()
    tf_runner.priority = 0
    tf_runner.apply = MagicMock(side_effect=runner_apply)
    tf_runner.plan = MagicMock()
    tf_runner.destroy = MagicMock()
    tf_runner.get_resource_ids = MagicMock()
    runner_registry = MagicMock()
    runner_registry.list_runners.return_value = ["terraform"]
    runner_registry.create_runner.return_value = tf_runner

    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 9
    console = Console(record=True)
    executor = DeploymentExecutor(
        runner_registry=runner_registry,
        state_manager=state_manager,
        event_manager=MagicMock(),
        providers=providers,
        console=console,
    )
    resources = {
        "opnsense": [_resource("fw1", "opnsense")],
        "proxmox": [_resource("vm1", "proxmox")],
    }
    orchestrator = ApplyOrchestrator(
        console,
        state_manager,
        MagicMock(),
        lambda env: ([r for rs in resources.values() for r in rs], resources),
        apply_serial=executor.apply_serial,
        apply_parallel=executor.apply_parallel,
        get_current_user=lambda: "tester",
    )
    return orchestrator, state_manager, applied


def test_parallel_apply_failure_records_failed_deployment() -> None:
    """The deployment ends FAILED, never COMPLETED, and the error names the provider."""
    orchestrator, state_manager, applied = _build()

    with pytest.raises(DeploymentError, match="opnsense"):
        orchestrator.apply(
            env_name="dev", resource_filter=None, auto_approve=True, parallel=True, max_workers=2
        )

    statuses = [c.args[1] for c in state_manager.update_deployment_status.call_args_list]
    assert statuses == [DeploymentStatus.FAILED]
    assert applied == ["opnsense"]


def test_cli_parallel_apply_failure_exits_nonzero_without_later_batch() -> None:
    """`infra apply --parallel` exits 1, fails the deployment, skips the dependent provider."""
    orchestrator, state_manager, applied = _build()
    cli_orchestrator = Mock()

    def apply(env: str, **kwargs: Any) -> dict[str, Any]:
        return orchestrator.apply(
            env_name=env,
            resource_filter=kwargs["resource_filter"],
            auto_approve=kwargs["auto_approve"],
            parallel=kwargs["parallel"],
            max_workers=kwargs["max_workers"],
        )

    cli_orchestrator.apply.side_effect = apply

    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=cli_orchestrator),
        patch("infrafoundry.core.secrets.secret_manager.SecretManager.__init__", return_value=None),
    ):
        result = CliRunner().invoke(
            cli, ["infra", "apply", "--env", "dev", "--auto-approve", "--parallel"]
        )

    assert result.exit_code == 1
    assert "Apply complete" not in result.output
    assert "opnsense" in result.output
    assert applied == ["opnsense"]
    statuses = [c.args[1] for c in state_manager.update_deployment_status.call_args_list]
    assert statuses == [DeploymentStatus.FAILED]
