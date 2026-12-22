"""Unit tests for the 'apply' CLI command."""

from typing import Any
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.exceptions import ProviderFilterError
from infrafoundry.core.orchestrator import Orchestrator


@pytest.fixture(autouse=True)
def _pin_max_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the resolved --max-workers default independent of the host."""
    monkeypatch.delenv("INFRAFOUNDRY_MAX_WORKERS", raising=False)
    monkeypatch.setattr("infrafoundry.core.deployment_executor.os.cpu_count", lambda: 4)


@pytest.fixture
def cli_runner() -> CliRunner:
    """Fixture for invoking CLI commands."""
    return CliRunner()


@pytest.fixture
def mock_orchestrator() -> Mock:
    """Mock orchestrator for testing."""
    mock = Mock(spec=Orchestrator)
    return mock


def _asking(answers: list[bool]) -> Any:
    """An ``Orchestrator.apply`` stand-in that asks the ``approve`` callback, like the real one."""

    def apply(*_args: Any, approve: Any = None, **_kwargs: Any) -> dict[str, Any]:
        answers.append(bool(approve()))
        return {}

    return apply


def test_apply_with_confirmation(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test apply command with user confirmation: the plan runs, then the question is asked."""
    answers: list[bool] = []
    mock_orchestrator.apply.side_effect = _asking(answers)
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        # User confirms
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test"], input="y\n")

        assert result.exit_code == 0
        assert "About to apply infrastructure for environment: test" in result.output
        assert "Do you want to continue?" in result.output
        assert "Apply complete!" in result.output
        assert answers == [True]
        mock_orchestrator.apply.assert_called_once()
        kwargs = dict(mock_orchestrator.apply.call_args.kwargs)
        assert callable(kwargs.pop("approve"))  # the question is asked after the plan
        assert mock_orchestrator.apply.call_args.args == ("test",)
        assert kwargs == {
            "auto_approve": False,  # the orchestrator applies what the question approved
            "resource_filter": None,
            "parallel": False,
            "max_workers": 4,
            "package_filter": None,
            "lock_timeout": 0,
            "lock_ttl": 600,
            "add_only": False,
            "provider_filter": None,
        }


def _unfinished_results() -> dict[str, Any]:
    return {
        "aiqum": {
            "aiqum_rest": {
                "deferred_resources": ["cluster1-aiqum"],
                "deferred_retry": {"error": "AIQUM answered HTTP 503"},
            }
        }
    }


def test_apply_repeats_the_unfinished_deferred_resources_after_apply_complete(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """The warning is the last thing printed, names the resource and the retry command (#2099)."""
    mock_orchestrator.apply.return_value = _unfinished_results()
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test", "--auto-approve"])

    assert result.exit_code == 0
    text = " ".join(result.output.split())
    assert text.index("Apply complete!") < text.index("cluster1-aiqum")
    assert "aiqum: not applied: cluster1-aiqum" in text
    assert "foundry infra apply --env test -P aiqum" in text


def test_apply_prints_no_closing_warning_when_nothing_is_unfinished(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    mock_orchestrator.apply.return_value = {
        "aiqum": {"aiqum_rest": {"deferred_resources": ["x"], "deferred_retry": {"success": True}}}
    }
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test", "--auto-approve"])

    assert result.exit_code == 0 and "Apply complete!" in result.output
    assert "not applied" not in result.output


def test_apply_prints_no_closing_warning_when_declined(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    def apply(*_args: Any, approve: Any = None, **_kwargs: Any) -> dict[str, Any]:
        approve()
        return _unfinished_results()

    mock_orchestrator.apply.side_effect = apply
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test"], input="n\n")

    assert "Apply cancelled." in result.output and "not applied" not in result.output


def test_apply_user_cancels(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test apply command when user cancels confirmation: nothing is applied."""
    answers: list[bool] = []
    mock_orchestrator.apply.side_effect = _asking(answers)
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        # User cancels
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test"], input="n\n")

        assert result.exit_code == 0
        assert "Apply cancelled." in result.output
        assert "Apply complete!" not in result.output
        assert answers == [False]  # the orchestrator got a refusal, so it applies nothing


def test_apply_ctrl_c_at_the_question_aborts(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """Ctrl-C or end of input at the question aborts: no completion message."""
    mock_orchestrator.apply.side_effect = _asking([])
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test"], input="")

        assert result.exit_code != 0
        assert "Apply complete!" not in result.output


def test_apply_with_auto_approve_asks_nothing(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """--auto-approve passes no callback and prints no heading."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test", "--auto-approve"])

        assert result.exit_code == 0
        assert "About to apply" not in result.output
        assert "approve" not in mock_orchestrator.apply.call_args.kwargs


def test_apply_with_auto_approve(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test apply command with auto-approve flag."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test", "--auto-approve"])

        assert result.exit_code == 0
        assert "Apply complete!" in result.output
        mock_orchestrator.apply.assert_called_once_with(
            "test",
            auto_approve=True,
            resource_filter=None,
            parallel=False,
            max_workers=4,
            package_filter=None,
            lock_timeout=0,
            lock_ttl=600,
            add_only=False,
            provider_filter=None,
        )


def test_apply_with_resource_filter(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test apply command with resource filter."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            ["infra", "apply", "--env", "test", "--auto-approve", "-r", "vm-01", "-r", "vm-02"],
        )

        assert result.exit_code == 0
        mock_orchestrator.apply.assert_called_once_with(
            "test",
            auto_approve=True,
            resource_filter=["vm-01", "vm-02"],
            parallel=False,
            max_workers=4,
            package_filter=None,
            lock_timeout=0,
            lock_ttl=600,
            add_only=False,
            provider_filter=None,
        )


def test_apply_with_parallel(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test apply command with parallel execution."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "apply",
                "--env",
                "test",
                "--auto-approve",
                "--parallel",
                "--max-workers",
                "8",
            ],
        )

        assert result.exit_code == 0
        mock_orchestrator.apply.assert_called_once_with(
            "test",
            auto_approve=True,
            resource_filter=None,
            parallel=True,
            max_workers=8,
            package_filter=None,
            lock_timeout=0,
            lock_ttl=600,
            add_only=False,
            provider_filter=None,
        )


def test_apply_orchestrator_failure(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """Test apply command when orchestrator.apply raises an error."""
    mock_orchestrator.apply.side_effect = Exception("Apply failed")

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["infra", "apply", "--env", "test", "--auto-approve"])

        assert result.exit_code == 1
        assert "Apply failed" in result.output


def test_apply_with_single_provider_filter(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """A single --provider value is passed through as a one-element list."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            ["infra", "apply", "--env", "test", "--auto-approve", "--provider", "opnsense"],
        )

        assert result.exit_code == 0
        mock_orchestrator.apply.assert_called_once_with(
            "test",
            auto_approve=True,
            resource_filter=None,
            parallel=False,
            max_workers=4,
            package_filter=None,
            lock_timeout=0,
            lock_ttl=600,
            add_only=False,
            provider_filter=["opnsense"],
        )


def test_apply_with_short_provider_flag(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """The -P short option is equivalent to --provider."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            ["infra", "apply", "--env", "test", "--auto-approve", "-P", "opnsense"],
        )

        assert result.exit_code == 0
        mock_orchestrator.apply.assert_called_once_with(
            "test",
            auto_approve=True,
            resource_filter=None,
            parallel=False,
            max_workers=4,
            package_filter=None,
            lock_timeout=0,
            lock_ttl=600,
            add_only=False,
            provider_filter=["opnsense"],
        )


def test_apply_with_multiple_provider_filter(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """Multiple --provider flags accumulate into a list."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "apply",
                "--env",
                "test",
                "--auto-approve",
                "--provider",
                "opnsense",
                "-P",
                "proxmox",
            ],
        )

        assert result.exit_code == 0
        mock_orchestrator.apply.assert_called_once_with(
            "test",
            auto_approve=True,
            resource_filter=None,
            parallel=False,
            max_workers=4,
            package_filter=None,
            lock_timeout=0,
            lock_ttl=600,
            add_only=False,
            provider_filter=["opnsense", "proxmox"],
        )


def test_apply_provider_and_package_mutually_exclusive(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """--provider with --package raises UsageError; orchestrator is not called."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "apply",
                "--env",
                "test",
                "--auto-approve",
                "-P",
                "opnsense",
                "-p",
                "core",
            ],
        )

        assert result.exit_code != 0
        assert "mutually exclusive" in result.output
        mock_orchestrator.apply.assert_not_called()


def test_apply_provider_and_resource_mutually_exclusive(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """--provider with --resource raises UsageError; orchestrator is not called."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "apply",
                "--env",
                "test",
                "--auto-approve",
                "-P",
                "opnsense",
                "-r",
                "vm-01",
            ],
        )

        assert result.exit_code != 0
        assert "mutually exclusive" in result.output
        mock_orchestrator.apply.assert_not_called()


def test_apply_three_way_mutex(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """All three of --provider, --package, --resource together fail."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            [
                "infra",
                "apply",
                "--env",
                "test",
                "--auto-approve",
                "-P",
                "opnsense",
                "-p",
                "core",
                "-r",
                "vm-01",
            ],
        )

        assert result.exit_code != 0
        assert "mutually exclusive" in result.output
        mock_orchestrator.apply.assert_not_called()


def test_apply_unknown_provider_filter_surfaces_error(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """Unknown provider names surface as ProviderFilterError via the orchestrator."""
    mock_orchestrator.apply.side_effect = ProviderFilterError(
        requested=["nope"], available=["opnsense", "proxmox"]
    )

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main,
            ["infra", "apply", "--env", "test", "--auto-approve", "--provider", "nope"],
        )

        assert result.exit_code != 0
        assert "nope" in result.output
        assert "opnsense" in result.output
        assert "proxmox" in result.output
        assert "Unknown provider(s): nope. Available: opnsense, proxmox" in result.output
        assert "IF-GENERAL-001" not in result.output
        assert "Traceback" not in result.output


def _invoke_apply(cli_runner: CliRunner, mock_orchestrator: Mock, *args: str) -> Any:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        return cli_runner.invoke(main, ["infra", "apply", "--env", "test", "--auto-approve", *args])


def test_apply_max_workers_default_is_cpu_count(
    cli_runner: CliRunner, mock_orchestrator: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without flag or env var, --max-workers resolves to the CPU count."""
    monkeypatch.setattr("infrafoundry.core.deployment_executor.os.cpu_count", lambda: 9)
    result = _invoke_apply(cli_runner, mock_orchestrator)
    assert result.exit_code == 0
    assert mock_orchestrator.apply.call_args.kwargs["max_workers"] == 9


def test_apply_max_workers_env_var(
    cli_runner: CliRunner, mock_orchestrator: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INFRAFOUNDRY_MAX_WORKERS overrides the CPU count."""
    monkeypatch.setenv("INFRAFOUNDRY_MAX_WORKERS", "7")
    result = _invoke_apply(cli_runner, mock_orchestrator)
    assert result.exit_code == 0
    assert mock_orchestrator.apply.call_args.kwargs["max_workers"] == 7


def test_apply_max_workers_flag_beats_env_var(
    cli_runner: CliRunner, mock_orchestrator: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flag overrides INFRAFOUNDRY_MAX_WORKERS."""
    monkeypatch.setenv("INFRAFOUNDRY_MAX_WORKERS", "7")
    result = _invoke_apply(cli_runner, mock_orchestrator, "--max-workers", "3")
    assert result.exit_code == 0
    assert mock_orchestrator.apply.call_args.kwargs["max_workers"] == 3


@pytest.mark.parametrize("value", ["0", "-1"])
def test_apply_max_workers_rejects_below_one(
    cli_runner: CliRunner, mock_orchestrator: Mock, value: str
) -> None:
    """--max-workers must be at least 1."""
    result = _invoke_apply(cli_runner, mock_orchestrator, "--max-workers", value)
    assert result.exit_code == 2
    mock_orchestrator.apply.assert_not_called()


def test_apply_help_shows_max_workers_envvar(cli_runner: CliRunner) -> None:
    """--help documents the environment variable."""
    result = cli_runner.invoke(main, ["infra", "apply", "--help"])
    assert result.exit_code == 0
    assert "INFRAFOUNDRY_MAX_WORKERS" in result.output


def test_apply_strict_is_passed_through(cli_runner: CliRunner, mock_orchestrator: Mock) -> None:
    """--strict reaches the orchestrator (#1753)."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main, ["infra", "apply", "--env", "test", "--auto-approve", "--strict"]
        )

    assert result.exit_code == 0
    assert mock_orchestrator.apply.call_args.kwargs["strict"] is True


def test_apply_enforce_policies_flag_reaches_the_orchestrator(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    """``--enforce-policies`` is passed on (#2041)."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(
            main, ["infra", "apply", "--env", "test", "--auto-approve", "--enforce-policies"]
        )

    assert result.exit_code == 0
    assert mock_orchestrator.apply.call_args.kwargs["enforce_policies"] is True


def test_apply_without_enforce_policies_flag_passes_nothing(
    cli_runner: CliRunner, mock_orchestrator: Mock
) -> None:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        cli_runner.invoke(main, ["infra", "apply", "--env", "test", "--auto-approve"])

    assert "enforce_policies" not in mock_orchestrator.apply.call_args.kwargs
