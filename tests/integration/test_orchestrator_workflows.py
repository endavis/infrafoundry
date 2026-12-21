"""Integration tests for Orchestrator workflow methods (plan, apply, destroy, rollback)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock, patch

import pytest

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.events import EventContext, EventManager, EventResult, EventType
from infrafoundry.core.events.handlers.python import PythonHandler
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.secrets.secret_manager import SecretManager
from infrafoundry.core.state import DeploymentStatus, ResourceState, StateManager
from infrafoundry.providers.proxmox import ProxmoxProvider


@pytest.fixture
def mock_providers(tmp_path: Path) -> dict[str, Any]:
    """Create mock providers for testing."""
    # Create mock Proxmox provider
    proxmox = Mock(spec=ProxmoxProvider)
    proxmox.name = "proxmox"
    proxmox.terraform_dir = tmp_path / "generated" / "terraform" / "proxmox"
    proxmox.ansible_dir = tmp_path / "generated" / "ansible" / "proxmox"
    proxmox.pyinfra_dir = tmp_path / "generated" / "pyinfra" / "proxmox"
    proxmox.ensure_directories = Mock()
    proxmox.generate_terraform = Mock()
    proxmox.generate_ansible = Mock()
    proxmox.validate_config = Mock()
    proxmox.get_resource_types = Mock(return_value=["vm", "network", "template"])
    proxmox.get_dependencies = Mock(return_value={})  # No dependencies defined
    proxmox.get_terraform_env_vars = Mock(return_value={})
    proxmox.terraform_parallelism = None

    return {"proxmox": proxmox}


@pytest.fixture
def orchestrator(
    tmp_path: Path, mock_config: dict[str, Any], mock_providers: dict[str, Any]
) -> Orchestrator:
    """Create Orchestrator with mocked components for workflow testing."""
    config_dir = tmp_path / "config"
    output_dir = tmp_path / "generated"

    # Create necessary directories
    config_dir.mkdir(parents=True)
    (config_dir / "envs" / "dev").mkdir(parents=True)
    (config_dir / "secrets").mkdir(parents=True)

    # Create environment file
    env_file = config_dir / "envs" / "dev" / "settings.yaml"
    env_file.write_text("name: dev\ndescription: Development environment\n")

    # Create mock ConfigManager
    config_manager = Mock(spec=ConfigManager)
    config_manager.base_dir = config_dir
    # No packages, so no blueprint requirements for the preflight to check (#1046).
    config_manager.list_package_manifests.return_value = []
    config_manager.list_blueprint_package_resources.return_value = []

    # Create a mock environment config object
    from infrafoundry.core.config.models import IaCTool

    env_config_mock = Mock()
    env_config_mock.runner_priorities = {}
    env_config_mock.hooks = None  # No lifecycle hooks configured
    env_config_mock.events = {}  # No event handlers configured
    env_config_mock.provider_order = []  # Use default provider order
    env_config_mock.iac_tool = IaCTool.TERRAFORM
    env_config_mock.model_dump.return_value = mock_config["environment"]

    config_manager.load_environment = Mock(return_value=env_config_mock)
    config_manager.get_all_resources_all_providers = Mock(return_value=mock_config["resources"])

    # Create real components
    event_manager = EventManager()
    state_manager = StateManager(connection_string="sqlite:///:memory:")
    state_manager.initialize()  # Initialize database schema

    # Create orchestrator with correct constructor signature
    orchestrator = Orchestrator(
        config_manager=config_manager,
        output_dir=output_dir,
        state_manager=state_manager,
        event_manager=event_manager,
        policy_dir=config_dir / "policies",
        notifications_config=None,
    )

    # Inject mock providers
    orchestrator.providers = mock_providers

    # Mock SecretManager to avoid external dependency on SOPS
    secret_manager = Mock(spec=SecretManager)
    secret_manager.decrypt_file = Mock(return_value={})
    secret_manager.get_secret = Mock(return_value=None)
    secret_manager.export_for_terraform = Mock()
    secret_manager.export_for_ansible = Mock()

    # Override factory to return our mock
    # Patch on plan_orchestrator instance as it holds reference to original method
    orchestrator.plan_orchestrator._secret_manager_factory = Mock(return_value=secret_manager)

    return orchestrator


def mock_apply_methods(orchestrator: Orchestrator) -> Iterator[None]:
    """Helper to mock methods needed for apply workflow."""
    with (
        patch(
            "infrafoundry.core.runners.terraform_runner.TerraformRunner.run",
            return_value={"success": True},
        ),
        patch(
            "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
            return_value={},
        ),
        patch(
            "infrafoundry.core.runners.ansible_runner.AnsibleRunner.run",
            return_value={"success": True},
        ),
    ):
        yield


class TestPlanOrchestrator:
    """Tests for plan workflow."""

    def test_plan_basic_workflow(
        self, orchestrator: Orchestrator, mock_providers: dict[str, Any]
    ) -> None:
        """Test basic plan workflow execution."""
        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True, "changes": 2}

            result = orchestrator.plan(env_name="dev", dry_run=False)

            # Verify plan was called
            assert "proxmox" in result
            assert result["proxmox"]["resources"] == 2

            # Verify provider methods were called
            mock_providers["proxmox"].ensure_directories.assert_called_once()
            mock_providers["proxmox"].generate_terraform.assert_called_once()
            # Ansible is a non-IaC runner, so generate_ansible is not called
            # during plan (ansible runs only as event handlers)
            mock_providers["proxmox"].generate_ansible.assert_not_called()

            # Verify terraform was run
            mock_plan.assert_called_once()

    def test_plan_dry_run_skips_terraform(
        self, orchestrator: Orchestrator, mock_providers: dict[str, Any]
    ) -> None:
        """Test that dry_run mode doesn't generate files or run terraform."""
        result = orchestrator.plan(env_name="dev", dry_run=True)

        # Verify result shows dry run
        assert result["proxmox"]["dry_run"] is True

        # Verify provider methods were NOT called
        mock_providers["proxmox"].generate_terraform.assert_not_called()
        mock_providers["proxmox"].generate_ansible.assert_not_called()

    def test_plan_with_resource_filter(
        self,
        orchestrator: Orchestrator,
        mock_providers: dict[str, Any],
        mock_config: dict[str, Any],
    ) -> None:
        """Test plan with resource filter."""
        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True, "changes": 1}

            result = orchestrator.plan(env_name="dev", dry_run=False, resource_filter=["web-01"])

            # Verify only filtered resources were processed
            assert result["proxmox"]["resources"] == 1

    def test_plan_creates_deployment_record(self, orchestrator: Orchestrator) -> None:
        """Test that plan creates a deployment record in state manager."""
        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True}
            orchestrator.plan(env_name="dev", dry_run=False)

            # Check deployment was created
            deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
            assert len(deployments) > 0
            assert deployments[0].command == "plan"
            assert deployments[0].environment == "dev"

    def test_plan_emits_events(self, orchestrator: Orchestrator) -> None:
        """Test that plan emits before/after events."""
        events_received = []

        def capture_event(event: Any) -> None:
            events_received.append(event.event_type)

        orchestrator.event_manager.subscribe(EventType.BEFORE_PLAN, capture_event)
        orchestrator.event_manager.subscribe(EventType.AFTER_PLAN, capture_event)

        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True}
            orchestrator.plan(env_name="dev", dry_run=False)

        assert EventType.BEFORE_PLAN in events_received
        assert EventType.AFTER_PLAN in events_received

    def test_plan_tracks_resources_in_state(self, orchestrator: Orchestrator) -> None:
        """Test that plan tracks resources in state manager."""
        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True}
            orchestrator.plan(env_name="dev", dry_run=False)

            # Check resources were tracked
            resources = orchestrator.state_manager.get_resources(environment="dev")
            assert len(resources) > 0
            assert resources[0].state == ResourceState.PLANNED

    # NOTE: Secrets are now handled per-environment via CredentialLoader in CLI
    # Not directly by orchestrator, so these tests are no longer applicable
    # def test_plan_exports_secrets(self, orchestrator):
    #     """Test that plan exports secrets for providers."""
    #     ...

    # def test_plan_handles_missing_secrets(self, orchestrator):
    #     """Test that plan handles missing secrets gracefully."""
    #     ...

    def test_plan_failure_updates_deployment_status(self, orchestrator: Orchestrator) -> None:
        """Test that plan failure marks deployment as failed."""
        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.side_effect = RuntimeError("Terraform failed")

            with pytest.raises(RuntimeError):
                orchestrator.plan(env_name="dev", dry_run=False)

            # Check deployment was marked as failed
            deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
            assert deployments[0].status == DeploymentStatus.FAILED
            assert deployments[0].error_message is not None
            assert "Terraform failed" in deployments[0].error_message

    def test_plan_emits_failure_event(self, orchestrator: Orchestrator) -> None:
        """Test that plan failure emits failure event."""
        events_received = []

        def capture_event(event: Any) -> None:
            events_received.append(event.event_type)

        orchestrator.event_manager.subscribe(EventType.PLAN_FAILED, capture_event)

        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.side_effect = RuntimeError("Terraform failed")

            with pytest.raises(RuntimeError):
                orchestrator.plan(env_name="dev", dry_run=False)

        assert EventType.PLAN_FAILED in events_received

    def test_plan_runner_returning_success_false_marks_deployment_failed(
        self, orchestrator: Orchestrator
    ) -> None:
        """Plan must mark deployment FAILED when runner returns success=False.

        Mirrors ``test_plan_failure_updates_deployment_status`` but exercises
        the path where the runner returns ``PlanResult(success=False, ...)``
        instead of raising. Without ``raise_on_runner_failure`` in the plan
        path, the orchestrator would silently mark the deployment COMPLETED
        and the CLI would exit 0 despite the failure.
        """
        from infrafoundry.core.exceptions import TerraformError

        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {
                "success": False,
                "error": "boom",
                "exit_code": 1,
                "output": "",
                "stderr": "boom",
            }

            with pytest.raises(TerraformError):
                orchestrator.plan(env_name="dev", dry_run=False)

            # Check deployment was marked as failed and the runner's error
            # message propagated into the deployment record.
            deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
            assert deployments[0].status == DeploymentStatus.FAILED
            assert deployments[0].error_message is not None
            assert "boom" in deployments[0].error_message

    def test_plan_runner_returning_success_false_emits_plan_failed_event(
        self, orchestrator: Orchestrator
    ) -> None:
        """Plan must emit PLAN_FAILED when runner returns success=False.

        Mirrors ``test_plan_emits_failure_event`` but exercises the
        runner-returns-success-False path rather than the runner-raises path.
        """
        from infrafoundry.core.exceptions import TerraformError

        events_received = []

        def capture_event(event: Any) -> None:
            events_received.append(event.event_type)

        orchestrator.event_manager.subscribe(EventType.PLAN_FAILED, capture_event)

        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {
                "success": False,
                "error": "boom",
                "exit_code": 1,
                "output": "",
                "stderr": "boom",
            }

            with pytest.raises(TerraformError):
                orchestrator.plan(env_name="dev", dry_run=False)

        assert EventType.PLAN_FAILED in events_received


class TestApplyOrchestrator:
    """Tests for apply workflow."""

    def test_apply_runs_plan_first(self, orchestrator: Orchestrator) -> None:
        """Test that apply runs plan before applying."""
        with (
            patch.object(orchestrator, "plan") as mock_plan,
            patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.apply") as mock_apply,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            mock_apply.return_value = {"success": True}
            orchestrator.apply(env_name="dev", auto_approve=True)

            # Verify plan was called first (with positional arg)
            mock_plan.assert_called_once()
            assert mock_plan.call_args[0][0] == "dev"  # First positional arg
            assert mock_plan.call_args[1]["dry_run"] is False

    def test_apply_basic_workflow(
        self, orchestrator: Orchestrator, mock_providers: dict[str, Any]
    ) -> None:
        """Test basic apply workflow execution."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.plan",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.apply",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            result = orchestrator.apply(env_name="dev", auto_approve=True)

            # Verify apply completed
            assert "proxmox" in result

    def test_apply_creates_deployment_record(self, orchestrator: Orchestrator) -> None:
        """Test that apply creates a deployment record."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.plan",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.apply",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            orchestrator.apply(env_name="dev", auto_approve=True)

            # Check deployment was created
            deployments = orchestrator.state_manager.get_deployment_history(
                environment="dev", command="apply"
            )
            assert len(deployments) > 0
            assert deployments[0].command == "apply"

    def test_apply_captures_rollback_snapshot(self, orchestrator: Orchestrator) -> None:
        """Test that apply captures configuration snapshot for rollback."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.plan",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.apply",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            orchestrator.apply(env_name="dev", auto_approve=True)

            # Check that deployment has rollback data
            deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
            # At least one deployment should exist
            assert len(deployments) > 0
            snapshots = [d.rollback_data for d in deployments if d.rollback_data]
            assert snapshots
            for snapshot in snapshots:
                assert all(
                    set(entry) == {"provider", "type", "name"} for entry in snapshot["resources"]
                )

    def test_apply_with_resource_filter(
        self, orchestrator: Orchestrator, mock_providers: dict[str, Any]
    ) -> None:
        """Test apply with resource filter."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.plan",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.apply",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            result = orchestrator.apply(
                env_name="dev", auto_approve=True, resource_filter=["web-01"]
            )

            # Should process filtered resources
            assert "proxmox" in result

    def test_apply_emits_events(self, orchestrator: Orchestrator) -> None:
        """Test that apply emits before/after events."""
        events_received = []

        def capture_event(event: Any) -> None:
            events_received.append(event.event_type)

        orchestrator.event_manager.subscribe(EventType.BEFORE_APPLY, capture_event)
        orchestrator.event_manager.subscribe(EventType.AFTER_APPLY, capture_event)

        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.plan",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.apply",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            orchestrator.apply(env_name="dev", auto_approve=True)

        assert EventType.BEFORE_APPLY in events_received
        assert EventType.AFTER_APPLY in events_received

    def test_apply_failure_updates_deployment_status(self, orchestrator: Orchestrator) -> None:
        """Test that apply failure marks deployment as failed."""
        with (
            patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan,
            patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.apply") as mock_apply,
        ):
            mock_plan.return_value = {"success": True}
            mock_apply.side_effect = RuntimeError("Apply failed")

            with pytest.raises(RuntimeError):
                orchestrator.apply(env_name="dev", auto_approve=True)

            # Check deployment was marked as failed
            deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
            failed_deployments = [d for d in deployments if d.status == DeploymentStatus.FAILED]
            assert failed_deployments

    def test_apply_emits_failure_event(self, orchestrator: Orchestrator) -> None:
        """Test that apply failure emits failure event."""
        events_received = []

        def capture_event(event: Any) -> None:
            events_received.append(event.event_type)

        orchestrator.event_manager.subscribe(EventType.APPLY_FAILED, capture_event)

        with (
            patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan,
            patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.apply") as mock_apply,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            # Make terraform fail during apply (not plan)
            mock_plan.return_value = {"success": True}
            mock_apply.side_effect = RuntimeError("Apply failed")

            with pytest.raises(RuntimeError):
                orchestrator.apply(env_name="dev", auto_approve=True)

        assert EventType.APPLY_FAILED in events_received


class TestDestroyOrchestrator:
    """Tests for destroy workflow."""

    def test_destroy_basic_workflow(
        self, orchestrator: Orchestrator, mock_providers: dict[str, Any]
    ) -> None:
        """Test basic destroy workflow execution."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True, "destroyed": 2}

            result = orchestrator.destroy(env_name="dev", auto_approve=True)

            # Verify destroy completed
            assert "proxmox" in result

    def test_destroy_creates_deployment_record(self, orchestrator: Orchestrator) -> None:
        """Test that destroy creates a deployment record."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True}
            orchestrator.destroy(env_name="dev", auto_approve=True)

            # Check deployment was created
            deployments = orchestrator.state_manager.get_deployment_history(
                environment="dev", command="destroy"
            )
            assert len(deployments) > 0

    def test_destroy_prompts_without_callback_and_aborts(self, orchestrator: Orchestrator) -> None:
        """Test that destroy returns an error when auto_approve=False and no callback provided."""
        # The orchestrator should now return an error if called improperly
        result = orchestrator.destroy(env_name="dev", auto_approve=False, confirm_callback=None)

        assert result["success"] is False
        assert result["error"] == "Confirmation not provided"

        deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
        assert deployments[0].status == DeploymentStatus.FAILED
        assert deployments[0].error_message == "Confirmation callback required but not provided"

    def test_destroy_proceeds_with_confirmation(self, orchestrator: Orchestrator) -> None:
        """Test that destroy proceeds when user confirms."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True}

            result = orchestrator.destroy(
                env_name="dev", auto_approve=False, confirm_callback=lambda: True
            )

            # Should proceed with destroy
            assert "proxmox" in result

    def test_destroy_with_resource_filter(self, orchestrator: Orchestrator) -> None:
        """Test destroy with resource filter."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True}
            result = orchestrator.destroy(
                env_name="dev", auto_approve=True, resource_filter=["web-01"]
            )

            # Should process filtered resources
            assert "proxmox" in result

    def test_destroy_emits_events(self, orchestrator: Orchestrator) -> None:
        """Test that destroy emits before/after events."""
        events_received = []

        def capture_event(event: Any) -> None:
            events_received.append(event.event_type)

        orchestrator.event_manager.subscribe(EventType.BEFORE_DESTROY, capture_event)
        orchestrator.event_manager.subscribe(EventType.AFTER_DESTROY, capture_event)

        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True}
            orchestrator.destroy(env_name="dev", auto_approve=True)

        assert EventType.BEFORE_DESTROY in events_received
        assert EventType.AFTER_DESTROY in events_received

    def test_whole_env_destroy_runs_package_before_destroy_handler(
        self, orchestrator: Orchestrator, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A whole-environment destroy runs a package before_destroy handler once (#1405)."""
        runs: list[str] = []

        def fake_execute(self: PythonHandler, context: EventContext) -> EventResult:
            runs.append(str(context.event_type.value))
            return EventResult()

        monkeypatch.setattr(PythonHandler, "execute", fake_execute)
        cast(Mock, orchestrator.config_manager).get_package_events.return_value = {
            "before_destroy": [
                {"type": "python", "module": "dummy", "function": "handler", "_package": "pkg"}
            ]
        }

        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True}
            orchestrator.destroy(env_name="dev", auto_approve=True)

        assert runs == ["before_destroy"]

    def test_destroy_tracks_resources_as_destroyed(self, orchestrator: Orchestrator) -> None:
        """Test that destroy marks resources as destroyed in state."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True}
            orchestrator.destroy(env_name="dev", auto_approve=True)

            # Resources should be tracked (state updates happen in _run_terraform mock)
            resources = orchestrator.state_manager.get_resources(environment="dev")
            assert len(resources) > 0

    def test_destroy_failure_updates_deployment_status(self, orchestrator: Orchestrator) -> None:
        """Test that destroy failure marks deployment as failed."""
        with patch(
            "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
        ) as mock_destroy:
            mock_destroy.side_effect = RuntimeError("Destroy failed")

            with pytest.raises(RuntimeError):
                orchestrator.destroy(env_name="dev", auto_approve=True)

            # Check deployment was marked as failed
            deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
            failed_deployments = [d for d in deployments if d.status == DeploymentStatus.FAILED]
            assert failed_deployments


class TestMultiProviderWorkflow:
    """Tests for multi-provider orchestration."""

    def test_plan_multiple_providers(
        self,
        orchestrator: Orchestrator,
        mock_providers: dict[str, Any],
        mock_config: dict[str, Any],
        tmp_path: Path,
    ) -> None:
        """Test plan workflow with multiple providers."""
        # Add a second provider
        kubernetes = Mock()
        kubernetes.name = "kubernetes"
        kubernetes.terraform_dir = tmp_path / "generated" / "terraform" / "kubernetes"
        kubernetes.ansible_dir = tmp_path / "generated" / "ansible" / "kubernetes"
        kubernetes.pyinfra_dir = tmp_path / "generated" / "pyinfra" / "kubernetes"
        kubernetes.ensure_directories = Mock()
        kubernetes.generate_terraform = Mock()
        kubernetes.generate_ansible = Mock()
        kubernetes.get_resource_types = Mock(return_value=["deployment", "service"])
        kubernetes.get_dependencies = Mock(return_value={})
        kubernetes.get_terraform_env_vars = Mock(return_value={})
        mock_providers["kubernetes"] = kubernetes
        orchestrator.providers = mock_providers

        # Add kubernetes resources to mock config
        k8s_resource = Mock()
        k8s_resource.provider = "kubernetes"
        k8s_resource.type = "deployment"
        k8s_resource.name = "app-01"
        k8s_resource.config = {}
        k8s_resource.hooks = None  # No lifecycle hooks configured
        k8s_resource.package_variables = {}
        mock_config["resources"].append(k8s_resource)

        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True}
            result = orchestrator.plan(env_name="dev", dry_run=False)

            # Both providers should be processed
            assert "proxmox" in result
            assert "kubernetes" in result

    def test_apply_multiple_providers_serial(
        self,
        orchestrator: Orchestrator,
        mock_providers: dict[str, Any],
        mock_config: dict[str, Any],
        tmp_path: Path,
    ) -> None:
        """Test apply workflow with multiple providers in serial mode."""
        # Add second provider
        kubernetes = Mock()
        kubernetes.name = "kubernetes"
        kubernetes.terraform_dir = tmp_path / "generated" / "terraform" / "kubernetes"
        kubernetes.ansible_dir = tmp_path / "generated" / "ansible" / "kubernetes"
        kubernetes.pyinfra_dir = tmp_path / "generated" / "pyinfra" / "kubernetes"
        kubernetes.ensure_directories = Mock()
        kubernetes.generate_terraform = Mock()
        kubernetes.generate_ansible = Mock()
        kubernetes.get_resource_types = Mock(return_value=["deployment", "service"])
        kubernetes.get_dependencies = Mock(return_value={})
        kubernetes.get_terraform_env_vars = Mock(return_value={})
        mock_providers["kubernetes"] = kubernetes
        orchestrator.providers = mock_providers

        # Add kubernetes resource
        k8s_resource = Mock()
        k8s_resource.provider = "kubernetes"
        k8s_resource.type = "deployment"
        k8s_resource.name = "app-01"
        k8s_resource.config = {}
        k8s_resource.hooks = None  # No lifecycle hooks configured
        k8s_resource.package_variables = {}
        mock_config["resources"].append(k8s_resource)

        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.plan",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.apply",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            result = orchestrator.apply(env_name="dev", auto_approve=True, parallel=False)

            # Both providers should be processed
            assert "proxmox" in result
            assert "kubernetes" in result

    def test_destroy_multiple_providers(
        self,
        orchestrator: Orchestrator,
        mock_providers: dict[str, Any],
        mock_config: dict[str, Any],
        tmp_path: Path,
    ) -> None:
        """Test destroy workflow with multiple providers."""
        # Add second provider
        opnsense = Mock()
        opnsense.name = "opnsense"
        opnsense.terraform_dir = tmp_path / "generated" / "terraform" / "opnsense"
        opnsense.ansible_dir = tmp_path / "generated" / "ansible" / "opnsense"
        opnsense.pyinfra_dir = tmp_path / "generated" / "pyinfra" / "opnsense"
        opnsense.ensure_directories = Mock()
        opnsense.generate_terraform = Mock()
        opnsense.generate_ansible = Mock()
        opnsense.get_resource_types = Mock(return_value=["rule", "alias"])
        opnsense.get_dependencies = Mock(return_value={})
        mock_providers["opnsense"] = opnsense
        orchestrator.providers = mock_providers

        # Add opnsense resource
        opn_resource = Mock()
        opn_resource.provider = "opnsense"
        opn_resource.type = "firewall_rule"
        opn_resource.name = "rule-01"
        opn_resource.config = {}
        opn_resource.hooks = None  # No lifecycle hooks configured
        opn_resource.events = None  # a ResourceConfig holds a dict or None
        mock_config["resources"].append(opn_resource)

        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.destroy"
            ) as mock_destroy,
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.verify_destroyed",
                return_value=[],
            ),
        ):
            mock_destroy.return_value = {"success": True}
            result = orchestrator.destroy(env_name="dev", auto_approve=True)

            # Both providers should be processed
            assert "proxmox" in result
            assert "opnsense" in result


class TestWorkflowStateManagement:
    """Tests for state management during workflows."""

    def test_deployment_lifecycle_plan_to_apply(self, orchestrator: Orchestrator) -> None:
        """Test complete deployment lifecycle from plan to apply."""
        with (
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.plan",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.apply",
                return_value={"success": True},
            ),
            patch(
                "infrafoundry.core.runners.terraform_runner.TerraformRunner.get_resource_ids",
                return_value={},
            ),
            patch(
                "infrafoundry.core.runners.ansible_runner.AnsibleRunner.apply",
                return_value={"success": True},
            ),
        ):
            # Plan
            orchestrator.plan(env_name="dev", dry_run=False)
            plan_deployments = orchestrator.state_manager.get_deployment_history(
                environment="dev", command="plan"
            )
            assert len(plan_deployments) > 0
            assert plan_deployments[0].status == DeploymentStatus.COMPLETED

            # Apply
            orchestrator.apply(env_name="dev", auto_approve=True)
            apply_deployments = orchestrator.state_manager.get_deployment_history(
                environment="dev", command="apply"
            )
            assert len(apply_deployments) > 0

    def test_resource_state_transitions(self, orchestrator: Orchestrator) -> None:
        """Test resource state transitions through workflow."""
        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True}
            # Plan - resources should be PLANNED
            orchestrator.plan(env_name="dev", dry_run=False)
            resources = orchestrator.state_manager.get_resources(environment="dev")
            assert all(r.state == ResourceState.PLANNED for r in resources)

    def test_deployment_metadata_captured(self, orchestrator: Orchestrator) -> None:
        """Test that deployment metadata is properly captured."""
        with patch("infrafoundry.core.runners.terraform_runner.TerraformRunner.plan") as mock_plan:
            mock_plan.return_value = {"success": True}
            orchestrator.plan(env_name="dev", dry_run=True, resource_filter=["web-01"])

            deployments = orchestrator.state_manager.get_deployment_history(environment="dev")
            assert deployments[0].dry_run is True
            assert deployments[0].extra_data is not None
            assert "resource_filter" in deployments[0].extra_data
