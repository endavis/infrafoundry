"""Unit tests for the backup config validator (#2103)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox.validators.backup_config_validator import (
    BackupConfigValidator,
    schedule_problem,
)
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext

BLOCK: dict[str, Any] = {"storage": "backup-store", "schedule": "02:00"}


def _run(
    vms: list[ResourceConfig] | None = None,
    containers: list[ResourceConfig] | None = None,
    storage: list[ResourceConfig] | None = None,
) -> list[str]:
    report = ValidationReport()
    BackupConfigValidator(report).validate(
        ProxmoxConfigContext(vms=vms or [], containers=containers or [], storage=storage or [])
    )
    assert all(r.level == ValidationLevel.ERROR for r in report.results if not r.passed)
    return [r.message for r in report.results if not r.passed]


def _vm(**config: Any) -> ResourceConfig:
    return ResourceConfig(name="app-server", type="vm", provider="proxmox", config=config)


def _ct(**config: Any) -> ResourceConfig:
    return ResourceConfig(name="web", type="container", provider="proxmox", config=config)


class TestBackupKey:
    """The ``backup`` key of a VM or a container."""

    @pytest.mark.parametrize("config", [{}, {"backup": None}, {"vmid": 1, "backup": False}])
    def test_valid_or_absent(self, config: dict[str, Any]) -> None:
        assert _run(vms=[_vm(**config)]) == []

    def test_a_valid_block_on_a_vm_and_a_container(self) -> None:
        errors = _run(vms=[_vm(vmid=1, backup=BLOCK)], containers=[_ct(ctid=2, backup=BLOCK)])

        assert errors == []

    def test_true_is_an_error(self) -> None:
        errors = _run(vms=[_vm(vmid=1, backup=True)])

        assert len(errors) == 1
        assert "backup: true" in errors[0]

    def test_every_problem_is_reported(self) -> None:
        errors = _run(vms=[_vm(backup={"mode": "fast", "extra": 1})])

        assert len(errors) == 5  # id, extra, storage, schedule, mode

    def test_a_container_needs_ctid(self) -> None:
        errors = _run(containers=[_ct(vmid=2, backup=BLOCK)])

        assert any("needs ctid" in e for e in errors)

    def test_bad_schedule(self) -> None:
        errors = _run(vms=[_vm(vmid=1, backup={**BLOCK, "schedule": "25:00"})])

        assert len(errors) == 1
        assert "backup.schedule" in errors[0]

    def test_a_declared_storage_without_backup_content(self) -> None:
        store = ResourceConfig(
            name="backup-store",
            type="storage",
            provider="proxmox",
            config={"name": "backup-store", "content_types": ["iso"]},
        )

        errors = _run(vms=[_vm(vmid=1, backup=BLOCK)], storage=[store])

        assert any("without 'backup'" in e for e in errors)

    def test_a_declared_storage_with_backup_content(self) -> None:
        store = ResourceConfig(
            name="backup-store",
            type="storage",
            provider="proxmox",
            config={"name": "backup-store", "content_types": ["iso", "backup"]},
        )

        assert _run(vms=[_vm(vmid=1, backup=BLOCK)], storage=[store]) == []

    def test_a_storage_that_is_not_declared_is_left_to_the_live_check(self) -> None:
        assert _run(vms=[_vm(vmid=1, backup=BLOCK)]) == []


class TestSchedule:
    """The calendar-event grammar, with Proxmox as the final judge."""

    @pytest.mark.parametrize(
        "schedule",
        [
            "02:00",
            "sat 18:15",
            "mon..fri 02:30",
            "mon,wed,fri 01:00",
            "*/15",
            "30",
            "daily",
            "Weekly",
            "*:0/30",
            "mon..fri */2:00",
            "*-1 03:00",
            "2030-06-01 04:00",
            "sun 1-15 12:00:30",
            "8,10,12:00",
        ],
    )
    def test_accepted(self, schedule: str) -> None:
        assert schedule_problem(schedule) is None

    @pytest.mark.parametrize(
        "schedule",
        [
            "",
            "   ",
            "25:00",
            "02:61",
            "someday 02:00",
            "02:00 mon",
            "mon mon 02:00",
            "*/0",
            "60",
            "13-1 02:00",
            "1-32 02:00",
            "5..1:00",
            "mon..fri..sun 02:00",
            "hello",
            "02:00:00:00",
        ],
    )
    def test_rejected(self, schedule: str) -> None:
        assert schedule_problem(schedule)
