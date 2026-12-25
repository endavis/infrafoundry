"""Unit tests for the declared guest ``backup`` and the job markers (#2103)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.backup.spec import (
    BackupSpec,
    GuestBackup,
    backup_problems,
    build_comment,
    guest_from_resource,
    own_job_id,
    parse_comment,
)

BLOCK: dict[str, Any] = {"storage": "backup-store", "schedule": "02:00"}


def _vm(name: str = "app-server", **config: Any) -> ResourceConfig:
    return ResourceConfig(name=name, type="vm", provider="proxmox", config=config)


def _ct(name: str = "web", **config: Any) -> ResourceConfig:
    return ResourceConfig(name=name, type="container", provider="proxmox", config=config)


class TestGuestFromResource:
    """Every guest kind gives the right ID and node."""

    @pytest.mark.parametrize(
        "resource",
        [
            _vm(vmid=101, target_node="pve1", backup=BLOCK),
            _vm(vmid="101", target_node="pve1", backup=BLOCK),
            _vm(vmid=101, target_node="pve1", clone=100, backup=BLOCK),
            _vm(vmid=101, target_node="pve1", ova_source="app.ova", backup=BLOCK),
            _vm(vmid=101, target_node="pve1", import_id="local:img/disk.qcow2", backup=BLOCK),
        ],
    )
    def test_vm_kinds_use_vmid(self, resource: ResourceConfig) -> None:
        guest = guest_from_resource(resource)

        assert (guest.kind, guest.vmid, guest.node) == ("vm", 101, "pve1")
        assert isinstance(guest.backup, BackupSpec)

    @pytest.mark.parametrize(
        "extra",
        [{}, {"clone": {"vm_id": 100}}, {"template": True}],
    )
    def test_container_kinds_use_ctid(self, extra: dict[str, Any]) -> None:
        guest = guest_from_resource(_ct(ctid=201, target_node="pve2", backup=BLOCK, **extra))

        assert (guest.kind, guest.vmid, guest.node) == ("container", 201, "pve2")

    def test_block_fields_and_defaults(self) -> None:
        guest = guest_from_resource(_vm(vmid=101, backup={**BLOCK, "schedule": "sat  18:15"}))

        assert guest.backup == BackupSpec("backup-store", "sat 18:15", "snapshot", ())

    def test_retention_is_sorted_and_zero_counts_are_left_out(self) -> None:
        retention = {"keep_last": 3, "keep_daily": 7, "keep_weekly": 0}
        guest = guest_from_resource(_vm(vmid=101, backup={**BLOCK, "retention": retention}))

        assert isinstance(guest.backup, BackupSpec)
        assert guest.backup.retention == (("keep-daily", 7), ("keep-last", 3))
        assert guest.backup.prune_backups == "keep-daily=7,keep-last=3"

    def test_false_is_excluded(self) -> None:
        assert guest_from_resource(_vm(vmid=101, backup=False)).backup is False

    @pytest.mark.parametrize("config", [{}, {"backup": None}])
    def test_null_and_absent_behave_the_same(self, config: dict[str, Any]) -> None:
        guest = guest_from_resource(_vm(vmid=101, **config))

        assert guest.backup is None

    def test_a_guest_without_the_key_needs_no_id(self) -> None:
        assert guest_from_resource(_vm()) == GuestBackup("app-server", "vm", None, None, None)

    def test_malformed_key_raises_naming_the_guest(self) -> None:
        with pytest.raises(ValueError, match=r"vm 'app-server'.*unknown backup key 'nope'"):
            guest_from_resource(_vm(vmid=101, backup={**BLOCK, "nope": 1}))


class TestBackupProblems:
    """What is an error."""

    def test_true_is_an_error(self) -> None:
        assert any("true" in p for p in backup_problems({"vmid": 1, "backup": True}, "vm"))

    @pytest.mark.parametrize("value", ["yes", 5, ["a"]])
    def test_other_types_are_errors(self, value: Any) -> None:
        assert backup_problems({"vmid": 1, "backup": value}, "vm") == [
            "backup must be false or a mapping"
        ]

    @pytest.mark.parametrize("missing", ["storage", "schedule"])
    def test_required_keys(self, missing: str) -> None:
        block = {k: v for k, v in BLOCK.items() if k != missing}

        problems = backup_problems({"vmid": 1, "backup": block}, "vm")

        assert any(f"backup.{missing} is required" in p for p in problems)

    def test_unknown_mode(self) -> None:
        problems = backup_problems({"vmid": 1, "backup": {**BLOCK, "mode": "fast"}}, "vm")

        assert any("backup.mode" in p for p in problems)

    @pytest.mark.parametrize("mode", ["snapshot", "suspend", "stop"])
    def test_modes(self, mode: str) -> None:
        assert backup_problems({"vmid": 1, "backup": {**BLOCK, "mode": mode}}, "vm") == []

    @pytest.mark.parametrize(
        "retention",
        [{}, {"keep_last": -1}, {"keep_last": True}, {"keep_last": "3"}, {"keep_last": 0}],
    )
    def test_bad_retention(self, retention: Any) -> None:
        problems = backup_problems({"vmid": 1, "backup": {**BLOCK, "retention": retention}}, "vm")

        assert problems

    def test_unknown_retention_key(self) -> None:
        retention = {"keep_last": 1, "keep_forever": 1}

        problems = backup_problems({"vmid": 1, "backup": {**BLOCK, "retention": retention}}, "vm")

        assert problems == ["unknown backup.retention key 'keep_forever'"]

    @pytest.mark.parametrize(("kind", "key"), [("vm", "vmid"), ("container", "ctid")])
    @pytest.mark.parametrize("value", [BLOCK, False])
    def test_a_missing_id_is_an_error(self, kind: Any, key: str, value: Any) -> None:
        problems = backup_problems({"backup": value}, kind)

        assert any(f"needs {key}" in p for p in problems)

    def test_a_vm_does_not_use_ctid(self) -> None:
        assert backup_problems({"ctid": 1, "backup": BLOCK}, "vm")

    @pytest.mark.parametrize("vmid", [True, 0, -3, "x1", None])
    def test_an_invalid_id_is_an_error(self, vmid: Any) -> None:
        assert backup_problems({"vmid": vmid, "backup": BLOCK}, "vm")


class TestJobMarkers:
    """The job ID and comment round-trip; damage is not parsed as another environment."""

    def test_job_id(self) -> None:
        assert own_job_id(101) == "infrafoundry-101"

    def test_comment_round_trips(self) -> None:
        guest = GuestBackup("app-server", "vm", 101, None, False)

        parsed = parse_comment(build_comment("lab", guest))

        assert parsed is not None
        assert (parsed.env, parsed.guest) == ("lab", "vm/app-server")

    @pytest.mark.parametrize(
        "comment",
        [
            "",
            None,
            "nightly backup",
            "managed-by=infrafoundry env=lab",
            "managed-by=infrafoundry env=lab guest=disk/x",
            "managed-by=infrafoundry env=lab guest=vm/a b",
            "managed-by=other env=lab guest=vm/a",
        ],
    )
    def test_damaged_comments_do_not_parse(self, comment: str | None) -> None:
        assert parse_comment(comment) is None
