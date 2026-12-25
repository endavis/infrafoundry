"""Unit tests for the guest backup plan (#2103)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.providers.proxmox.backup.plan import (
    BackupPlan,
    ExcludeChange,
    JobCreate,
    JobUpdate,
    LiveGuest,
    LiveJob,
    build_backup_plan,
    create_params,
    parse_prune,
    parse_vmid_list,
    update_params,
)
from infrafoundry.providers.proxmox.backup.spec import (
    BackupSpec,
    GuestBackup,
    build_comment,
)

SPEC = BackupSpec("backup-store", "02:00", "snapshot", (("keep-daily", 7), ("keep-last", 3)))
APP = GuestBackup("app-server", "vm", 101, "pve1", SPEC)
DB = GuestBackup("db-server", "vm", 102, "pve1", False)
WEB = GuestBackup("web", "container", 201, "pve1", None)
GUESTS = {
    101: LiveGuest(101, "pve1", "app-server"),
    102: LiveGuest(102, "pve1", "db-server"),
    201: LiveGuest(201, "pve1", "web"),
}


def own_job(guest: GuestBackup = APP, env: str = "lab", **overrides: Any) -> LiveJob:
    """A live own job that matches ``APP``'s declaration."""
    assert guest.vmid is not None
    fields: dict[str, Any] = {
        "id": f"infrafoundry-{guest.vmid}",
        "vmids": frozenset({guest.vmid}),
        "storage": "backup-store",
        "schedule": "02:00",
        "mode": "snapshot",
        "prune": (("keep-daily", 7), ("keep-last", 3)),
        "comment": build_comment(env, guest),
    }
    return LiveJob(**{**fields, **overrides})


def all_job(job_id: str = "hand-made", **overrides: Any) -> LiveJob:
    """A hand-made job that covers all guests."""
    return LiveJob(id=job_id, all=True, storage="elsewhere", schedule="sun 01:00", **overrides)


def plan_for(
    guests: list[GuestBackup],
    jobs: list[LiveJob],
    managed: list[GuestBackup] | None = None,
    **options: Any,
) -> BackupPlan:
    return build_backup_plan("lab", guests, managed or [], jobs, GUESTS, **options)


class TestParsing:
    """Live values come as strings, integers or mappings."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("101", {101}),
            ("101, 102", {101, 102}),
            ("101 102", {101, 102}),
            ("101;102", {101, 102}),
            (101, {101}),
            ("", set()),
            (None, set()),
        ],
    )
    def test_vmid_list(self, raw: Any, expected: set[int]) -> None:
        assert parse_vmid_list(raw) == frozenset(expected)

    @pytest.mark.parametrize(
        "raw",
        [
            "keep-last=3,keep-daily=7",
            {"keep-daily": "7", "keep-last": 3},
            "keep-last=3,keep-daily=7,keep-hourly=0",
        ],
    )
    def test_prune_as_string_or_mapping(self, raw: Any) -> None:
        assert parse_prune(raw) == (("keep-daily", 7), ("keep-last", 3))

    def test_missing_enabled_means_enabled(self) -> None:
        job = LiveJob.from_api({"id": "j"})

        assert job is not None
        assert job.enabled is True

    @pytest.mark.parametrize(("raw", "enabled"), [(0, False), ("0", False), (1, True)])
    def test_enabled(self, raw: Any, enabled: bool) -> None:
        job = LiveJob.from_api({"id": "j", "enabled": raw})

        assert job is not None
        assert job.enabled is enabled

    def test_a_job_without_id_is_ignored(self) -> None:
        assert LiveJob.from_api({"vmid": "1"}) is None


class TestOwnJob:
    """A guest with a ``backup:`` block gets its own job."""

    def test_new_block_gives_one_create_with_the_contract_fields(self) -> None:
        plan = plan_for([APP], [])

        assert plan.creates == [
            JobCreate("infrafoundry-101", "vm/app-server", 101, SPEC, build_comment("lab", APP))
        ]
        assert create_params(plan.creates[0]) == {
            "id": "infrafoundry-101",
            "vmid": "101",
            "storage": "backup-store",
            "schedule": "02:00",
            "mode": "snapshot",
            "enabled": "1",
            "compress": "zstd",
            "comment": "managed-by=infrafoundry env=lab guest=vm/app-server",
            "prune-backups": "keep-daily=7,keep-last=3",
        }
        assert plan.counts == {"create": 1, "update": 0, "delete": 0}

    def test_no_retention_sends_no_prune_backups(self) -> None:
        guest = GuestBackup("app-server", "vm", 101, "pve1", BackupSpec("s", "daily"))

        plan = plan_for([guest], [])

        assert "prune-backups" not in create_params(plan.creates[0])

    @pytest.mark.parametrize("prune", [(("keep-daily", 7), ("keep-last", 3))])
    def test_same_live_state_gives_no_change(self, prune: Any) -> None:
        plan = plan_for([APP], [own_job(prune=prune)])

        assert not plan.has_changes
        assert plan.summary_lines() == []

    def test_job_without_enabled_field_is_unchanged(self) -> None:
        job = LiveJob.from_api(
            {
                "id": "infrafoundry-101",
                "vmid": "101",
                "storage": "backup-store",
                "schedule": "02:00",
                "mode": "snapshot",
                "prune-backups": "keep-last=3,keep-daily=7",
                "comment": build_comment("lab", APP),
            }
        )
        assert job is not None

        assert not plan_for([APP], [job]).has_changes

    @pytest.mark.parametrize(
        ("override", "field"),
        [
            ({"schedule": "03:00"}, "schedule"),
            ({"storage": "other"}, "storage"),
            ({"mode": "stop"}, "mode"),
            ({"prune": (("keep-last", 1),)}, "retention"),
            ({"enabled": False}, "enabled"),
            ({"vmids": frozenset({101, 102})}, "vmid"),
            ({"node": "pve2"}, "node"),
            ({"comment": "edited by hand"}, "comment"),
            ({"all": True}, "all"),
            ({"pool": "prod"}, "pool"),
        ],
    )
    def test_hand_change_gives_an_update(self, override: dict[str, Any], field: str) -> None:
        plan = plan_for([APP], [own_job(**override)])

        assert [u.fields for u in plan.updates] == [(field,)]
        assert plan.counts["update"] == 1

    def test_update_sends_only_the_changed_fields(self) -> None:
        plan = plan_for([APP], [own_job(schedule="03:00", node="pve2")])

        assert update_params(plan.updates[0]) == {"schedule": "02:00", "delete": "node"}

    def test_dropping_retention_deletes_prune_backups(self) -> None:
        guest = GuestBackup("app-server", "vm", 101, "pve1", BackupSpec("backup-store", "02:00"))

        plan = plan_for([guest], [own_job()])

        assert update_params(plan.updates[0]) == {"delete": "prune-backups"}

    def test_a_job_of_another_environment_is_refused(self) -> None:
        plan = plan_for([APP], [own_job(env="prod")])

        assert plan.refusals == [
            "job 'infrafoundry-101' belongs to environment 'prod', not to 'lab'"
        ]
        assert not plan.has_changes

    def test_a_damaged_comment_on_a_declared_guest_is_repaired(self) -> None:
        plan = plan_for([APP], [own_job(comment="oops")])

        assert [u.fields for u in plan.updates] == [("comment",)]

    def test_two_guests_with_one_id_are_refused(self) -> None:
        clash = GuestBackup("other", "container", 101, "pve1", SPEC)

        plan = plan_for([APP, clash], [])

        assert any("both use ID 101" in r for r in plan.refusals)

    def test_changed_vmid_removes_the_old_job_and_creates_the_new_one(self) -> None:
        moved = GuestBackup("app-server", "vm", 111, "pve1", SPEC)
        old = own_job(APP)

        plan = plan_for([moved], [old])

        assert [c.job_id for c in plan.creates] == ["infrafoundry-111"]
        assert [d.job_id for d in plan.deletes] == ["infrafoundry-101"]


class TestExclusion:
    """``backup: false`` keeps the guest out of "all guests" jobs."""

    def test_adds_the_guest_and_keeps_existing_entries(self) -> None:
        job = all_job(exclude=frozenset({300}))

        plan = plan_for([DB], [job])

        assert plan.excludes == [ExcludeChange("hand-made", add=(102,))]
        assert plan.counts == {"create": 0, "update": 1, "delete": 0}

    def test_no_duplicate_when_already_excluded(self) -> None:
        assert not plan_for([DB], [all_job(exclude=frozenset({102}))]).has_changes

    def test_two_excluded_guests_on_one_job_give_one_change(self) -> None:
        other = GuestBackup("cache", "vm", 103, "pve1", False)

        plan = plan_for([DB, other], [all_job()])

        assert plan.excludes == [ExcludeChange("hand-made", add=(102, 103))]

    @pytest.mark.parametrize(
        ("job_node", "edited"), [(None, True), ("pve1", True), ("pve2", False)]
    )
    def test_only_jobs_on_the_guests_node_or_without_node(
        self, job_node: str | None, edited: bool
    ) -> None:
        plan = plan_for([DB], [all_job(node=job_node)])

        assert bool(plan.excludes) is edited

    def test_disabled_jobs_are_edited_too(self) -> None:
        assert plan_for([DB], [all_job(enabled=False)]).excludes

    def test_jobs_that_are_not_all_are_not_edited(self) -> None:
        job = LiveJob(id="listed", vmids=frozenset({1, 2}))

        assert not plan_for([DB], [job]).excludes

    def test_explicit_list_and_pool_jobs_give_a_warning_and_no_edit(self) -> None:
        listed = LiveJob(id="listed", vmids=frozenset({102}))
        pooled = LiveJob(id="pooled", pool="prod")

        plan = plan_for([DB], [listed, pooled], pool_members={"pooled": frozenset({102})})

        assert not plan.excludes
        assert any("'listed'" in w for w in plan.warnings)
        assert any("'pooled'" in w for w in plan.warnings)

    def test_a_pool_that_cannot_be_read_gives_a_warning(self) -> None:
        pooled = LiveJob(id="pooled", pool="prod")

        plan = plan_for([DB], [pooled], pool_members={"pooled": None})

        assert any("'pooled'" in w for w in plan.warnings)

    def test_a_disabled_explicit_job_gives_no_warning(self) -> None:
        listed = LiveJob(id="listed", vmids=frozenset({102}), enabled=False)

        assert plan_for([DB], [listed]).warnings == []

    def test_block_changed_to_false_deletes_the_own_job_and_excludes(self) -> None:
        plan = plan_for(
            [GuestBackup("app-server", "vm", 101, "pve1", False)], [own_job(), all_job()]
        )

        assert [d.job_id for d in plan.deletes] == ["infrafoundry-101"]
        assert plan.excludes == [ExcludeChange("hand-made", add=(101,))]

    def test_false_changed_to_a_block_removes_our_exclusion(self) -> None:
        was_false = GuestBackup("app-server", "vm", 101, "pve1", False)
        job = all_job(exclude=frozenset({101, 300}))

        plan = plan_for([APP], [job], managed=[was_false])

        assert plan.excludes == [ExcludeChange("hand-made", remove=(101,))]
        assert [c.job_id for c in plan.creates] == ["infrafoundry-101"]

    def test_unknown_guest_node_edits_every_all_job(self) -> None:
        nodeless = GuestBackup("db-server", "vm", 999, None, False)

        plan = plan_for([nodeless], [all_job(node="pve2")])

        assert plan.excludes

    def test_the_live_node_wins_over_the_declared_one(self) -> None:
        moved = GuestBackup("db-server", "vm", 102, "pve2", False)

        plan = plan_for([moved], [all_job(node="pve1")])

        assert plan.excludes

    def test_a_guest_not_created_yet_is_still_planned_but_skipped_on_apply(self) -> None:
        fresh = GuestBackup("new", "vm", 500, "pve1", False)

        planned = plan_for([fresh], [all_job()])
        applied = plan_for([fresh], [all_job()], require_live=True)

        assert planned.excludes
        assert not applied.excludes
        assert any("not in the cluster" in w for w in applied.warnings)


class TestKeyRemoved:
    """Removing the key returns the guest to the hand-made jobs."""

    def test_own_job_is_deleted(self) -> None:
        was_block = GuestBackup("web", "container", 201, "pve1", SPEC)
        job = own_job(was_block)

        plan = plan_for([WEB], [job], managed=[was_block])

        assert [d.job_id for d in plan.deletes] == ["infrafoundry-201"]

    def test_exclusion_is_removed_only_with_a_matching_state_row(self) -> None:
        job = all_job(exclude=frozenset({201}))
        was_false = GuestBackup("web", "container", 201, "pve1", False)

        with_row = plan_for([WEB], [job], managed=[was_false])
        without_row = plan_for([WEB], [job])

        assert with_row.excludes == [ExcludeChange("hand-made", remove=(201,))]
        assert not without_row.has_changes

    def test_a_guest_without_the_key_and_without_history_changes_nothing(self) -> None:
        assert not plan_for([WEB], [all_job()]).has_changes


class TestOrphans:
    """Own jobs nobody declares are swept, in a full run only."""

    def test_orphan_of_this_environment_is_deleted(self) -> None:
        ghost = GuestBackup("ghost", "vm", 900, "pve1", SPEC)

        plan = plan_for([APP], [own_job(), own_job(ghost)])

        assert [d.job_id for d in plan.deletes] == ["infrafoundry-900"]

    def test_job_of_another_environment_is_left_alone(self) -> None:
        ghost = GuestBackup("ghost", "vm", 900, "pve1", SPEC)

        assert not plan_for([APP], [own_job(), own_job(ghost, env="prod")]).deletes

    def test_prefixed_job_without_a_comment_is_left_alone_with_a_warning(self) -> None:
        stray = LiveJob(id="infrafoundry-900", comment="hand made")

        plan = plan_for([APP], [own_job(), stray])

        assert not plan.deletes
        assert any("infrafoundry-900" in w for w in plan.warnings)

    def test_a_filtered_run_skips_the_sweep(self) -> None:
        ghost = GuestBackup("ghost", "vm", 900, "pve1", SPEC)

        plan = plan_for([APP], [own_job(), own_job(ghost)], scoped=True)

        assert not plan.deletes

    def test_a_filtered_run_still_removes_a_named_guests_own_job(self) -> None:
        plan = plan_for([WEB], [own_job(WEB)], scoped=True)

        assert [d.job_id for d in plan.deletes] == ["infrafoundry-201"]

    def test_exclusion_of_a_removed_guest_goes_once_its_id_left_the_cluster(self) -> None:
        gone = GuestBackup("old", "vm", 700, "pve1", False)
        job = all_job(exclude=frozenset({700}))

        plan = plan_for([APP], [job], managed=[gone])

        assert plan.excludes == [ExcludeChange("hand-made", remove=(700,))]

    def test_exclusion_stays_while_its_id_is_still_in_the_cluster(self) -> None:
        still_there = GuestBackup("old", "vm", 102, "pve1", False)
        job = all_job(exclude=frozenset({102}))

        assert not plan_for([APP], [job], managed=[still_there]).excludes


class TestAddOnly:
    """Drift and remediation never delete or remove."""

    def test_add_only_suppresses_deletes_and_exclusion_removals(self) -> None:
        ghost = GuestBackup("ghost", "vm", 900, "pve1", SPEC)
        gone = GuestBackup("old", "vm", 700, "pve1", False)
        was_false = GuestBackup("app-server", "vm", 101, "pve1", False)
        jobs = [own_job(ghost), all_job(exclude=frozenset({700, 101}))]

        plan = plan_for([APP, WEB], jobs, managed=[gone, was_false], add_only=True)

        assert not plan.deletes
        assert not any(e.remove for e in plan.excludes)
        assert [c.job_id for c in plan.creates] == ["infrafoundry-101"]

    def test_add_only_still_adds_exclusions(self) -> None:
        assert plan_for([DB], [all_job()], add_only=True).excludes


class TestDoubleCoverage:
    """A guest with its own job that another job also covers is warned about."""

    def test_covered_by_an_all_job(self) -> None:
        plan = plan_for([APP], [own_job(), all_job()])

        assert any("'hand-made'" in w and "twice" in w for w in plan.warnings)

    def test_disabled_job_does_not_count(self) -> None:
        assert plan_for([APP], [own_job(), all_job(enabled=False)]).warnings == []

    def test_excluded_or_other_node_job_does_not_count(self) -> None:
        jobs = [own_job(), all_job("a", exclude=frozenset({101})), all_job("b", node="pve2")]

        assert plan_for([APP], jobs).warnings == []

    def test_explicit_list_and_pool_count(self) -> None:
        jobs = [
            own_job(),
            LiveJob(id="listed", vmids=frozenset({101})),
            LiveJob(id="pooled", pool="prod"),
        ]

        plan = plan_for([APP], jobs, pool_members={"pooled": frozenset({101})})

        assert len(plan.warnings) == 2

    def test_a_pool_that_cannot_be_read_is_not_a_double_coverage_warning(self) -> None:
        jobs = [own_job(), LiveJob(id="pooled", pool="prod")]

        assert plan_for([APP], jobs, pool_members={"pooled": None}).warnings == []


class TestSummary:
    """Plan lines and the fingerprint material."""

    def test_lines_and_changes(self) -> None:
        plan = plan_for(
            [APP, DB],
            [all_job(), own_job(GuestBackup("ghost", "vm", 900, None, SPEC), schedule="x")],
        )

        assert plan.summary_lines() == [
            "exclude 102 from job hand-made",
            "create job infrafoundry-101 for vm/app-server: backup-store, 02:00, snapshot",
            "delete job infrafoundry-900",
        ]
        assert len(plan.changes) == 3

    def test_update_line(self) -> None:
        plan = plan_for([APP], [own_job(schedule="03:00")])

        assert plan.summary_lines() == ["update job infrafoundry-101 (schedule)"]
        assert isinstance(plan.changes[0], JobUpdate)
