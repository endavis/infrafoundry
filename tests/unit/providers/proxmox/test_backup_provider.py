"""ProxmoxProvider entry points of the backup runner (#2103)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import SchemaValidationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox import ProxmoxProvider

BLOCK = {"storage": "backup-store", "schedule": "02:00"}


@pytest.fixture
def provider(tmp_path: Path) -> ProxmoxProvider:
    p = ProxmoxProvider(tmp_path, tmp_path / "generated")
    p.set_environment("lab")
    return p


def _res(res_name: str, type_: str = "vm", **config: Any) -> ResourceConfig:
    return ResourceConfig(name=res_name, type=type_, provider="proxmox", config=config)


class TestInputs:
    """Guests in scope, recorded guests and declared storages."""

    def test_scope_and_storages(self) -> None:
        resources = [
            _res("a", vmid=1, backup=False),
            _res("b", "container", ctid=2),
            _res("c", vmid=3),
            _res("backup-store", "storage", name="backup-store", content_types=["backup"]),
            _res("iso-store", "storage", name="iso-store", content_types=["iso"]),
        ]

        guests, managed, storages = ProxmoxProvider._backup_inputs(resources, ["a", "b"])

        assert [g.name for g in guests] == ["a", "b"]
        assert managed == []
        assert storages == {"backup-store"}

    def test_recorded_guests_are_cut_to_the_targets_and_malformed_rows_are_skipped(self) -> None:
        rows = {
            "vm": [_res("a", vmid=1, backup=False), _res("z", vmid=9, backup=False)],
            "container": [_res("bad", "container", ctid=2, backup=True)],
        }

        _guests, managed, _storages = ProxmoxProvider._backup_inputs([], ["a", "bad"], rows)

        assert [g.name for g in managed] == ["a"]

    def test_a_malformed_guest_in_scope_raises(self) -> None:
        with pytest.raises(ValueError, match="backup: true"):
            ProxmoxProvider._backup_inputs([_res("a", vmid=1, backup=True)], None)


class TestGate:
    """No API client is built unless a guest or a recorded guest has ``backup``."""

    def test_plan_without_backup_makes_no_client(self, provider: ProxmoxProvider) -> None:
        with patch.object(ProxmoxProvider, "_api_client", side_effect=AssertionError):
            plan = provider.backup_plan("lab", [_res("a", vmid=1)])

        assert not plan.has_changes

    def test_a_recorded_backup_opens_the_gate(self, provider: ProxmoxProvider) -> None:
        recorded = {"vm": [_res("a", vmid=1, backup=False)]}
        client = MagicMock()
        client.get_json.return_value = {"data": []}
        with patch.object(ProxmoxProvider, "_api_client", return_value=client):
            provider.backup_plan("lab", [_res("a", vmid=1)], managed_resources=recorded)

        client.get_json.assert_any_call("cluster/backup")

    def test_destroy_ignores_recorded_rows(self, provider: ProxmoxProvider) -> None:
        with patch.object(ProxmoxProvider, "_api_client", side_effect=AssertionError):
            result = provider.backup_destroy("lab", [_res("a", vmid=1)])

        assert result.success


class TestValidation:
    """Terraform generation rejects a malformed ``backup`` key."""

    @pytest.mark.parametrize("backup", [True, {"storage": "s"}, {**BLOCK, "mode": "fast"}])
    def test_generate_terraform_rejects_it(self, provider: ProxmoxProvider, backup: Any) -> None:
        guest = _res("a", vmid=1, target_node="pve1", backup=backup)

        with pytest.raises(SchemaValidationError, match="backup"):
            provider.generate_terraform([guest])
