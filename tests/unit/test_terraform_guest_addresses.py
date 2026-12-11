"""Guest-address change reporting for Proxmox VMs (#1900)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.runners.terraform_guest_addresses import (
    declared_vm_ip_tags,
    guest_address_changes,
    guest_address_warning,
    state_vm_ip_tags,
)
from infrafoundry.core.runners.terraform_runner import TerraformRunner

VM = "proxmox_virtual_environment_vm"

TF = f"""
resource "{VM}" "web" {{
  name = "web"
  tags = ["198.51.100.10", "web"]
  clone {{
    tags = ["192.0.2.99"]
  }}
}}

resource "{VM}" "plain" {{
  tags = ["web"]
}}

resource "proxmox_virtual_environment_container" "ct" {{
  tags = ["192.0.2.50"]
}}
"""


def _write(tmp_path: Path, content: str = TF) -> Path:
    (tmp_path / "vms.tf").write_text(content)
    return tmp_path


def _show(*vms: tuple[str, list[str]], child: bool = False) -> dict[str, Any]:
    resources = [
        {"address": a, "mode": "managed", "type": VM, "values": {"tags": t}} for a, t in vms
    ]
    resources.append(
        {"address": "x.y", "mode": "managed", "type": "x", "values": {"tags": ["192.0.2.1"]}}
    )
    root: dict[str, Any] = {"resources": [] if child else resources}
    if child:
        root["child_modules"] = [{"resources": resources}]
    return {"values": {"root_module": root}}


def test_declared_parses_top_level_ipv4_tags_of_vms_only(tmp_path: Path) -> None:
    assert declared_vm_ip_tags(_write(tmp_path)) == {f"{VM}.web": ["198.51.100.10"]}


def test_state_walks_child_modules_and_ignores_other_types() -> None:
    show = _show((f"module.m.{VM}.web", ["web", "192.0.2.10"]), child=True)
    assert state_vm_ip_tags(show) == {f"module.m.{VM}.web": ["192.0.2.10"]}


def test_changes_report_old_and_new() -> None:
    changes = guest_address_changes({f"{VM}.web": ["198.51.100.10"]}, {f"{VM}.web": ["192.0.2.10"]})
    assert changes == [(f"{VM}.web", ["192.0.2.10"], ["198.51.100.10"])]


def test_changes_ignore_vms_not_in_state_and_unchanged() -> None:
    declared = {
        f"{VM}.new": ["192.0.2.1"],
        f"{VM}.same": ["192.0.2.2"],
        f"{VM}.tagged": ["192.0.2.3"],
    }
    state = {f"{VM}.same": ["192.0.2.2"], f"{VM}.tagged": []}
    assert guest_address_changes(declared, state) == []


def test_warning_names_both_addresses_and_guide() -> None:
    text = guest_address_warning("proxmox", [(f"{VM}.web", ["192.0.2.10"], ["198.51.100.10"])])
    assert "198.51.100.10" in text
    assert "192.0.2.10" in text
    assert "docs/guides/renumbering.md" in text
    assert "redeployed (destroyed and recreated)" in text
    assert "network_data_file_id" in text
    assert "not automated yet" not in text


@pytest.fixture
def console() -> MagicMock:
    return MagicMock()


@pytest.fixture
def runner(console: MagicMock) -> TerraformRunner:
    r = TerraformRunner()
    r.console = console
    return r


def _provider() -> MagicMock:
    provider = MagicMock()
    provider.name = "proxmox"
    return provider


def _completed(show: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 0, stdout=json.dumps(show), stderr="")


def test_runner_prints_warning_on_changed_tag(
    tmp_path: Path, runner: TerraformRunner, console: MagicMock
) -> None:
    _write(tmp_path)
    show = _show((f"{VM}.web", ["192.0.2.10"]))
    with patch("subprocess.run", return_value=_completed(show)):
        runner._report_guest_address_changes(_provider(), tmp_path, None)
    printed = console.print.call_args.args[0]
    assert "198.51.100.10" in printed
    assert "192.0.2.10" in printed


def test_runner_silent_when_unchanged(
    tmp_path: Path, runner: TerraformRunner, console: MagicMock
) -> None:
    _write(tmp_path)
    with patch("subprocess.run", return_value=_completed(_show((f"{VM}.web", ["198.51.100.10"])))):
        runner._report_guest_address_changes(_provider(), tmp_path, None)
    console.print.assert_not_called()


def test_runner_skips_terraform_show_without_declared_ip_tags(
    tmp_path: Path, runner: TerraformRunner
) -> None:
    _write(tmp_path, f'resource "{VM}" "a" {{\n  tags = ["web"]\n}}\n')
    with patch("subprocess.run") as run:
        runner._report_guest_address_changes(_provider(), tmp_path, None)
    run.assert_not_called()


def test_runner_never_fails_when_show_fails(
    tmp_path: Path, runner: TerraformRunner, console: MagicMock
) -> None:
    _write(tmp_path)
    with patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "terraform")):
        runner._report_guest_address_changes(_provider(), tmp_path, None)
    console.print.assert_not_called()
