"""Unit tests for the 'reset' CLI command."""

from unittest.mock import MagicMock, Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.orchestrator import Orchestrator


@pytest.fixture
def cli_runner() -> CliRunner:
    """Fixture for invoking CLI commands."""
    return CliRunner()


@pytest.fixture
def mock_orchestrator() -> Mock:
    """Mock orchestrator for testing."""
    mock = MagicMock(spec=Orchestrator)
    mock.providers = {}
    return mock


@pytest.fixture
def mock_opnsense_provider() -> Mock:
    """Mock OPNsense provider."""
    from infrafoundry.providers.opnsense import OPNsenseProvider

    mock = Mock(spec=OPNsenseProvider)
    return mock


def test_reset_dhcpv4_with_auto_approve(
    cli_runner: CliRunner, mock_orchestrator: Mock, mock_opnsense_provider: Mock
) -> None:
    """Test reset command for DHCPv4 with auto-approve."""
    mock_orchestrator.providers["opnsense"] = mock_opnsense_provider

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "reset",
                "--env",
                "test",
                "--provider",
                "opnsense",
                "--component",
                "kea/dhcpv4",
                "--auto-approve",
            ],
        )

        assert result.exit_code == 0
        assert "Reset complete!" in result.output
        mock_opnsense_provider.reset_kea_dhcpv4.assert_called_once_with("test")
        mock_opnsense_provider.reset_kea_dhcpv6.assert_not_called()


def test_reset_dhcpv6_with_auto_approve(
    cli_runner: CliRunner, mock_orchestrator: Mock, mock_opnsense_provider: Mock
) -> None:
    """Test reset command for DHCPv6 with auto-approve."""
    mock_orchestrator.providers["opnsense"] = mock_opnsense_provider

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "reset",
                "--env",
                "test",
                "--provider",
                "opnsense",
                "--component",
                "kea/dhcpv6",
                "--auto-approve",
            ],
        )

        assert result.exit_code == 0
        assert "Reset complete!" in result.output
        mock_opnsense_provider.reset_kea_dhcpv4.assert_not_called()
        mock_opnsense_provider.reset_kea_dhcpv6.assert_called_once_with("test")


def test_reset_both_dhcp_versions(
    cli_runner: CliRunner, mock_orchestrator: Mock, mock_opnsense_provider: Mock
) -> None:
    """Test reset command for both DHCPv4 and DHCPv6."""
    mock_orchestrator.providers["opnsense"] = mock_opnsense_provider

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "reset",
                "--env",
                "test",
                "--provider",
                "opnsense",
                "--component",
                "kea/dhcp",
                "--auto-approve",
            ],
        )

        assert result.exit_code == 0
        assert "Reset complete!" in result.output
        mock_opnsense_provider.reset_kea_dhcpv4.assert_called_once_with("test")
        mock_opnsense_provider.reset_kea_dhcpv6.assert_called_once_with("test")


def test_reset_with_confirmation(
    cli_runner: CliRunner, mock_orchestrator: Mock, mock_opnsense_provider: Mock
) -> None:
    """Test reset command with user confirmation."""
    mock_orchestrator.providers["opnsense"] = mock_opnsense_provider

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        # User confirms
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "reset",
                "--env",
                "test",
                "--provider",
                "opnsense",
                "--component",
                "kea/dhcpv4",
            ],
            input="y\n",
        )

        assert result.exit_code == 0
        assert "Reset complete!" in result.output
        mock_opnsense_provider.reset_kea_dhcpv4.assert_called_once()


def test_reset_user_cancels(
    cli_runner: CliRunner, mock_orchestrator: Mock, mock_opnsense_provider: Mock
) -> None:
    """Test reset command when user cancels."""
    mock_orchestrator.providers["opnsense"] = mock_opnsense_provider

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        # User cancels
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "reset",
                "--env",
                "test",
                "--provider",
                "opnsense",
                "--component",
                "kea/dhcpv4",
            ],
            input="n\n",
        )

        assert result.exit_code == 0
        assert "Reset cancelled." in result.output
        mock_opnsense_provider.reset_kea_dhcpv4.assert_not_called()


def test_reset_provider_not_found(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test reset command when provider is not found."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "reset",
                "--env",
                "test",
                "--provider",
                "opnsense",
                "--component",
                "kea/dhcpv4",
                "--auto-approve",
            ],
        )

        assert result.exit_code != 0
        assert "OPNsense provider not found" in result.output


def test_reset_holds_the_environment_lock_while_it_resets(
    cli_runner: CliRunner, mock_orchestrator: MagicMock, mock_opnsense_provider: Mock
) -> None:
    """The reset runs inside ``environment_lock`` for its environment (#2046)."""
    mock_orchestrator.providers["opnsense"] = mock_opnsense_provider
    order: list[str] = []
    mock_orchestrator.environment_lock.return_value.__enter__.side_effect = lambda: order.append(
        "enter"
    )
    mock_orchestrator.environment_lock.return_value.__exit__.side_effect = lambda *a: order.append(
        "exit"
    )
    mock_opnsense_provider.reset_kea_dhcpv4.side_effect = lambda env: order.append("reset")

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra", "reset", "--env", "test", "--provider", "opnsense",
                "--component", "kea/dhcpv4", "--auto-approve", "--lock-timeout", "5",
            ],
        )  # fmt: skip

    assert result.exit_code == 0, result.output
    assert order == ["enter", "reset", "exit"]
    mock_orchestrator.environment_lock.assert_called_once_with("test", timeout=5)


def test_reset_refused_when_the_environment_is_locked(
    cli_runner: CliRunner, mock_orchestrator: MagicMock, mock_opnsense_provider: Mock
) -> None:
    """A held lock stops the reset before it touches the device."""
    from datetime import UTC, datetime

    from infrafoundry.core.exceptions import LockAcquisitionError

    mock_orchestrator.providers["opnsense"] = mock_opnsense_provider
    now = datetime.now(UTC)
    mock_orchestrator.environment_lock.side_effect = LockAcquisitionError(
        environment="test", locked_by="alice@host:1", acquired_at=now, expires_at=now
    )

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra", "reset", "--env", "test", "--provider", "opnsense",
                "--component", "kea/dhcpv4", "--auto-approve",
            ],
        )  # fmt: skip

    assert result.exit_code != 0
    assert "locked by alice@host:1" in result.output
    mock_opnsense_provider.reset_kea_dhcpv4.assert_not_called()
