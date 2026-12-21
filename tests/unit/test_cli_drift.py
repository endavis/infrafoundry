"""Unit tests for the 'drift' CLI command."""

from pathlib import Path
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


_FAILED_CHECK = {
    "has_changes": False,
    "to_add": 0,
    "to_change": 0,
    "to_destroy": 0,
    "summary": "Drift check failed: terraform plan failed",
    "raw_output": "",
    "parsed": False,
}


def test_drift_failed_check_is_not_reported_as_no_drift(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """A failed check is listed with its reason, prints no success line, exits 1 (#2011)."""
    mock_orchestrator.detect_drift.return_value = {"proxmox": dict(_FAILED_CHECK)}

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "drift", "detect", "--env", "test"])

    assert result.exit_code == 1
    assert "proxmox: not checked" in result.output
    assert "terraform plan failed" in result.output
    assert "Drift check incomplete" in result.output
    assert "No drift detected" not in result.output
    assert "matches configuration" not in result.output


def test_drift_found_and_failed_check_shows_drift_and_exits_nonzero(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """Drift elsewhere is still shown, and the failed check still fails the command (#2011)."""
    mock_orchestrator.detect_drift.return_value = {
        "proxmox": {
            "has_changes": True,
            "to_add": 2,
            "to_change": 0,
            "to_destroy": 0,
            "summary": "2 resources to add",
        },
        "opnsense": dict(_FAILED_CHECK),
    }

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "drift", "detect", "--env", "test"])

    assert result.exit_code == 1
    assert "Drift detected!" in result.output
    assert "opnsense: not checked" in result.output
    assert "Drift check incomplete" in result.output


def test_drift_skipped_only_still_exits_zero(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """An offline transient instance alone does not fail the command (#1753)."""
    mock_orchestrator.detect_drift.return_value = {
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
    assert "Drift check incomplete" not in result.output


def _remediate_orchestrator(detect_result: dict[str, dict[str, object]]) -> Mock:
    mock = Mock(spec=Orchestrator)
    mock.config_manager = Mock()
    mock.config_manager.load_environment.return_value.drift_remediation = None
    mock.event_manager = Mock()
    mock.drift_detector = Mock()
    mock.drift_detector.detect.return_value = detect_result
    mock.apply.return_value = {}
    return mock


def test_remediate_failed_check_does_not_apply_and_exits_nonzero(
    cli_runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """remediate lists the unchecked provider, applies nothing and exits 1 (#2011)."""
    monkeypatch.chdir(tmp_path)
    mock = _remediate_orchestrator(
        {
            "proxmox": {"has_changes": True, "to_add": 1, "to_change": 0, "to_destroy": 0},
            "opnsense": dict(_FAILED_CHECK),
        }
    )

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock):
        result = cli_runner.invoke(
            main, ["infra", "drift", "remediate", "--env", "test", "--auto-approve"]
        )

    assert result.exit_code == 1
    assert "opnsense" in result.output
    assert "not remediating" in result.output
    mock.apply.assert_not_called()


def test_remediate_failed_check_without_drift_exits_nonzero(
    cli_runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """remediate does not print the no-drift success line when a check failed (#2011)."""
    monkeypatch.chdir(tmp_path)
    mock = _remediate_orchestrator({"opnsense": dict(_FAILED_CHECK)})

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock):
        result = cli_runner.invoke(main, ["infra", "drift", "remediate", "--env", "test"])

    assert result.exit_code == 1
    assert "No drift detected" not in result.output
    mock.apply.assert_not_called()


def test_remediate_applies_only_drifted_providers(
    cli_runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no failed check, remediate applies just the drifted providers (#2011)."""
    monkeypatch.chdir(tmp_path)
    mock = _remediate_orchestrator(
        {
            "proxmox": {"has_changes": True, "to_add": 1, "to_change": 0, "to_destroy": 0},
            "kea": {"has_changes": False},
        }
    )

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock):
        result = cli_runner.invoke(
            main, ["infra", "drift", "remediate", "--env", "test", "--auto-approve"]
        )

    assert result.exit_code == 0
    mock.apply.assert_called_once_with(
        env_name="test",
        auto_approve=True,
        provider_filter=["proxmox"],
        add_only=True,
        skip_firmware_update=True,
    )
