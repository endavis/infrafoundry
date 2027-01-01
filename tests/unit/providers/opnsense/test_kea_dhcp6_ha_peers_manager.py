"""Unit tests for ``KeaDHCPv6HAPeerManager`` (#2176)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.components.kea_dhcp6_ha_peers import (
    KeaDHCPv6HAPeerManager,
)
from infrafoundry.providers.opnsense.services.kea_dhcp4_ha import LiveKeaHAPeer

SERVICE_PATH = "infrafoundry.providers.opnsense.components.kea_dhcp6_ha_peers.KeaHAPeerV6Service"
URL = "http://192.0.2.1:8002/"


def _res(handle: str, name: str, role: str = "primary", **kw: Any) -> ResourceConfig:
    return ResourceConfig(
        name=handle,
        type="kea.dhcp6.ha_peers",
        provider="opnsense",
        config={"name": name, "role": role, "url": URL, **kw},
    )


def _live(uuid: str, name: str, role: str = "primary") -> LiveKeaHAPeer:
    return LiveKeaHAPeer(uuid=uuid, name=name, role=role, url=URL)


def _service(live: list[LiveKeaHAPeer]) -> MagicMock:
    service = MagicMock()
    service.search.return_value = live
    service.apply_diff.side_effect = lambda diff: {
        "created": len(diff.adds),
        "updated": len(diff.updates),
        "deleted": len(diff.deletes),
    }
    return service


def _call(method: str, tmp_path: Path, service: MagicMock, *args: Any, **kwargs: Any) -> Any:
    with patch(SERVICE_PATH) as cls:
        cls.from_environment.return_value = service
        return getattr(KeaDHCPv6HAPeerManager(tmp_path), method)("env", *args, **kwargs)


def test_class_vars() -> None:
    assert KeaDHCPv6HAPeerManager.DELETE_SCOPE == "managed_set"
    assert KeaDHCPv6HAPeerManager.FINALIZATION_HOOK == "kea_reconfigure"


def test_plan_scopes_deletes_to_the_managed_set_and_honours_add_only(tmp_path: Path) -> None:
    service = _service([_live("u1", "old"), _live("u2", "stray")])
    managed = [_res("old-v6", "old")]
    diff = _call("plan", tmp_path, service, [_res("fw-a-v6", "fw-a")], managed_resources=managed)
    assert [a.name for a in diff.adds] == ["fw-a"]
    assert [d.uuid for d in diff.deletes] == ["u1"]
    assert [d.uuid for d in diff.unmanaged] == ["u2"]
    diff = _call("plan", tmp_path, service, [_res("fw-a-v6", "fw-a")], add_only=True)
    assert diff.deletes == []


def test_plan_honours_lock(tmp_path: Path) -> None:
    service = _service([_live("u1", "fw-a", "standby")])
    diff = _call("plan", tmp_path, service, [_res("fw-a-v6", "fw-a", lock=True)])
    assert diff.is_empty
    assert len(diff.locked) == 1


def test_apply_outcomes_use_handles_and_dhcp6_addresses(tmp_path: Path) -> None:
    service = _service([_live("u1", "fw-a", "standby"), _live("u2", "gone")])
    result = _call(
        "apply",
        tmp_path,
        service,
        [_res("fw-a-v6", "fw-a"), _res("fw-b-v6", "fw-b", "standby")],
        managed_resources=[_res("gone-v6", "gone")],
    )
    assert {(o.action, o.resource_name, o.address) for o in result["resource_outcomes"]} == {
        ("add", "fw-b-v6", "opnsense_kea_dhcp6_ha_peer.fw-b"),
        ("update", "fw-a-v6", "opnsense_kea_dhcp6_ha_peer.fw-a"),
        ("delete", "gone-v6", "opnsense_kea_dhcp6_ha_peer.gone"),
    }
    service.reconfigure.assert_not_called()


def test_delete_without_a_parsable_managed_row_falls_back_to_the_name(tmp_path: Path) -> None:
    broken = ResourceConfig(
        name="broken", type="kea.dhcp6.ha_peers", provider="opnsense", config={}
    )
    service = _service([_live("u1", "gone")])
    result = _call("apply", tmp_path, service, [], managed_resources=None)
    assert [o.resource_name for o in result["resource_outcomes"]] == ["gone"]
    result = _call("apply", tmp_path, service, [], managed_resources=[broken])
    assert result["resources_deleted"] == 0
    assert result["unresolved_managed"] == ["broken"]


def test_get_resource_ids_keyed_by_handle(tmp_path: Path) -> None:
    service = _service([_live("u1", "fw-a")])
    ids = _call("get_resource_ids", tmp_path, service, [_res("fw-a-v6", "fw-a")])
    assert ids == {"fw-a-v6": "u1"}


def test_destroy_reconfigures_only_when_deleted(tmp_path: Path) -> None:
    service = _service([_live("u1", "fw-a")])
    result = _call("destroy", tmp_path, service, [_res("fw-a-v6", "fw-a")])
    assert result["resources_destroyed"] == 1
    service.reconfigure.assert_called_once()

    service = _service([_live("u1", "fw-a")])
    result = _call("destroy", tmp_path, service, [_res("fw-a-v6", "fw-a", lock=True)])
    assert result["locked_skipped"] == 1
    service.reconfigure.assert_not_called()


def test_list(tmp_path: Path) -> None:
    live = [_live("u1", "fw-a")]
    assert _call("list", tmp_path, _service(live)) == live
