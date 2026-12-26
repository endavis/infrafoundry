"""Unit tests for ``infrafoundry.providers.opnsense.services.vlan``.

Coverage:
    - Domain dataclasses (``VlanConfig``, ``LiveVlan``, ``Diff``).
    - ``compute_diff`` keyed by ``(device, tag)`` with lock + add-only semantics.
    - ``vlan_configs_from_resources`` validation.
    - ``VlanService`` API method dispatch via ``OPNsenseClient.request``.
    - ``apply_diff`` orchestration.
    - ``export_to_yaml`` round-trip.
"""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.services.vlan import (
    Diff,
    LiveVlan,
    VlanConfig,
    VlanService,
    _row_to_live_vlan,
    compute_diff,
    device_name_error,
    field_deltas,
    find_device_name_conflicts,
    vlan_configs_from_resources,
)
from tests.helpers.mocks import opnsense_client_mock

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _vlan(
    device: str, tag: int, desc: str = "x", pcp: int = 0, *, lock: bool = False
) -> VlanConfig:
    return VlanConfig(
        name=f"vlan-{device}-{tag}",
        device=device,
        tag=tag,
        description=desc,
        priority=pcp,
        lock=lock,
    )


def _live(uuid: str, device: str, tag: int, desc: str = "x", pcp: int = 0) -> LiveVlan:
    return LiveVlan(uuid=uuid, device=device, tag=tag, description=desc, priority=pcp)


def _resource(
    name: str,
    device: str,
    tag: int,
    *,
    description: str = "test",
    priority: int = 0,
    lock: bool | None = None,
) -> ResourceConfig:
    config: dict[str, Any] = {
        "device": device,
        "tag": tag,
        "description": description,
        "priority": priority,
    }
    if lock is not None:
        config["lock"] = lock
    return ResourceConfig(name=name, type="interfaces.vlans", provider="opnsense", config=config)


# ---------------------------------------------------------------------------
# VlanConfig.to_payload
# ---------------------------------------------------------------------------


class TestVlanPayloadShape:
    """API expects ``{"vlan": {"if", "tag", "descr", "pcp"}}`` with stringified ints."""

    def test_payload_keys_and_types(self) -> None:
        v = VlanConfig(name="v1", device="igb0", tag=100, description="hello", priority=3)
        payload = v.to_payload()
        assert set(payload.keys()) == {"vlan"}
        inner = payload["vlan"]
        assert inner["if"] == "igb0"
        # OPNsense expects strings even for integer-looking fields.
        assert inner["tag"] == "100"
        assert inner["descr"] == "hello"
        assert inner["pcp"] == "3"

    def test_diff_key_is_device_and_tag(self) -> None:
        v = VlanConfig(name="something", device="igb0", tag=100, description="x", priority=0)
        assert v.diff_key == ("igb0", 100)

    def test_lock_default_false(self) -> None:
        v = VlanConfig(name="v", device="igb0", tag=10, description="x", priority=0)
        assert v.lock is False


class TestLiveVlanDiffKey:
    def test_diff_key_is_device_and_tag(self) -> None:
        live = LiveVlan(uuid="u1", device="igb0", tag=100, description="x", priority=0)
        assert live.diff_key == ("igb0", 100)


# ---------------------------------------------------------------------------
# compute_diff
# ---------------------------------------------------------------------------


class TestComputeDiff:
    """``compute_diff`` keyed by ``(device, tag)``."""

    def test_no_changes_when_desired_matches_current(self) -> None:
        desired = [_vlan("igb0", 10, "storage", 0)]
        current = [_live("u1", "igb0", 10, "storage", 0)]
        diff = compute_diff(desired, current)
        assert diff.is_empty
        assert diff.adds == []
        assert diff.updates == []
        assert diff.deletes == []

    def test_add_only(self) -> None:
        desired = [_vlan("igb0", 10)]
        current: list[LiveVlan] = []
        diff = compute_diff(desired, current)
        assert len(diff.adds) == 1
        assert len(diff.updates) == 0
        assert len(diff.deletes) == 0
        assert diff.adds[0].diff_key == ("igb0", 10)

    def test_remove_only(self) -> None:
        desired: list[VlanConfig] = []
        current = [_live("u1", "igb0", 10)]
        diff = compute_diff(desired, current)
        assert len(diff.adds) == 0
        assert len(diff.updates) == 0
        assert len(diff.deletes) == 1
        assert diff.deletes[0].uuid == "u1"

    def test_update_only_when_description_differs(self) -> None:
        desired = [_vlan("igb0", 10, desc="new-desc")]
        current = [_live("u1", "igb0", 10, desc="old-desc")]
        diff = compute_diff(desired, current)
        assert len(diff.adds) == 0
        assert len(diff.updates) == 1
        assert len(diff.deletes) == 0
        live, want = diff.updates[0]
        assert live.uuid == "u1"
        assert want.description == "new-desc"

    def test_update_only_when_priority_differs(self) -> None:
        desired = [_vlan("igb0", 10, pcp=3)]
        current = [_live("u1", "igb0", 10, pcp=0)]
        diff = compute_diff(desired, current)
        assert len(diff.updates) == 1

    def test_diff_keypair_is_device_tag_not_name_or_uuid(self) -> None:
        # Same UUID, same description — but different (device, tag) means add+delete.
        desired = [_vlan("igb1", 10, desc="same")]
        current = [_live("u1", "igb0", 10, desc="same")]
        diff = compute_diff(desired, current)
        assert len(diff.adds) == 1
        assert len(diff.deletes) == 1
        assert len(diff.updates) == 0
        assert diff.adds[0].device == "igb1"
        assert diff.deletes[0].device == "igb0"

    def test_mixed_add_update_delete(self) -> None:
        desired = [
            _vlan("igb0", 10, desc="keep"),
            _vlan("igb0", 20, desc="updated"),
            _vlan("igb0", 30, desc="brand-new"),
        ]
        current = [
            _live("u1", "igb0", 10, desc="keep"),
            _live("u2", "igb0", 20, desc="old"),
            _live("u3", "igb0", 99, desc="going-away"),
        ]
        diff = compute_diff(desired, current)
        assert len(diff.adds) == 1
        assert len(diff.updates) == 1
        assert len(diff.deletes) == 1
        assert diff.adds[0].tag == 30
        assert diff.updates[0][0].uuid == "u2"
        assert diff.deletes[0].uuid == "u3"

    def test_locked_yaml_entry_with_match_skipped_from_actions(self) -> None:
        desired = [_vlan("vtnet0", 4000, desc="", lock=True)]
        current = [_live("u1", "vtnet0", 4000, desc="")]
        diff = compute_diff(desired, current)
        assert diff.adds == []
        assert diff.updates == []
        assert diff.deletes == []
        assert len(diff.locked) == 1
        want, have = diff.locked[0]
        assert want.lock is True
        assert have is not None
        assert have.uuid == "u1"

    def test_locked_yaml_entry_without_match_recorded_as_missing(self) -> None:
        desired = [_vlan("igb0", 100, lock=True)]
        current: list[LiveVlan] = []
        diff = compute_diff(desired, current)
        assert diff.adds == []
        assert diff.updates == []
        assert diff.deletes == []
        assert len(diff.locked) == 1
        want, have = diff.locked[0]
        assert want.lock is True
        assert have is None

    def test_locked_entry_protects_live_resource_from_delete(self) -> None:
        desired = [
            _vlan("vtnet0", 4000, lock=True),
            _vlan("igb1", 100, desc="new"),
        ]
        current = [
            _live("u1", "vtnet0", 4000),
            _live("u2", "igb0", 99),
        ]
        diff = compute_diff(desired, current)
        assert len(diff.adds) == 1
        assert diff.adds[0].tag == 100
        assert len(diff.deletes) == 1
        assert diff.deletes[0].uuid == "u2"
        assert len(diff.locked) == 1

    def test_add_only_suppresses_deletes(self) -> None:
        desired = [_vlan("igb1", 100)]
        current = [
            _live("u1", "vtnet0", 4000),
            _live("u2", "igb0", 99),
        ]
        diff = compute_diff(desired, current, add_only=True)
        assert len(diff.adds) == 1
        assert len(diff.deletes) == 0
        assert diff.locked == []
        assert not diff.is_empty

    def test_add_only_still_emits_updates(self) -> None:
        desired = [_vlan("igb0", 10, desc="new")]
        current = [_live("u1", "igb0", 10, desc="old")]
        diff = compute_diff(desired, current, add_only=True)
        assert len(diff.updates) == 1
        assert len(diff.deletes) == 0

    def test_add_only_combined_with_lock(self) -> None:
        desired = [
            _vlan("vtnet0", 4000, lock=True),
            _vlan("igb1", 100, desc="new"),
        ]
        current = [
            _live("u1", "vtnet0", 4000),
            _live("u2", "igb0", 99),
        ]
        diff = compute_diff(desired, current, add_only=True)
        assert len(diff.adds) == 1
        assert len(diff.deletes) == 0
        assert len(diff.locked) == 1


class TestDiffIsEmpty:
    def test_empty_diff(self) -> None:
        assert Diff().is_empty

    def test_non_empty_when_adds(self) -> None:
        diff = Diff(adds=[_vlan("igb0", 10)])
        assert not diff.is_empty

    def test_locked_alone_counts_as_empty(self) -> None:
        # Locked entries are observed-only and don't constitute "work".
        want = _vlan("igb0", 10, lock=True)
        diff = Diff(locked=[(want, None)])
        assert diff.is_empty


# ---------------------------------------------------------------------------
# vlan_configs_from_resources
# ---------------------------------------------------------------------------


class TestVlanConfigsFromResources:
    """ResourceConfig -> VlanConfig conversion validates the same fields the spike does."""

    def test_valid_resource_parses(self) -> None:
        resource = _resource("v1", "igb0", 100, description="test", priority=0)
        result = vlan_configs_from_resources([resource])
        assert len(result) == 1
        assert result[0].device == "igb0"
        assert result[0].tag == 100

    def test_non_vlan_resources_ignored(self) -> None:
        vlan = _resource("v1", "igb0", 100)
        alias = ResourceConfig(name="a", type="firewall.aliases", provider="opnsense", config={})
        result = vlan_configs_from_resources([vlan, alias])
        assert len(result) == 1
        assert result[0].name == "v1"

    def test_missing_required_field(self) -> None:
        bad = ResourceConfig(
            name="v1",
            type="interfaces.vlans",
            provider="opnsense",
            config={"device": "igb0", "tag": 10, "description": "x"},  # priority missing
        )
        with pytest.raises(ValueError, match="priority"):
            vlan_configs_from_resources([bad])

    def test_tag_out_of_range_high(self) -> None:
        bad = _resource("v1", "igb0", 5000)
        with pytest.raises(ValueError, match="tag 5000"):
            vlan_configs_from_resources([bad])

    def test_tag_out_of_range_low(self) -> None:
        bad = _resource("v1", "igb0", 0)
        with pytest.raises(ValueError, match="tag 0"):
            vlan_configs_from_resources([bad])

    def test_priority_out_of_range(self) -> None:
        bad = _resource("v1", "igb0", 10, priority=9)
        with pytest.raises(ValueError, match="priority 9"):
            vlan_configs_from_resources([bad])

    def test_non_integer_tag(self) -> None:
        bad = ResourceConfig(
            name="v1",
            type="interfaces.vlans",
            provider="opnsense",
            config={
                "device": "igb0",
                "tag": "not-an-int",
                "description": "x",
                "priority": 0,
            },
        )
        with pytest.raises(ValueError, match="non-integer"):
            vlan_configs_from_resources([bad])

    def test_empty_device_rejected(self) -> None:
        bad = ResourceConfig(
            name="v1",
            type="interfaces.vlans",
            provider="opnsense",
            config={
                "device": "",
                "tag": 10,
                "description": "x",
                "priority": 0,
            },
        )
        with pytest.raises(ValueError, match="device"):
            vlan_configs_from_resources([bad])

    def test_lock_field_loads_when_present(self) -> None:
        resource = _resource("v1", "igb0", 100, lock=True)
        result = vlan_configs_from_resources([resource])
        assert result[0].lock is True

    def test_lock_default_when_absent(self) -> None:
        resource = _resource("v1", "igb0", 100)
        result = vlan_configs_from_resources([resource])
        assert result[0].lock is False

    def test_lock_must_be_boolean(self) -> None:
        bad = ResourceConfig(
            name="v1",
            type="interfaces.vlans",
            provider="opnsense",
            config={
                "device": "igb0",
                "tag": 10,
                "description": "x",
                "priority": 0,
                "lock": "yes",
            },
        )
        with pytest.raises(ValueError, match="lock must be a boolean"):
            vlan_configs_from_resources([bad])

    def test_description_must_be_string(self) -> None:
        bad = ResourceConfig(
            name="v1",
            type="interfaces.vlans",
            provider="opnsense",
            config={
                "device": "igb0",
                "tag": 10,
                "description": 123,
                "priority": 0,
            },
        )
        with pytest.raises(ValueError, match="description"):
            vlan_configs_from_resources([bad])


# ---------------------------------------------------------------------------
# _row_to_live_vlan
# ---------------------------------------------------------------------------


class TestRowToLiveVlan:
    """Row normalization handles strings, missing keys, and non-numeric values."""

    def test_normal_row(self) -> None:
        row = {"uuid": "u1", "if": "igb0", "tag": "100", "descr": "v100", "pcp": "3"}
        live = _row_to_live_vlan(row)
        assert live.uuid == "u1"
        assert live.device == "igb0"
        assert live.tag == 100
        assert live.priority == 3

    def test_non_numeric_tag_falls_back_to_zero(self) -> None:
        row = {"uuid": "u1", "if": "igb0", "tag": "not-int"}
        live = _row_to_live_vlan(row)
        assert live.tag == 0

    def test_missing_keys_default(self) -> None:
        live = _row_to_live_vlan({})
        assert live.uuid == ""
        assert live.device == ""
        assert live.tag == 0


# ---------------------------------------------------------------------------
# VlanService API methods
# ---------------------------------------------------------------------------


class TestVlanServiceAPIDispatch:
    """The service issues the correct ``client.request`` calls."""

    def test_search_calls_post_searchitem(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"rows": []}
        service = VlanService(client)
        result = service.search()
        client.request.assert_called_once_with("POST", "interfaces/vlan_settings/searchItem")
        assert result == []

    def test_search_normalizes_rows(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {"uuid": "u1", "if": "igb0", "tag": "10", "descr": "v10", "pcp": "0"},
                "not-a-dict",  # filtered out
                {"uuid": "u2", "if": "igb1", "tag": "20", "descr": "v20", "pcp": "3"},
            ]
        }
        service = VlanService(client)
        result = service.search()
        assert len(result) == 2
        assert {r.uuid for r in result} == {"u1", "u2"}

    def test_search_empty_response(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {}
        service = VlanService(client)
        assert service.search() == []

    def test_add_posts_payload(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved", "uuid": "new-uuid"}
        service = VlanService(client)
        v = _vlan("igb0", 100, desc="hello", pcp=3)
        result = service.add(v)
        client.request.assert_called_once_with(
            "POST", "interfaces/vlan_settings/addItem", data=v.to_payload()
        )
        assert result["uuid"] == "new-uuid"

    def test_update_posts_with_uuid_in_path(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = VlanService(client)
        v = _vlan("igb0", 100, desc="hello")
        service.update("uuid-abc", v)
        client.request.assert_called_once_with(
            "POST",
            "interfaces/vlan_settings/setItem/uuid-abc",
            data=v.to_payload(),
        )

    def test_delete_posts_with_uuid_in_path(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "deleted"}
        service = VlanService(client)
        service.delete("uuid-xyz")
        client.request.assert_called_once_with("POST", "interfaces/vlan_settings/delItem/uuid-xyz")

    def test_reconfigure(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"status": "ok"}
        service = VlanService(client)
        service.reconfigure()
        client.request.assert_called_once_with("POST", "interfaces/vlan_settings/reconfigure")


# ---------------------------------------------------------------------------
# apply_diff orchestration
# ---------------------------------------------------------------------------


class TestApplyDiff:
    """``apply_diff`` dispatches add/update/delete and reconfigures once."""

    def test_empty_diff_is_a_noop(self) -> None:
        client = opnsense_client_mock()
        service = VlanService(client)
        counts = service.apply_diff(Diff())
        # No mutations, no reconfigure.
        client.request.assert_not_called()
        assert counts == {"created": 0, "updated": 0, "deleted": 0}

    def test_dispatches_add_then_reconfigure(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = VlanService(client)
        diff = Diff(adds=[_vlan("igb0", 10)])
        counts = service.apply_diff(diff)
        # addItem then reconfigure.
        endpoints = [c.args[1] for c in client.request.call_args_list]
        assert "interfaces/vlan_settings/addItem" in endpoints
        assert "interfaces/vlan_settings/reconfigure" in endpoints
        assert counts["created"] == 1

    def test_dispatches_update(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = VlanService(client)
        live = _live("u1", "igb0", 10, desc="old")
        want = _vlan("igb0", 10, desc="new")
        diff = Diff(updates=[(live, want)])
        counts = service.apply_diff(diff)
        endpoints = [c.args[1] for c in client.request.call_args_list]
        assert "interfaces/vlan_settings/setItem/u1" in endpoints
        assert counts["updated"] == 1

    def test_dispatches_delete(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "deleted"}
        service = VlanService(client)
        live = _live("u1", "igb0", 10)
        diff = Diff(deletes=[live])
        counts = service.apply_diff(diff)
        endpoints = [c.args[1] for c in client.request.call_args_list]
        assert "interfaces/vlan_settings/delItem/u1" in endpoints
        assert counts["deleted"] == 1

    def test_reconfigure_only_called_when_changes(self) -> None:
        client = opnsense_client_mock()
        service = VlanService(client)
        service.apply_diff(Diff())
        # Even with reconfigure being available, an empty diff doesn't call it.
        for call in client.request.call_args_list:
            assert call.args[1] != "interfaces/vlan_settings/reconfigure"


class TestComputeDiffViaServiceMethod:
    """Service method ``compute_diff`` mirrors the module-level helper."""

    def test_service_compute_diff_matches_function(self) -> None:
        client = opnsense_client_mock()
        service = VlanService(client)
        desired = [_vlan("igb0", 10)]
        live: list[LiveVlan] = []
        result = service.compute_diff(desired, live, add_only=False)
        expected = compute_diff(desired, live, add_only=False)
        assert result.adds == expected.adds


# ---------------------------------------------------------------------------
# export_to_yaml
# ---------------------------------------------------------------------------


class TestExportToYaml:
    """Live VLANs render as nested ``opnsense:`` YAML (ADR-0016, #793 Phase 4)."""

    def test_export_renders_yaml(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {"uuid": "u1", "if": "igb0", "tag": "10", "descr": "vlan10", "pcp": "0"},
            ]
        }
        service = VlanService(client)
        text = service.export_to_yaml()
        assert "vlan-igb0-10" in text
        assert "device: igb0" in text
        assert "tag: 10" in text
        # Nested format: VLANs land at opnsense.interfaces.vlans (per ADR-0016).
        assert "opnsense:" in text
        assert "interfaces:" in text
        assert "vlans:" in text

    def test_export_with_no_vlans_yields_empty_resources(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"rows": []}
        service = VlanService(client)
        text = service.export_to_yaml()
        # Empty leaf list at opnsense.interfaces.vlans.
        assert "vlans: []" in text


# ---------------------------------------------------------------------------
# device_name (#2129)
# ---------------------------------------------------------------------------


def _named(
    device: str, tag: int, device_name: str | None, *, lock: bool = False, desc: str = "x"
) -> VlanConfig:
    return VlanConfig(
        name=f"vlan-{device}-{tag}",
        device=device,
        tag=tag,
        description=desc,
        priority=0,
        lock=lock,
        device_name=device_name,
    )


def _live_named(
    uuid: str, device: str, tag: int, device_name: str, *, assigned: bool = False
) -> LiveVlan:
    return LiveVlan(
        uuid=uuid,
        device=device,
        tag=tag,
        description="x",
        priority=0,
        device_name=device_name,
        assigned=assigned,
    )


class TestDeviceNamePayload:
    def test_payload_without_device_name_is_unchanged(self) -> None:
        v = VlanConfig(name="v", device="igb1", tag=10, description="STAFF", priority=0)
        assert v.to_payload() == {"vlan": {"if": "igb1", "tag": "10", "descr": "STAFF", "pcp": "0"}}

    def test_payload_with_device_name_sends_vlanif(self) -> None:
        assert _named("igb1", 10, "vlan01.10").to_payload()["vlan"]["vlanif"] == "vlan01.10"


class TestDeviceNameRow:
    @pytest.mark.parametrize(
        ("raw", "name", "assigned"),
        [
            ("vlan01.10", "vlan01.10", False),
            ("vlan01.10 [STAFF]", "vlan01.10", True),
            ("vlan01.10 [a [b]]", "vlan01.10", True),
        ],
    )
    def test_vlanif_is_split_from_the_description(
        self, raw: str, name: str, assigned: bool
    ) -> None:
        live = _row_to_live_vlan({"uuid": "u", "if": "igb1", "tag": "10", "vlanif": raw})
        assert (live.device_name, live.assigned) == (name, assigned)

    def test_missing_vlanif_gives_empty_name(self) -> None:
        live = _row_to_live_vlan({"uuid": "u", "if": "igb1", "tag": "10"})
        assert (live.device_name, live.assigned) == ("", False)


class TestDeviceNameDiff:
    def test_no_field_ignores_a_differing_live_name(self) -> None:
        diff = compute_diff([_named("igb1", 10, None)], [_live_named("u", "igb1", 10, "vlan03")])
        assert diff.is_empty

    def test_description_update_without_field_omits_vlanif(self) -> None:
        want = _named("igb1", 10, None, desc="new")
        diff = compute_diff([want], [_live_named("u", "igb1", 10, "vlan03")])
        assert len(diff.updates) == 1
        assert "vlanif" not in want.to_payload()["vlan"]

    def test_equal_name_on_assigned_row_is_empty(self) -> None:
        live = _live_named("u", "igb1", 10, "vlan01.10", assigned=True)
        assert compute_diff([_named("igb1", 10, "vlan01.10")], [live]).is_empty

    def test_unassigned_mismatch_is_one_delta(self) -> None:
        live = _live_named("u", "igb1", 10, "vlan03")
        diff = compute_diff([_named("igb1", 10, "vlan01.10")], [live])
        assert len(diff.updates) == 1
        assert [d.field for d in field_deltas(*diff.updates[0])] == ["device_name"]


class TestDeviceNameRule:
    @pytest.mark.parametrize(
        ("name", "device", "tag"),
        [("vlan01.10", "igb1", 10), ("igb1_vlan10", "igb1", 10), ("qinq01", "vlan01", 20)],
    )
    def test_accepts(self, name: str, device: str, tag: int) -> None:
        assert device_name_error(name, device, tag) is None

    @pytest.mark.parametrize(
        ("name", "device", "tag"),
        [
            ("vlan10", "igb1", 10),
            ("vlan0", "igb1", 10),
            ("qinq01", "igb1", 10),
            ("vlan01", "vlan02", 10),
            ("igb1_vlan11", "igb1", 10),
            ("vlan0" + "1" * 11, "igb1", 10),
            ("vlan01\n", "igb1", 10),
            ("", "igb1", 10),
            (None, "igb1", 10),
            (5, "igb1", 10),
        ],
    )
    def test_rejects(self, name: Any, device: str, tag: int) -> None:
        assert device_name_error(name, device, tag) is not None

    def test_rejection_lists_the_allowed_forms(self) -> None:
        message = device_name_error("vlan10", "igb1", 10)
        assert message is not None
        assert "igb1_vlan10" in message


class TestDeviceNameConflicts:
    def test_assigned_rename(self) -> None:
        live = [_live_named("u", "igb1", 10, "vlan01.10", assigned=True)]
        diff = compute_diff([_named("igb1", 10, "vlan01.99")], live)
        msgs = find_device_name_conflicts(diff, live)
        assert len(msgs) == 1
        assert "vlan01.10" in msgs[0]
        assert "vlan01.99" in msgs[0]

    def test_name_held_by_another_live_vlan(self) -> None:
        live = [_live_named("u1", "igb1", 10, "vlan01"), _live_named("u2", "igb1", 20, "vlan02")]
        diff = compute_diff([_named("igb1", 10, "vlan02"), _named("igb1", 20, "vlan02")], live)
        assert len(find_device_name_conflicts(diff, live)) == 1

    def test_name_held_by_a_vlan_being_deleted(self) -> None:
        live = [_live_named("u1", "igb1", 10, "vlan01"), _live_named("u2", "igb1", 20, "vlan02")]
        diff = compute_diff([_named("igb1", 10, "vlan02")], live)
        assert len(diff.deletes) == 1
        assert len(find_device_name_conflicts(diff, live)) == 1

    def test_add_with_a_taken_name(self) -> None:
        live = [_live_named("u1", "igb1", 10, "vlan01.10")]
        diff = compute_diff(
            [_named("igb1", 10, "vlan01.10"), _named("igb1", 11, "vlan01.10")], live
        )
        assert len(find_device_name_conflicts(diff, live)) == 1

    def test_rename_of_a_qinq_parent(self) -> None:
        live = [
            _live_named("u1", "igb1", 10, "vlan01"),
            _live_named("u2", "vlan01", 20, "qinq01"),
        ]
        diff = compute_diff([_named("igb1", 10, "vlan02"), _named("vlan01", 20, "qinq01")], live)
        msgs = find_device_name_conflicts(diff, live)
        assert len(msgs) == 1
        assert "parent" in msgs[0]

    def test_no_conflict_cases(self) -> None:
        live = [
            _live_named("u1", "igb1", 10, "vlan01"),
            _live_named("u2", "igb1", 20, "vlan02", assigned=True),
            _live_named("u3", "igb1", 30, "vlan03", assigned=True),
        ]
        desired = [
            _named("igb1", 10, "vlan01.10"),  # unassigned rename
            _named("igb1", 20, "vlan02"),  # matching name
            _named("igb1", 30, "vlan09", lock=True),  # locked entry
        ]
        diff = compute_diff(desired, live)
        assert find_device_name_conflicts(diff, live) == []


class TestDeviceNameApplyOrder:
    def _service(self) -> tuple[VlanService, list[str]]:
        client = opnsense_client_mock()
        order: list[str] = []

        def request(method: str, path: str, data: Any = None, **_: Any) -> dict[str, Any]:
            if data is not None:
                order.append(data["vlan"]["descr"])
            return {"result": "saved"}

        client.request.side_effect = request
        return VlanService(client), order

    def test_named_vlans_are_added_first(self) -> None:
        service, order = self._service()
        diff = Diff(
            adds=[
                _named("igb1", 10, None, desc="a"),
                _named("igb1", 20, "vlan01.20", desc="b"),
                _named("igb1", 30, None, desc="c"),
            ]
        )
        service.apply_diff(diff)
        assert order == ["b", "a", "c"]

    def test_yaml_order_is_kept_without_names(self) -> None:
        service, order = self._service()
        diff = Diff(adds=[_named("igb1", n, None, desc=str(n)) for n in (30, 10, 20)])
        service.apply_diff(diff)
        assert order == ["30", "10", "20"]


class TestDeviceNameResourcesAndExport:
    def test_resource_with_device_name_is_parsed(self) -> None:
        r = _resource("v", "igb1", 10)
        r.config["device_name"] = "vlan01.10"
        assert vlan_configs_from_resources([r])[0].device_name == "vlan01.10"

    def test_resource_without_device_name_is_none(self) -> None:
        assert vlan_configs_from_resources([_resource("v", "igb1", 10)])[0].device_name is None

    @pytest.mark.parametrize("bad", [None, "", 5, "vlan10"])
    def test_bad_device_name_raises(self, bad: Any) -> None:
        r = _resource("v", "igb1", 10)
        r.config["device_name"] = bad
        with pytest.raises(ValueError, match="device_name"):
            vlan_configs_from_resources([r])

    def test_export_writes_the_stripped_name_and_reparses(self) -> None:
        import yaml

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {
                    "uuid": "u1",
                    "if": "igb1",
                    "tag": "10",
                    "pcp": "0",
                    "descr": "STAFF",
                    "vlanif": "vlan01.10 [STAFF]",
                },
                {"uuid": "u2", "if": "igb1", "tag": "20", "pcp": "0", "descr": "B"},
            ]
        }
        text = VlanService(client).export_to_yaml()
        entries = yaml.safe_load(text)["opnsense"]["interfaces"]["vlans"]
        assert entries[0]["config"]["device_name"] == "vlan01.10"
        assert "device_name" not in entries[1]["config"]
        resources = [
            ResourceConfig(
                name=e["name"], type="interfaces.vlans", provider="opnsense", config=e["config"]
            )
            for e in entries
        ]
        assert vlan_configs_from_resources(resources)[0].device_name == "vlan01.10"
