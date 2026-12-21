"""Unit tests for TerraformRunner."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import (
    FilteredDestroyRefusedError,
    OrphanedResourceConflictError,
    TerraformError,
)
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.runners.base_runner import SKIPPED_PLAN_SUMMARY
from infrafoundry.core.runners.terraform_runner import TerraformRunner


@pytest.fixture
def runner() -> TerraformRunner:
    """Create TerraformRunner instance."""
    return TerraformRunner()


@pytest.fixture
def provider(tmp_path: Path) -> MagicMock:
    """Create a mock provider with terraform_dir."""
    mock = MagicMock(spec=ProviderBase)
    mock.terraform_dir = tmp_path / "terraform"
    mock.terraform_dir.mkdir(parents=True)
    return mock


def test_is_available(runner: TerraformRunner) -> None:
    """Availability depends on terraform binary."""
    with patch("shutil.which", return_value="/usr/bin/terraform"):
        assert runner.is_available()
    with patch("shutil.which", return_value=None):
        assert not runner.is_available()


def test_initialize_runs_init_even_when_already_initialized(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    """Init is always invoked, even when ``.terraform/`` is already present.

    Regression test for #524: the previous short-circuit trusted
    ``.terraform/`` presence as proof of consistency and hid ``provider.tf``
    changes (e.g. a newly-declared provider) until apply time, producing
    an ``Inconsistent dependency lock file`` error. ``terraform init`` is
    idempotent and cheap, so we always run it.
    """
    (provider.terraform_dir / ".terraform").mkdir()
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        result = runner.initialize(provider.terraform_dir)
    assert result["success"]
    mock_run.assert_called_once()
    assert mock_run.call_args[0][0][1] == "init"
    # No special flags should be added in the default re-init case
    assert "-reconfigure" not in mock_run.call_args[0][0]
    assert "-upgrade" not in mock_run.call_args[0][0]


def test_initialize_detects_stale_provider_lock_scenario(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    """Documents the #524 repro: stale ``.terraform.lock.hcl`` after a new provider is added.

    Creates a working dir with ``.terraform/``, a stale lock file containing
    only provider A, and a ``provider.tf`` declaring both A and B. Before
    the fix, initialize short-circuited and apply later failed with
    ``Inconsistent dependency lock file``. After the fix, init runs and
    (in a real terraform invocation) would download B and update the lock.
    Here we mock subprocess and assert init is actually called.
    """
    (provider.terraform_dir / ".terraform").mkdir()
    (provider.terraform_dir / ".terraform.lock.hcl").write_text(
        'provider "registry.terraform.io/bpg/proxmox" {\n  version = "0.98.1"\n}\n'
    )
    (provider.terraform_dir / "provider.tf").write_text(
        "terraform {\n  required_providers {\n"
        '    proxmox = { source = "bpg/proxmox" }\n'
        '    cloudinit = { source = "hashicorp/cloudinit" }\n'
        "  }\n}\n"
    )
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        result = runner.initialize(provider.terraform_dir)
    assert result["success"]
    mock_run.assert_called_once()
    assert mock_run.call_args[0][0][1] == "init"


def test_initialize_preserves_backend_change_reconfigure(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    """Backend swap detection still adds ``-reconfigure`` to the init command."""
    (provider.terraform_dir / ".terraform").mkdir()
    # Simulate prior local-backend state + a new backend.tf (i.e. a swap TO remote)
    (provider.terraform_dir / ".terraform" / "terraform.tfstate").write_text(
        json.dumps({"backend": {"type": "local"}})
    )
    (provider.terraform_dir / "backend.tf").write_text('terraform { backend "s3" {} }\n')
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        result = runner.initialize(provider.terraform_dir)
    assert result["success"]
    args = mock_run.call_args[0][0]
    assert "-reconfigure" in args


def test_initialize_honors_explicit_upgrade_flag(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    """Explicit ``upgrade=True`` still triggers ``terraform init -upgrade``."""
    (provider.terraform_dir / ".terraform").mkdir()
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner.initialize(provider.terraform_dir, upgrade=True)
    args = mock_run.call_args[0][0]
    assert "-upgrade" in args


def test_initialize_honors_explicit_reconfigure_flag(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    """Explicit ``reconfigure=True`` still triggers ``terraform init -reconfigure``."""
    (provider.terraform_dir / ".terraform").mkdir()
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner.initialize(provider.terraform_dir, reconfigure=True)
    args = mock_run.call_args[0][0]
    assert "-reconfigure" in args


def test_initialize_fresh_directory(runner: TerraformRunner, provider: MagicMock) -> None:
    """Fresh directory (no ``.terraform/``) runs plain ``terraform init``."""
    # provider fixture already leaves .terraform absent
    assert not (provider.terraform_dir / ".terraform").exists()
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        result = runner.initialize(provider.terraform_dir)
    assert result["success"]
    args = mock_run.call_args[0][0]
    assert args[1] == "init"
    assert "-reconfigure" not in args
    assert "-upgrade" not in args


def test_initialize_missing_binary(runner: TerraformRunner, provider: MagicMock) -> None:
    """Initialization fails when terraform is unavailable."""
    with patch("shutil.which", return_value=None):
        result = runner.initialize(provider.terraform_dir)
    assert not result["success"]
    assert "command not found" in result["error"]


def test_plan_runs_terraform_with_capture(runner: TerraformRunner, provider: MagicMock) -> None:
    """Plan should capture stdout/stderr and set success based on return code."""
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.side_effect = [
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # init
            SimpleNamespace(returncode=0, stdout="Plan: 1 to add", stderr=""),
        ]
        result = runner.plan(provider)

    assert result["success"]
    assert "output" in result
    mock_run.assert_called()  # ensure terraform invoked


class TestParsePlannedDeletes:
    """``parse_planned_deletes`` reads the plan text for deletes and replacements (#1771)."""

    @pytest.mark.parametrize(
        "line",
        [
            "  # proxmox_virtual_environment_vm.web_01 must be replaced",
            "  # proxmox_virtual_environment_vm.web_01 is tainted, so must be replaced",
            "  # proxmox_virtual_environment_vm.web_01 will be replaced, as requested",
            "  # proxmox_virtual_environment_vm.web_01 will be destroyed",
        ],
    )
    def test_delete_and_replace_headers(self, line: str) -> None:
        assert TerraformRunner.parse_planned_deletes(line) == [
            "proxmox_virtual_environment_vm.web_01"
        ]

    def test_ignores_other_actions(self) -> None:
        output = "\n".join(
            [
                "  # aws_instance.a will be created",
                "  # aws_instance.b will be updated in-place",
                "  # (because aws_instance.c is not in configuration)",
                "  # aws_instance.d (deposed object abcd) will be destroyed",
            ]
        )
        assert TerraformRunner.parse_planned_deletes(output) == []

    def test_ansi_output_and_dedup(self) -> None:
        line = "  \x1b[1m  # aws_instance.node_a\x1b[0m must be \x1b[1m\x1b[31mreplaced\x1b[0m"
        assert TerraformRunner.parse_planned_deletes(f"{line}\n{line}") == ["aws_instance.node_a"]


def _plan_with_stdout(
    runner: TerraformRunner, provider: MagicMock, stdout: str, returncode: int = 0
) -> Any:
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.side_effect = [
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # init
            SimpleNamespace(returncode=returncode, stdout=stdout, stderr=""),
        ]
        return runner.plan(provider, resource_names=["web-01"])


def test_plan_reports_planned_deletes(runner: TerraformRunner, provider: MagicMock) -> None:
    """A replaced resource is reported with its InfraFoundry name."""
    (provider.terraform_dir / "main.tf").write_text(
        'resource "proxmox_virtual_environment_vm" "web_01" {\n}\n', encoding="utf-8"
    )
    stdout = "  # proxmox_virtual_environment_vm.web_01 must be replaced\nPlan: 1 to add"
    result = _plan_with_stdout(runner, provider, stdout)

    assert result["planned_deletes"] == [
        {
            "address": "proxmox_virtual_environment_vm.web_01",
            "action": "delete",
            "resource_name": "web-01",
        }
    ]


def test_plan_in_place_update_has_no_planned_deletes(
    runner: TerraformRunner, provider: MagicMock
) -> None:
    stdout = "  # aws_instance.web_01 will be updated in-place\nPlan: 0 to add, 1 to change"
    result = _plan_with_stdout(runner, provider, stdout)
    assert result["planned_deletes"] == []


def test_failed_plan_has_no_planned_deletes(runner: TerraformRunner, provider: MagicMock) -> None:
    stdout = "  # aws_instance.web_01 must be replaced"
    result = _plan_with_stdout(runner, provider, stdout, returncode=1)
    assert not result["success"]
    assert "planned_deletes" not in result


def test_apply_adds_auto_approve(runner: TerraformRunner, provider: MagicMock) -> None:
    """Apply passes -auto-approve when requested."""
    mock_process = MagicMock()
    mock_process.stdout = iter([])
    mock_process.stderr = MagicMock()
    mock_process.stderr.__iter__ = MagicMock(return_value=iter([]))
    mock_process.returncode = 0
    mock_process.wait.return_value = 0

    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
        patch("subprocess.Popen", return_value=mock_process) as mock_popen,
    ):
        # subprocess.run is used for init
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner.apply(provider, auto_approve=True)

        # Popen is used for apply with -json
        mock_popen.assert_called_once()
        args = mock_popen.call_args[0][0]
        assert "-auto-approve" in args
        assert "-json" in args
        assert mock_popen.call_args[1]["cwd"] == provider.terraform_dir


def test_apply_passes_parallelism_flag(runner: TerraformRunner, provider: MagicMock) -> None:
    """Apply passes -parallelism=N when requested."""
    mock_process = MagicMock()
    mock_process.stdout = iter([])
    mock_process.stderr = MagicMock()
    mock_process.stderr.__iter__ = MagicMock(return_value=iter([]))
    mock_process.returncode = 0
    mock_process.wait.return_value = 0

    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
        patch("subprocess.Popen", return_value=mock_process) as mock_popen,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner.apply(provider, auto_approve=True, parallelism=1)

        args = mock_popen.call_args[0][0]
        assert "-parallelism=1" in args
        assert "-auto-approve" in args


def test_apply_omits_parallelism_when_none(runner: TerraformRunner, provider: MagicMock) -> None:
    """Apply does not add -parallelism when parallelism is None."""
    mock_process = MagicMock()
    mock_process.stdout = iter([])
    mock_process.stderr = MagicMock()
    mock_process.stderr.__iter__ = MagicMock(return_value=iter([]))
    mock_process.returncode = 0
    mock_process.wait.return_value = 0

    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
        patch("subprocess.Popen", return_value=mock_process) as mock_popen,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner.apply(provider, auto_approve=True)

        args = mock_popen.call_args[0][0]
        assert not any(a.startswith("-parallelism") for a in args)


def test_destroy_passes_parallelism_flag(runner: TerraformRunner, provider: MagicMock) -> None:
    """Destroy passes -parallelism=N when requested."""
    mock_process = MagicMock()
    mock_process.stdout = iter([])
    mock_process.stderr = MagicMock()
    mock_process.stderr.__iter__ = MagicMock(return_value=iter([]))
    mock_process.returncode = 0
    mock_process.wait.return_value = 0

    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
        patch("subprocess.Popen", return_value=mock_process) as mock_popen,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner.destroy(provider, auto_approve=True, parallelism=2)

        args = mock_popen.call_args[0][0]
        assert "-parallelism=2" in args


def test_validate_config_success(runner: TerraformRunner, provider: MagicMock) -> None:
    """Validate config succeeds when terraform validate exits 0."""
    (provider.terraform_dir / "main.tf").write_text("# test")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="ok", stderr="")
        result = runner.validate_config(provider)
    assert result["valid"]


def test_get_resource_ids_parses_state(runner: TerraformRunner, provider: MagicMock) -> None:
    """Resource IDs parsed from terraform show output."""
    state = {
        "values": {
            "root_module": {
                "resources": [
                    {"address": "proxmox_vm.vm1", "name": "vm1"},
                    {"address": "opnsense_fw.rule1", "name": "rule1"},
                ]
            }
        }
    }
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = SimpleNamespace(stdout=json.dumps(state), returncode=0)
        resource_ids = runner.get_resource_ids(provider)
    assert resource_ids == {"vm1": "proxmox_vm.vm1", "rule1": "opnsense_fw.rule1"}


def test_parse_plan_for_drift_unparsable_output_is_unknown(runner: TerraformRunner) -> None:
    """Successful output with no plan line maps to no changes, flagged as not parsed (#1077)."""
    output = "Error: provider crashed"
    result = runner.parse_plan_for_drift({"success": True, "output": output})
    assert result == {
        "has_changes": False,
        "to_add": 0,
        "to_change": 0,
        "to_destroy": 0,
        "parsed": False,
        "summary": "Unable to parse plan output",
        "raw_output": output,
    }


def test_parse_plan_for_drift_no_changes_is_parsed(runner: TerraformRunner) -> None:
    """Terraform's "No changes" message is a parsed result with zero counts."""
    result = runner.parse_plan_for_drift({"success": True, "output": "No changes."})
    assert result["has_changes"] is False
    assert result.get("to_add") == result.get("to_change") == result.get("to_destroy") == 0
    assert "parsed" not in result


def test_parse_plan_for_drift_skipped_plan_is_not_unparsable(runner: TerraformRunner) -> None:
    """A plan skipped by the filter has no drift and is not flagged as unparsed (#1125)."""
    result = runner.parse_plan_for_drift({"success": True, "skipped": True, "output": ""})
    assert result["has_changes"] is False
    assert result["summary"] == SKIPPED_PLAN_SUMMARY
    assert "parsed" not in result


def test_parse_plan_for_drift_detects_changes(runner: TerraformRunner) -> None:
    """Plan parser returns counts and summary."""
    output = "Plan: 1 to add, 2 to change, 0 to destroy"
    result = runner.parse_plan_for_drift({"success": True, "output": output})
    assert result["has_changes"] is True
    assert result.get("to_add") == 1
    assert result.get("to_change") == 2
    assert result.get("to_destroy") == 0
    assert "add" in result["summary"]


class TestExtractPlanSummary:
    """Tests for ``TerraformRunner.extract_plan_summary``.

    Mirrors the patterns at line 174 of this file: deterministic input
    string in, summary string out. Used by the plan orchestrator (#771)
    to surface terraform plan results to the operator.
    """

    def test_returns_canonical_summary_for_typical_plan(self) -> None:
        """A typical terraform plan summary line yields a comma-joined summary.

        Zero-count fields are omitted to mirror ``parse_plan_for_drift``'s
        existing summary shape.
        """
        output = (
            "Terraform will perform the following actions:\n"
            "Plan: 21 to add, 0 to change, 0 to destroy.\n"
        )
        assert TerraformRunner.extract_plan_summary(output) == "21 to add"

    def test_returns_full_triple_when_all_nonzero(self) -> None:
        """Adds, changes, and destroys all appear when each is nonzero."""
        output = "Plan: 1 to add, 2 to change, 3 to destroy."
        assert TerraformRunner.extract_plan_summary(output) == "1 to add, 2 to change, 3 to destroy"

    def test_returns_no_changes_when_all_zero(self) -> None:
        """``Plan: 0 to add, 0 to change, 0 to destroy`` collapses to ``No changes``."""
        output = "Plan: 0 to add, 0 to change, 0 to destroy."
        assert TerraformRunner.extract_plan_summary(output) == "No changes"

    def test_returns_no_changes_for_no_changes_marker(self) -> None:
        """Output containing ``No changes`` (with no Plan: line) returns ``No changes``."""
        output = "No changes. Your infrastructure matches the configuration.\n"
        assert TerraformRunner.extract_plan_summary(output) == "No changes"

    def test_returns_no_changes_for_lowercase_marker(self) -> None:
        """The lowercase ``no changes are needed`` form is also recognized."""
        output = "Note: no changes are needed.\n"
        assert TerraformRunner.extract_plan_summary(output) == "No changes"

    def test_returns_default_for_empty_output(self) -> None:
        """Empty output falls through to the documented default."""
        assert TerraformRunner.extract_plan_summary("") == "Unable to parse plan output"

    def test_returns_default_for_malformed_output(self) -> None:
        """Output that contains neither marker falls through to the default."""
        output = "Something terraform-shaped but not the canonical summary.\n"
        assert TerraformRunner.extract_plan_summary(output) == "Unable to parse plan output"

    def test_summary_for_outputs_only_plan(self) -> None:
        """An outputs-only plan is not reported as unparsable (#1404)."""
        output = (
            "Changes to Outputs:\n"
            '  + example_output = "value"\n\n'
            "You can apply this plan to save these new output values.\n"
        )
        assert TerraformRunner.extract_plan_summary(output) == "Output changes only"

    def test_summary_for_ansi_coloured_outputs_only_plan(self) -> None:
        """Colour escapes around the outputs header are stripped (#1404)."""
        output = "\x1b[1mChanges to Outputs:\x1b[0m\n  + example_output = 1\n"
        assert TerraformRunner.extract_plan_summary(output) == "Output changes only"

    def test_plan_line_wins_over_outputs_block(self) -> None:
        """A Plan line plus an outputs block keeps the resource summary (#1404)."""
        output = "Plan: 2 to add, 0 to change, 0 to destroy.\n\nChanges to Outputs:\n  + a = 1\n"
        assert TerraformRunner.extract_plan_summary(output) == "2 to add"

    def test_drift_for_outputs_only_plan(self, runner: TerraformRunner) -> None:
        """An outputs-only plan is parsed, with no resource changes (#1404)."""
        output = "Changes to Outputs:\n  + example_output = 1\n"
        drift = runner.parse_plan_for_drift({"success": True, "output": output})
        assert drift["summary"] == "Output changes only"
        assert drift["has_changes"] is False
        assert drift.get("parsed", True) is True

    def test_parse_plan_for_drift_uses_helper_summary(self, runner: TerraformRunner) -> None:
        """``parse_plan_for_drift`` returns the same summary shape as the helper.

        Regression guard for the refactor: the drift function and the new
        helper must agree on the visible summary string.
        """
        output = "Plan: 5 to add, 3 to change, 0 to destroy."
        drift = runner.parse_plan_for_drift({"success": True, "output": output})
        assert drift["summary"] == TerraformRunner.extract_plan_summary(output)
        assert drift["summary"] == "5 to add, 3 to change"

    def test_strips_ansi_escape_codes_before_parsing(self) -> None:
        """ANSI-colored terraform output still yields the canonical summary.

        Regression test for #773: real ``terraform plan`` output contains
        CSI color escapes (``\x1b[1m``, ``\x1b[0m``, etc.) inline with the
        ``Plan:`` line even when stdout is captured by ``subprocess.run``.
        Without stripping, the regex never matches and the helper falls
        through to ``"Unable to parse plan output"``. The fixture below is a
        realistic captured-from-terraform sample.
        """
        output = (
            "Terraform will perform the following actions:\n"
            "\x1b[1mPlan:\x1b[0m \x1b[0m32 to add, 8 to change, 0 to destroy.\n"
        )
        assert TerraformRunner.extract_plan_summary(output) == "32 to add, 8 to change"

    def test_summary_lists_import_before_other_counts(self) -> None:
        """A pending import is listed first, in Terraform's order (#1353)."""
        output = "Plan: 1 to import, 4 to add, 1 to change, 0 to destroy."
        assert TerraformRunner.extract_plan_summary(output) == "1 to import, 4 to add, 1 to change"

    def test_summary_for_import_only_plan(self) -> None:
        """An import-only plan is not reported as unparsable or unchanged (#1353)."""
        output = "Plan: 1 to import, 0 to add, 0 to change, 0 to destroy."
        assert TerraformRunner.extract_plan_summary(output) == "1 to import"

    def test_summary_for_ansi_coloured_import_line(self) -> None:
        """Colour escapes around the import line are stripped before parsing (#1353)."""
        output = (
            "\x1b[1mPlan:\x1b[0m \x1b[0m1 to import, 4 to add, 1 to change, 0 to destroy.\x1b[0m\n"
        )
        assert TerraformRunner.extract_plan_summary(output) == "1 to import, 4 to add, 1 to change"

    def test_summary_without_import_is_unchanged(self) -> None:
        """A plan line with no import count keeps its existing summary (#1353)."""
        output = "Plan: 4 to add, 1 to change, 0 to destroy."
        assert TerraformRunner.extract_plan_summary(output) == "4 to add, 1 to change"

    def test_drift_counts_import_only_plan(self, runner: TerraformRunner) -> None:
        """An import-only plan reports the import and counts as a change (#1353)."""
        output = "Plan: 1 to import, 0 to add, 0 to change, 0 to destroy."
        drift = runner.parse_plan_for_drift({"success": True, "output": output})
        assert drift["has_changes"] is True
        assert drift.get("to_import") == 1
        assert drift.get("to_add") == 0
        assert drift.get("to_change") == 0
        assert drift.get("to_destroy") == 0
        assert drift["summary"] == "1 to import"
        assert "parsed" not in drift

    def test_drift_counts_import_with_changes(self, runner: TerraformRunner) -> None:
        """Import plus other counts are all parsed from one plan line (#1353)."""
        output = "Plan: 1 to import, 4 to add, 1 to change, 2 to destroy."
        drift = runner.parse_plan_for_drift({"success": True, "output": output})
        assert drift["has_changes"] is True
        assert drift.get("to_import") == 1
        assert drift.get("to_add") == 4
        assert drift.get("to_change") == 1
        assert drift.get("to_destroy") == 2
        assert drift["summary"] == "1 to import, 4 to add, 1 to change, 2 to destroy"

    def test_drift_to_import_is_zero_when_absent(self, runner: TerraformRunner) -> None:
        """A plan line without an import count reports ``to_import`` as 0 (#1353)."""
        output = "Plan: 1 to add, 0 to change, 0 to destroy."
        drift = runner.parse_plan_for_drift({"success": True, "output": output})
        assert drift.get("to_import") == 0

    def test_drift_parses_ansi_coloured_plan_line(self, runner: TerraformRunner) -> None:
        """Real terraform output is coloured; drift must still read the counts (#1353)."""
        output = "\x1b[1mPlan:\x1b[0m 1 to import, 4 to add, 1 to change, 0 to destroy.\n"
        drift = runner.parse_plan_for_drift({"success": True, "output": output})
        assert drift["has_changes"] is True
        assert drift.get("to_import") == 1
        assert drift.get("to_add") == 4
        assert drift.get("to_change") == 1
        assert drift["raw_output"] == output


class TestResolveTargets:
    """Tests for _resolve_terraform_targets."""

    def test_exact_match(self, runner: TerraformRunner, tmp_path: Path) -> None:
        """Exact resource name matches."""
        tf_file = tmp_path / "main.tf"
        tf_file.write_text('resource "esxi_guest" "my_vm" {\n}\n')
        targets = runner._resolve_terraform_targets(tmp_path, ["my-vm"])
        assert targets == ["esxi_guest.my_vm"]

    def test_prefix_suffix_match(self, runner: TerraformRunner, tmp_path: Path) -> None:
        """Resource with prefix matches via suffix (e.g., ovf_ontap_node_01)."""
        tf_file = tmp_path / "ovf.tf"
        tf_file.write_text('resource "terraform_data" "ovf_ontap_node_01" {\n}\n')
        targets = runner._resolve_terraform_targets(tmp_path, ["ontap-node-01"])
        assert targets == ["terraform_data.ovf_ontap_node_01"]

    def test_sdn_targets_add_appliers(self, runner: TerraformRunner, tmp_path: Path) -> None:
        """Targeting an SDN zone or vnet also targets both appliers (#1153)."""
        (tmp_path / "sdn.tf").write_text(
            'resource "proxmox_sdn_applier" "finalize" {\n}\n'
            'resource "proxmox_sdn_zone_vxlan" "demonet" {\n}\n'
            'resource "proxmox_sdn_vnet" "demolan" {\n}\n'
            'resource "proxmox_sdn_applier" "apply" {\n}\n'
        )
        targets = runner._resolve_terraform_targets(tmp_path, ["demolan"])
        assert sorted(targets) == [
            "proxmox_sdn_applier.apply",
            "proxmox_sdn_applier.finalize",
            "proxmox_sdn_vnet.demolan",
        ]

    def test_sdn_destroy_does_not_target_appliers(
        self, runner: TerraformRunner, tmp_path: Path
    ) -> None:
        """A filtered destroy of a vnet must not target the appliers (#1153)."""
        (tmp_path / "sdn.tf").write_text(
            'resource "proxmox_sdn_applier" "finalize" {\n}\n'
            'resource "proxmox_sdn_vnet" "demolan" {\n}\n'
            'resource "proxmox_sdn_applier" "apply" {\n}\n'
        )
        targets = runner._resolve_terraform_targets(tmp_path, ["demolan"], command="destroy")
        assert targets == ["proxmox_sdn_vnet.demolan"]

    def test_non_sdn_targets_skip_appliers(self, runner: TerraformRunner, tmp_path: Path) -> None:
        """A VM target does not pull in the SDN appliers."""
        (tmp_path / "sdn.tf").write_text('resource "proxmox_sdn_applier" "apply" {\n}\n')
        (tmp_path / "vm.tf").write_text('resource "esxi_guest" "my_vm" {\n}\n')
        assert runner._resolve_terraform_targets(tmp_path, ["my-vm"]) == ["esxi_guest.my_vm"]

    def test_no_match_returns_empty(self, runner: TerraformRunner, tmp_path: Path) -> None:
        """Unmatched filter returns empty list."""
        tf_file = tmp_path / "main.tf"
        tf_file.write_text('resource "esxi_guest" "other_vm" {\n}\n')
        targets = runner._resolve_terraform_targets(tmp_path, ["my-vm"])
        assert targets == []

    def test_no_false_suffix_match(self, runner: TerraformRunner, tmp_path: Path) -> None:
        """Suffix match requires underscore separator (no partial matches)."""
        tf_file = tmp_path / "main.tf"
        tf_file.write_text('resource "esxi_guest" "bigontap_node_01" {\n}\n')
        targets = runner._resolve_terraform_targets(tmp_path, ["node-01"])
        assert targets == []

    def test_multiple_resources_matched(self, runner: TerraformRunner, tmp_path: Path) -> None:
        """Multiple resources can match from different files."""
        (tmp_path / "a.tf").write_text('resource "terraform_data" "ovf_node_01" {\n}\n')
        (tmp_path / "b.tf").write_text('resource "terraform_data" "ovf_node_02" {\n}\n')
        targets = runner._resolve_terraform_targets(tmp_path, ["node-01", "node-02"])
        assert sorted(targets) == [
            "terraform_data.ovf_node_01",
            "terraform_data.ovf_node_02",
        ]

    def test_unmatched_filter_skips_terraform(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """When no targets match, the apply subprocess is skipped."""
        (provider.terraform_dir / "main.tf").write_text('resource "esxi_guest" "other_vm" {\n}\n')
        (provider.terraform_dir / ".terraform").mkdir()
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen") as mock_popen,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            result = runner.apply(provider, auto_approve=True, target_resources=["no-match"])

        assert result["success"]
        # Init runs (via subprocess.run) regardless, but the apply itself
        # (via subprocess.Popen) must be skipped when the filter matches nothing.
        mock_popen.assert_not_called()

    def test_unmatched_filter_marks_plan_skipped(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """A plan the filter leaves empty is reported as skipped, not run (#1125)."""
        (provider.terraform_dir / "main.tf").write_text('resource "esxi_guest" "other_vm" {\n}\n')
        (provider.terraform_dir / ".terraform").mkdir()
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            result = runner.plan(provider, target_resources=["no-match"])

        assert result["success"]
        assert result.get("skipped") is True
        assert not any("plan" in call.args[0] for call in mock_run.call_args_list)


class TestDestroyFailureCapture:
    """Tests for _run_terraform capturing stderr/error on destroy failures."""

    def _popen_mock(
        self, returncode: int, stdout_lines: list[str], stderr_lines: list[str]
    ) -> MagicMock:
        process = MagicMock()
        process.stdout = iter([line + "\n" for line in stdout_lines])
        process.stderr = MagicMock()
        process.stderr.__iter__ = MagicMock(
            return_value=iter([line + "\n" for line in stderr_lines])
        )
        process.returncode = returncode
        process.wait.return_value = returncode
        return process

    def test_run_terraform_destroy_includes_stderr_in_response(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """On non-zero exit the response surfaces stderr and error keys."""
        (provider.terraform_dir / ".terraform").mkdir()
        process = self._popen_mock(
            returncode=1,
            stdout_lines=[],
            stderr_lines=["Error: Instance cannot be destroyed"],
        )

        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen", return_value=process),
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            result = runner.destroy(provider, auto_approve=True)

        assert result["success"] is False
        assert "stderr" in result and "error" in result
        assert result.get("exit_code") == 1
        assert "Instance cannot be destroyed" in result["stderr"]
        assert "Instance cannot be destroyed" in result["error"]

    def test_run_terraform_destroy_extracts_diagnostic_summary(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """JSON diagnostic summaries are extracted into the error field."""
        (provider.terraform_dir / ".terraform").mkdir()
        diagnostic = json.dumps(
            {
                "@level": "error",
                "@message": "Error: Instance cannot be destroyed",
                "type": "diagnostic",
                "diagnostic": {
                    "summary": "Instance cannot be destroyed",
                    "detail": "Resource has lifecycle.prevent_destroy set",
                },
            }
        )
        process = self._popen_mock(
            returncode=1,
            stdout_lines=[diagnostic],
            stderr_lines=["(from terraform)"],
        )

        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen", return_value=process),
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            result = runner.destroy(provider, auto_approve=True)

        assert result["success"] is False
        assert "error" in result
        assert "Instance cannot be destroyed" in result["error"]
        assert "Resource has lifecycle.prevent_destroy set" in result["error"]


class TestFormatDiagnostic:
    """Terraform diagnostics keep their detail and resource address (#1189)."""

    def test_summary_address_and_detail(self) -> None:
        data = {
            "@level": "error",
            "@message": "Error: Error downloading file from url",
            "type": "diagnostic",
            "diagnostic": {
                "summary": "Error downloading file from url",
                "detail": "received an HTTP 400 response - Reason: Parameter verification failed.",
                "address": "proxmox_virtual_environment_download_file.cloud_image",
            },
        }
        assert TerraformRunner._format_diagnostic(data) == (
            "Error downloading file from url "
            "(proxmox_virtual_environment_download_file.cloud_image): "
            "received an HTTP 400 response - Reason: Parameter verification failed."
        )

    def test_summary_only(self) -> None:
        data = {"type": "diagnostic", "diagnostic": {"summary": "Invalid reference"}}
        assert TerraformRunner._format_diagnostic(data) == "Invalid reference"

    def test_detail_without_summary_falls_back_to_message(self) -> None:
        data = {
            "type": "diagnostic",
            "@message": "Error: boom",
            "diagnostic": {"detail": "the reason"},
        }
        assert TerraformRunner._format_diagnostic(data) == "Error: boom: the reason"

    def test_empty_diagnostic(self) -> None:
        assert TerraformRunner._format_diagnostic({"type": "diagnostic"}) == ""

    def test_error_summary_joins_multiple_diagnostics_with_detail(self) -> None:
        lines = [
            json.dumps(
                {
                    "@level": "error",
                    "type": "diagnostic",
                    "diagnostic": {"summary": f"err{i}", "detail": f"why{i}"},
                }
            )
            for i in (1, 2)
        ]
        lines.append(json.dumps({"@level": "warning", "type": "diagnostic", "diagnostic": {}}))
        assert TerraformRunner._extract_error_summary(lines, "") == "err1: why1; err2: why2"

    def test_live_progress_prints_detail_escaped(self, runner: TerraformRunner) -> None:
        runner.console = MagicMock()
        runner._print_json_progress(
            json.dumps(
                {
                    "@level": "error",
                    "type": "diagnostic",
                    "diagnostic": {"summary": "Bad value", "detail": "expected [a-z]+"},
                }
            )
        )
        printed = runner.console.print.call_args.args[0]
        assert "Bad value: expected \\[a-z]+" in printed


class TestVerifyDestroyed:
    """Tests for TerraformRunner.verify_destroyed."""

    def test_verify_destroyed_returns_empty_when_state_is_clean(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """Empty state means nothing remains."""
        with patch.object(runner, "get_resource_ids", return_value={}):
            assert runner.verify_destroyed(provider, ["vm1"]) == []

    def test_verify_destroyed_returns_remaining_names(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """Names still in state are reported; missing ones are not."""
        with patch.object(runner, "get_resource_ids", return_value={"vm1": "proxmox_vm_qemu.vm1"}):
            result = runner.verify_destroyed(provider, ["vm1", "vm2"])
        assert result == ["vm1"]

    def test_verify_destroyed_handles_templated_names(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """Suffix matching mirrors _resolve_terraform_targets for templated names."""
        with patch.object(
            runner,
            "get_resource_ids",
            return_value={"ovf_ontap_node_01": "terraform_data.ovf_ontap_node_01"},
        ):
            result = runner.verify_destroyed(provider, ["ontap-node-01"])
        assert result == ["ontap-node-01"]


class TestOutcomeNamesWithoutFilter:
    """Prefixed addresses map to resource names on an unfiltered run (#1099)."""

    ADDRESS = "terraform_data.ova_vm_fw_test"

    def _popen_mock(self, action: str) -> MagicMock:
        line = json.dumps(
            {
                "type": "apply_complete",
                "hook": {"resource": {"addr": self.ADDRESS}, "action": action},
            }
        )
        process = MagicMock()
        process.stdout = iter([line + "\n"])
        process.stderr = MagicMock()
        process.stderr.__iter__ = MagicMock(return_value=iter([]))
        process.returncode = 0
        process.wait.return_value = 0
        return process

    def _run(
        self, runner: TerraformRunner, provider: MagicMock, command: str, **kwargs: Any
    ) -> Any:
        (provider.terraform_dir / "ova_vms.tf").write_text(
            'resource "terraform_data" "ova_vm_fw_test" {\n}\n'
        )
        (provider.terraform_dir / ".terraform").mkdir()
        action = "create" if command == "apply" else "delete"
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen", return_value=self._popen_mock(action)),
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            return getattr(runner, command)(provider, auto_approve=True, **kwargs)

    @pytest.mark.parametrize("command", ["apply", "destroy"])
    def test_resource_names_map_prefixed_address_without_a_filter(
        self, runner: TerraformRunner, provider: MagicMock, command: str
    ) -> None:
        result = self._run(runner, provider, command, resource_names=["fw-test"])

        [outcome] = result["resource_outcomes"]
        assert outcome.address == self.ADDRESS
        assert outcome.resource_name == "fw-test"

    def test_target_resources_still_map_when_no_names_are_given(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        result = self._run(runner, provider, "apply", target_resources=["fw-test"])

        [outcome] = result["resource_outcomes"]
        assert outcome.resource_name == "fw-test"


SDN_TF = (
    'resource "proxmox_sdn_applier" "finalize" {\n}\n'
    'resource "proxmox_sdn_zone_vxlan" "demonet" {\n}\n'
    'resource "proxmox_sdn_vnet" "demolan" {\n}\n'
    'resource "proxmox_sdn_applier" "apply" {\n}\n'
    'resource "proxmox_virtual_environment_vm" "web_01" {\n}\n'
)
ORPHAN = "proxmox_sdn_vnet.vnet2"
STATE_WITH_ORPHAN = [
    "proxmox_sdn_applier.finalize",
    "proxmox_sdn_applier.apply",
    "proxmox_sdn_zone_vxlan.demonet",
    "proxmox_sdn_vnet.demolan",
    ORPHAN,
]


def _resource(name: str, rtype: str) -> ResourceConfig:
    return ResourceConfig(name=name, type=rtype, provider="proxmox", config={})


class _SdnRunHelpers:
    """Shared helpers that run terraform with SDN state mocked."""

    def _cmd(
        self,
        runner: TerraformRunner,
        provider: MagicMock,
        command: str,
        state: list[str],
        tf: str = SDN_TF,
        **kwargs: Any,
    ) -> list[str] | None:
        """Run a command with terraform mocked and return the command line it ran."""
        (provider.terraform_dir / "sdn.tf").write_text(tf)
        (provider.terraform_dir / ".terraform").mkdir(exist_ok=True)
        process = MagicMock()
        process.stdout = iter([])
        process.stderr = MagicMock()
        process.stderr.__iter__ = MagicMock(return_value=iter([]))
        process.returncode = 0
        process.wait.return_value = 0
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch.object(runner, "state_list", return_value=state),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen", return_value=process) as mock_popen,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            getattr(runner, command)(provider, auto_approve=True, **kwargs)
            if command == "plan":
                calls = [c.args[0] for c in mock_run.call_args_list if "plan" in c.args[0]]
                return calls[0] if calls else None
            if not mock_popen.called:
                return None
            return list(mock_popen.call_args[0][0])

    @staticmethod
    def _flag_values(cmd: list[str], flag: str) -> list[str]:
        return [cmd[i + 1] for i, a in enumerate(cmd) if a == flag]


class TestSdnRemoval(_SdnRunHelpers):
    """SDN removal through apply and the filtered-destroy guard (#1153)."""

    TF_TYPES: ClassVar[dict[str, list[str]]] = {
        "vm": ["proxmox_virtual_environment_vm"],
        "sdn_zone": ["proxmox_sdn_zone_vxlan"],
        "sdn_vnet": ["proxmox_sdn_vnet"],
    }

    # check_filtered_destroy

    @pytest.mark.parametrize(("rtype", "name"), [("sdn_vnet", "demolan"), ("sdn_zone", "demonet")])
    def test_check_refuses_sdn(
        self, runner: TerraformRunner, provider: MagicMock, rtype: str, name: str
    ) -> None:
        provider.get_terraform_resource_types.return_value = self.TF_TYPES
        with pytest.raises(FilteredDestroyRefusedError) as exc:
            runner.check_filtered_destroy(provider, [_resource(name, rtype)])
        assert name in str(exc.value)
        assert "apply" in str(exc.value)

    def test_check_allows_vm(self, runner: TerraformRunner, provider: MagicMock) -> None:
        provider.get_terraform_resource_types.return_value = self.TF_TYPES
        runner.check_filtered_destroy(provider, [_resource("web-01", "vm")])

    # backstop and destroy

    def test_backstop_refuses_filtered_destroy_of_declared_vnet(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        (provider.terraform_dir / "sdn.tf").write_text(SDN_TF)
        (provider.terraform_dir / ".terraform").mkdir()
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen") as mock_popen,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            with pytest.raises(FilteredDestroyRefusedError):
                runner.destroy(provider, auto_approve=True, target_resources=["demolan"])
        mock_popen.assert_not_called()

    def test_unfiltered_destroy_with_sdn_runs_without_targets(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "destroy", STATE_WITH_ORPHAN)
        assert cmd is not None
        assert "-target" not in cmd
        assert "-replace" not in cmd

    def test_destroy_never_computes_sdn_removal(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        with patch.object(runner, "_sdn_change_args") as removal:
            cmd = self._cmd(
                runner, provider, "destroy", STATE_WITH_ORPHAN, target_resources=["web-01"]
            )
        removal.assert_not_called()
        assert cmd is not None
        assert "-replace" not in cmd

    # filtered plan and apply

    @pytest.mark.parametrize("command", ["apply", "plan"])
    def test_filtered_run_with_orphan_targets_orphan_and_appliers(
        self, runner: TerraformRunner, provider: MagicMock, command: str
    ) -> None:
        cmd = self._cmd(runner, provider, command, STATE_WITH_ORPHAN, target_resources=["demolan"])
        assert cmd is not None
        targets = self._flag_values(cmd, "-target")
        assert ORPHAN in targets
        assert "proxmox_sdn_applier.apply" in targets
        assert "proxmox_sdn_applier.finalize" in targets
        assert "proxmox_virtual_environment_vm.web_01" not in targets
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]

    def test_filter_matching_nothing_declared_still_runs_for_orphans(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "apply", STATE_WITH_ORPHAN, target_resources=["vnet2"])
        assert cmd is not None
        targets = self._flag_values(cmd, "-target")
        assert targets == [
            ORPHAN,
            "proxmox_sdn_applier.apply",
            "proxmox_sdn_applier.finalize",
        ]

    def test_all_sdn_removed_targets_all_orphans_without_replace(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        state = [
            "proxmox_sdn_applier.finalize",
            "proxmox_sdn_applier.apply",
            "proxmox_sdn_zone_vxlan.demonet",
            "proxmox_sdn_vnet.demolan",
        ]
        cmd = self._cmd(
            runner,
            provider,
            "apply",
            state,
            tf='resource "proxmox_virtual_environment_vm" "web_01" {\n}\n',
            target_resources=["demonet"],
        )
        assert cmd is not None
        assert sorted(self._flag_values(cmd, "-target")) == sorted(state)
        assert "-replace" not in cmd

    def test_unfiltered_apply_with_orphan_replaces_without_targets(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "apply", STATE_WITH_ORPHAN)
        assert cmd is not None
        assert "-target" not in cmd
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]

    def test_no_orphans_changes_nothing(self, runner: TerraformRunner, provider: MagicMock) -> None:
        state = [a for a in STATE_WITH_ORPHAN if a != ORPHAN]
        cmd = self._cmd(runner, provider, "apply", state, target_resources=["demolan"])
        assert cmd is not None
        assert "-replace" not in cmd
        assert self._flag_values(cmd, "-target") == [
            "proxmox_sdn_vnet.demolan",
            "proxmox_sdn_applier.apply",
            "proxmox_sdn_applier.finalize",
        ]

    # state_list

    def test_state_list_runs_with_only_backend_tf(
        self, runner: TerraformRunner, tmp_path: Path
    ) -> None:
        (tmp_path / "backend.tf").write_text("terraform {}\n")
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="a.b\n", stderr="")
            assert runner.state_list(tmp_path) == ["a.b"]
        mock_run.assert_called_once()

    def test_state_list_empty_without_state_or_backend(
        self, runner: TerraformRunner, tmp_path: Path
    ) -> None:
        with patch("subprocess.run") as mock_run:
            assert runner.state_list(tmp_path) == []
        mock_run.assert_not_called()


SDN_TF_NEW_VNET = SDN_TF + 'resource "proxmox_sdn_vnet" "nttmp" {\n}\n'
SDN_TF_NEW_ZONE = SDN_TF_NEW_VNET + 'resource "proxmox_sdn_zone_vxlan" "zone2" {\n}\n'
STATE_DEPLOYED = [
    "proxmox_sdn_applier.finalize",
    "proxmox_sdn_applier.apply",
    "proxmox_sdn_zone_vxlan.demonet",
    "proxmox_sdn_vnet.demolan",
    "proxmox_virtual_environment_vm.web_01",
]
APPLIERS = ["proxmox_sdn_applier.apply", "proxmox_sdn_applier.finalize"]


class TestSdnAddition(_SdnRunHelpers):
    """An SDN zone or vnet added to a deployed setup re-runs the applier (#1153)."""

    def test_filtered_apply_of_new_vnet_replaces_and_targets_appliers(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(
            runner,
            provider,
            "apply",
            STATE_DEPLOYED,
            tf=SDN_TF_NEW_VNET,
            target_resources=["nttmp"],
        )
        assert cmd is not None
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]
        targets = self._flag_values(cmd, "-target")
        assert "proxmox_sdn_vnet.nttmp" in targets
        assert set(APPLIERS) <= set(targets)

    def test_filtered_apply_of_vm_with_new_vnet_replaces(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(
            runner,
            provider,
            "apply",
            STATE_DEPLOYED,
            tf=SDN_TF_NEW_VNET,
            target_resources=["web-01"],
        )
        assert cmd is not None
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]
        targets = self._flag_values(cmd, "-target")
        assert "proxmox_virtual_environment_vm.web_01" in targets
        assert set(APPLIERS) <= set(targets)

    def test_filtered_apply_of_unchanged_vnet_with_new_vnet_elsewhere(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(
            runner,
            provider,
            "apply",
            STATE_DEPLOYED,
            tf=SDN_TF_NEW_VNET,
            target_resources=["demolan"],
        )
        assert cmd is not None
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]
        assert set(APPLIERS) <= set(self._flag_values(cmd, "-target"))

    def test_new_zone_and_new_vnet_replace_once(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "apply", STATE_DEPLOYED, tf=SDN_TF_NEW_ZONE)
        assert cmd is not None
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]

    def test_filter_selecting_new_zone_but_not_its_vnet(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(
            runner,
            provider,
            "apply",
            STATE_DEPLOYED,
            tf=SDN_TF_NEW_ZONE,
            target_resources=["zone2"],
        )
        assert cmd is not None
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]
        targets = self._flag_values(cmd, "-target")
        assert "proxmox_sdn_zone_vxlan.zone2" in targets
        assert "proxmox_sdn_vnet.nttmp" not in targets
        assert set(APPLIERS) <= set(targets)

    def test_unfiltered_apply_with_new_vnet_replaces_without_targets(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "apply", STATE_DEPLOYED, tf=SDN_TF_NEW_VNET)
        assert cmd is not None
        assert "-target" not in cmd
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]

    def test_first_sdn_deploy_adds_nothing(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        state = [a for a in STATE_DEPLOYED if a != "proxmox_sdn_applier.apply"]
        cmd = self._cmd(
            runner, provider, "apply", state, tf=SDN_TF_NEW_VNET, target_resources=["web-01"]
        )
        assert cmd is not None
        assert "-replace" not in cmd
        assert self._flag_values(cmd, "-target") == ["proxmox_virtual_environment_vm.web_01"]

    def test_empty_state_adds_no_replace(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "apply", [], tf=SDN_TF_NEW_VNET)
        assert cmd is not None
        assert "-replace" not in cmd

    def test_state_list_failure_adds_no_replace(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        (provider.terraform_dir / "sdn.tf").write_text(SDN_TF_NEW_VNET)
        (provider.terraform_dir / ".terraform").mkdir(exist_ok=True)
        process = MagicMock()
        process.stdout = iter([])
        process.stderr = MagicMock()
        process.stderr.__iter__ = MagicMock(return_value=iter([]))
        process.returncode = 0
        process.wait.return_value = 0

        def fake_run(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
            if "state" in cmd:
                raise subprocess.CalledProcessError(1, cmd)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", side_effect=fake_run),
            patch("subprocess.Popen", return_value=process) as mock_popen,
        ):
            runner.apply(provider, auto_approve=True)
        assert mock_popen.called
        assert "-replace" not in mock_popen.call_args[0][0]

    def test_plan_with_new_vnet_has_replace(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "plan", STATE_DEPLOYED, tf=SDN_TF_NEW_VNET)
        assert cmd is not None
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]

    def test_addition_and_orphan_replace_once(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(
            runner,
            provider,
            "apply",
            [*STATE_DEPLOYED, ORPHAN],
            tf=SDN_TF_NEW_VNET,
            target_resources=["web-01"],
        )
        assert cmd is not None
        assert self._flag_values(cmd, "-replace") == ["proxmox_sdn_applier.apply"]
        targets = self._flag_values(cmd, "-target")
        assert ORPHAN in targets
        assert len(targets) == len(set(targets))

    def test_no_additions_and_no_orphans_adds_nothing(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        cmd = self._cmd(runner, provider, "apply", STATE_DEPLOYED, target_resources=["web-01"])
        assert cmd is not None
        assert "-replace" not in cmd

    def test_destroy_never_computes_sdn_changes(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        with patch.object(runner, "_sdn_change_args") as change:
            cmd = self._cmd(runner, provider, "destroy", STATE_DEPLOYED, tf=SDN_TF_NEW_VNET)
        change.assert_not_called()
        assert cmd is not None
        assert "-replace" not in cmd


class TestForgetKeptOnDestroy:
    """forget_kept_on_destroy drops opted-out addresses from state (#1349)."""

    ADDR = "tailscale_device_tags.fw_test_tags"

    def _run(
        self,
        runner: TerraformRunner,
        provider: MagicMock,
        addresses: list[str],
        *,
        init_ok: bool = True,
        state: list[str] | None = None,
        rm_ok: bool = True,
    ) -> tuple[Any, list[str] | None, Exception | None]:
        provider.get_state_addresses_kept_on_destroy.return_value = addresses
        err: Exception | None = None
        result: list[str] | None = None
        with (
            patch.object(runner, "initialize", return_value={"success": init_ok}) as init,
            patch.object(runner, "state_list", return_value=state or []) as slist,
            patch.object(runner, "state_rm", return_value=rm_ok) as rm,
        ):
            try:
                result = runner.forget_kept_on_destroy(provider, [])
            except TerraformError as e:
                err = e
        return SimpleNamespace(init=init, slist=slist, rm=rm), result, err

    def test_no_addresses_runs_nothing(self, runner: TerraformRunner, provider: MagicMock) -> None:
        m, result, err = self._run(runner, provider, [])
        assert result == [] and err is None
        m.init.assert_not_called()
        m.slist.assert_not_called()
        m.rm.assert_not_called()

    def test_address_in_state_is_removed(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        m, result, _ = self._run(runner, provider, [self.ADDR], state=[self.ADDR, "other.x"])
        assert result == [self.ADDR]
        m.rm.assert_called_once_with(provider.terraform_dir, self.ADDR)

    def test_address_not_in_state_is_skipped(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        m, result, _ = self._run(runner, provider, [self.ADDR], state=["other.x"])
        assert result == []
        m.rm.assert_not_called()

    def test_state_rm_failure_raises(self, runner: TerraformRunner, provider: MagicMock) -> None:
        _, _, err = self._run(runner, provider, [self.ADDR], state=[self.ADDR], rm_ok=False)
        assert isinstance(err, TerraformError)

    def test_init_failure_raises_before_state_list(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        m, _, err = self._run(runner, provider, [self.ADDR], init_ok=False)
        assert isinstance(err, TerraformError)
        m.slist.assert_not_called()

    @pytest.mark.parametrize(
        "make_provider",
        [
            pytest.param(lambda: MagicMock(spec=["terraform_dir"]), id="no-hook"),
            pytest.param(
                lambda: MagicMock(**{"get_state_addresses_kept_on_destroy.return_value": None}),
                id="hook-returns-none",
            ),
            pytest.param(
                lambda: MagicMock(
                    **{"get_state_addresses_kept_on_destroy.return_value": MagicMock()}
                ),
                id="hook-returns-non-list",
            ),
        ],
    )
    def test_pluggable_provider_without_list_hook_keeps_nothing(
        self, runner: TerraformRunner, make_provider: Any
    ) -> None:
        """A provider lacking the hook, or returning no list, leaves state alone."""
        with (
            patch.object(runner, "initialize") as init,
            patch.object(runner, "state_rm") as rm,
        ):
            assert runner.forget_kept_on_destroy(make_provider(), []) == []
        init.assert_not_called()
        rm.assert_not_called()


def _popen_process() -> MagicMock:
    """Build a finished fake process for the streamed apply/destroy path."""
    process = MagicMock()
    process.stdout = iter([])
    process.stderr = MagicMock()
    process.stderr.__iter__ = MagicMock(return_value=iter([]))
    process.returncode = 0
    process.wait.return_value = 0
    return process


class TestNonInteractive:
    """Terraform must never wait for input nobody can give (#1467)."""

    def test_init_is_non_interactive(self, runner: TerraformRunner, provider: MagicMock) -> None:
        """Init passes -input=false and closes stdin."""
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            runner.initialize(provider.terraform_dir)
        assert "-input=false" in mock_run.call_args[0][0]
        assert mock_run.call_args[1]["stdin"] == subprocess.DEVNULL

    def test_plan_is_non_interactive(self, runner: TerraformRunner, provider: MagicMock) -> None:
        """Plan passes -input=false and closes stdin."""
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            runner.plan(provider)
        plan_call = mock_run.call_args_list[-1]
        assert plan_call[0][0][1] == "plan"
        assert "-input=false" in plan_call[0][0]
        assert plan_call[1]["stdin"] == subprocess.DEVNULL

    @pytest.mark.parametrize("command", ["apply", "destroy"])
    def test_apply_and_destroy_are_non_interactive(
        self, runner: TerraformRunner, provider: MagicMock, command: str
    ) -> None:
        """Apply and destroy pass -input=false and close stdin."""
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
            patch("subprocess.Popen", return_value=_popen_process()) as mock_popen,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            getattr(runner, command)(provider, auto_approve=True)
        args = mock_popen.call_args[0][0]
        assert args[1] == command
        assert "-input=false" in args
        assert mock_popen.call_args[1]["stdin"] == subprocess.DEVNULL

    def test_other_commands_close_stdin_without_input_flag(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        """state list, validate, show and version reject -input, so only stdin is closed."""
        (provider.terraform_dir / "terraform.tfstate").write_text("{}")
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="{}", stderr="")
            runner.state_list(provider.terraform_dir)
            runner.state_rm(provider.terraform_dir, "null_resource.x")
            runner.validate_config(provider)
            runner.get_resource_ids(provider)
            runner.get_version()
        assert mock_run.call_count == 5
        for call in mock_run.call_args_list:
            assert "-input=false" not in call[0][0]
            assert call[1]["stdin"] == subprocess.DEVNULL


ORPHAN_TF = """resource "terraform_data" "ova_vm_fw_test_a" {
  triggers_replace = {
    vmid = "105"
  }
}
"""


def _show_json(orphan_vmid: str) -> str:
    return json.dumps(
        {
            "values": {
                "root_module": {
                    "resources": [
                        {
                            "address": "terraform_data.ova_vm_fw_test",
                            "mode": "managed",
                            "values": {"triggers_replace": {"vmid": orphan_vmid}},
                        }
                    ]
                }
            }
        }
    )


class TestOrphanCheck:
    """Orphaned state warning and VM id collision refusal (#1459)."""

    def _run(
        self,
        runner: TerraformRunner,
        provider: MagicMock,
        *,
        state: list[str],
        show: Any = None,
        tf: str = ORPHAN_TF,
        **kwargs: Any,
    ) -> tuple[MagicMock, MagicMock, MagicMock]:
        """Plan with terraform mocked; return (run, state_list, console) mocks."""
        provider.name = "proxmox"
        (provider.terraform_dir / "main.tf").write_text(tf)
        (provider.terraform_dir / ".terraform").mkdir(exist_ok=True)

        def fake_run(cmd: list[str], **_: Any) -> Any:
            if "show" in cmd:
                if isinstance(show, Exception):
                    raise show
                return SimpleNamespace(returncode=0, stdout=show or "{}", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        console = MagicMock()
        runner.console = console
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch.object(runner, "state_list", return_value=state) as state_list,
            patch("subprocess.run", side_effect=fake_run) as mock_run,
        ):
            runner.plan(provider, **kwargs)
        return mock_run, state_list, console

    @staticmethod
    def _shown(mock_run: MagicMock) -> bool:
        return any("show" in c.args[0] for c in mock_run.call_args_list)

    @staticmethod
    def _planned(mock_run: MagicMock) -> bool:
        return any("plan" in c.args[0] for c in mock_run.call_args_list)

    @pytest.mark.parametrize("filtered", [True, False])
    def test_collision_refused(
        self, runner: TerraformRunner, provider: MagicMock, filtered: bool
    ) -> None:
        extra: dict[str, Any] = {"target_resources": ["fw-test-a"]} if filtered else {}
        with pytest.raises(OrphanedResourceConflictError) as exc:
            self._run(
                runner,
                provider,
                state=["terraform_data.ova_vm_fw_test"],
                show=_show_json("105"),
                report_orphans=True,
                env_name="dev",
                **extra,
            )
        msg = str(exc.value)
        assert "terraform_data.ova_vm_fw_test_a" in msg
        assert "terraform_data.ova_vm_fw_test" in msg
        assert "105" in msg
        assert "foundry infra destroy --env dev -p" in msg

    @pytest.mark.parametrize("filtered", [True, False])
    def test_different_vmid_warns_only(
        self, runner: TerraformRunner, provider: MagicMock, filtered: bool
    ) -> None:
        extra: dict[str, Any] = {"target_resources": ["fw-test-a"]} if filtered else {}
        mock_run, _, console = self._run(
            runner,
            provider,
            state=["terraform_data.ova_vm_fw_test"],
            show=_show_json("106"),
            report_orphans=True,
            env_name="dev",
            **extra,
        )
        text = str(console.print.call_args_list)
        assert "terraform_data.ova_vm_fw_test" in text
        assert ("leaves them in place" if filtered else "destroys them") in text
        assert self._planned(mock_run)

    def test_new_resource_outside_targets_warns_only(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        tf = ORPHAN_TF + 'resource "terraform_data" "ova_vm_web_01" {\n}\n'
        mock_run, _, console = self._run(
            runner,
            provider,
            state=["terraform_data.ova_vm_fw_test", "terraform_data.ova_vm_web_01"],
            show=_show_json("105"),
            tf=tf,
            target_resources=["web-01"],
            report_orphans=True,
            env_name="dev",
        )
        assert "terraform_data.ova_vm_fw_test" in str(console.print.call_args_list)
        assert not self._shown(mock_run)
        assert self._planned(mock_run)

    def test_default_is_silent(self, runner: TerraformRunner, provider: MagicMock) -> None:
        mock_run, _, console = self._run(
            runner, provider, state=["terraform_data.ova_vm_fw_test"], show=_show_json("105")
        )
        assert not self._shown(mock_run)
        assert "no package declares" not in str(console.print.call_args_list)
        assert self._planned(mock_run)

    def test_no_orphans_no_show(self, runner: TerraformRunner, provider: MagicMock) -> None:
        mock_run, _, console = self._run(
            runner, provider, state=["terraform_data.ova_vm_fw_test_a"], report_orphans=True
        )
        assert not self._shown(mock_run)
        assert "no package declares" not in str(console.print.call_args_list)

    def test_orphans_without_new_vmid_resources_no_show(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        mock_run, _, _ = self._run(
            runner,
            provider,
            state=["terraform_data.ova_vm_fw_test", "terraform_data.ova_vm_fw_test_a"],
            report_orphans=True,
        )
        assert not self._shown(mock_run)

    @pytest.mark.parametrize(
        "show",
        [subprocess.CalledProcessError(1, "terraform"), "not json"],
        ids=["exit", "invalid-json"],
    )
    def test_show_failure_keeps_warning(
        self, runner: TerraformRunner, provider: MagicMock, show: Any
    ) -> None:
        mock_run, _, console = self._run(
            runner,
            provider,
            state=["terraform_data.ova_vm_fw_test"],
            show=show,
            report_orphans=True,
        )
        assert "terraform_data.ova_vm_fw_test" in str(console.print.call_args_list)
        assert self._planned(mock_run)

    def test_sdn_orphans_already_targeted_not_listed(
        self, runner: TerraformRunner, provider: MagicMock
    ) -> None:
        tf = ORPHAN_TF + 'resource "proxmox_sdn_applier" "apply" {\n}\n'
        _, _, console = self._run(
            runner,
            provider,
            state=["proxmox_sdn_zone_vxlan.old", "proxmox_sdn_applier.apply"],
            tf=tf,
            target_resources=["fw-test-a"],
            report_orphans=True,
        )
        assert "no package declares" not in str(console.print.call_args_list)

    def test_state_listed_once(self, runner: TerraformRunner, provider: MagicMock) -> None:
        _, state_list, _ = self._run(
            runner, provider, state=["terraform_data.ova_vm_fw_test"], report_orphans=True
        )
        assert state_list.call_count == 1


def _state_with_resources(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "resources": [
                    {"mode": "managed", "type": "t_a", "name": "x", "instances": [{}]},
                    {"mode": "data", "type": "t_d", "name": "y", "instances": [{}]},
                    {
                        "module": "module.m",
                        "mode": "managed",
                        "type": "t_a",
                        "name": "z",
                        "instances": [{"index_key": 0}, {"index_key": "k"}],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )


def _layout(tmp_path: Path) -> Path:
    """Return generated/<env>/terraform/<provider> with a backend.tf."""
    wd = tmp_path / "generated" / "prod" / "terraform" / "pve"
    wd.mkdir(parents=True)
    (wd / "backend.tf").write_text('terraform { backend "s3" {} }\n')
    return wd


def test_local_state_addresses_formats_each_kind(tmp_path: Path) -> None:
    _state_with_resources(tmp_path / "terraform.tfstate")
    assert TerraformRunner.local_state_addresses(tmp_path) == sorted(
        ["t_a.x", "data.t_d.y", "module.m.t_a.z[0]", 'module.m.t_a.z["k"]']
    )


def test_local_state_addresses_missing_and_empty(tmp_path: Path) -> None:
    assert TerraformRunner.local_state_addresses(tmp_path) == []
    (tmp_path / "terraform.tfstate").write_text("")
    assert TerraformRunner.local_state_addresses(tmp_path) == []


def test_local_state_addresses_invalid_json_raises(tmp_path: Path) -> None:
    (tmp_path / "terraform.tfstate").write_text("{not json")
    with pytest.raises(TerraformError):
        TerraformRunner.local_state_addresses(tmp_path)


def test_recorded_backend_type(tmp_path: Path) -> None:
    assert TerraformRunner.recorded_backend_type(tmp_path) is None
    (tmp_path / ".terraform").mkdir()
    recorded = tmp_path / ".terraform" / "terraform.tfstate"
    recorded.write_text("{bad")
    assert TerraformRunner.recorded_backend_type(tmp_path) is None
    recorded.write_text(json.dumps({"backend": {"type": "s3"}}))
    assert TerraformRunner.recorded_backend_type(tmp_path) == "s3"


@pytest.mark.parametrize("recorded", ["local", None])
def test_initialize_refuses_silent_switch_with_local_state(
    runner: TerraformRunner, tmp_path: Path, recorded: str | None
) -> None:
    wd = _layout(tmp_path)
    _state_with_resources(wd / "terraform.tfstate")
    if recorded:
        (wd / ".terraform").mkdir()
        (wd / ".terraform" / "terraform.tfstate").write_text(
            json.dumps({"backend": {"type": recorded}})
        )
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        result = runner.initialize(wd)
    assert not result["success"]
    assert "foundry state backend migrate --env prod" in result["error"]
    mock_run.assert_not_called()


def test_initialize_refuses_unreadable_local_state(runner: TerraformRunner, tmp_path: Path) -> None:
    wd = _layout(tmp_path)
    (wd / "terraform.tfstate").write_text("{broken")
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        result = runner.initialize(wd)
    assert not result["success"]
    mock_run.assert_not_called()


def test_initialize_reconfigures_when_local_state_is_empty(
    runner: TerraformRunner, tmp_path: Path
) -> None:
    wd = _layout(tmp_path)
    (wd / ".terraform").mkdir()
    (wd / ".terraform" / "terraform.tfstate").write_text(json.dumps({"backend": {"type": "local"}}))
    (wd / "terraform.tfstate").write_text(json.dumps({"resources": []}))
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        result = runner.initialize(wd)
    assert result["success"]
    assert "-reconfigure" in mock_run.call_args[0][0]


def test_plan_is_refused_by_the_guard(
    runner: TerraformRunner, provider: MagicMock, tmp_path: Path
) -> None:
    wd = _layout(tmp_path)
    _state_with_resources(wd / "terraform.tfstate")
    provider.terraform_dir = wd
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        result = runner.plan(provider)
    assert not result["success"]
    assert "state backend migrate" in str(result.get("error"))
    mock_run.assert_not_called()


def test_initialize_migrate_state_force_copy_bypasses_guard(
    runner: TerraformRunner, tmp_path: Path
) -> None:
    wd = _layout(tmp_path)
    _state_with_resources(wd / "terraform.tfstate")
    with (
        patch("shutil.which", return_value="/usr/bin/terraform"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        result = runner.initialize(wd, migrate_state=True, force_copy=True)
    assert result["success"]
    args = mock_run.call_args[0][0]
    assert "-migrate-state" in args
    assert "-force-copy" in args


class TestStateFileCommands:
    """state_pull, state_push and state_mv_files (#1862)."""

    @staticmethod
    def _ok(stdout: str = "") -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    def test_state_pull_returns_stdout(self, runner: TerraformRunner, tmp_path: Path) -> None:
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", return_value=self._ok('{"serial": 1}')) as mock_run,
        ):
            assert runner.state_pull(tmp_path) == '{"serial": 1}'
        assert mock_run.call_args[0][0] == ["/usr/bin/terraform", "state", "pull"]
        assert mock_run.call_args[1]["cwd"] == tmp_path
        assert mock_run.call_args[1]["stdin"] == subprocess.DEVNULL

    def test_state_push_passes_the_file(self, runner: TerraformRunner, tmp_path: Path) -> None:
        state_file = tmp_path / "push.tfstate"
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", return_value=self._ok()) as mock_run,
        ):
            runner.state_push(tmp_path, state_file)
        assert mock_run.call_args[0][0] == [
            "/usr/bin/terraform",
            "state",
            "push",
            str(state_file),
        ]

    def test_state_mv_files_runs_once_per_address(
        self, runner: TerraformRunner, tmp_path: Path
    ) -> None:
        src, dst = tmp_path / "s.tfstate", tmp_path / "d.tfstate"
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", return_value=self._ok()) as mock_run,
        ):
            runner.state_mv_files(src, dst, ["a.one", "a.two"], tmp_path)
        assert mock_run.call_count == 2
        assert mock_run.call_args_list[0][0][0] == [
            "/usr/bin/terraform",
            "state",
            "mv",
            f"-state={src}",
            f"-state-out={dst}",
            "a.one",
            "a.one",
        ]
        assert mock_run.call_args_list[1][0][0][-1] == "a.two"
        assert mock_run.call_args_list[0][1]["cwd"] == tmp_path

    @pytest.mark.parametrize("command", ["pull", "push", "mv"])
    def test_failures_raise_terraform_error(
        self, runner: TerraformRunner, tmp_path: Path, command: str
    ) -> None:
        error = subprocess.CalledProcessError(1, "terraform", stderr="backend unreachable")
        with (
            patch("shutil.which", return_value="/usr/bin/terraform"),
            patch("subprocess.run", side_effect=error),
            pytest.raises(TerraformError, match="backend unreachable"),
        ):
            if command == "pull":
                runner.state_pull(tmp_path)
            elif command == "push":
                runner.state_push(tmp_path, tmp_path / "f")
            else:
                runner.state_mv_files(tmp_path / "a", tmp_path / "b", ["x.y"], tmp_path)
