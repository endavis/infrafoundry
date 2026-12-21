"""Unit tests for the 'rollback' CLI command."""

from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.orchestrator import Orchestrator


@pytest.fixture
def cli_runner() -> CliRunner:
    """Fixture for invoking CLI commands."""
    return CliRunner()


@pytest.fixture(autouse=True)
def deployment_env() -> Iterator[Mock]:
    """Stand in for the state database: deployment 123 belongs to ``dev``.

    ``rollback to`` reads the deployment's environment to load its credentials; the
    credential loader is replaced too, so no real state or secrets are touched.
    """
    state_manager = Mock()
    state_manager.get_deployment_by_id.return_value = Mock(environment="dev")
    with (
        patch("infrafoundry.cli.commands.infra.rollback.StateManager", return_value=state_manager),
        patch("infrafoundry.cli.main._load_env_credentials") as load_credentials,
    ):
        state_manager.load_credentials = load_credentials
        yield state_manager


@pytest.fixture
def mock_orchestrator() -> Mock:
    """Mock orchestrator for testing."""
    mock = Mock(spec=Orchestrator)
    return mock


def test_rollback_with_auto_approve(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test rollback command with auto-approve."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "rollback", "to", "123", "--auto-approve"])

        assert result.exit_code == 0
        # Verify confirm_callback is passed
        call_args = mock_orchestrator.rollback.call_args
        assert call_args[1]["deployment_id"] == 123
        assert call_args[1]["auto_approve"] is True
        assert callable(call_args[1]["confirm_callback"])


def test_rollback_basic(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test basic rollback command (orchestrator handles confirmation)."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "rollback", "to", "123"])

        assert result.exit_code == 0
        call_args = mock_orchestrator.rollback.call_args
        assert call_args[1]["deployment_id"] == 123
        assert call_args[1]["auto_approve"] is False
        assert callable(call_args[1]["confirm_callback"])


def test_rollback_orchestrator_failure(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test rollback command when orchestrator.rollback raises an error."""
    mock_orchestrator.rollback.side_effect = Exception("Rollback failed")

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "rollback", "to", "123", "--auto-approve"])

        assert result.exit_code == 1
        assert "Rollback command failed" in result.output


def test_rollback_loads_credentials_of_the_deployments_environment(
    cli_runner: CliRunner, mock_orchestrator: Mock, deployment_env: Mock
) -> None:
    """The command has no --env; the deployment's environment supplies the credentials."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "rollback", "to", "123", "--auto-approve"])

    assert result.exit_code == 0
    deployment_env.get_deployment_by_id.assert_called_once_with(123)
    deployment_env.load_credentials.assert_called_once()
    assert deployment_env.load_credentials.call_args.args[0] == "dev"


def test_rollback_passes_lock_options_through(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            ["infra", "rollback", "to", "123", "--lock-timeout", "30", "--lock-ttl", "900"],
        )

    assert result.exit_code == 0
    kwargs = mock_orchestrator.rollback.call_args[1]
    assert kwargs["lock_timeout"] == 30
    assert kwargs["lock_ttl"] == 900


def test_rollback_lock_options_default_to_fail_fast(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        cli_runner.invoke(main, ["infra", "rollback", "to", "123"])

    kwargs = mock_orchestrator.rollback.call_args[1]
    assert kwargs["lock_timeout"] == 0
    assert kwargs["lock_ttl"] == 600


def test_rollback_unknown_deployment_loads_no_credentials(
    cli_runner: CliRunner, mock_orchestrator: Mock, deployment_env: Mock
) -> None:
    deployment_env.get_deployment_by_id.return_value = None
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        cli_runner.invoke(main, ["infra", "rollback", "to", "999"])

    deployment_env.load_credentials.assert_not_called()
    mock_orchestrator.rollback.assert_called_once()
