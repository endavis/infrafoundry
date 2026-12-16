"""``infra plan|apply|destroy|doctor`` set the host-key scope from their filters (#1984)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.config.host_key_scope import HostKeyScope, active_host_key_scope

pytestmark = pytest.mark.unit

PROXMOX_SCOPE = HostKeyScope(providers=frozenset({"proxmox"}))


def _orchestrator(method: str, seen: list[HostKeyScope | None]) -> MagicMock:
    mock = MagicMock()

    def capture(*_args: object, **_kwargs: object) -> object:
        seen.append(active_host_key_scope())
        return {"proxmox": {"errors": 0, "warnings": 0}} if method == "validate" else None

    getattr(mock, method).side_effect = capture
    return mock


def _run(args: list[str], mock: MagicMock) -> None:
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock):
        result = CliRunner().invoke(main, args, input="y\n")
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(
    ("command", "method"),
    [("plan", "plan"), ("apply", "apply"), ("destroy", "destroy"), ("doctor", "validate")],
)
def test_the_provider_filter_sets_the_scope_while_the_command_runs(
    command: str, method: str
) -> None:
    seen: list[HostKeyScope | None] = []
    _run(["infra", command, "--env", "test", "-P", "proxmox"], _orchestrator(method, seen))
    assert seen == [PROXMOX_SCOPE]
    assert active_host_key_scope() is None


@pytest.mark.parametrize(
    ("command", "method"),
    [("plan", "plan"), ("apply", "apply"), ("destroy", "destroy"), ("doctor", "validate")],
)
def test_an_unfiltered_command_runs_without_a_scope(command: str, method: str) -> None:
    seen: list[HostKeyScope | None] = []
    _run(["infra", command, "--env", "test"], _orchestrator(method, seen))
    assert seen == [None]
