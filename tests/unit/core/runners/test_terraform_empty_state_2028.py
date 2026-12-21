"""Terraform plan and apply refuse an empty state that the database says is populated (#2028)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.cli.errors import get_error_code
from infrafoundry.core.exceptions import EmptyTerraformStateError, StateError
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.runners import terraform_empty_state
from infrafoundry.core.runners.terraform_runner import TerraformRunner

TYPE_MAP = {
    "vm": ["proxmox_virtual_environment_vm", "terraform_data"],
    "container": ["proxmox_virtual_environment_container"],
    "trigger": ["terraform_data"],
}
VM_TF = 'resource "proxmox_virtual_environment_vm" "web_01" {\n  name = "web-01"\n}\n'
NO_STATE = "Error: No state file was found!\n\nState management commands require a state file."


def _row(name: str, resource_type: str = "vm", provider: str = "proxmox") -> ResourceConfig:
    return ResourceConfig(name=name, type=resource_type, provider=provider, config={})


def _managed(*rows: ResourceConfig) -> dict[str, list[ResourceConfig]]:
    managed: dict[str, list[ResourceConfig]] = {}
    for row in rows:
        managed.setdefault(row.type, []).append(row)
    return managed


@pytest.fixture
def runner() -> TerraformRunner:
    instance = TerraformRunner()
    instance.console = MagicMock()
    return instance


@pytest.fixture
def provider(tmp_path: Path) -> MagicMock:
    """A provider whose terraform dir is ``generated/<env>/terraform/<provider>``."""
    mock = MagicMock(spec=ProviderBase)
    mock.name = "proxmox"
    mock.terraform_dir = tmp_path / "generated" / "prod" / "terraform" / "proxmox"
    mock.terraform_dir.mkdir(parents=True)
    mock.get_terraform_resource_types.return_value = TYPE_MAP
    (mock.terraform_dir / "main.tf").write_text(VM_TF)
    (mock.terraform_dir / "backend.tf").write_text("terraform {}\n")
    return mock


class Terraform:
    """Fake terraform binary: records every command, answers ``state list`` as told."""

    def __init__(self, state_stdout: str = "", state_stderr: str = "", state_code: int = 0) -> None:
        self.state_stdout = state_stdout
        self.state_stderr = state_stderr
        self.state_code = state_code
        self.commands: list[list[str]] = []

    def run(self, cmd: list[str], **kwargs: Any) -> Any:
        self.commands.append(cmd)
        if cmd[1:3] == ["state", "list"]:
            if self.state_code:
                raise subprocess.CalledProcessError(
                    self.state_code, cmd, output=self.state_stdout, stderr=self.state_stderr
                )
            return SimpleNamespace(returncode=0, stdout=self.state_stdout, stderr="")
        return SimpleNamespace(returncode=0, stdout="Plan: 0 to add", stderr="")

    def popen(self, cmd: list[str], **kwargs: Any) -> Any:
        self.commands.append(cmd)
        process = MagicMock()
        process.stdout = iter([])
        process.stderr = iter([])
        process.returncode = 0
        return process

    def ran(self, subcommand: str) -> bool:
        return any(len(c) > 1 and c[1] == subcommand for c in self.commands)

    def state_list_calls(self) -> int:
        return sum(1 for c in self.commands if c[1:3] == ["state", "list"])


def _invoke(
    runner: TerraformRunner,
    provider: MagicMock,
    terraform: Terraform,
    command: str,
    managed: dict[str, list[ResourceConfig]] | None,
    **kwargs: Any,
) -> Any:
    (provider.terraform_dir / ".terraform").mkdir(exist_ok=True)
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run", side_effect=terraform.run),
        patch("subprocess.Popen", side_effect=terraform.popen),
    ):
        method = getattr(runner, command)
        if managed is not None:
            kwargs["managed_resources"] = managed
        return method(provider, **kwargs)


# Reproduction: an ACTIVE row, a matching resource block and no state.


@pytest.mark.parametrize("command", ["plan", "apply"])
def test_empty_state_with_recorded_resource_is_refused(
    runner: TerraformRunner, provider: MagicMock, command: str
) -> None:
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    with pytest.raises(EmptyTerraformStateError) as raised:
        _invoke(runner, provider, terraform, command, _managed(_row("web-01")))
    assert not terraform.ran("plan")
    assert not terraform.ran("apply")
    assert terraform.state_list_calls() == 1
    assert isinstance(raised.value, StateError)
    assert get_error_code(raised.value) == "IF-STATE-006"


def test_no_local_state_file_and_no_backend_is_refused(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    (provider.terraform_dir / "backend.tf").unlink()
    terraform = Terraform()
    with pytest.raises(EmptyTerraformStateError):
        _invoke(runner, provider, terraform, "plan", _managed(_row("web-01")))
    assert terraform.state_list_calls() == 0
    assert not terraform.ran("plan")


def test_message_names_provider_count_and_prune_commands(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    (provider.terraform_dir / "main.tf").write_text(
        VM_TF + 'resource "proxmox_virtual_environment_vm" "web_02" {\n}\n'
    )
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    with pytest.raises(EmptyTerraformStateError) as raised:
        _invoke(runner, provider, terraform, "plan", _managed(_row("web-01"), _row("web-02")))
    message = str(raised.value)
    assert "proxmox" in message
    assert "2 active resource(s)" in message
    assert "web-01" in message
    assert "foundry state prune --env prod --provider proxmox --dry-run" in message
    assert "foundry state prune --env prod --provider proxmox --force" in message
    assert "state reconcile" in message  # says it is not a way out


def test_env_name_argument_wins_over_the_path(runner: TerraformRunner, provider: MagicMock) -> None:
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    with pytest.raises(EmptyTerraformStateError) as raised:
        _invoke(
            runner,
            provider,
            terraform,
            "plan",
            _managed(_row("web-01")),
            env_name="staging",
        )
    assert "--env staging" in str(raised.value)


# What counts as empty


def test_zero_resource_state_is_empty(runner: TerraformRunner, provider: MagicMock) -> None:
    with pytest.raises(EmptyTerraformStateError):
        _invoke(runner, provider, Terraform(state_stdout=""), "plan", _managed(_row("web-01")))


def test_state_with_only_data_sources_is_empty(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    terraform = Terraform(state_stdout="data.proxmox_virtual_environment_nodes.all\n")
    with pytest.raises(EmptyTerraformStateError):
        _invoke(runner, provider, terraform, "apply", _managed(_row("web-01")))
    assert not terraform.ran("apply")


def test_state_holding_resources_is_not_empty(runner: TerraformRunner, provider: MagicMock) -> None:
    terraform = Terraform(state_stdout="proxmox_virtual_environment_vm.web_01\n")
    result = _invoke(runner, provider, terraform, "plan", _managed(_row("web-01")))
    assert result["success"]
    assert terraform.ran("plan")


def test_other_state_list_failure_carries_on(runner: TerraformRunner, provider: MagicMock) -> None:
    terraform = Terraform(state_stderr="Error: Failed to load state: timeout", state_code=1)
    result = _invoke(runner, provider, terraform, "plan", _managed(_row("web-01")))
    assert result["success"]
    assert terraform.ran("plan")


# Rows that must not count


@pytest.mark.parametrize(
    "tf",
    [
        "",  # nothing declared: a scaffold of a provider without terraform resources
        'resource "proxmox_virtual_environment_vm" "db_01" {\n}\n',  # other resource
        'resource "other_kind" "web_01" {\n}\n',  # type the provider does not map to the row
        'import {\n  to = proxmox_virtual_environment_vm.web_01\n  id = "100"\n}\n' + VM_TF,
    ],
    ids=["nothing-declared", "other-label", "unmapped-type", "imported"],
)
def test_rows_a_plan_would_not_create_do_not_count(
    runner: TerraformRunner, provider: MagicMock, tf: str
) -> None:
    (provider.terraform_dir / "main.tf").write_text(tf)
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    result = _invoke(runner, provider, terraform, "plan", _managed(_row("web-01")))
    assert result["success"]
    assert terraform.ran("plan")


def test_row_of_a_type_the_provider_does_not_map_is_ignored(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    managed = _managed(_row("web-01", "corosync"))
    result = _invoke(runner, provider, terraform, "plan", managed)
    assert result["success"]


def test_first_deployment_without_recorded_rows_is_not_refused(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    cases: list[dict[str, list[ResourceConfig]] | None] = [{}, None]
    for managed in cases:
        result = _invoke(runner, provider, terraform, "plan", managed)
        assert result["success"]


def test_unusable_type_map_counts_nothing(runner: TerraformRunner, provider: MagicMock) -> None:
    provider.get_terraform_resource_types.return_value = MagicMock()
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    result = _invoke(runner, provider, terraform, "plan", _managed(_row("web-01")))
    assert result["success"]


@pytest.mark.parametrize("label", ["web_01", "ova_vm_web_01", "ova_vm_spec_web_01"])
def test_label_variants_of_a_row_count(
    runner: TerraformRunner, provider: MagicMock, label: str
) -> None:
    (provider.terraform_dir / "main.tf").write_text(f'resource "terraform_data" "{label}" {{\n}}\n')
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    with pytest.raises(EmptyTerraformStateError):
        _invoke(runner, provider, terraform, "plan", _managed(_row("web-01")))


def test_a_label_ending_in_the_name_without_a_template_prefix_does_not_count(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    (provider.terraform_dir / "main.tf").write_text('resource "terraform_data" "fw_web_01" {\n}\n')
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    result = _invoke(runner, provider, terraform, "plan", _managed(_row("web-01")))
    assert result["success"]


# Filtered runs and destroy


def test_filtered_run_counts_only_the_filtered_rows(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    (provider.terraform_dir / "main.tf").write_text(
        VM_TF + 'resource "proxmox_virtual_environment_vm" "db_01" {\n}\n'
    )
    managed = _managed(_row("web-01"), _row("db_01"))
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    with pytest.raises(EmptyTerraformStateError) as raised:
        _invoke(runner, provider, terraform, "plan", managed, target_resources=["web-01"])
    assert "1 active resource(s)" in str(raised.value)


def test_filter_matching_no_recorded_row_is_not_refused(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    (provider.terraform_dir / "main.tf").write_text(
        VM_TF + 'resource "proxmox_virtual_environment_vm" "db_01" {\n}\n'
    )
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    result = _invoke(
        runner,
        provider,
        terraform,
        "plan",
        _managed(_row("web-01")),
        target_resources=["db-01"],
    )
    assert result["success"]


def test_destroy_is_never_refused(runner: TerraformRunner, provider: MagicMock) -> None:
    terraform = Terraform(state_stderr=NO_STATE, state_code=1)
    result = _invoke(
        runner, provider, terraform, "destroy", _managed(_row("web-01")), auto_approve=True
    )
    assert result["success"]
    assert terraform.state_list_calls() == 0


# released_resources


def _apply_json(*events: tuple[str, str]) -> list[str]:
    return [
        json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": a}, "action": act}})
        for a, act in events
    ]


def _apply_with_outcomes(
    runner: TerraformRunner,
    provider: MagicMock,
    lines: list[str],
    managed: dict[str, list[ResourceConfig]],
    **kwargs: Any,
) -> Any:
    terraform = Terraform(state_stdout="proxmox_virtual_environment_vm.old_01\n")

    def popen(cmd: list[str], **_: Any) -> Any:
        process = terraform.popen(cmd)
        process.stdout = iter(line + "\n" for line in lines)
        return process

    (provider.terraform_dir / ".terraform").mkdir(exist_ok=True)
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run", side_effect=terraform.run),
        patch("subprocess.Popen", side_effect=popen),
    ):
        return runner.apply(provider, managed_resources=managed, **kwargs)


def test_apply_releases_a_deleted_row_no_block_declares_any_more(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    lines = _apply_json(("proxmox_virtual_environment_vm.old_01", "delete"))
    result = _apply_with_outcomes(runner, provider, lines, _managed(_row("old-01")))
    assert result["released_resources"] == [{"resource_type": "vm", "name": "old-01"}]


def test_apply_keeps_a_deleted_row_that_is_still_declared(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    lines = _apply_json(("proxmox_virtual_environment_vm.web_01", "delete"))
    result = _apply_with_outcomes(runner, provider, lines, _managed(_row("web-01")))
    assert "released_resources" not in result


def test_apply_keeps_a_replaced_row(runner: TerraformRunner, provider: MagicMock) -> None:
    addr = "proxmox_virtual_environment_vm.old_01"
    lines = _apply_json((addr, "delete"), (addr, "create"))
    result = _apply_with_outcomes(runner, provider, lines, _managed(_row("old-01")))
    assert "released_resources" not in result


def test_apply_releases_nothing_for_unrecorded_or_filtered_runs(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    lines = _apply_json(("proxmox_virtual_environment_vm.old_01", "delete"))
    assert "released_resources" not in _apply_with_outcomes(runner, provider, lines, {})
    filtered = _apply_with_outcomes(
        runner, provider, lines, _managed(_row("old-01")), target_resources=["web-01"]
    )
    assert "released_resources" not in filtered


# Pure helpers


@pytest.mark.parametrize(
    ("addresses", "expected"),
    [
        ([], False),
        (["data.x.y"], False),
        (["module.m.data.x.y", "data.a.b"], False),
        (['module.m["a.b"].data.x.y'], False),
        (["a.b"], True),
        (["data.x.y", "module.m.a.b"], True),
    ],
)
def test_holds_managed_resources(addresses: list[str], expected: bool) -> None:
    assert terraform_empty_state.holds_managed_resources(addresses) is expected


def test_import_targets_drop_the_index() -> None:
    text = 'import {\n  to = a.b["k"]\n  id = "1"\n}\nresource "a" "c" {\n}\n'
    assert terraform_empty_state.import_targets_in(text) == {"a.b"}


def test_message_lists_at_most_five_names() -> None:
    names = [f"vm-{i}" for i in range(8)]
    message = terraform_empty_state.empty_state_message("proxmox", "prod", names)
    assert "8 active resource(s)" in message
    assert "vm-4" in message
    assert "vm-5" not in message
    assert "3 more" in message
