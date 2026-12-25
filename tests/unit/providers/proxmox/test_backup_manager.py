"""Unit tests for the backup manager against a fake Proxmox API (#2103)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.exceptions import APIError, AuthenticationError
from infrafoundry.providers.proxmox.backup.manager import BackupManager, covered_vmids
from infrafoundry.providers.proxmox.backup.plan import parse_vmid_list
from infrafoundry.providers.proxmox.backup.spec import BackupSpec, GuestBackup, build_comment

SPEC = BackupSpec("backup-store", "02:00", "snapshot", (("keep-last", 3),))
APP = GuestBackup("app-server", "vm", 101, "pve1", SPEC)
DB = GuestBackup("db-server", "vm", 102, "pve1", False)
STORAGE = {"storage": "backup-store", "content": "backup,iso", "type": "pbs"}


class FakeCluster:
    """A cluster that keeps jobs and answers like the API; records every write."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self.guests: dict[int, str] = {101: "pve1", 102: "pve1"}
        self.storages: list[dict[str, Any]] = [dict(STORAGE)]
        self.writes: list[tuple[str, str, dict[str, Any]]] = []
        self.paths: list[str] = []
        self.fail_on: dict[tuple[str, str], Exception] = {}
        self.ignore_exclude = False  # model a cluster that does not honour an exclusion
        self.covers_wrongly = False
        self.strange_shape = False

    # reads ------------------------------------------------------------------------
    def get_json(self, endpoint: str, **kwargs: Any) -> dict[str, Any]:
        self.paths.append(endpoint)
        if (error := self.fail_on.get(("GET", endpoint))) is not None:
            raise error
        if endpoint == "cluster/backup":
            return {"data": [dict(j) for j in self.jobs.values()]}
        if endpoint == "cluster/resources":
            return {
                "data": [{"vmid": v, "node": n, "type": "qemu"} for v, n in self.guests.items()]
            }
        if endpoint == "storage":
            return {"data": self.storages}
        if endpoint.endswith("/included_volumes"):
            return self._included(endpoint.split("/")[2])
        job_id = endpoint.split("/")[2]
        if job_id not in self.jobs:
            raise APIError("Proxmox API request failed: 500", status_code=500, provider="proxmox")
        return {"data": dict(self.jobs[job_id])}

    def _included(self, job_id: str) -> dict[str, Any]:
        if self.strange_shape:
            return {"data": {"unexpected": []}}
        job = self.jobs[job_id]
        if job.get("all"):
            excluded = parse_vmid_list(job.get("exclude"))
            ids = set(self.guests) - (set() if self.ignore_exclude else excluded)
        else:
            ids = {int(x) for x in str(job.get("vmid", "")).split(",") if x}
        if self.covers_wrongly:
            ids |= {999}
        return {
            "data": {
                "children": [
                    {"id": i, "type": "qemu", "leaf": 0, "children": []} for i in sorted(ids)
                ]
            }
        }

    # writes -----------------------------------------------------------------------
    def post_json(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        self._record("POST", endpoint, data)
        self.jobs[data["id"]] = dict(data)
        return {"data": None}

    def put_json(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        self._record("PUT", endpoint, data)
        job = self.jobs[endpoint.split("/")[2]]
        for key, value in data.items():
            if key == "delete":
                for name in value.split(","):
                    job.pop(name, None)
            else:
                job[key] = value
        return {"data": None}

    def delete_json(self, endpoint: str) -> dict[str, Any]:
        self._record("DELETE", endpoint, {})
        self.jobs.pop(endpoint.split("/")[2], None)
        return {"data": None}

    def _record(self, method: str, endpoint: str, data: dict[str, Any]) -> None:
        if (error := self.fail_on.get((method, endpoint))) is not None:
            raise error
        self.writes.append((method, endpoint, dict(data)))


def hand_made(**fields: Any) -> dict[str, Any]:
    return {"id": "hand-made", "all": 1, "storage": "elsewhere", "schedule": "sun 01:00", **fields}


def own(guest: GuestBackup = APP, **fields: Any) -> dict[str, Any]:
    assert guest.vmid is not None
    return {
        "id": f"infrafoundry-{guest.vmid}",
        "vmid": str(guest.vmid),
        "storage": "backup-store",
        "schedule": "02:00",
        "mode": "snapshot",
        "prune-backups": "keep-last=3",
        "comment": build_comment("lab", guest),
        **fields,
    }


@pytest.fixture
def cluster() -> FakeCluster:
    return FakeCluster()


def manager(cluster: FakeCluster) -> BackupManager:
    return BackupManager(cluster)  # type: ignore[arg-type]


class TestPlan:
    """The plan reads and writes nothing."""

    def test_reads_only(self, cluster: FakeCluster) -> None:
        plan = manager(cluster).plan("lab", [APP], [])

        assert [c.job_id for c in plan.creates] == ["infrafoundry-101"]
        assert cluster.writes == []

    def test_storage_is_not_read_without_a_block(self, cluster: FakeCluster) -> None:
        manager(cluster).plan("lab", [DB], [])

        assert "storage" not in cluster.paths

    def test_pool_members_are_read_through_included_volumes(self, cluster: FakeCluster) -> None:
        cluster.jobs["pooled"] = {"id": "pooled", "pool": "prod", "vmid": "", "enabled": 1}
        cluster.jobs["pooled"]["all"] = 0

        plan = manager(cluster).plan("lab", [DB], [])

        assert "cluster/backup/pooled/included_volumes" in cluster.paths
        assert plan.warnings == []

    def test_a_pool_that_fails_to_read_gives_a_warning_not_an_error(
        self, cluster: FakeCluster
    ) -> None:
        cluster.jobs["pooled"] = {"id": "pooled", "pool": "prod", "all": 0}
        cluster.fail_on[("GET", "cluster/backup/pooled/included_volumes")] = APIError(
            "x", status_code=500
        )

        plan = manager(cluster).plan("lab", [DB], [])

        assert any("'pooled'" in w for w in plan.warnings)

    def test_a_failed_job_read_is_an_error(self, cluster: FakeCluster) -> None:
        cluster.fail_on[("GET", "cluster/backup")] = APIError("x", status_code=500)

        with pytest.raises(APIError):
            manager(cluster).plan("lab", [APP], [])

    @pytest.mark.parametrize(
        ("storage", "message"),
        [
            ({"storage": "elsewhere", "content": "backup"}, "does not exist"),
            ({"storage": "backup-store", "content": "iso,images"}, "does not allow backup"),
            (
                {"storage": "backup-store", "content": "backup", "nodes": "pve2,pve3"},
                "not available on node 'pve1'",
            ),
        ],
    )
    def test_unusable_storage_is_refused(
        self, cluster: FakeCluster, storage: dict[str, Any], message: str
    ) -> None:
        cluster.storages = [storage]

        plan = manager(cluster).plan("lab", [APP], [])

        assert any(message in r for r in plan.refusals)

    def test_storage_available_on_the_node_is_accepted(self, cluster: FakeCluster) -> None:
        cluster.storages = [{**STORAGE, "nodes": "pve1,pve2"}]

        assert manager(cluster).plan("lab", [APP], []).refusals == []

    def test_storage_declared_in_the_same_yaml_is_accepted_at_plan_time(
        self, cluster: FakeCluster
    ) -> None:
        cluster.storages = []

        plan = manager(cluster).plan("lab", [APP], [], accepted_storages={"backup-store"})

        assert plan.refusals == []


class TestApply:
    """Exclusions first, then creates and updates, then deletes."""

    def test_order_and_requests(self, cluster: FakeCluster) -> None:
        cluster.jobs["hand-made"] = hand_made()
        cluster.jobs["infrafoundry-900"] = own(GuestBackup("ghost", "vm", 900, None, SPEC))
        cluster.jobs["infrafoundry-900"]["comment"] = build_comment(
            "lab", GuestBackup("ghost", "vm", 900, None, SPEC)
        )

        result = manager(cluster).apply("lab", [APP, DB], [])

        assert result.success
        assert [(m, e) for m, e, _ in cluster.writes] == [
            ("PUT", "cluster/backup/hand-made"),
            ("POST", "cluster/backup"),
            ("DELETE", "cluster/backup/infrafoundry-900"),
        ]
        assert result.counts == {"create": 1, "update": 1, "delete": 1}
        assert result.outcomes == []

    def test_the_exclusion_request_has_only_exclude(self, cluster: FakeCluster) -> None:
        cluster.jobs["hand-made"] = hand_made(exclude="300")

        manager(cluster).apply("lab", [DB], [])

        assert cluster.writes == [("PUT", "cluster/backup/hand-made", {"exclude": "102,300"})]
        assert cluster.jobs["hand-made"]["storage"] == "elsewhere"

    @pytest.mark.parametrize("existing", ["300 400", "300;400", "300, 400"])
    def test_every_separator_proxmox_accepts_keeps_the_existing_entries(
        self, cluster: FakeCluster, existing: str
    ) -> None:
        cluster.jobs["hand-made"] = hand_made(exclude=existing)

        manager(cluster).apply("lab", [DB], [])

        assert cluster.writes == [("PUT", "cluster/backup/hand-made", {"exclude": "102,300,400"})]

    def test_an_entry_that_is_not_an_id_is_kept(self, cluster: FakeCluster) -> None:
        cluster.jobs["hand-made"] = hand_made(exclude="300,something")

        manager(cluster).apply("lab", [DB], [])

        assert cluster.writes == [
            ("PUT", "cluster/backup/hand-made", {"exclude": "102,300,something"})
        ]

    def test_emptying_the_list_sends_delete_exclude(self, cluster: FakeCluster) -> None:
        cluster.jobs["hand-made"] = hand_made(exclude="102")
        was_false = GuestBackup("db-server", "vm", 102, "pve1", False)
        gone = GuestBackup("db-server", "vm", 102, "pve1", None)

        manager(cluster).apply("lab", [gone], [was_false])

        assert cluster.writes == [("PUT", "cluster/backup/hand-made", {"delete": "exclude"})]

    def test_a_job_changed_between_plan_and_write_keeps_the_concurrent_entry(
        self, cluster: FakeCluster
    ) -> None:
        cluster.jobs["hand-made"] = hand_made(exclude="300")
        real_get = cluster.get_json
        reads = {"n": 0}

        def racing_get(endpoint: str, **kwargs: Any) -> dict[str, Any]:
            if endpoint == "cluster/backup/hand-made":
                reads["n"] += 1
                cluster.jobs["hand-made"]["exclude"] = "300,400"  # somebody else edits it
            return real_get(endpoint, **kwargs)

        cluster.get_json = racing_get  # type: ignore[method-assign]

        manager(cluster).apply("lab", [DB], [])

        assert cluster.writes == [("PUT", "cluster/backup/hand-made", {"exclude": "102,300,400"})]
        assert reads["n"] == 1

    def test_rebuild_adds_the_exclusion_again(self, cluster: FakeCluster) -> None:
        """The plan saw 102 excluded; Proxmox dropped it when the guest was rebuilt."""
        cluster.jobs["hand-made"] = hand_made(exclude="102")
        planned = manager(cluster).plan("lab", [DB], [])
        assert not planned.has_changes

        cluster.jobs["hand-made"]["exclude"] = ""  # the apply, after Terraform
        result = manager(cluster).apply("lab", [DB], [])

        assert result.success
        assert cluster.jobs["hand-made"]["exclude"] == "102"

    def test_rebuild_creates_the_own_job_again(self, cluster: FakeCluster) -> None:
        cluster.jobs["infrafoundry-101"] = own()
        assert not manager(cluster).plan("lab", [APP], []).has_changes

        cluster.jobs["infrafoundry-101"]["vmid"] = ""  # Proxmox stripped the VMID
        result = manager(cluster).apply("lab", [APP], [])

        assert result.success
        assert cluster.writes == [("PUT", "cluster/backup/infrafoundry-101", {"vmid": "101"})]

    def test_updates_send_only_what_changed(self, cluster: FakeCluster) -> None:
        cluster.jobs["infrafoundry-101"] = own(schedule="03:00")

        manager(cluster).apply("lab", [APP], [])

        assert cluster.writes == [("PUT", "cluster/backup/infrafoundry-101", {"schedule": "02:00"})]

    def test_a_guest_missing_from_the_cluster_is_skipped_with_a_warning(
        self, cluster: FakeCluster
    ) -> None:
        del cluster.guests[101]

        result = manager(cluster).apply("lab", [APP], [])

        assert result.success
        assert cluster.writes == []
        assert any("not in the cluster" in w for w in result.warnings)

    @pytest.mark.parametrize(
        ("storages", "message"),
        [
            ([], "does not exist"),
            ([{"storage": "backup-store", "content": "iso"}], "backup content"),
        ],
    )
    def test_storage_problems_are_refused_before_any_write(
        self, cluster: FakeCluster, storages: list[dict[str, Any]], message: str
    ) -> None:
        cluster.jobs["hand-made"] = hand_made()
        cluster.storages = storages

        result = manager(cluster).apply("lab", [APP, DB], [])

        assert not result.success
        assert any(message in r for r in result.refusals)
        assert cluster.writes == []

    def test_apply_is_idempotent(self, cluster: FakeCluster) -> None:
        manager(cluster).apply("lab", [APP, DB], [])
        cluster.jobs["hand-made"] = hand_made()
        manager(cluster).apply("lab", [APP, DB], [])
        cluster.writes.clear()

        result = manager(cluster).apply("lab", [APP, DB], [])

        assert result.success
        assert cluster.writes == []

    def test_add_only_writes_no_delete(self, cluster: FakeCluster) -> None:
        ghost = GuestBackup("ghost", "vm", 900, None, SPEC)
        cluster.jobs["infrafoundry-900"] = own(ghost)

        manager(cluster).apply("lab", [APP], [], add_only=True)

        assert "infrafoundry-900" in cluster.jobs


class TestFailures:
    """A failure fails the run."""

    def test_api_error_on_write_fails_the_run(self, cluster: FakeCluster) -> None:
        cluster.fail_on[("POST", "cluster/backup")] = APIError("boom", status_code=500)

        result = manager(cluster).apply("lab", [APP], [])

        assert not result.success
        assert "request failed" in (result.error or "")

    def test_a_read_failure_fails_the_run(self, cluster: FakeCluster) -> None:
        cluster.fail_on[("GET", "cluster/resources")] = AuthenticationError("denied")

        result = manager(cluster).apply("lab", [APP], [])

        assert not result.success
        assert "cannot read" in (result.error or "")

    def test_verification_failure_when_an_excluded_guest_is_still_covered(
        self, cluster: FakeCluster
    ) -> None:
        cluster.jobs["hand-made"] = hand_made()
        cluster.ignore_exclude = True

        result = manager(cluster).apply("lab", [DB], [])

        assert not result.success
        assert "still covers ID 102" in (result.error or "")

    def test_verification_failure_when_the_own_job_covers_more_than_its_guest(
        self, cluster: FakeCluster
    ) -> None:
        cluster.covers_wrongly = True

        result = manager(cluster).apply("lab", [APP], [])

        assert not result.success
        assert "instead of only 101" in (result.error or "")

    def test_an_unrecognised_included_volumes_shape_is_a_warning(
        self, cluster: FakeCluster
    ) -> None:
        cluster.strange_shape = True

        result = manager(cluster).apply("lab", [APP], [])

        assert result.success
        assert any("could not verify" in w for w in result.warnings)

    def test_a_vanished_all_job_leaves_its_exclusions_alone(self, cluster: FakeCluster) -> None:
        cluster.jobs["hand-made"] = hand_made()
        real_get = cluster.get_json

        def get(endpoint: str, **kwargs: Any) -> dict[str, Any]:
            if endpoint == "cluster/backup/hand-made":
                cluster.jobs["hand-made"]["all"] = 0
            return real_get(endpoint, **kwargs)

        cluster.get_json = get  # type: ignore[method-assign]

        result = manager(cluster).apply("lab", [DB], [])

        assert any("changed since it was read" in w for w in result.warnings)
        assert cluster.writes == []


class TestDelete:
    """A delete that errors is fine only when the job is gone."""

    def _ghost(self, cluster: FakeCluster) -> None:
        ghost = GuestBackup("ghost", "vm", 900, None, SPEC)
        cluster.jobs["infrafoundry-900"] = own(ghost)

    def test_a_404_for_a_job_that_is_gone_is_success(self, cluster: FakeCluster) -> None:
        self._ghost(cluster)

        def delete(endpoint: str) -> dict[str, Any]:
            cluster.jobs.pop("infrafoundry-900")
            raise APIError("gone", status_code=404)

        cluster.delete_json = delete  # type: ignore[method-assign]

        assert manager(cluster).apply("lab", [APP], []).success

    def test_an_error_while_the_job_remains_fails_the_run(self, cluster: FakeCluster) -> None:
        self._ghost(cluster)
        cluster.fail_on[("DELETE", "cluster/backup/infrafoundry-900")] = APIError(
            "gone", status_code=404
        )

        result = manager(cluster).apply("lab", [APP], [])

        assert not result.success

    def test_forbidden_is_never_success(self, cluster: FakeCluster) -> None:
        self._ghost(cluster)
        cluster.fail_on[("DELETE", "cluster/backup/infrafoundry-900")] = AuthenticationError(
            "denied", status_code=403
        )

        assert not manager(cluster).apply("lab", [APP], []).success


class TestDestroy:
    """Destroy removes the own job and leftover exclusions, and keeps the backups."""

    def test_deletes_the_own_job(self, cluster: FakeCluster) -> None:
        cluster.jobs["infrafoundry-101"] = own()
        del cluster.guests[101]

        result = manager(cluster).destroy("lab", [APP])

        assert result.success
        assert cluster.jobs == {}
        assert result.counts["delete"] == 1

    def test_a_job_that_is_already_gone_is_fine(self, cluster: FakeCluster) -> None:
        result = manager(cluster).destroy("lab", [APP])

        assert result.success
        assert cluster.writes == []

    def test_finds_the_job_by_comment_when_the_id_differs(self, cluster: FakeCluster) -> None:
        cluster.jobs["infrafoundry-555"] = own(id="infrafoundry-555")

        manager(cluster).destroy("lab", [APP])

        assert "infrafoundry-555" not in cluster.jobs

    def test_another_environments_job_is_kept(self, cluster: FakeCluster) -> None:
        cluster.jobs["infrafoundry-101"] = own(comment=build_comment("prod", APP))

        manager(cluster).destroy("lab", [APP])

        assert "infrafoundry-101" in cluster.jobs

    def test_clears_a_leftover_exclusion_once_the_id_left_the_cluster(
        self, cluster: FakeCluster
    ) -> None:
        cluster.jobs["hand-made"] = hand_made(exclude="102,300")
        del cluster.guests[102]

        result = manager(cluster).destroy("lab", [DB])

        assert result.success
        assert cluster.writes == [("PUT", "cluster/backup/hand-made", {"exclude": "300"})]

    def test_keeps_the_exclusion_while_the_guest_exists(self, cluster: FakeCluster) -> None:
        cluster.jobs["hand-made"] = hand_made(exclude="102")

        manager(cluster).destroy("lab", [DB])

        assert cluster.writes == []

    def test_never_touches_storage_content(self, cluster: FakeCluster) -> None:
        cluster.jobs["infrafoundry-101"] = own()
        cluster.jobs["hand-made"] = hand_made(exclude="102")
        del cluster.guests[101]
        del cluster.guests[102]

        manager(cluster).destroy("lab", [APP, DB])

        everything = [*cluster.paths, *(e for _, e, _ in cluster.writes)]
        assert not any("content" in e or e.startswith("nodes/") for e in everything)
        assert "storage" not in cluster.paths

    def test_a_guest_without_the_key_is_ignored(self, cluster: FakeCluster) -> None:
        cluster.jobs["infrafoundry-201"] = own(GuestBackup("web", "container", 201, None, SPEC))

        manager(cluster).destroy("lab", [GuestBackup("web", "container", 201, None, None)])

        assert "infrafoundry-201" in cluster.jobs

    def test_a_failed_read_fails_the_run(self, cluster: FakeCluster) -> None:
        cluster.fail_on[("GET", "cluster/backup")] = APIError("x", status_code=500)

        result = manager(cluster).destroy("lab", [APP])

        assert not result.success


class TestCoveredVmids:
    """``included_volumes`` is read leniently."""

    @pytest.mark.parametrize(
        ("data", "expected"),
        [
            (
                {"data": {"children": [{"id": "qemu/101"}, {"id": 102}, {"id": "lxc/201"}]}},
                {101, 102, 201},
            ),
            ({"data": {"children": []}}, set()),
        ],
    )
    def test_recognised_shapes(self, data: dict[str, Any], expected: set[int]) -> None:
        assert covered_vmids(data) == frozenset(expected)

    @pytest.mark.parametrize(
        "data",
        [
            None,
            {},
            {"data": []},
            {"data": {"children": "x"}},
            {"data": {"children": [{"id": "x"}]}},
        ],
    )
    def test_unrecognised_shapes_are_none(self, data: Any) -> None:
        assert covered_vmids(data) is None
