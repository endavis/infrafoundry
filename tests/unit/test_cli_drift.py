"""Unit tests for the 'drift' CLI command."""

from unittest.mock import Mock, patch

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
    mock = Mock(spec=Orchestrator)
    return mock


def test_drift_no_drift_detected(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test drift detect command when no drift is detected."""
    mock_orchestrator.detect_drift.return_value = {
        "proxmox": {"has_changes": False},
        "opnsense": {"has_changes": False},
    }

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "drift", "detect", "--env", "test"])

        assert result.exit_code == 0
        assert "No drift detected" in result.output
        mock_orchestrator.detect_drift.assert_called_once_with("test")


def test_drift_detected(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test drift detect command when drift is detected."""
    mock_orchestrator.detect_drift.return_value = {
        "proxmox": {
            "has_changes": True,
            "to_add": 2,
            "to_change": 1,
            "to_destroy": 0,
            "summary": "3 resources to change",
        },
        "opnsense": {"has_changes": False},
    }

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "drift", "detect", "--env", "test"])

        assert result.exit_code == 0
        assert "Drift detected!" in result.output
        assert "Run 'infra plan' to see detailed changes" in result.output


def test_drift_orchestrator_failure(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test drift detect command when orchestrator.detect_drift raises an error."""
    mock_orchestrator.detect_drift.side_effect = Exception("Drift detection failed")

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "drift", "detect", "--env", "test"])

        assert result.exit_code == 1
        assert "Drift detection failed" in result.output


def test_drift_skipped_instance_is_not_reported_as_matching(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """An offline transient instance is not checked, so "matches configuration" is wrong (#1753)."""
    mock_orchestrator.detect_drift.return_value = {
        "openwrt": {"has_changes": False},
        "openwrt@travel-router": {
            "has_changes": False,
            "parsed": False,
            "skipped": True,
            "summary": "offline, not checked (connection timed out)",
        },
    }

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "drift", "detect", "--env", "test"])

    assert result.exit_code == 0
    assert "openwrt@travel-router: offline, not checked" in result.output
    assert "1 not checked" in result.output
    assert "matches configuration" not in result.output


def test_drift_strict_is_passed_through(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """--strict reaches the orchestrator (#1753)."""
    mock_orchestrator.detect_drift.return_value = {}

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "drift", "detect", "--env", "test", "--strict"])

    assert result.exit_code == 0
    mock_orchestrator.detect_drift.assert_called_once_with("test", strict=True)


def _device_orchestrator() -> Mock:
    """Orchestrator with two OpenWrt devices declared (generic stand-ins)."""
    from infrafoundry.core.provider import ResourceConfig

    mock = Mock(spec=Orchestrator)
    mock.config_manager = Mock()
    mock.config_manager.load_environment.return_value.provider_settings = {
        "openwrt": {
            "primary": "edge-router",
            "devices": {
                "edge-router": {"address": "192.0.2.1"},
                "travel-router": {"address": "198.51.100.2", "transient": True},
            },
        }
    }
    mock.config_manager.get_all_resources_all_providers.return_value = [
        ResourceConfig(name=f"r{i}", type="t", provider=p, config={})
        for i, p in enumerate(["openwrt", "openwrt@travel-router"])
    ]
    mock.detect_drift.return_value = {}
    return mock


def test_drift_device_is_forwarded_as_provider_filter(cli_runner: CliRunner) -> None:
    """--device alone forwards the exact provider id, without strict (#1754)."""
    mock = _device_orchestrator()
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock):
        result = cli_runner.invoke(
            main, ["infra", "drift", "detect", "--env", "test", "--device", "travel-router"]
        )

    assert result.exit_code == 0
    mock.detect_drift.assert_called_once_with("test", provider_filter=["openwrt@travel-router"])


def test_drift_device_and_strict_are_both_forwarded(cli_runner: CliRunner) -> None:
    """--device and --strict compose (#1754, #1753)."""
    mock = _device_orchestrator()
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock):
        result = cli_runner.invoke(
            main,
            ["infra", "drift", "detect", "--env", "test", "--device", "travel-router", "--strict"],
        )

    assert result.exit_code == 0
    mock.detect_drift.assert_called_once_with(
        "test", strict=True, provider_filter=["openwrt@travel-router"]
    )
