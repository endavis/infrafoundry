"""``NfsShareManager``: plan, diff, apply and destroy against a fake NAS."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.omv.client import OmvConnectionError, OmvRpcError
from infrafoundry.providers.omv.components.certificate import NEW_OBJECT_UUID
from infrafoundry.providers.omv.components.nfs_share import (
    NfsApplyResult,
    NfsPlan,
    NfsShareManager,
)
from infrafoundry.providers.omv.settings import OmvSettings

from .rpc_fake import FakeOmv

pytestmark = pytest.mark.unit

SETTINGS = OmvSettings("https://192.0.2.10", "admin", "pw-example-0123", apply_timeout=123)
NET_A = "192.0.2.0/24"
NET_B = "198.51.100.0/24"


def _share(name: str = "a", client: str = NET_A, **config: Any) -> ResourceConfig:
    base = {
        "shared_folder": "data",
        "client": client,
        "options": "rw",
        "extra_options": "subtree_check",
        "name": name,
    }
    return ResourceConfig(name=name, type="nfs_share", provider="omv", config={**base, **config})


def _rows(*resources: ResourceConfig) -> dict[str, list[ResourceConfig]]:
    return {"nfs_share": list(resources)}


def _run(method: str, fake: FakeOmv, resources: list[ResourceConfig], **kwargs: Any) -> Any:
    manager = NfsShareManager(Path("unused"), lambda _settings: fake)
    with patch(
        "infrafoundry.providers.omv.components.nfs_share.load_settings", return_value=SETTINGS
    ):
        return getattr(manager, method)("test", resources, **kwargs)


def _plan(fake: FakeOmv, resources: list[ResourceConfig], **kwargs: Any) -> NfsPlan:
    plan: NfsPlan = _run("plan", fake, resources, **kwargs)
    return plan


def _apply(fake: FakeOmv, resources: list[ResourceConfig], **kwargs: Any) -> NfsApplyResult:
    result: NfsApplyResult = _run("apply", fake, resources, **kwargs)
    return result


def _writes(fake: FakeOmv) -> list[str]:
    wanted = ("NFS.setShare", "NFS.deleteShare", "Config.applyChanges", "Config.revertChanges")
    return [n for n in fake.names() if n in wanted]


def _kinds(plan: NfsPlan) -> list[tuple[str, str]]:
    return [(s.kind, s.key[1]) for s in plan.steps]


# -- diff -------------------------------------------------------------------------------


def test_matching_entry_in_another_option_order_is_no_change() -> None:
    fake = FakeOmv()
    fake.add_share("192.0.2.9/24", extra="no_subtree_check,sync", comment="kept")
    plan = _plan(fake, [_share(extra_options="sync,no_subtree_check")])
    assert not plan.has_changes
    assert plan.summary_lines() == []
    assert "ShareMgmt.enumerateSharedFolders" not in fake.names()
    assert fake.logouts == 1


def test_live_host_prefix_matches_the_bare_address() -> None:
    fake = FakeOmv()
    fake.add_share("192.0.2.7/32")
    assert not _plan(fake, [_share(client="192.0.2.7")]).has_changes


def test_undeclared_entries_are_listed_and_never_stepped() -> None:
    fake = FakeOmv()
    for client in ("*", "nas-a.example.com", "@staff", NET_B):
        fake.add_share(client)
    plan = _plan(fake, [_share()])
    assert _kinds(plan) == [("create", NET_A)]
    assert plan.unmanaged["nfs_share"] == sorted(
        f"data [{c}]" for c in ("*", "nas-a.example.com", "@staff", NET_B)
    )


def test_comment_is_compared_only_when_declared() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A, comment="by hand")
    assert not _plan(fake, [_share()]).has_changes
    plan = _plan(fake, [_share(comment="declared")])
    assert _kinds(plan) == [("update", NET_A)]
    assert "by hand" in plan.steps[0].detail and "declared" in plan.steps[0].detail


def test_update_keeps_identity_fields_and_comment() -> None:
    fake = FakeOmv()
    live = fake.add_share("192.0.2.9/24", options="ro", comment="by hand")
    (step,) = _plan(fake, [_share()]).steps
    assert step.params == {
        "uuid": live["uuid"],
        "sharedfolderref": "folder-data",
        "mntentref": "mnt-data",
        "client": "192.0.2.9/24",
        "options": "rw",
        "extraoptions": "subtree_check",
        "comment": "by hand",
    }
    assert "options=ro" in step.detail and "options=rw" in step.detail


def test_create_params() -> None:
    (step,) = _plan(FakeOmv(), [_share(extra_options="sync")]).steps
    assert step.params["uuid"] == step.params["mntentref"] == NEW_OBJECT_UUID
    assert step.params["sharedfolderref"] == "folder-data"
    assert step.params["extraoptions"] == "sync"


def test_duplicates_are_refused_only_when_declared_or_to_be_deleted() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    fake.add_share(NET_A)
    with pytest.raises(Exception, match=r"share-1, share-2"):
        _plan(fake, [_share()])
    with pytest.raises(Exception, match=r"share-1, share-2"):
        _plan(fake, [], managed_resources=_rows(_share()))
    plan = _plan(fake, [_share("b", NET_B)])
    assert _kinds(plan) == [("create", NET_B)]
    assert len(plan.unmanaged["nfs_share"]) == 2


def test_removed_entry_is_deleted_only_with_a_managed_row() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    fake.add_share(NET_B)
    plan = _plan(fake, [], managed_resources=_rows(_share("b", NET_B)))
    assert _kinds(plan) == [("delete", NET_B)]
    assert any("lose access" in w for w in plan.warnings)
    assert plan.summary_lines()[-1] == "the NFS server restarts, clients may pause"


@pytest.mark.parametrize("mode", [{}, {"target_resources": ["a"]}, {"add_only": True}])
@pytest.mark.parametrize("change", [{"client": NET_B}, {"shared_folder": "other"}])
def test_changed_identity_creates_then_deletes(
    mode: dict[str, Any], change: dict[str, str]
) -> None:
    fake = FakeOmv()
    fake.folders.append({"uuid": "folder-other", "name": "other"})
    fake.add_share(NET_A)
    plan = _plan(fake, [_share(**change)], managed_resources=_rows(_share()), **mode)
    assert [s.kind for s in plan.steps] == ["create", "delete"]
    assert plan.counts == {"create": 1, "update": 0, "delete": 1}


@pytest.mark.parametrize("mode", [{}, {"target_resources": ["a"]}])
def test_old_identity_stays_when_another_resource_declares_it(mode: dict[str, Any]) -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    resources = [_share("a", NET_B), _share("c", NET_A)]
    plan = _plan(fake, resources, managed_resources=_rows(_share("a", NET_A)), **mode)
    assert _kinds(plan) == [("create", NET_B)]


def test_targeted_run_deletes_nothing_that_left_the_yaml() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    fake.add_share(NET_B)
    plan = _plan(
        fake, [_share()], managed_resources=_rows(_share("b", NET_B)), target_resources=["a"]
    )
    assert not plan.has_changes
    assert not plan.unmanaged


def test_unparsable_row_is_neither_deleted_nor_released(caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    broken = ResourceConfig(name="old", type="nfs_share", provider="omv", config={})
    result = _apply(fake, [], managed_resources=_rows(broken, _share("gone", NET_B)))
    assert result.success and not result.completed
    assert result.released == [{"resource_type": "nfs_share", "name": "gone"}]
    assert "'old' could not be parsed" in caplog.text


def test_unknown_shared_folder_writes_nothing() -> None:
    fake = FakeOmv()
    result = _apply(fake, [_share(shared_folder="absent")])
    assert "0 shared folders named 'absent'" in str(result.error)
    assert _writes(fake) == []


def test_nothing_declared_or_managed_contacts_nothing() -> None:
    manager = NfsShareManager(Path("unused"), lambda _s: pytest.fail("client built"))
    with patch(
        "infrafoundry.providers.omv.components.nfs_share.load_settings",
        side_effect=AssertionError("settings loaded"),
    ):
        assert not manager.plan("test", []).has_changes
        assert manager.apply("test", []).success
        assert manager.destroy("test", []).success
        assert manager.resource_ids("test", []) == {}


# -- apply and destroy ------------------------------------------------------------------


def test_apply_orders_the_writes_and_deploys_once() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A, options="ro")
    fake.add_share(NET_B)
    resources = [_share(), _share("c", "203.0.113.0/24")]
    result = _apply(fake, resources, managed_resources=_rows(_share("b", NET_B)))
    assert result.success, result.error
    assert _writes(fake) == [
        "NFS.setShare",
        "NFS.setShare",
        "NFS.deleteShare",
        "Config.applyChanges",
    ]
    assert [s.kind for s in result.completed] == ["create", "update", "delete"]
    (call,) = [c for c in fake.calls if c[1] == "applyChanges"]
    assert call[2] == {"modules": [], "force": False}
    assert call[3] == 123
    assert {(o.resource_name, o.action) for o in result.outcomes} == {
        ("a", "update"),
        ("c", "create"),
        ("b", "delete"),
    }
    assert result.released == [{"resource_type": "nfs_share", "name": "b"}]
    assert fake.logouts == 1


def test_replacement_is_one_update_outcome() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    result = _apply(fake, [_share(client=NET_B)], managed_resources=_rows(_share()))
    assert [(o.address, o.action) for o in result.outcomes] == [("omv_nfs_share.a", "update")]
    assert result.counts == {"create": 1, "update": 0, "delete": 1}
    assert [s["client"] for s in fake.shares] == [NET_B]


def test_foreign_pending_changes_refuse_apply_and_only_warn_plan() -> None:
    fake = FakeOmv()
    fake.dirty = {"cron"}
    plan = _plan(fake, [_share()])
    assert plan.pending and plan.has_changes
    assert any("pending configuration" in w for w in plan.warnings)
    result = _apply(fake, [_share()])
    assert "none of them nfs, avahi or fstab" in str(result.error)
    assert _writes(fake) == []
    assert fake.logouts == 2


@pytest.mark.parametrize("module", ["nfs", "avahi", "fstab"])
def test_own_module_pending_refuses_an_empty_plan(module: str) -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    fake.dirty = {module}
    result = _apply(fake, [_share()], managed_resources=_rows(_share("b", NET_B)))
    assert f"including {module}" in str(result.error)
    assert result.released == []
    assert _writes(fake) == []


def test_foreign_pending_without_steps_succeeds_with_a_warning() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    fake.dirty = {"cron"}
    result = _apply(fake, [_share()])
    assert result.success
    assert any("other modules" in w for w in result.warnings)
    assert _writes(fake) == []


def test_failed_second_write_does_not_deploy() -> None:
    fake = FakeOmv()
    fake.fail_share_write = 2
    result = _apply(fake, [_share(), _share("b", NET_B)])
    assert "still pending" in str(result.error)
    assert f"create nfs_share 'a' data [{NET_A}]" in str(result.error)
    assert "Config.applyChanges" not in fake.names()
    assert result.outcomes == [] and result.released == []
    assert fake.logouts == 1


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (OmvRpcError("Config.applyChanges failed: boom"), "the deploy failed"),
        (OmvConnectionError("Could not reach OpenMediaVault"), "may still be applying"),
        (None, "still pending after the deploy"),
    ],
)
def test_failed_deploy_releases_nothing(error: OmvRpcError | None, message: str) -> None:
    fake = FakeOmv()
    fake.add_share(NET_B)
    if error is None:
        fake.stays_dirty = True
    else:
        fake.errors[("Config", "applyChanges")] = error
    result = _apply(fake, [_share()], managed_resources=_rows(_share("b", NET_B)))
    assert message in str(result.error)
    assert result.released == [] and result.outcomes == []
    assert SETTINGS.password not in str(result.error)
    assert "Config.revertChanges" not in fake.names()
    assert fake.logouts == 1


def test_rerun_after_apply_or_revert_in_the_web_ui() -> None:
    fake = FakeOmv()
    first = _plan(fake, [_share()])
    fake.errors[("Config", "applyChanges")] = OmvRpcError("boom")
    assert not _apply(fake, [_share()]).success
    assert not _apply(fake, [_share()]).success  # still pending
    fake.dirty.clear()  # applied in the web UI
    assert not _plan(fake, [_share()]).has_changes
    fake.shares.clear()  # reverted in the web UI
    assert _plan(fake, [_share()]).steps == first.steps


def test_destroy_deletes_only_declared_entries_and_warns() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    fake.add_share(NET_B)
    result = _run("destroy", fake, [_share(), _share("c", "203.0.113.0/24")])
    assert result.success
    assert result.counts["delete"] == 1
    assert [s["client"] for s in fake.shares] == [NET_B]
    assert any("lose access" in w for w in result.warnings)
    assert _writes(fake) == ["NFS.deleteShare", "Config.applyChanges"]


def test_destroy_refuses_pending_changes() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    fake.dirty = {"nfs"}
    assert not _run("destroy", fake, [_share()]).success
    assert _writes(fake) == []


def test_resource_ids() -> None:
    fake = FakeOmv()
    fake.add_share(NET_A)
    assert _run("resource_ids", fake, [_share(), _share("b", NET_B)]) == {"a": "share-1"}
