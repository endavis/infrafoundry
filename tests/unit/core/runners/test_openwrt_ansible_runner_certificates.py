"""OpenWrtAnsibleRunner prints the certificate warnings of ``plan`` (#1687)."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.openwrt_ansible_runner import OpenWrtAnsibleRunner
from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.openwrt.settings import OpenWrtSettings
from tests.unit.providers.openwrt.conftest import doc, lan, task

pytestmark = pytest.mark.unit

SETTINGS = OpenWrtSettings(address="192.0.2.2")
WARNING = [("certificate 'router-a': the router serves a different certificate", True)]


def _provider(tmp_path: Path) -> OpenWrtProvider:
    provider = OpenWrtProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def _ansible(argv: list[str], cwd: Path, env: dict[str, str]) -> Any:
    return subprocess.CompletedProcess(argv, 0, doc(task("noop")), "")


def _plan(
    provider: OpenWrtProvider, resources: list[ResourceConfig], lines: Any, **kwargs: Any
) -> tuple[Any, str, Any]:
    out = io.StringIO()
    runner = OpenWrtAnsibleRunner(Console(file=out, width=200, no_color=True))
    with (
        patch("infrafoundry.core.runners.openwrt_ansible_runner._run", _ansible),
        patch(
            "infrafoundry.core.runners.openwrt_ansible_runner.shutil.which",
            return_value="/usr/bin/ansible-playbook",
        ),
        patch("infrafoundry.providers.openwrt.load_settings", return_value=SETTINGS),
        patch.object(OpenWrtAnsibleRunner, "_load_resources", return_value=resources),
        patch.object(
            OpenWrtProvider, "certificate_plan_lines", autospec=True, side_effect=lines
        ) as mocked,
    ):
        result = runner.plan(provider, **kwargs)
    return result, out.getvalue(), mocked


def test_the_warning_is_printed_with_the_device_label_and_the_plan_succeeds(
    tmp_path: Path,
) -> None:
    result, output, mocked = _plan(
        _provider(tmp_path), [lan()], lambda *a, **k: WARNING, env_name="test"
    )
    assert result["success"] and not result["has_changes"]
    assert "the router serves a different certificate" in output
    assert mocked.call_args.args[1] == "test"


def test_nothing_is_printed_when_every_certificate_matches(tmp_path: Path) -> None:
    result, output, mocked = _plan(_provider(tmp_path), [lan()], lambda *a, **k: [])
    assert result["success"]
    mocked.assert_called_once()
    assert "certificate" not in output


@pytest.mark.parametrize("kwargs", [{"add_only": True}, {"target_resources": ["lan"]}])
def test_drift_and_targeted_runs_never_contact_the_router(
    tmp_path: Path, kwargs: dict[str, Any]
) -> None:
    _, _, mocked = _plan(_provider(tmp_path), [lan()], lambda *a, **k: WARNING, **kwargs)
    mocked.assert_not_called()


def test_a_raising_hook_does_not_fail_the_plan(tmp_path: Path) -> None:
    def boom(*_a: Any, **_k: Any) -> list[tuple[str, bool]]:
        raise RuntimeError("secret-looking detail")

    result, output, _ = _plan(_provider(tmp_path), [lan()], boom)
    assert result["success"]
    assert "secret-looking detail" not in output


def test_a_provider_without_the_hook_is_fine(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    out = io.StringIO()
    runner = OpenWrtAnsibleRunner(Console(file=out, width=200, no_color=True))
    with patch.object(OpenWrtProvider, "certificate_plan_lines", None):
        runner._print_certificates(provider, {})
    assert out.getvalue() == ""
