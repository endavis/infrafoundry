"""Tests for the local-to-remote Terraform state migrator (#1794)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from infrafoundry.core.backend_migration import BackendMigrator
from infrafoundry.core.config.backend_config import BackendConfig
from infrafoundry.core.runners.terraform_runner import TerraformRunner


def _backend() -> BackendConfig:
    return BackendConfig(
        type="s3",  # type: ignore[arg-type]
        s3={"bucket": "example-tfstate", "key": "prod/terraform.tfstate", "region": "r"},  # type: ignore[arg-type]
    )


def _provider(tmp_path: Path, pid: str, peers: set[str], resources: int = 2) -> MagicMock:
    tf_dir = tmp_path / pid / "terraform"
    tf_dir.mkdir(parents=True)
    if resources:
        (tf_dir / "terraform.tfstate").write_text(
            json.dumps(
                {
                    "resources": [
                        {"mode": "managed", "type": "t", "name": f"r{i}", "instances": [{}]}
                        for i in range(resources)
                    ]
                }
            )
        )
    provider = MagicMock()
    provider.terraform_dir = tf_dir
    provider.backend_peer_ids = frozenset(peers)
    provider.render_backend.return_value = True
    return provider


def _runner(state_list: list[str] | None = None, init_ok: bool = True) -> MagicMock:
    runner = MagicMock(spec=TerraformRunner)
    runner.recorded_backend_type.side_effect = TerraformRunner.recorded_backend_type
    runner.local_state_addresses.side_effect = TerraformRunner.local_state_addresses
    runner.initialize.return_value = (
        {"success": True, "output": ""}
        if init_ok
        else {"success": False, "error": "init exploded", "output": "details"}
    )
    runner.state_list.return_value = state_list if state_list is not None else ["t.r0", "t.r1"]
    return runner


def _migrator(runner: Any) -> BackendMigrator:
    return BackendMigrator(runner, Console(quiet=True))


def test_migrates_backs_up_and_removes_local_state(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"})
    original = (provider.terraform_dir / "terraform.tfstate").read_text()
    runner = _runner()
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=False)
    assert result.status == "migrated"
    assert result.resources == 2
    assert result.location == "prod/terraform.tfstate"
    assert result.backup is not None
    assert result.backup.read_text() == original
    assert ".pre-migrate-" in result.backup.name
    assert not (provider.terraform_dir / "terraform.tfstate").exists()
    provider.render_backend.assert_called_once()
    runner.initialize.assert_called_once_with(
        provider.terraform_dir, migrate_state=True, force_copy=True
    )


def test_skips_provider_without_local_state(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"}, resources=0)
    runner = _runner()
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=False)
    assert result.status == "skipped"
    assert result.detail == "no local state"
    runner.initialize.assert_not_called()


def test_dry_run_reports_zero_resource_state_file(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"}, resources=0)
    (provider.terraform_dir / "terraform.tfstate").write_text(
        json.dumps({"resources": [], "outputs": {"x": {"value": 1}}})
    )
    runner = _runner()
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=True)
    assert result.status == "would_migrate"
    assert result.resources == 0
    runner.initialize.assert_not_called()


def test_migrates_zero_resource_state_file(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"}, resources=0)
    state_file = provider.terraform_dir / "terraform.tfstate"
    state_file.write_text(json.dumps({"resources": [], "outputs": {"x": {"value": 1}}}))
    runner = _runner(state_list=[])
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=False)
    assert result.status == "migrated"
    assert result.resources == 0
    assert result.backup is not None
    assert result.backup.exists()
    assert not state_file.exists()
    runner.initialize.assert_called_once()


def test_skips_provider_already_on_remote_backend(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"})
    (provider.terraform_dir / ".terraform").mkdir()
    (provider.terraform_dir / ".terraform" / "terraform.tfstate").write_text(
        json.dumps({"backend": {"type": "s3"}})
    )
    runner = _runner()
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=False)
    assert result.status == "skipped"
    assert result.detail == "already on s3 backend"
    runner.initialize.assert_not_called()


def test_init_failure_stops_the_run(tmp_path: Path) -> None:
    first = _provider(tmp_path, "a", {"a", "b"})
    second = _provider(tmp_path, "b", {"a", "b"})
    runner = _runner(init_ok=False)
    results = _migrator(runner).run({"a": first, "b": second}, _backend(), dry_run=False)
    assert [r.provider_id for r in results] == ["a"]
    assert results[0].status == "failed"
    assert "init exploded" in results[0].detail
    second.render_backend.assert_not_called()
    assert runner.initialize.call_count == 1
    assert (first.terraform_dir / "terraform.tfstate").exists()


def test_verification_mismatch_keeps_local_state(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"})
    runner = _runner(state_list=["t.r0", "t.extra"])
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=False)
    assert result.status == "failed"
    assert "t.r1" in result.detail
    assert "t.extra" in result.detail
    assert (provider.terraform_dir / "terraform.tfstate").exists()
    assert result.backup is not None
    assert result.backup.exists()


def test_render_failure_is_reported_before_any_change(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"})
    provider.render_backend.return_value = False
    runner = _runner()
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=False)
    assert result.status == "failed"
    runner.initialize.assert_not_called()
    assert list(provider.terraform_dir.glob("*.backup")) == []


def test_unreadable_local_state_fails(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve"}, resources=0)
    (provider.terraform_dir / "terraform.tfstate").write_text("{broken")
    runner = _runner()
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=False)
    assert result.status == "failed"
    runner.initialize.assert_not_called()


@pytest.mark.parametrize(("peers", "expected"), [({"pve"}, "prod/terraform.tfstate")])
def test_dry_run_touches_nothing(tmp_path: Path, peers: set[str], expected: str) -> None:
    provider = _provider(tmp_path, "pve", peers)
    runner = _runner()
    (result,) = _migrator(runner).run({"pve": provider}, _backend(), dry_run=True)
    assert result.status == "would_migrate"
    assert result.resources == 2
    assert result.location == expected
    provider.render_backend.assert_not_called()
    runner.initialize.assert_not_called()
    assert (provider.terraform_dir / "terraform.tfstate").exists()
    assert list(provider.terraform_dir.glob("*.backup")) == []


def test_dry_run_location_includes_provider_id_with_peers(tmp_path: Path) -> None:
    provider = _provider(tmp_path, "pve", {"pve", "other"})
    (result,) = _migrator(_runner()).run({"pve": provider}, _backend(), dry_run=True)
    assert result.location is not None
    assert "pve" in result.location
