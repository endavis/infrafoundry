"""Unit tests for ``KeaDHCPv4SubnetManager`` (#777).

Coverage:
    - plan/apply/destroy delegate to KeaDHCPService correctly.
    - apply emits ``ResourceOutcome`` entries for adds/updates/deletes.
    - apply does NOT call ``service.reconfigure`` directly (the runner
      fires the finalization hook instead).
    - DNS / NTP drift on existing subnets is detected as an update (the
      cutover-regression case from the prod migration plan).
    - get_resource_ids maps live UUIDs to operator-facing names.
    - add_only flag is honored (no deletes when it's set).
    - ``ensure_dhcpv4_enabled`` is invoked with the union of interfaces
      across all subnet resources.
    - The ``FINALIZATION_HOOK`` ClassVar is the documented key
      (``"kea_reconfigure"``, shared with the DHCPv4 reservation
      manager and both DHCPv6 managers).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.components.kea_dhcp4_subnet import (
    KeaDHCPv4SubnetManager,
    _build_subnet_payload,
)
from infrafoundry.providers.opnsense.services.interface_assignment import (
    LiveInterfaceAssignment,
)
from infrafoundry.providers.opnsense.services.kea_dhcp import (
    _drop_non_round_trip_subnet4_fields,
)

# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------


def _subnet(name: str, *, subnet: str = "192.0.2.0/24", **overrides: Any) -> ResourceConfig:
    config: dict[str, Any] = {
        "subnet": subnet,
        "interface": overrides.pop("interface", "opt1"),
        "description": overrides.pop("description", f"{name} desc"),
    }
    config.update(overrides)
    return ResourceConfig(name=name, type="kea.dhcp4.subnets", provider="opnsense", config=config)


SERVICE_PATH = "infrafoundry.providers.opnsense.components.kea_dhcp4_subnet.KeaDHCPService"
IFACE_SERVICE_PATH = (
    "infrafoundry.providers.opnsense.components.kea_dhcp4_subnet.InterfaceAssignmentService"
)


def _make_service_mock(
    *,
    existing: list[dict[str, Any]] | None = None,
    get_responses: dict[str, dict[str, Any]] | None = None,
    add_response: dict[str, Any] | None = None,
) -> MagicMock:
    """Build a ``KeaDHCPService`` mock with sensible defaults."""
    service = MagicMock()
    service.search_dhcpv4_subnets.return_value = existing or []
    if get_responses is not None:
        service.get_dhcpv4_subnet.side_effect = lambda uuid: get_responses.get(
            uuid, {"subnet4": {}}
        )
    else:
        service.get_dhcpv4_subnet.return_value = {"subnet4": {}}
    service.add_dhcpv4_subnet.return_value = add_response or {"result": "saved"}
    service.update_dhcpv4_subnet.return_value = {"result": "saved"}
    return service


# ---------------------------------------------------------------------------
# Class-level metadata
# ---------------------------------------------------------------------------


class TestFinalizationHook:
    """The manager declares the documented hook key."""

    def test_class_attribute_is_kea_reconfigure(self) -> None:
        assert KeaDHCPv4SubnetManager.FINALIZATION_HOOK == "kea_reconfigure"


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------


class TestPlan:
    def test_plan_add_when_subnet_missing(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(existing=[])
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan("test-env", [_subnet("vlan10")])
        assert len(diff.adds) == 1
        assert diff.updates == []
        assert diff.deletes == []
        assert not diff.is_empty

    def test_plan_update_when_fields_differ(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "old desc",
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan("test-env", [_subnet("vlan10", description="new desc")])
        assert diff.adds == []
        assert len(diff.updates) == 1
        uuid, payload = diff.updates[0]
        assert uuid == "u1"
        assert payload["description"] == "new desc"
        assert payload["__name__"] == "vlan10"

    def test_plan_update_when_dns_servers_differ_cutover_regression(self, tmp_path: Path) -> None:
        """Cutover-regression case: DNS server drift detected as an update.

        The 2026-05-08 prod cutover plan listed 7 DNS/NTP-only changes on
        existing subnets that the legacy terraform path captured cleanly.
        After migrating to direct-API the diff engine must detect the same
        drift and emit a single update per subnet (not delete+add).
        """
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                        "option_data": {"domain_name_servers": "192.0.2.101"},
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            # Operator updates DNS servers (e.g., points at new resolvers).
            diff = manager.plan(
                "test-env",
                [_subnet("vlan10", dns_servers=["192.0.2.110", "192.0.2.111"])],
            )
        assert diff.adds == []
        assert len(diff.updates) == 1
        uuid, payload = diff.updates[0]
        assert uuid == "u1"
        # 26.1 wire shape: DHCP options nested under option_data (#1165).
        assert payload["option_data"]["domain_name_servers"] == "192.0.2.110,192.0.2.111"

    def test_plan_update_when_ntp_servers_differ_cutover_regression(self, tmp_path: Path) -> None:
        """Cutover-regression case: NTP server drift detected as an update."""
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                        "option_data": {"ntp_servers": "192.0.2.101"},
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan(
                "test-env",
                [_subnet("vlan10", ntp_servers=["192.0.2.123"])],
            )
        assert diff.adds == []
        assert len(diff.updates) == 1
        _, payload = diff.updates[0]
        assert payload["option_data"]["ntp_servers"] == "192.0.2.123"

    def test_plan_no_change_when_fields_match(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan("test-env", [_subnet("vlan10")])
        assert diff.is_empty

    def test_plan_delete_when_live_subnet_not_in_yaml(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[
                {"subnet": "192.0.2.0/24", "uuid": "u1"},
                {"subnet": "203.0.113.192/26", "uuid": "u9"},
            ],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                    }
                },
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan("test-env", [_subnet("vlan10")])
        assert len(diff.deletes) == 1
        uuid, addr = diff.deletes[0]
        assert uuid == "u9"
        assert addr == "203.0.113.192/26"

    def test_plan_add_only_suppresses_deletes(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[
                {"subnet": "192.0.2.0/24", "uuid": "u1"},
                {"subnet": "203.0.113.192/26", "uuid": "u9"},
            ],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                    }
                },
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan("test-env", [_subnet("vlan10")], add_only=True)
        assert diff.deletes == []
        assert diff.is_empty


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------


class TestInterfaceNotReturnedByLiveApi:
    """OPNsense 26.1 returns no ``interface`` in getSubnet (#1253)."""

    @staticmethod
    def _plan(live: dict[str, Any], **overrides: Any) -> Any:
        manager = KeaDHCPv4SubnetManager(Path("."))
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={"u1": {"subnet4": live}},
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            return manager.plan("test-env", [_subnet("vlan10", interface="lan", **overrides)])

    def test_absent_live_interface_is_not_drift(self) -> None:
        diff = self._plan({"subnet": "192.0.2.0/24", "description": "vlan10 desc"})
        assert diff.updates == []

    def test_present_but_different_live_interface_is_not_drift(self) -> None:
        # ``interface`` is never sent (#2134), so a live value never causes an update.
        diff = self._plan(
            {"subnet": "192.0.2.0/24", "interface": "opt1", "description": "vlan10 desc"}
        )
        assert diff.updates == []

    def test_other_field_differing_still_updates_without_live_interface(self) -> None:
        diff = self._plan({"subnet": "192.0.2.0/24", "description": "old"})
        assert len(diff.updates) == 1
        assert "interface" not in diff.updates[0][1]


class TestApply:
    def test_apply_creates_subnet_and_emits_outcome(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(existing=[])
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.apply("test-env", [_subnet("vlan10")])

        service.add_dhcpv4_subnet.assert_called_once()
        # Outgoing payload: subnet/interface/description, no leaked __name__.
        sent = service.add_dhcpv4_subnet.call_args.args[0]
        assert "__name__" not in sent
        assert sent["subnet"] == "192.0.2.0/24"

        assert result["resources_created"] == 1
        outcomes = result["resource_outcomes"]
        assert len(outcomes) == 1
        assert outcomes[0].action == "add"
        assert outcomes[0].resource_name == "vlan10"
        assert outcomes[0].address == "opnsense_kea_subnet.vlan10"
        # The reconfigure call lives on the runner's finalization hook,
        # not on the manager — verify the manager doesn't fire it directly.
        service.reconfigure.assert_not_called()

    def test_apply_updates_subnet_when_fields_differ(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "old desc",
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.apply("test-env", [_subnet("vlan10", description="new desc")])

        service.update_dhcpv4_subnet.assert_called_once()
        update_uuid, update_payload = service.update_dhcpv4_subnet.call_args.args
        assert update_uuid == "u1"
        assert "__name__" not in update_payload
        assert update_payload["description"] == "new desc"

        assert result["resources_updated"] == 1
        outcomes = result["resource_outcomes"]
        assert outcomes[0].action == "update"
        assert outcomes[0].resource_name == "vlan10"
        service.reconfigure.assert_not_called()

    def test_apply_deletes_subnet_not_in_yaml(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[
                {"subnet": "192.0.2.0/24", "uuid": "u1"},
                {"subnet": "203.0.113.192/26", "uuid": "u9"},
            ],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                    }
                },
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.apply("test-env", [_subnet("vlan10")])

        service.delete_dhcpv4_subnet.assert_called_once_with("u9")
        assert result["resources_deleted"] == 1
        outcome = result["resource_outcomes"][0]
        assert outcome.action == "delete"
        assert outcome.resource_name == "subnet-203.0.113.192/26"
        service.reconfigure.assert_not_called()

    def test_apply_calls_ensure_dhcpv4_enabled_with_sorted_interfaces(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(existing=[])
        resources = [
            _subnet("vlan10", subnet="192.0.2.0/24", interface="opt2"),
            _subnet("vlan20", subnet="203.0.113.128/26", interface="opt1"),
        ]
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            manager.apply("test-env", resources)
        service.ensure_dhcpv4_enabled.assert_called_once_with(["opt1", "opt2"])

    def test_apply_skips_ensure_dhcpv4_enabled_when_no_interfaces(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(existing=[])
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            # An empty resource list means no interfaces — no enable call.
            manager.apply("test-env", [])
        service.ensure_dhcpv4_enabled.assert_not_called()

    def test_apply_threads_add_only(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "203.0.113.192/26", "uuid": "u9"}],
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.apply("test-env", [], add_only=True)
        # add_only suppresses the otherwise-implied delete of u9.
        service.delete_dhcpv4_subnet.assert_not_called()
        assert result["resources_deleted"] == 0

    def test_apply_idempotent_no_changes_on_reapply(self, tmp_path: Path) -> None:
        """Re-applying a no-change YAML produces 0/0/0 (the round-trip property)."""
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.apply("test-env", [_subnet("vlan10")])
        assert result["resources_created"] == 0
        assert result["resources_updated"] == 0
        assert result["resources_deleted"] == 0


# ---------------------------------------------------------------------------
# destroy
# ---------------------------------------------------------------------------


class TestDestroy:
    def test_destroy_deletes_matching_subnets(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.destroy("test-env", [_subnet("vlan10")])
        service.delete_dhcpv4_subnet.assert_called_once_with("u1")
        assert result["resources_destroyed"] == 1
        assert result["locked_skipped"] == 0

    def test_destroy_skips_when_no_match(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(existing=[])
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.destroy("test-env", [_subnet("vlan10")])
        service.delete_dhcpv4_subnet.assert_not_called()
        assert result["resources_destroyed"] == 0


# ---------------------------------------------------------------------------
# get_resource_ids
# ---------------------------------------------------------------------------


class TestGetResourceIds:
    def test_maps_names_to_uuids(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[
                {"subnet": "192.0.2.0/24", "uuid": "u1"},
                {"subnet": "203.0.113.128/26", "uuid": "u2"},
            ],
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.get_resource_ids(
                "test-env",
                [
                    _subnet("vlan10", subnet="192.0.2.0/24"),
                    _subnet("vlan20", subnet="203.0.113.128/26"),
                ],
            )
        assert result == {"vlan10": "u1", "vlan20": "u2"}

    def test_omits_resources_with_no_live_match(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = manager.get_resource_ids(
                "test-env",
                [
                    _subnet("vlan10", subnet="192.0.2.0/24"),
                    _subnet("vlan99", subnet="203.0.113.192/26"),
                ],
            )
        assert result == {"vlan10": "u1"}


def _selected(*values: str) -> dict[str, dict[str, Any]]:
    """Live option-dict shape for a multi-select option (as getSubnet returns it)."""
    return {v: {"value": v, "selected": 1} for v in values}


class TestOptionDataWireShape:
    """DHCP options go nested under option_data on 26.1 (#1165)."""

    def test_payload_nests_every_option_and_sends_no_flat_keys(self) -> None:
        payload = _build_subnet_payload(
            _subnet(
                "test-lan",
                routers=["203.0.113.1"],
                dns_servers=["203.0.113.11", "203.0.113.12"],
                ntp_servers=["203.0.113.1"],
                domain_search=["example.net"],
                domain_name="example.net",
            )
        )

        assert payload["option_data"] == {
            "routers": "203.0.113.1",
            "domain_name_servers": "203.0.113.11,203.0.113.12",
            "ntp_servers": "203.0.113.1",
            "domain_search": "example.net",
            "domain_name": "example.net",
        }
        assert not [
            k for k in payload if k.startswith("option_data_") and k != "option_data_autocollect"
        ]
        assert "domain_name" not in payload

    def test_payload_has_no_option_data_when_none_set(self) -> None:
        assert "option_data" not in _build_subnet_payload(_subnet("plain"))

    def test_missing_live_router_plans_an_update(self, tmp_path: Path) -> None:
        # The fw-test case: created through the API, routers left empty.
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "description": "vlan10 desc",
                        "option_data": {"routers": {"": {"value": "", "selected": 1}}},
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan("test-env", [_subnet("vlan10", routers=["192.0.2.1"])])

        assert len(diff.updates) == 1
        assert diff.updates[0][1]["option_data"] == {"routers": "192.0.2.1"}

    def test_matching_live_options_need_no_update_in_any_order(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                        "option_data": {
                            "routers": _selected("192.0.2.1"),
                            "domain_name_servers": _selected("192.0.2.2", "192.0.2.1"),
                            "domain_name": "lab.local",
                        },
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan(
                "test-env",
                [
                    _subnet(
                        "vlan10",
                        routers=["192.0.2.1"],
                        dns_servers=["192.0.2.2", "192.0.2.1"],
                        domain_name="lab.local",
                    )
                ],
            )

        assert diff.updates == []

    def test_option_not_set_in_yaml_is_not_drift(self, tmp_path: Path) -> None:
        # Prod subnets: options filled in the GUI, YAML relies on auto_collect.
        manager = KeaDHCPv4SubnetManager(tmp_path)
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "interface": "opt1",
                        "description": "vlan10 desc",
                        "option_data": {
                            "routers": _selected("192.0.2.1"),
                            "domain_name_servers": _selected("192.0.2.1"),
                        },
                    }
                }
            },
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = manager.plan("test-env", [_subnet("vlan10")])

        assert diff.updates == []


class TestExportReadsDottedOptionKeys:
    """export_to_yaml reads the dotted option keys 26.1 search rows carry (#1165)."""

    def test_dhcpv4_options_survive_export(self) -> None:
        import yaml

        from infrafoundry.providers.opnsense.services.kea_dhcp import KeaDHCPService

        service = KeaDHCPService(MagicMock())
        # Shape of a live searchSubnet row on fw-prod (198.51.100.0/24).
        row = {
            "subnet": "198.51.100.0/24",
            "description": "opt2 network",
            "pools": "198.51.100.100-198.51.100.199",
            "option_data_autocollect": "1",
            "option_data.routers": "198.51.100.1",
            "option_data.domain_name_servers": "198.51.100.1,203.0.113.11",
            "option_data.domain_name": "example.net",
            "option_data.ntp_servers": "198.51.100.1",
        }
        with (
            patch.object(service, "search_dhcpv4_subnets", return_value=[row]),
            patch.object(service, "search_dhcpv4_reservations", return_value=[]),
            patch.object(service, "search_dhcpv6_subnets", return_value=[]),
            patch.object(service, "search_dhcpv6_reservations", return_value=[]),
        ):
            doc = yaml.safe_load(service.export_to_yaml())

        [subnet] = doc["opnsense"]["kea"]["dhcp4"]["subnets"]
        assert subnet["config"]["routers"] == ["198.51.100.1"]
        assert subnet["config"]["dns_servers"] == ["198.51.100.1", "203.0.113.11"]
        assert subnet["config"]["domain_name"] == "example.net"
        assert subnet["config"]["ntp_servers"] == ["198.51.100.1"]


class TestDropNonRoundTripSubnet4Fields:
    """Direct tests of the DHCPv4 drop helper for ``interface``."""

    def test_drops_interface_from_both_sides_when_live_empty(self) -> None:
        from infrafoundry.providers.opnsense.services.kea_dhcp import (
            _drop_non_round_trip_subnet4_fields,
        )

        current = {"interface": "", "description": "a"}
        desired = {"interface": "lan", "description": "a"}
        _drop_non_round_trip_subnet4_fields(current, desired)
        assert "interface" not in current
        assert "interface" not in desired

    def test_keeps_interface_when_live_present(self) -> None:
        from infrafoundry.providers.opnsense.services.kea_dhcp import (
            _drop_non_round_trip_subnet4_fields,
        )

        current = {"interface": "opt1"}
        desired = {"interface": "lan"}
        _drop_non_round_trip_subnet4_fields(current, desired)
        assert current == {"interface": "opt1"}
        assert desired == {"interface": "lan"}


# ---------------------------------------------------------------------------
# auto_collect fill (#2001)
# ---------------------------------------------------------------------------


def _assignment(name: str, ipv4: dict[str, Any] | None = None) -> ResourceConfig:
    config: dict[str, Any] = {"device": "vtnet1"}
    if ipv4 is not None:
        config["ipv4"] = ipv4
    return ResourceConfig(
        name=name, type="interfaces.assignments", provider="opnsense", config=config
    )


def _static(address: str, prefix: int = 24) -> dict[str, Any]:
    return {"type": "static", "address": address, "subnet": prefix}


def _live_row(name: str, ipaddr: str, subnet: str = "24") -> LiveInterfaceAssignment:
    return LiveInterfaceAssignment(
        identifier=name,
        device="vtnet1",
        description="",
        is_physical=True,
        ipv4={"ipaddr": ipaddr, "subnet": subnet},
        ipv6={},
        macaddr="02:00:00:00:00:01",
        mtu=0,
    )


def _auto_subnet(name: str = "lan", **overrides: Any) -> ResourceConfig:
    return _subnet(name, auto_collect=True, **overrides)


_FILLED = {"routers": "192.0.2.1", "domain_name_servers": "192.0.2.1"}


def _plan(
    tmp_path: Path,
    resources: list[ResourceConfig],
    siblings: list[ResourceConfig] | None,
    *,
    service: MagicMock | None = None,
    live: list[LiveInterfaceAssignment] | Exception | None = None,
) -> tuple[Any, MagicMock]:
    """Plan with both services mocked; returns the diff and the iface service class mock."""
    kea = service or _make_service_mock(existing=[])
    with patch(SERVICE_PATH) as svc_cls, patch(IFACE_SERVICE_PATH) as iface_cls:
        svc_cls.from_environment.return_value = kea
        iface = iface_cls.from_environment.return_value
        if isinstance(live, Exception):
            iface.list.side_effect = live
        else:
            iface.list.return_value = live or []
        diff = KeaDHCPv4SubnetManager(tmp_path).plan(
            "test-env", resources, sibling_resources=siblings
        )
    return diff, iface_cls


class TestAutoCollectFill:
    """An auto_collect subnet gets routers and DNS from its interface address (#2001)."""

    def test_add_fills_options_from_config(self, tmp_path: Path) -> None:
        diff, iface_cls = _plan(
            tmp_path, [_auto_subnet()], [_assignment("opt1", _static("192.0.2.1"))]
        )
        assert diff.adds[0]["option_data"] == _FILLED
        assert diff.adds[0]["option_data_autocollect"] == "1"
        assert diff.warnings == []
        iface_cls.from_environment.assert_not_called()

    def test_match_by_cidr_without_interface(self, tmp_path: Path) -> None:
        resource = ResourceConfig(
            name="guest",
            type="kea.dhcp4.subnets",
            provider="opnsense",
            config={"subnet": "198.51.100.0/24", "auto_collect": True},
        )
        siblings = [
            _assignment("opt1", _static("192.0.2.1")),
            _assignment("opt2", _static("198.51.100.1")),
        ]
        diff, _ = _plan(tmp_path, [resource], siblings)
        assert diff.adds[0]["option_data"]["routers"] == "198.51.100.1"

    def test_ambiguous_cidr_match_warns(self, tmp_path: Path) -> None:
        resource = ResourceConfig(
            name="guest",
            type="kea.dhcp4.subnets",
            provider="opnsense",
            config={"subnet": "192.0.2.0/25", "auto_collect": True},
        )
        siblings = [
            _assignment("opt1", _static("192.0.2.1")),
            _assignment("opt2", _static("192.0.2.2")),
        ]
        diff, _ = _plan(tmp_path, [resource], siblings)
        assert "option_data" not in diff.adds[0]
        assert len(diff.warnings) == 1
        assert "guest" in diff.warnings[0]

    def test_explicit_routers_kept(self, tmp_path: Path) -> None:
        diff, _ = _plan(
            tmp_path,
            [_auto_subnet(routers=["192.0.2.254"])],
            [_assignment("opt1", _static("192.0.2.1"))],
        )
        assert diff.adds[0]["option_data"] == {
            "routers": "192.0.2.254",
            "domain_name_servers": "192.0.2.1",
        }

    def test_no_fill_without_auto_collect(self, tmp_path: Path) -> None:
        for resource in (_subnet("a"), _subnet("b", auto_collect=False)):
            diff, iface_cls = _plan(
                tmp_path, [resource], [_assignment("opt1", _static("192.0.2.1"))]
            )
            assert "option_data" not in diff.adds[0]
            iface_cls.from_environment.assert_not_called()

    def test_apply_renumber_adds_filled_and_deletes_old(self, tmp_path: Path) -> None:
        kea = _make_service_mock(existing=[{"subnet": "198.51.100.0/24", "uuid": "old"}])
        with patch(SERVICE_PATH) as svc_cls, patch(IFACE_SERVICE_PATH) as iface_cls:
            svc_cls.from_environment.return_value = kea
            KeaDHCPv4SubnetManager(tmp_path).apply(
                "test-env",
                [_auto_subnet()],
                sibling_resources=[_assignment("opt1", _static("192.0.2.1"))],
                managed_sibling_resources=[],
                managed_resources=[_subnet("old", subnet="198.51.100.0/24")],
            )
        assert kea.add_dhcpv4_subnet.call_args.args[0]["option_data"] == _FILLED
        kea.delete_dhcpv4_subnet.assert_called_once_with("old")
        iface_cls.from_environment.assert_not_called()

    def test_existing_filled_subnet_is_not_drift(self, tmp_path: Path) -> None:
        kea = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "description": "lan desc",
                        "option_data_autocollect": "1",
                        "option_data": {
                            "routers": _selected("192.0.2.1"),
                            "domain_name_servers": _selected("192.0.2.1"),
                        },
                    }
                }
            },
        )
        diff, _ = _plan(
            tmp_path, [_auto_subnet()], [_assignment("opt1", _static("192.0.2.1"))], service=kea
        )
        assert diff.updates == []

    def test_existing_empty_subnet_is_repaired(self, tmp_path: Path) -> None:
        empty = {"": {"value": "", "selected": 1}}
        kea = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "description": "lan desc",
                        "option_data_autocollect": "1",
                        "option_data": {"routers": empty, "domain_name_servers": empty},
                    }
                }
            },
        )
        diff, _ = _plan(
            tmp_path, [_auto_subnet()], [_assignment("opt1", _static("192.0.2.1"))], service=kea
        )
        assert len(diff.updates) == 1
        assert diff.updates[0][1]["option_data"] == _FILLED

    def test_dhcp_config_warns_without_live_lookup(self, tmp_path: Path) -> None:
        diff, iface_cls = _plan(tmp_path, [_auto_subnet()], [_assignment("opt1", {"type": "dhcp"})])
        assert "option_data" not in diff.adds[0]
        assert len(diff.warnings) == 1
        assert "'lan'" in diff.warnings[0]
        iface_cls.from_environment.assert_not_called()

    def test_live_fallback_reads_once(self, tmp_path: Path) -> None:
        resources = [
            _auto_subnet("a"),
            _auto_subnet("b", subnet="198.51.100.0/24", interface="opt2"),
        ]
        live = [_live_row("opt1", "192.0.2.1"), _live_row("opt2", "198.51.100.1")]
        diff, iface_cls = _plan(tmp_path, resources, [], live=live)
        assert diff.adds[0]["option_data"]["routers"] == "192.0.2.1"
        assert diff.adds[1]["option_data"]["routers"] == "198.51.100.1"
        iface_cls.from_environment.return_value.list.assert_called_once()

    def test_unmanaged_ipv4_block_uses_live(self, tmp_path: Path) -> None:
        diff, _ = _plan(
            tmp_path,
            [_auto_subnet()],
            [_assignment("opt1")],
            live=[_live_row("opt1", "192.0.2.1")],
        )
        assert diff.adds[0]["option_data"] == _FILLED

    def test_live_dhcp_or_error_warns_and_does_not_fail(self, tmp_path: Path) -> None:
        for live in ([_live_row("opt1", "dhcp")], RuntimeError("api down")):
            diff, _ = _plan(tmp_path, [_auto_subnet()], [], live=live)
            assert "option_data" not in diff.adds[0]
            assert len(diff.warnings) == 1

    def test_address_outside_subnet_warns(self, tmp_path: Path) -> None:
        diff, _ = _plan(tmp_path, [_auto_subnet()], [_assignment("opt1", _static("198.51.100.1"))])
        assert "option_data" not in diff.adds[0]
        assert len(diff.warnings) == 1

    def test_unresolvable_existing_filled_subnet_does_not_warn(self, tmp_path: Path) -> None:
        kea = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={
                "u1": {
                    "subnet4": {
                        "subnet": "192.0.2.0/24",
                        "description": "lan desc",
                        "option_data_autocollect": "1",
                        "option_data": {
                            "routers": _selected("192.0.2.1"),
                            "domain_name_servers": _selected("192.0.2.1"),
                        },
                    }
                }
            },
        )
        diff, _ = _plan(tmp_path, [_auto_subnet()], [], service=kea, live=[])
        assert diff.warnings == []
        assert diff.updates == []

    def test_deletes_only_does_no_lookup(self, tmp_path: Path) -> None:
        kea = _make_service_mock(existing=[])
        with patch(SERVICE_PATH) as svc_cls, patch(IFACE_SERVICE_PATH) as iface_cls:
            svc_cls.from_environment.return_value = kea
            KeaDHCPv4SubnetManager(tmp_path).apply(
                "test-env", [_auto_subnet()], deletes_only=True, sibling_resources=[]
            )
        iface_cls.from_environment.assert_not_called()
        kea.add_dhcpv4_subnet.assert_not_called()

    def test_destroy_and_get_resource_ids_accept_sibling_resources(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        kea = _make_service_mock(existing=[])
        kea.search_dhcpv4_reservations.return_value = []
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = kea
            manager.destroy("test-env", [_auto_subnet()], sibling_resources=[])
            assert (
                manager.get_resource_ids("test-env", [_auto_subnet()], sibling_resources=[]) == {}
            )

    def test_plan_accepts_managed_sibling_resources(self, tmp_path: Path) -> None:
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = _make_service_mock(existing=[])
            KeaDHCPv4SubnetManager(tmp_path).plan(
                "test-env", [_subnet("a")], managed_sibling_resources=[]
            )


_FAR_FUTURE = "4102444800"  # year 2100, so the lease is always active
_OLD = "192.0.2.0/24"
_NEW = "198.51.100.0/24"
_MAC = "02:00:00:00:00:01"


def _renumber_service(*, interface: str = "opt1", lifetime: str = "") -> MagicMock:
    """A box with ``_OLD`` live on ``opt1``, one lease and one reservation on it."""
    service = _make_service_mock(
        existing=[{"subnet": _OLD, "uuid": "u-old"}],
        get_responses={
            "u-old": {
                "subnet4": {"subnet": _OLD, "interface": interface, "valid_lifetime": lifetime}
            }
        },
    )
    service.search_dhcpv4_leases.return_value = [
        {"hwaddr": _MAC, "address": "192.0.2.50", "hostname": "host-a", "expire": _FAR_FUTURE},
        {"hwaddr": "02:00:00:00:00:09", "address": "203.0.113.5", "expire": _FAR_FUTURE},
    ]
    service.search_dhcpv4_reservations.return_value = [
        {"hw_address": _MAC, "ip_address": "192.0.2.9", "subnet": "u-old", "uuid": "r1"}
    ]
    return service


class TestRenumberedSubnet:
    """A CIDR change on one interface lists the live clients and reports them (#2000)."""

    def _plan(self, tmp_path: Path, service: MagicMock, new: ResourceConfig) -> Any:
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            return KeaDHCPv4SubnetManager(tmp_path).plan(
                "test-env", [new], managed_resources=[_subnet("old", subnet=_OLD)]
            )

    def test_lease_check_flag_is_declared(self) -> None:
        assert KeaDHCPv4SubnetManager.DHCP_LEASE_CHECK is True

    def test_plan_pairs_delete_and_add_and_warns(self, tmp_path: Path) -> None:
        diff = self._plan(tmp_path, _renumber_service(), _subnet("new", subnet=_NEW))
        assert len(diff.adds) == 1
        assert [c for _, c in diff.deletes] == [_OLD]
        (pair,) = diff.renumbered
        assert (pair.old_cidr, pair.new_cidr, pair.interface) == (_OLD, _NEW, "opt1")
        assert pair.restart is False
        assert [lease.mac for lease in pair.leases] == [_MAC]
        text = "\n".join(diff.warnings)
        assert f"{_MAC} 192.0.2.50 host-a" in text
        assert "192.0.2.9" in text
        assert "4000 s" in text

    def test_warning_uses_the_live_valid_lifetime(self, tmp_path: Path) -> None:
        diff = self._plan(tmp_path, _renumber_service(lifetime="300"), _subnet("n", subnet=_NEW))
        assert "300 s" in "\n".join(diff.warnings)

    def test_restart_flag_is_reported_and_never_sent(self, tmp_path: Path) -> None:
        new = _subnet("new", subnet=_NEW, restart_guests_on_renumber=True)
        diff = self._plan(tmp_path, _renumber_service(), new)
        assert diff.renumbered[0].restart is True
        assert "will be rebooted" in "\n".join(diff.warnings)
        assert "restart_guests_on_renumber" not in _build_subnet_payload(new)
        assert "restart_guests_on_renumber" not in diff.adds[0]

    def test_different_interface_is_not_a_pair_and_reads_no_leases(self, tmp_path: Path) -> None:
        service = _renumber_service()
        diff = self._plan(tmp_path, service, _subnet("new", subnet=_NEW, interface="opt2"))
        assert diff.renumbered == []
        service.search_dhcpv4_leases.assert_not_called()

    def test_plain_delete_reads_no_leases(self, tmp_path: Path) -> None:
        service = _renumber_service()
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = KeaDHCPv4SubnetManager(tmp_path).plan("test-env", [])
        assert diff.renumbered == []
        service.search_dhcpv4_leases.assert_not_called()

    def test_apply_reads_leases_before_deleting_and_returns_the_moved_clients(
        self, tmp_path: Path
    ) -> None:
        service = _renumber_service()
        # The reservation phase ran first, so none is left to block the delete.
        service.search_dhcpv4_reservations.return_value = []
        calls: list[str] = []
        leases = service.search_dhcpv4_leases.return_value

        def search_leases() -> list[dict[str, Any]]:
            calls.append("leases")
            return cast("list[dict[str, Any]]", leases)

        def delete_subnet(uuid: str) -> None:
            calls.append("delete")

        service.search_dhcpv4_leases.side_effect = search_leases
        service.delete_dhcpv4_subnet.side_effect = delete_subnet
        new = _subnet("new", subnet=_NEW, restart_guests_on_renumber=True)
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = KeaDHCPv4SubnetManager(tmp_path).apply(
                "test-env",
                [new],
                deletes_only=True,
                managed_resources=[_subnet("old", subnet=_OLD)],
            )
        assert calls == ["leases", "delete"]
        assert result["moved_dhcp_clients"] == [
            {
                "mac": _MAC,
                "address": "192.0.2.50",
                "hostname": "host-a",
                "subnet": _OLD,
                "new_subnet": _NEW,
                "interface": "opt1",
                "restart": True,
                "reserved": False,
            }
        ]

    def test_apply_without_a_pair_returns_no_moved_clients(self, tmp_path: Path) -> None:
        service = _make_service_mock(existing=[])
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = KeaDHCPv4SubnetManager(tmp_path).apply("test-env", [_subnet("a")])
        assert result["moved_dhcp_clients"] == []


class TestValidLifetimeReturnedEmpty:
    """An empty ``valid_lifetime`` in a response that carries the key is drift (#2006)."""

    @staticmethod
    def _plan(live: dict[str, Any], **overrides: Any) -> Any:
        manager = KeaDHCPv4SubnetManager(Path("."))
        service = _make_service_mock(
            existing=[{"subnet": "192.0.2.0/24", "uuid": "u1"}],
            get_responses={"u1": {"subnet4": live}},
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            return manager.plan("test-env", [_subnet("vlan10", **overrides)])

    @staticmethod
    def _live(**extra: Any) -> dict[str, Any]:
        return {
            "subnet": "192.0.2.0/24",
            "interface": "opt1",
            "description": "vlan10 desc",
            **extra,
        }

    def test_key_present_and_empty_with_configured_lifetime_updates(self) -> None:
        diff = self._plan(self._live(valid_lifetime=""), valid_lifetime=86400)
        assert len(diff.updates) == 1
        assert diff.updates[0][1]["valid_lifetime"] == "86400"

    def test_key_absent_does_not_update(self) -> None:
        diff = self._plan(self._live(), valid_lifetime=86400)
        assert diff.updates == []

    def test_key_present_and_equal_does_not_update(self) -> None:
        diff = self._plan(self._live(valid_lifetime="86400"), valid_lifetime=86400)
        assert diff.updates == []

    def test_key_present_and_empty_without_configured_lifetime_does_not_update(self) -> None:
        diff = self._plan(self._live(valid_lifetime=""))
        assert diff.updates == []


class TestDropSubnet4FieldsReturnedFields:
    """``returned_fields`` keeps an empty ``valid_lifetime`` in the comparison (#2006)."""

    def test_default_drops_empty_valid_lifetime(self) -> None:
        current = {"subnet": "192.0.2.0/24", "valid_lifetime": ""}
        desired = {"subnet": "192.0.2.0/24", "valid_lifetime": "86400"}
        _drop_non_round_trip_subnet4_fields(current, desired)
        assert "valid_lifetime" not in current
        assert "valid_lifetime" not in desired

    def test_returned_key_keeps_empty_valid_lifetime(self) -> None:
        current = {"subnet": "192.0.2.0/24", "valid_lifetime": ""}
        desired = {"subnet": "192.0.2.0/24", "valid_lifetime": "86400"}
        _drop_non_round_trip_subnet4_fields(current, desired, returned_fields={"valid_lifetime"})
        assert current["valid_lifetime"] == ""
        assert desired["valid_lifetime"] == "86400"
        assert current != desired

    def test_key_not_returned_drops_valid_lifetime(self) -> None:
        current = {"subnet": "192.0.2.0/24", "valid_lifetime": ""}
        desired = {"subnet": "192.0.2.0/24", "valid_lifetime": "86400"}
        _drop_non_round_trip_subnet4_fields(current, desired, returned_fields={"subnet"})
        assert "valid_lifetime" not in current
        assert "valid_lifetime" not in desired

    def test_empty_interface_still_dropped_when_returned(self) -> None:
        current = {"interface": "", "valid_lifetime": ""}
        desired = {"interface": "opt1", "valid_lifetime": "86400"}
        _drop_non_round_trip_subnet4_fields(
            current, desired, returned_fields={"interface", "valid_lifetime"}
        )
        assert "interface" not in current
        assert "interface" not in desired
        assert "valid_lifetime" in current


# ---------------------------------------------------------------------------
# Fields removed from YAML are cleared or unmanaged, and the next plan is empty (#2048)
# ---------------------------------------------------------------------------


class _FakeBox:
    """A subnet record that, like OPNsense's ``setSubnet``, changes only the fields it is sent."""

    def __init__(self, record: dict[str, Any], key: str = "subnet4") -> None:
        self.record = record
        self.key = key
        self.updates: list[dict[str, Any]] = []

    def service(self) -> MagicMock:
        service = _make_service_mock(existing=[{"subnet": self.record["subnet"], "uuid": "u1"}])
        service.get_dhcpv4_subnet.side_effect = lambda _uuid: {
            self.key: json.loads(json.dumps(self.record))
        }
        service.update_dhcpv4_subnet.side_effect = self._update
        service.update_dhcpv6_subnet.side_effect = self._update
        service.get_dhcpv6_subnet.side_effect = service.get_dhcpv4_subnet.side_effect
        service.search_dhcpv6_subnets.return_value = service.search_dhcpv4_subnets.return_value
        return service

    def _update(self, _uuid: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.updates.append(json.loads(json.dumps(payload)))
        for field, value in payload.items():
            if field == "option_data":
                self.record.setdefault("option_data", {}).update(value)
            else:
                self.record[field] = value
        return {"result": "saved"}


def _live4(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "subnet": "192.0.2.0/24",
        "interface": "opt1",
        "description": "lan desc",
        "pools": "192.0.2.10-192.0.2.99",
        "valid_lifetime": "7200",
        "match_client_id": "1",
        "option_data_autocollect": "0",
        "option_data": {
            "routers": "192.0.2.1",
            "domain_name_servers": "192.0.2.53",
            "ntp_servers": "192.0.2.123",
            "domain_search": "example.com",
            "domain_name": "example.com",
        },
    }
    record.update(overrides)
    return record


def _plan_apply_plan(tmp_path: Path, box: _FakeBox, resources: list[ResourceConfig]) -> Any:
    manager = KeaDHCPv4SubnetManager(tmp_path)
    with patch(SERVICE_PATH) as svc_cls:
        svc_cls.from_environment.return_value = box.service()
        first = manager.plan("test-env", resources)
        manager.apply("test-env", resources)
        second = manager.plan("test-env", resources)
    return first, second


class TestRemovedFields:
    def test_removed_pools_description_and_lifetime_are_cleared(self, tmp_path: Path) -> None:
        box = _FakeBox(_live4())
        bare = ResourceConfig(
            name="lan",
            type="kea.dhcp4.subnets",
            provider="opnsense",
            config={"subnet": "192.0.2.0/24", "interface": "opt1"},
        )
        first, second = _plan_apply_plan(tmp_path, box, [bare])
        assert len(first.updates) == 1
        sent = box.updates[0]
        assert sent["pools"] == ""
        assert sent["description"] == ""
        assert sent["valid_lifetime"] == ""
        assert second.updates == []
        assert second.is_empty

    def test_options_are_cleared_when_auto_collect_is_off(self, tmp_path: Path) -> None:
        box = _FakeBox(_live4())
        resource = _subnet("lan", auto_collect=False, description="lan desc")
        first, second = _plan_apply_plan(tmp_path, box, [resource])
        assert len(first.updates) == 1
        assert box.updates[0]["option_data"] == {
            "routers": "",
            "domain_name_servers": "",
            "ntp_servers": "",
            "domain_search": "",
            "domain_name": "",
        }
        assert box.record["option_data"]["domain_name_servers"] == ""
        assert second.is_empty

    def test_kept_option_survives_a_cleared_sibling(self, tmp_path: Path) -> None:
        box = _FakeBox(_live4())
        resource = _subnet(
            "lan",
            auto_collect=False,
            description="lan desc",
            pools=["192.0.2.10-192.0.2.99"],
            valid_lifetime=7200,
            dns_servers=["192.0.2.53"],
        )
        first, second = _plan_apply_plan(tmp_path, box, [resource])
        assert len(first.updates) == 1
        option_data = box.updates[0]["option_data"]
        assert option_data["domain_name_servers"] == "192.0.2.53"
        assert option_data["routers"] == ""
        assert second.is_empty

    @pytest.mark.parametrize("autocollect", ["1", "0"])
    def test_options_stay_unmanaged_when_auto_collect_is_not_declared(
        self, tmp_path: Path, autocollect: str
    ) -> None:
        # OPNsense fills the options of an auto_collect subnet; YAML that says nothing
        # about auto_collect must not fight it.
        live = _live4(option_data_autocollect=autocollect, match_client_id="0")
        box = _FakeBox(live)
        resource = _subnet(
            "lan",
            description="lan desc",
            pools=["192.0.2.10-192.0.2.99"],
            valid_lifetime=7200,
        )
        first, second = _plan_apply_plan(tmp_path, box, [resource])
        assert first.is_empty
        assert box.updates == []
        assert second.is_empty

    def test_auto_collect_subnet_keeps_filled_options_and_clears_pools(
        self, tmp_path: Path
    ) -> None:
        live = _live4(option_data_autocollect="1")
        box = _FakeBox(live)
        resource = _subnet("lan", description="lan desc", auto_collect=True)
        first, second = _plan_apply_plan(tmp_path, box, [resource])
        assert len(first.updates) == 1
        sent = box.updates[0]
        assert sent["pools"] == ""
        assert sent["option_data_autocollect"] == "1"
        # no option is touched: OPNsense fills routers and DNS, the rest is not ours
        assert box.record["option_data"]["routers"] == "192.0.2.1"
        assert box.record["option_data"]["ntp_servers"] == "192.0.2.123"
        assert second.is_empty

    def test_flags_and_interface_left_out_are_unmanaged(self, tmp_path: Path) -> None:
        box = _FakeBox(_live4(match_client_id="0"))
        bare = ResourceConfig(
            name="lan",
            type="kea.dhcp4.subnets",
            provider="opnsense",
            config={
                "subnet": "192.0.2.0/24",
                "description": "lan desc",
                "pools": ["192.0.2.10-192.0.2.99"],
                "valid_lifetime": 7200,
            },
        )
        first, second = _plan_apply_plan(tmp_path, box, [bare])
        assert first.is_empty
        assert second.is_empty

    def test_a_fresh_add_does_not_send_empty_fields(self, tmp_path: Path) -> None:
        service = _make_service_mock(existing=[])
        bare = ResourceConfig(
            name="lan",
            type="kea.dhcp4.subnets",
            provider="opnsense",
            config={"subnet": "192.0.2.0/24", "interface": "opt1"},
        )
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = KeaDHCPv4SubnetManager(tmp_path).plan("test-env", [bare])
        assert set(diff.adds[0]) == {"subnet", "__name__"}


class TestInterfaceIsNeverSent:
    """``interface`` selects Kea's listen interfaces; it is not a subnet write field (#2134)."""

    def test_payload_has_no_interface(self) -> None:
        assert "interface" not in _build_subnet_payload(_subnet("lan"))

    def test_add_and_apply_send_no_interface(self, tmp_path: Path) -> None:
        service = _make_service_mock(existing=[])
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            manager = KeaDHCPv4SubnetManager(tmp_path)
            diff = manager.plan("test-env", [_subnet("lan")])
            manager.apply("test-env", [_subnet("lan")])
        assert "interface" not in diff.adds[0]
        assert "interface" not in service.add_dhcpv4_subnet.call_args.args[0]
        service.ensure_dhcpv4_enabled.assert_called_once_with(["opt1"])

    def test_update_sends_no_interface_and_keeps_the_live_one(self, tmp_path: Path) -> None:
        # A live value (a shared-network binding set in the GUI) is left alone.
        box = _FakeBox(_live4(interface="shared-net", description="old"))
        first, second = _plan_apply_plan(tmp_path, box, [_subnet("lan", **_KEPT_FIELDS)])
        assert len(first.updates) == 1
        assert len(box.updates) == 1
        assert "interface" not in box.updates[0]
        assert box.record["interface"] == "shared-net"
        assert second.updates == []
        assert second.is_empty

    def test_auto_collect_still_resolves_through_the_declared_interface(
        self, tmp_path: Path
    ) -> None:
        diff, _ = _plan(tmp_path, [_auto_subnet()], [_assignment("opt1", _static("192.0.2.1"))])
        assert diff.adds[0]["option_data"] == _FILLED
        assert "interface" not in diff.adds[0]

    def test_renumber_pairs_through_the_declared_interface(self, tmp_path: Path) -> None:
        # The live subnet reports ``opt1``; the new one declares it but sends nothing.
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = _renumber_service()
            diff = KeaDHCPv4SubnetManager(tmp_path).plan(
                "test-env",
                [_subnet("new", subnet=_NEW)],
                managed_resources=[_subnet("old", subnet=_OLD)],
            )
        assert [pair.interface for pair in diff.renumbered] == ["opt1"]
        assert "interface" not in diff.adds[0]


_KEPT_FIELDS: dict[str, Any] = {
    "pools": ["192.0.2.10-192.0.2.99"],
    "valid_lifetime": 7200,
    "match_client_id": True,
    "auto_collect": False,
    "routers": ["192.0.2.1"],
    "dns_servers": ["192.0.2.53"],
    "ntp_servers": ["192.0.2.123"],
    "domain_search": ["example.com"],
    "domain_name": "example.com",
}


# ---------------------------------------------------------------------------
# Plan details and the lost-router warning (#2080)
# ---------------------------------------------------------------------------


def _plan_diff(tmp_path: Path, live: dict[str, Any], resource: ResourceConfig) -> Any:
    manager = KeaDHCPv4SubnetManager(tmp_path)
    with patch(SERVICE_PATH) as svc_cls:
        svc_cls.from_environment.return_value = _FakeBox(live).service()
        return manager.plan("test-env", [resource])


def _lines(diff: Any) -> list[str]:
    from infrafoundry.core.plan_details import describe, render_changes

    return [line.plain for line in render_changes(describe(diff, "kea.dhcp4.subnets"))]


class TestPlanDetails:
    def test_the_issue_scenario_names_the_subnet_and_the_cleared_options(
        self, tmp_path: Path
    ) -> None:
        resource = _subnet(
            "guest-dhcp",
            auto_collect=False,
            description="lan desc",
            pools=["192.0.2.10-192.0.2.99"],
            valid_lifetime=7200,
            dns_servers=["192.0.2.53"],
            domain_search=["example.com"],
            domain_name="example.com",
        )
        diff = _plan_diff(tmp_path, _live4(), resource)
        assert _lines(diff) == [
            "    ~ guest-dhcp",
            "        option_data.ntp_servers: 192.0.2.123 -> (empty)",
            "        option_data.routers: 192.0.2.1 -> (empty)",
        ]
        assert len(diff.warnings) == 1
        warning = diff.warnings[0]
        assert "guest-dhcp" in warning and "192.0.2.0/24" in warning
        assert "routers" in warning and "auto_collect: true" in warning

    @pytest.mark.parametrize(
        "overrides",
        [
            {"auto_collect": True},
            {},
            {"auto_collect": False, "routers": ["192.0.2.1"]},
        ],
        ids=["auto-collect-true", "auto-collect-unset", "routers-kept"],
    )
    def test_no_warning_when_the_router_is_kept_or_filled(
        self, tmp_path: Path, overrides: dict[str, Any]
    ) -> None:
        resource = _subnet(
            "lan",
            description="lan desc",
            pools=["192.0.2.10-192.0.2.99"],
            valid_lifetime=7200,
            dns_servers=["192.0.2.53"],
            ntp_servers=["192.0.2.124"],
            domain_search=["example.com"],
            domain_name="example.com",
            **overrides,
        )
        diff = _plan_diff(tmp_path, _live4(), resource)
        assert diff.warnings == []

    def test_no_warning_when_the_live_router_is_empty(self, tmp_path: Path) -> None:
        live = _live4(option_data={"routers": "", "domain_name_servers": "192.0.2.53"})
        resource = _subnet("lan", auto_collect=False, description="lan desc")
        assert _plan_diff(tmp_path, live, resource).warnings == []

    def test_no_warning_for_an_add(self, tmp_path: Path) -> None:
        manager = KeaDHCPv4SubnetManager(tmp_path)
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = _make_service_mock(existing=[])
            diff = manager.plan("test-env", [_subnet("lan", auto_collect=False)])
        assert diff.warnings == []
        assert _lines(diff) == ["    + lan"]

    def test_names_in_the_warning_are_sanitized(self, tmp_path: Path) -> None:
        resource = _subnet("[bold]x\x1b[0m", auto_collect=False, description="lan desc")
        diff = _plan_diff(tmp_path, _live4(), resource)
        assert diff.warnings
        assert "\x1b" not in diff.warnings[0]


def test_lease_subnet_reconcile_flag_is_declared() -> None:
    from infrafoundry.providers.opnsense.components.kea_dhcp4_reservation import (
        KeaDHCPv4ReservationManager,
    )

    assert KeaDHCPv4SubnetManager.LEASE_SUBNET_RECONCILE is True
    assert KeaDHCPv4ReservationManager.LEASE_SUBNET_RECONCILE is True


def _matching_subnet(**overrides: Any) -> ResourceConfig:
    """A subnet entry that equals ``_live4()`` apart from ``overrides``."""
    config: dict[str, Any] = {
        "description": "lan desc",
        "pools": ["192.0.2.10-192.0.2.99"],
        "valid_lifetime": 7200,
    }
    config.update(overrides)
    return _subnet("lan", **config)


class TestMatchClientIdWireKey:
    """The model field is ``match-client-id``; the YAML key stays underscored (#2132)."""

    @pytest.mark.parametrize(("yaml_value", "wire"), [(True, "1"), (False, "0")])
    def test_payload_uses_the_hyphenated_key(self, yaml_value: bool, wire: str) -> None:
        payload = _build_subnet_payload(_subnet("lan", match_client_id=yaml_value))
        assert payload["match-client-id"] == wire
        assert "match_client_id" not in payload

    def test_payload_without_the_key_sends_nothing(self) -> None:
        payload = _build_subnet_payload(_subnet("lan"))
        assert "match-client-id" not in payload
        assert "match_client_id" not in payload

    def test_live_on_and_yaml_off_updates_and_settles(self, tmp_path: Path) -> None:
        box = _FakeBox(_live4(**{"match-client-id": "1"}))
        resource = _matching_subnet(match_client_id=False)
        diff = _plan_diff(tmp_path, _live4(**{"match-client-id": "1"}), resource)
        assert _lines(diff) == ["    ~ lan", "        match_client_id: 1 -> 0"]
        first, second = _plan_apply_plan(tmp_path, box, [resource])
        assert len(first.updates) == 1
        assert box.updates[0]["match-client-id"] == "0"
        assert "match_client_id" not in box.updates[0]
        assert box.record["match-client-id"] == "0"
        assert second.is_empty

    @pytest.mark.parametrize(("live", "yaml_value"), [("1", True), ("0", False)])
    def test_live_equal_is_no_change(self, tmp_path: Path, live: str, yaml_value: bool) -> None:
        box = _FakeBox(_live4(**{"match-client-id": live}))
        first, second = _plan_apply_plan(
            tmp_path, box, [_matching_subnet(match_client_id=yaml_value)]
        )
        assert first.is_empty
        assert box.updates == []
        assert second.is_empty

    def test_key_left_out_keeps_a_live_zero(self, tmp_path: Path) -> None:
        box = _FakeBox(_live4(**{"match-client-id": "0"}))
        first, second = _plan_apply_plan(tmp_path, box, [_matching_subnet()])
        assert first.is_empty
        assert box.updates == []
        assert second.is_empty

    def test_key_left_out_is_not_sent_when_another_field_changes(self, tmp_path: Path) -> None:
        box = _FakeBox(_live4(**{"match-client-id": "0"}))
        resource = _matching_subnet(valid_lifetime=3600)
        first, second = _plan_apply_plan(tmp_path, box, [resource])
        assert len(first.updates) == 1
        assert box.updates[0]["valid_lifetime"] == "3600"
        assert "match-client-id" not in box.updates[0]
        assert "match_client_id" not in box.updates[0]
        assert box.record["match-client-id"] == "0"
        assert second.is_empty

    def test_a_new_subnet_sends_zero_for_false(self, tmp_path: Path) -> None:
        service = _make_service_mock(existing=[])
        resource = _subnet("lan", match_client_id=False)
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            KeaDHCPv4SubnetManager(tmp_path).apply("test-env", [resource])
        sent = service.add_dhcpv4_subnet.call_args.args[0]
        assert sent["match-client-id"] == "0"
        assert "match_client_id" not in sent


# ---------------------------------------------------------------------------
# Pairing by name and the no-effect warning (#2133)
# ---------------------------------------------------------------------------

_OTHER = "203.0.113.0/24"
_THIRD = "198.51.100.128/25"
_RESERVATIONS = "kea.dhcp4.reservations"


def _bare(name: str, *, subnet: str, **overrides: Any) -> ResourceConfig:
    """A subnet entry that declares no ``interface``."""
    resource = _subnet(name, subnet=subnet, **overrides)
    resource.config.pop("interface")
    return resource


def _declared(mac: str, name: str = "r") -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type=_RESERVATIONS,
        provider="opnsense",
        config={"subnet_ref": "s", "hw_address": mac, "ip_address": "198.51.100.9"},
    )


class TestPairByName:
    """An entry that keeps its name is paired through its managed row (#2133)."""

    def _plan(
        self,
        service: MagicMock,
        resources: list[ResourceConfig],
        managed: list[ResourceConfig] | None,
        tmp_path: Path,
        **kwargs: Any,
    ) -> Any:
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            return KeaDHCPv4SubnetManager(tmp_path).plan(
                "test-env", resources, managed_resources=managed, **kwargs
            )

    def test_same_name_without_interface_is_paired(self, tmp_path: Path) -> None:
        diff = self._plan(
            _renumber_service(interface=""),
            [_bare("s", subnet=_NEW, restart_guests_on_renumber=True)],
            [_bare("s", subnet=_OLD)],
            tmp_path,
            dependent_resources=[_declared(_MAC)],
        )
        (pair,) = diff.renumbered
        assert (pair.old_cidr, pair.new_cidr, pair.interface) == (_OLD, _NEW, "")
        assert [lease.mac for lease in pair.leases] == [_MAC]
        text = "\n".join(diff.warnings)
        assert "kea subnet moves" in text
        assert " on " not in text.split(":")[0]
        assert f"{_MAC} 192.0.2.50 host-a" in text
        assert f"will be rebooted: {_MAC}" in text

    def test_apply_delete_phase_returns_the_client(self, tmp_path: Path) -> None:
        service = _renumber_service(interface="")
        service.search_dhcpv4_reservations.return_value = []
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            result = KeaDHCPv4SubnetManager(tmp_path).apply(
                "test-env",
                [_bare("s", subnet=_NEW, restart_guests_on_renumber=True)],
                deletes_only=True,
                managed_resources=[_bare("s", subnet=_OLD)],
                dependent_resources=[_declared(_MAC)],
            )
        (client,) = result["moved_dhcp_clients"]
        assert (client["mac"], client["interface"], client["restart"], client["reserved"]) == (
            _MAC,
            "",
            True,
            True,
        )

    def test_new_cidr_already_live_is_still_paired(self, tmp_path: Path) -> None:
        service = _renumber_service(interface="")
        service.search_dhcpv4_subnets.return_value = [
            {"subnet": _OLD, "uuid": "u-old"},
            {"subnet": _NEW, "uuid": "u-new"},
        ]
        diff = self._plan(service, [_bare("s", subnet=_NEW)], [_bare("s", subnet=_OLD)], tmp_path)
        assert [(p.old_cidr, p.new_cidr) for p in diff.renumbered] == [(_OLD, _NEW)]

    def test_renamed_entry_pairs_through_the_managed_row_interface(self, tmp_path: Path) -> None:
        diff = self._plan(
            _renumber_service(interface=""),
            [_subnet("renamed", subnet=_NEW, interface="opt1")],
            [_subnet("old", subnet=_OLD, interface="opt1")],
            tmp_path,
        )
        (pair,) = diff.renumbered
        assert (pair.old_cidr, pair.new_cidr, pair.interface) == (_OLD, _NEW, "opt1")

    def test_two_renamed_subnets_on_one_interface_are_not_paired(self, tmp_path: Path) -> None:
        service = _renumber_service(interface="")
        diff = self._plan(
            service,
            [_subnet("n1", subnet=_NEW), _subnet("n2", subnet=_OTHER)],
            [_subnet("old", subnet=_OLD)],
            tmp_path,
        )
        assert diff.renumbered == []
        service.search_dhcpv4_leases.assert_not_called()

    def test_two_entries_each_renumbered_under_their_own_name(self, tmp_path: Path) -> None:
        service = _make_service_mock(
            existing=[{"subnet": _OLD, "uuid": "u1"}, {"subnet": _OTHER, "uuid": "u2"}]
        )
        service.search_dhcpv4_leases.return_value = []
        service.search_dhcpv4_reservations.return_value = []
        new_other = "203.0.113.128/25"
        diff = self._plan(
            service,
            [_subnet("a", subnet=_NEW), _subnet("b", subnet=new_other)],
            [_subnet("a", subnet=_OLD), _subnet("b", subnet=_OTHER)],
            tmp_path,
        )
        assert sorted((p.old_cidr, p.new_cidr) for p in diff.renumbered) == sorted(
            [(_OLD, _NEW), (_OTHER, new_other)]
        )

    def test_chain_pairs_the_first_entry_only(self, tmp_path: Path) -> None:
        service = _make_service_mock(
            existing=[{"subnet": _OLD, "uuid": "u-x"}, {"subnet": _NEW, "uuid": "u-y"}]
        )
        service.search_dhcpv4_leases.return_value = []
        service.search_dhcpv4_reservations.return_value = []
        diff = self._plan(
            service,
            [
                _bare("a", subnet=_NEW),
                _bare("b", subnet=_THIRD, restart_guests_on_renumber=True),
            ],
            [_bare("a", subnet=_OLD), _bare("b", subnet=_NEW)],
            tmp_path,
        )
        assert [(p.old_cidr, p.new_cidr) for p in diff.renumbered] == [(_OLD, _NEW)]
        text = "\n".join(diff.warnings)
        assert "kea subnet 'b' (198.51.100.128/25)" in text
        assert "kea subnet 'a'" not in text


class TestReservedMacs:
    """The MACs the plan names for reboot are the ones the apply reboots (#2133)."""

    def _both(
        self,
        tmp_path: Path,
        declared: list[ResourceConfig] | None,
        *,
        leases: list[dict[str, Any]] | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        new = _bare("s", subnet=_NEW, restart_guests_on_renumber=True)
        old = _bare("s", subnet=_OLD)
        plan_service = _renumber_service(interface="")
        apply_service = _renumber_service(interface="")
        # The reservation phase has deleted the reservations of the old subnet.
        apply_service.search_dhcpv4_reservations.return_value = []
        if leases is not None:
            plan_service.search_dhcpv4_leases.return_value = leases
            apply_service.search_dhcpv4_leases.return_value = leases
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = plan_service
            diff = KeaDHCPv4SubnetManager(tmp_path).plan(
                "test-env", [new], managed_resources=[old], dependent_resources=declared
            )
            svc_cls.from_environment.return_value = apply_service
            result = KeaDHCPv4SubnetManager(tmp_path).apply(
                "test-env",
                [new],
                deletes_only=True,
                managed_resources=[old],
                dependent_resources=declared,
            )
        return "\n".join(diff.warnings), result["moved_dhcp_clients"]

    @staticmethod
    def _named(text: str) -> set[str]:
        tail = text.split("will be rebooted: ")[1].split(";")[0]
        return set() if tail == "none" else {m.strip() for m in tail.split(",")}

    def test_plan_names_exactly_the_macs_the_apply_reserves(self, tmp_path: Path) -> None:
        text, moved = self._both(tmp_path, [_declared(_MAC)])
        assert self._named(text) == {c["mac"] for c in moved if c["reserved"]} == {_MAC}

    def test_a_lease_mac_without_a_reservation_is_not_reserved(self, tmp_path: Path) -> None:
        text, moved = self._both(tmp_path, [_declared(_MAC)])
        by_mac = {c["mac"]: c["reserved"] for c in moved}
        assert by_mac == {_MAC: True}  # the pool-only lease is on another network
        pool_only = "02:00:00:00:00:07"
        leases = [
            {"hwaddr": _MAC, "address": "192.0.2.50", "expire": _FAR_FUTURE},
            {"hwaddr": pool_only, "address": "192.0.2.60", "expire": _FAR_FUTURE},
        ]
        text, moved = self._both(tmp_path, [_declared(_MAC)], leases=leases)
        assert {c["mac"]: c["reserved"] for c in moved} == {_MAC: True, pool_only: False}
        assert self._named(text) == {_MAC}
        assert "1 pool-only" in text

    def test_a_reservation_dropped_from_yaml_is_not_rebooted(self, tmp_path: Path) -> None:
        text, moved = self._both(tmp_path, [])
        assert self._named(text) == set()
        assert [c["reserved"] for c in moved] == [False]

    def test_yaml_macs_are_normalized_like_lease_macs(self, tmp_path: Path) -> None:
        text, moved = self._both(tmp_path, [_declared("02-00-00-00-00-01".upper())])
        assert self._named(text) == {c["mac"] for c in moved if c["reserved"]} == {_MAC}

    def test_a_reservation_declared_on_another_subnet_counts(self, tmp_path: Path) -> None:
        other = _declared(_MAC)
        other.config["subnet_ref"] = "elsewhere"
        text, moved = self._both(tmp_path, [other])
        assert self._named(text) == {c["mac"] for c in moved if c["reserved"]} == {_MAC}

    def test_without_dependent_resources_every_live_reservation_counts(
        self, tmp_path: Path
    ) -> None:
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = _renumber_service(interface="")
            diff = KeaDHCPv4SubnetManager(tmp_path).plan(
                "test-env",
                [_bare("s", subnet=_NEW, restart_guests_on_renumber=True)],
                managed_resources=[_bare("s", subnet=_OLD)],
            )
        assert diff.renumbered[0].reserved_macs == {_MAC}


class TestNoEffectWarning:
    """restart_guests_on_renumber that cannot take effect says so (#2133)."""

    @staticmethod
    def _plan(
        tmp_path: Path,
        service: MagicMock,
        resources: list[ResourceConfig],
        managed: list[ResourceConfig] | None,
        **kwargs: Any,
    ) -> str:
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = KeaDHCPv4SubnetManager(tmp_path).plan(
                "test-env", resources, managed_resources=managed, **kwargs
            )
        return "\n".join(diff.warnings)

    def test_renamed_entry_without_interface_warns_once(self, tmp_path: Path) -> None:
        text = self._plan(
            tmp_path,
            _renumber_service(interface=""),
            [_bare("renamed", subnet=_NEW, restart_guests_on_renumber=True)],
            [_bare("old", subnet=_OLD)],
        )
        assert text.count("has no effect") == 1
        assert "kea subnet 'renamed' (198.51.100.0/24)" in text
        assert "no guest will be rebooted" in text
        assert "docs/guides/renumbering.md" in text

    def test_swap_warns_for_each_flagged_entry(self, tmp_path: Path) -> None:
        service = _make_service_mock(
            existing=[{"subnet": _OLD, "uuid": "u1"}, {"subnet": _NEW, "uuid": "u2"}]
        )
        text = self._plan(
            tmp_path,
            service,
            [
                _bare("a", subnet=_NEW, restart_guests_on_renumber=True),
                _bare("b", subnet=_OLD, restart_guests_on_renumber=True),
            ],
            [_bare("a", subnet=_OLD), _bare("b", subnet=_NEW)],
        )
        assert text.count("has no effect") == 2

    def test_no_warning_for_a_flagged_plain_add(self, tmp_path: Path) -> None:
        text = self._plan(
            tmp_path,
            _make_service_mock(existing=[]),
            [_bare("a", subnet=_NEW, restart_guests_on_renumber=True)],
            [],
        )
        assert text == ""

    def test_no_warning_for_a_flagged_unchanged_entry_beside_an_unrelated_delete(
        self, tmp_path: Path
    ) -> None:
        service = _make_service_mock(
            existing=[{"subnet": _OLD, "uuid": "u1"}, {"subnet": _OTHER, "uuid": "u2"}]
        )
        text = self._plan(
            tmp_path,
            service,
            [_bare("keep", subnet=_OLD, restart_guests_on_renumber=True)],
            [_bare("keep", subnet=_OLD), _bare("gone", subnet=_OTHER)],
        )
        assert "has no effect" not in text

    def test_no_warning_with_add_only(self, tmp_path: Path) -> None:
        text = self._plan(
            tmp_path,
            _renumber_service(interface=""),
            [_bare("renamed", subnet=_NEW, restart_guests_on_renumber=True)],
            [_bare("old", subnet=_OLD)],
            add_only=True,
        )
        assert text == ""

    def test_no_warning_with_an_empty_managed_set(self, tmp_path: Path) -> None:
        text = self._plan(
            tmp_path,
            _renumber_service(interface=""),
            [_bare("renamed", subnet=_NEW, restart_guests_on_renumber=True)],
            [],
        )
        assert text == ""

    def test_unflagged_pair_without_leases_does_not_warn(self, tmp_path: Path) -> None:
        service = _renumber_service(interface="")
        service.search_dhcpv4_leases.return_value = []
        text = self._plan(tmp_path, service, [_bare("s", subnet=_NEW)], [_bare("s", subnet=_OLD)])
        assert text == ""

    def test_flagged_pair_without_leases_warns(self, tmp_path: Path) -> None:
        service = _renumber_service(interface="")
        service.search_dhcpv4_leases.return_value = []
        text = self._plan(
            tmp_path,
            service,
            [_bare("s", subnet=_NEW, restart_guests_on_renumber=True)],
            [_bare("s", subnet=_OLD)],
        )
        assert "kea subnet moves" in text
        assert "will be rebooted: none" in text

    def test_entry_name_in_the_warning_is_sanitized(self, tmp_path: Path) -> None:
        name = "bad\nname\x1b[31m"
        text = self._plan(
            tmp_path,
            _renumber_service(interface=""),
            [_bare(name, subnet=_NEW, restart_guests_on_renumber=True)],
            [_bare("old", subnet=_OLD)],
        )
        assert "has no effect" in text
        assert "\n" not in text
        assert "\x1b" not in text
