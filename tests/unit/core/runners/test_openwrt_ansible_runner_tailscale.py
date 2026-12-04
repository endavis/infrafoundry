"""OpenWrtAnsibleRunner and the glinet.tailscale resource (#1742, ADR-0044)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.openwrt_ansible_runner import OpenWrtAnsibleRunner
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.openwrt.glinet.tailscale import (
    TAILSCALE_TYPE,
    PlanEntry,
    TailscaleError,
)
from infrafoundry.providers.openwrt.settings import OpenWrtSettings
from tests.unit.providers.openwrt.conftest import doc, lan, res, task

pytestmark = pytest.mark.unit

SETTINGS = OpenWrtSettings(address="192.0.2.2")
LINE = "glinet.tailscale 'ts': 1.102.3 → 1.106.3 (sha256 abc)"


def _ts(name: str = "ts") -> ResourceConfig:
    return res(TAILSCALE_TYPE, name, version="1.106.3")


def _provider(tmp_path: Path) -> OpenWrtProvider:
    provider = OpenWrtProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


class Ansible:
    def __init__(self, *outputs: str) -> None:
        self.outputs = list(outputs)
        self.calls = 0

    def __call__(self, argv: list[str], cwd: Path, env: dict[str, str]) -> Any:
        import subprocess

        self.calls += 1
        return subprocess.CompletedProcess(argv, 0, self.outputs.pop(0) if self.outputs else "", "")


class Installer:
    """Stands in for TailscaleInstaller."""

    def __init__(self, changes: int = 1, error: str | None = None) -> None:
        self.changes = changes
        self.error = error
        self.planned: list[str] = []
        self.installed: list[str] = []

    def plan(self, resource: ResourceConfig) -> PlanEntry:
        self.planned.append(resource.name)
        if self.error:
            raise TailscaleError(self.error)
        line = LINE if self.changes else "glinet.tailscale 'ts': up to date (1.106.3)"
        return PlanEntry(line, self.changes)

    def install(self, resource: ResourceConfig, *, over_tailnet: bool = False) -> bool:
        self.installed.append(resource.name)
        if self.error:
            raise TailscaleError(self.error)
        return True


def _go(
    action: str,
    provider: OpenWrtProvider,
    resources: list[ResourceConfig],
    *,
    ansible: Ansible,
    installer: Installer,
    **kwargs: Any,
) -> tuple[Any, str]:
    out = io.StringIO()
    runner = OpenWrtAnsibleRunner(Console(file=out, width=200, no_color=True))
    with (
        patch("infrafoundry.core.runners.openwrt_ansible_runner._run", ansible),
        patch(
            "infrafoundry.core.runners.openwrt_ansible_runner.shutil.which",
            return_value="/usr/bin/ansible-playbook",
        ),
        patch("infrafoundry.providers.openwrt.load_settings", return_value=SETTINGS),
        patch.object(OpenWrtAnsibleRunner, "_load_resources", return_value=resources),
        patch.object(OpenWrtProvider, "_tailscale_installer", return_value=installer),
    ):
        result = getattr(runner, action)(provider, **kwargs)
    return result, out.getvalue()


def test_tailscale_only_plan_counts_the_change_and_runs_no_ansible(tmp_path: Path) -> None:
    ansible, installer = Ansible(), Installer()
    result, output = _go("plan", _provider(tmp_path), [_ts()], ansible=ansible, installer=installer)
    assert result["success"] and result["has_changes"]
    assert ansible.calls == 0 and LINE in output
    assert '"update": 1' in result["output"]
    assert LINE in result["changes_summary"]


def test_up_to_date_is_not_a_change(tmp_path: Path) -> None:
    result, output = _go(
        "plan", _provider(tmp_path), [_ts()], ansible=Ansible(), installer=Installer(0)
    )
    assert result["success"] and not result["has_changes"]
    assert result["changes_summary"] == "No changes" and "up to date" in output


def test_drift_runs_see_the_change(tmp_path: Path) -> None:
    runner = OpenWrtAnsibleRunner(Console(file=io.StringIO()))
    result, _ = _go(
        "plan",
        _provider(tmp_path),
        [_ts()],
        ansible=Ansible(),
        installer=Installer(),
        add_only=True,
    )
    drift = runner.parse_plan_for_drift(result)
    assert drift["has_changes"] and drift["to_change"] == 1


def test_hook_error_fails_the_plan(tmp_path: Path) -> None:
    result, _ = _go(
        "plan",
        _provider(tmp_path),
        [_ts()],
        ansible=Ansible(),
        installer=Installer(error="no release v9.9.9"),
    )
    assert not result["success"] and "no release v9.9.9" in result["error"]


def test_untargeted_resource_skips_the_hook(tmp_path: Path) -> None:
    installer = Installer()
    result, _ = _go(
        "plan",
        _provider(tmp_path),
        [lan(), _ts()],
        ansible=Ansible(doc(task("x"))),
        installer=installer,
        target_resources=["lan"],
    )
    assert installer.planned == []
    assert result["success"]


def test_uci_changes_and_tailscale_change_add_up(tmp_path: Path) -> None:
    installer = Installer()
    _result, output = _go(
        "plan", _provider(tmp_path), [lan(), _ts()], ansible=Ansible(doc()), installer=installer
    )
    assert installer.planned == ["ts"] and LINE in output


def test_apply_installs_and_records_create_or_update(tmp_path: Path) -> None:
    installer = Installer()
    result, _ = _go("apply", _provider(tmp_path), [_ts()], ansible=Ansible(), installer=installer)
    assert result["success"] and installer.installed == ["ts"]
    [outcome] = result["resource_outcomes"]
    assert (outcome.address, outcome.action) == ("openwrt_glinet_tailscale.ts", "create")
    assert result["resources_created"] == 1

    managed = {TAILSCALE_TYPE: [_ts()]}
    result, _ = _go(
        "apply",
        _provider(tmp_path),
        [_ts()],
        ansible=Ansible(),
        installer=Installer(),
        managed_resources=managed,
    )
    assert result["resource_outcomes"][0].action == "update"
    assert result["resources_updated"] == 1


def test_apply_error_fails_with_the_message(tmp_path: Path) -> None:
    result, _ = _go(
        "apply",
        _provider(tmp_path),
        [_ts()],
        ansible=Ansible(),
        installer=Installer(error="restored the previous binary"),
    )
    assert not result["success"] and "restored the previous binary" in result["error"]


def test_apply_calls_the_hook_only_after_a_good_ansible_pass(tmp_path: Path) -> None:
    installer = Installer()
    bad = doc(task("openwrt_network.interface lan", failed=True, msg="boom"))
    result, _ = _go(
        "apply", _provider(tmp_path), [lan(), _ts()], ansible=Ansible(bad), installer=installer
    )
    assert not result["success"] and installer.installed == []


def test_removed_resource_is_released_on_a_full_apply_only(tmp_path: Path) -> None:
    managed = {TAILSCALE_TYPE: [_ts("old")]}
    result, _ = _go(
        "apply",
        _provider(tmp_path),
        [lan()],
        ansible=Ansible(doc(), doc()),
        installer=Installer(),
        managed_resources=managed,
    )
    assert {"resource_type": TAILSCALE_TYPE, "name": "old"} in result["released_resources"]
    result, _ = _go(
        "apply",
        _provider(tmp_path),
        [lan()],
        ansible=Ansible(doc(), doc()),
        installer=Installer(),
        managed_resources=managed,
        add_only=True,
    )
    assert TAILSCALE_TYPE not in [r["resource_type"] for r in result.get("released_resources", [])]


def test_destroy_records_delete_and_runs_no_ansible(tmp_path: Path) -> None:
    ansible = Ansible()
    result, _ = _go("destroy", _provider(tmp_path), [_ts()], ansible=ansible, installer=Installer())
    assert result["success"] and ansible.calls == 0
    [outcome] = result["resource_outcomes"]
    assert isinstance(outcome, ResourceOutcome)
    assert (outcome.address, outcome.action) == ("openwrt_glinet_tailscale.ts", "delete")


def test_provider_hook_helpers(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    fake = MagicMock()
    fake.plan.return_value = PlanEntry(LINE, 1)
    with patch.object(OpenWrtProvider, "_tailscale_installer", return_value=fake):
        assert provider.tailscale_plan("test", [lan(), _ts()]) == ([LINE], 1)
        assert provider.tailscale_plan("test", [lan()]) == ([], 0)
        assert provider.tailscale_apply("test", [lan()], set()) == []
    fake.install.assert_not_called()


# ----- ssh (#1746) -----


def _ssh_off(**extra: object) -> ResourceConfig:
    return res(TAILSCALE_TYPE, "ts", ssh=False, **extra)


def _go_at(action: str, address: str, tmp_path: Path, resources: list[ResourceConfig], **kw: Any):  # type: ignore[no-untyped-def]
    with patch(f"{__name__}.SETTINGS", OpenWrtSettings(address=address)):
        return _go(action, _provider(tmp_path), resources, **kw)


def test_ssh_off_over_the_tailnet_is_refused_in_plan_before_ansible(tmp_path: Path) -> None:
    ansible, installer = Ansible(), Installer()
    result, _ = _go_at(
        "plan", "100.64.0.1", tmp_path, [_ssh_off()], ansible=ansible, installer=installer
    )
    assert not result["success"] and "refused" in result["error"]
    assert "confirm_management_change" in result["error"]
    assert ansible.calls == 0 and installer.planned == []


def test_ssh_off_over_the_tailnet_is_refused_in_apply_before_ansible(tmp_path: Path) -> None:
    ansible, installer = Ansible(), Installer()
    result, _ = _go_at(
        "apply", "100.64.0.1", tmp_path, [_ssh_off()], ansible=ansible, installer=installer
    )
    assert not result["success"] and "refused" in result["error"]
    assert ansible.calls == 0 and installer.installed == []


def test_confirm_flag_lets_ssh_off_proceed(tmp_path: Path) -> None:
    resource = _ssh_off(confirm_management_change=True)
    result, _ = _go_at(
        "apply", "100.64.0.1", tmp_path, [resource], ansible=Ansible(), installer=Installer()
    )
    assert result["success"]


def test_ssh_off_over_the_lan_is_not_refused(tmp_path: Path) -> None:
    installer = Installer()
    result, _ = _go_at(
        "plan", "192.0.2.2", tmp_path, [_ssh_off()], ansible=Ansible(), installer=installer
    )
    assert result["success"] and installer.planned == ["ts"]


def test_plan_shows_the_extra_lines(tmp_path: Path) -> None:
    class Extra(Installer):
        def plan(self, resource: ResourceConfig) -> PlanEntry:
            return PlanEntry(LINE, 1, ("glinet.tailscale 'ts': ssh off → on",))

    result, output = _go_at(
        "plan", "192.0.2.2", tmp_path, [_ts()], ansible=Ansible(), installer=Extra()
    )
    assert "ssh off → on" in output and "ssh off → on" in result["changes_summary"]


def test_provider_apply_refuses_when_called_directly(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    with (
        patch(
            "infrafoundry.providers.openwrt.load_settings",
            return_value=OpenWrtSettings(address="router.example.ts.net"),
        ),
        patch.object(OpenWrtProvider, "_tailscale_installer", return_value=MagicMock()) as inst,
        pytest.raises(TailscaleError, match="confirm_management_change"),
    ):
        provider.tailscale_apply("test", [_ssh_off()], set())
    inst.assert_not_called()
