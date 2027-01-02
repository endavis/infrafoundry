"""Unit tests for ``infrafoundry.providers.opnsense.services.interface_assignment``.

Coverage (full-CRUD path, #720):
    - ``LiveInterfaceAssignment`` / ``InterfaceAssignmentConfig`` invariants.
    - ``InterfaceAssignmentConfig.to_payload`` shape per controller contract.
    - ``interface_assignment_configs_from_resources`` parsing edge cases.
    - ``InterfaceAssignmentService`` REST CRUD methods (mocked client).
    - ``compute_diff`` behaviors (adds / updates / deletes / locked /
      add_only).
    - ``_needs_update`` deep-equality across all writable fields.
    - ``find_lockout_conflicts`` device-collision detection.
    - ``apply_diff`` happy-path counts + first-failure stop semantics.
    - ``_parse_live_to_config`` projector edge cases (DHCP, track,
      static, dual-stack, unmapped-mode raises).
    - ``_row_to_live_assignment`` defensive coercion.
    - ``export_to_yaml`` round-trip.
"""

from __future__ import annotations

import dataclasses
from typing import Any
from unittest.mock import call

import pytest
import yaml

from infrafoundry.core.exceptions import APIError, AuthenticationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.services.interface_assignment import (
    ApplyDiffResult,
    Diff,
    InterfaceAssignmentConfig,
    InterfaceAssignmentService,
    LiveInterfaceAssignment,
    _needs_update,
    _parse_ipv6_block,
    _parse_live_to_config,
    _project_live_ipv6,
    _row_to_live_assignment,
    _search_row_to_live_assignment,
    compute_diff,
    find_connection_lockouts,
    find_disable_lockouts,
    find_lockout_conflicts,
    interface_assignment_configs_from_resources,
    is_address_only_change,
    management_family,
    management_update,
)
from tests.helpers.mocks import opnsense_client_mock

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _row(
    identifier: str = "lan",
    device: str = "vtnet1",
    *,
    description: str = "",
    is_physical: bool = True,
    ipv4: dict[str, Any] | None = None,
    ipv6: dict[str, Any] | None = None,
    macaddr: str = "00:11:22:33:44:55",
    mtu: int | str = 1500,
) -> dict[str, Any]:
    return {
        "identifier": identifier,
        "device": device,
        "description": description,
        "is_physical": is_physical,
        "ipv4": ipv4 if ipv4 is not None else {},
        "ipv6": ipv6 if ipv6 is not None else {},
        "macaddr": macaddr,
        "mtu": mtu,
    }


def _resource(
    name: str,
    *,
    device: str = "vtnet1",
    description: str = "",
    enabled: bool | None = None,
    lock: bool | None = None,
    spoof_mac: str | None = None,
    ipv4: dict[str, Any] | None = None,
    ipv6: dict[str, Any] | None = None,
) -> ResourceConfig:
    config: dict[str, Any] = {"device": device, "description": description}
    if enabled is not None:
        config["enabled"] = enabled
    if lock is not None:
        config["lock"] = lock
    if spoof_mac is not None:
        config["spoof_mac"] = spoof_mac
    if ipv4 is not None:
        config["ipv4"] = ipv4
    if ipv6 is not None:
        config["ipv6"] = ipv6
    return ResourceConfig(
        name=name, type="interfaces.assignments", provider="opnsense", config=config
    )


def _cfg(
    name: str = "opt5",
    *,
    device: str = "em0",
    description: str = "x",
    enabled: bool = True,
    lock: bool = False,
    spoof_mac: str | None = None,
    ipv4_type: str | None = "none",
    ipv4_address: str | None = None,
    ipv4_subnet: int | None = None,
    ipv6_type: str | None = "none",
    ipv6_address: str | None = None,
    ipv6_subnet: int | None = None,
    ipv6_track: str | None = None,
) -> InterfaceAssignmentConfig:
    return InterfaceAssignmentConfig(
        name=name,
        device=device,
        description=description,
        enabled=enabled,
        lock=lock,
        spoof_mac=spoof_mac,
        ipv4_type=ipv4_type,
        ipv4_address=ipv4_address,
        ipv4_subnet=ipv4_subnet,
        ipv6_type=ipv6_type,
        ipv6_address=ipv6_address,
        ipv6_subnet=ipv6_subnet,
        ipv6_track=ipv6_track,
    )


def _live(
    identifier: str = "opt5",
    device: str = "em0",
    *,
    description: str = "x",
    is_physical: bool = True,
    ipv4: dict[str, Any] | None = None,
    ipv6: dict[str, Any] | None = None,
    mtu: int = 1500,
) -> LiveInterfaceAssignment:
    return LiveInterfaceAssignment(
        identifier=identifier,
        device=device,
        description=description,
        is_physical=is_physical,
        ipv4=ipv4 if ipv4 is not None else {},
        ipv6=ipv6 if ipv6 is not None else {},
        macaddr="",
        mtu=mtu,
    )


# ---------------------------------------------------------------------------
# Dataclass invariants
# ---------------------------------------------------------------------------


class TestLiveInterfaceAssignment:
    def test_frozen_dataclass(self) -> None:
        live = LiveInterfaceAssignment(
            identifier="lan",
            device="vtnet1",
            description="LAN",
            is_physical=True,
            ipv4={},
            ipv6={},
            macaddr="aa:bb:cc:dd:ee:ff",
            mtu=1500,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            live.identifier = "wan"  # type: ignore[misc]

    def test_diff_key_is_identifier(self) -> None:
        live = _live("opt3", device="em0")
        assert live.diff_key == "opt3"


class TestInterfaceAssignmentConfigDefaults:
    def test_defaults(self) -> None:
        cfg = InterfaceAssignmentConfig(name="lan", device="vtnet1", description="")
        assert cfg.enabled is True
        assert cfg.lock is False
        assert cfg.spoof_mac is None
        assert cfg.ipv4_type == "none"
        assert cfg.ipv6_type == "none"
        assert cfg.diff_key == "lan"


# ---------------------------------------------------------------------------
# to_payload (controller contract)
# ---------------------------------------------------------------------------


class TestPayloadShape:
    def test_minimal_payload_includes_basics(self) -> None:
        cfg = _cfg("opt5", device="em0", description="hi")
        payload = cfg.to_payload()
        assert "assign" in payload
        assign = payload["assign"]
        assert assign["device"] == "em0"
        assert assign["description"] == "hi"
        assert assign["enable"] is True
        assert assign["name"] == "opt5"
        assert assign["ipv4Type"] == "none"
        assert assign["ipv6Type"] == "none"
        # Optional fields are NOT emitted unless set.
        assert "ipv4Address" not in assign
        assert "ipv4Subnet" not in assign
        assert "spoofMac" not in assign
        assert "ipv6Track" not in assign

    def test_static_ipv4_payload(self) -> None:
        cfg = _cfg(ipv4_type="static", ipv4_address="192.0.2.1", ipv4_subnet=24)
        assign = cfg.to_payload()["assign"]
        assert assign["ipv4Type"] == "static"
        assert assign["ipv4Address"] == "192.0.2.1"
        assert assign["ipv4Subnet"] == 24

    def test_track_ipv6_payload(self) -> None:
        cfg = _cfg(ipv6_type="track-interface", ipv6_track="wan")
        assign = cfg.to_payload()["assign"]
        assert assign["ipv6Type"] == "track-interface"
        assert assign["ipv6Track"] == "wan"

    def test_static_ipv6_payload(self) -> None:
        cfg = _cfg(ipv6_type="static", ipv6_address="fd00::1", ipv6_subnet=64)
        assign = cfg.to_payload()["assign"]
        assert assign["ipv6Type"] == "static"
        assert assign["ipv6Address"] == "fd00::1"
        assert assign["ipv6Subnet"] == 64
        assert "ipv6Track" not in assign

    def test_spoof_mac_emitted_when_set(self) -> None:
        cfg = _cfg(spoof_mac="aa:bb:cc:dd:ee:ff")
        assign = cfg.to_payload()["assign"]
        assert assign["spoofMac"] == "aa:bb:cc:dd:ee:ff"


# ---------------------------------------------------------------------------
# interface_assignment_configs_from_resources
# ---------------------------------------------------------------------------


class TestConfigsFromResources:
    def test_minimal_resource_parses(self) -> None:
        result = interface_assignment_configs_from_resources([_resource("lan")])
        assert len(result) == 1
        assert result[0].name == "lan"
        assert result[0].device == "vtnet1"
        assert result[0].ipv4_type is None
        assert result[0].ipv6_type is None

    def test_non_matching_resources_ignored(self) -> None:
        ifa = _resource("lan")
        alias = ResourceConfig(name="a", type="firewall.aliases", provider="opnsense", config={})
        result = interface_assignment_configs_from_resources([ifa, alias])
        assert len(result) == 1

    def test_typed_ipv4_static_parses(self) -> None:
        result = interface_assignment_configs_from_resources(
            [
                _resource(
                    "opt5",
                    device="em0",
                    ipv4={"type": "static", "address": "192.0.2.1", "subnet": 24},
                )
            ]
        )
        assert result[0].ipv4_type == "static"
        assert result[0].ipv4_address == "192.0.2.1"
        assert result[0].ipv4_subnet == 24

    def test_typed_ipv6_track_parses(self) -> None:
        result = interface_assignment_configs_from_resources(
            [
                _resource(
                    "opt5",
                    device="em0",
                    ipv6={"type": "track-interface", "track": "wan"},
                )
            ]
        )
        assert result[0].ipv6_type == "track-interface"
        assert result[0].ipv6_track == "wan"

    def test_typed_ipv6_static_parses(self) -> None:
        result = interface_assignment_configs_from_resources(
            [
                _resource(
                    "opt5",
                    device="em0",
                    ipv6={"type": "static", "address": "fd00::1", "subnet": 64},
                )
            ]
        )
        assert result[0].ipv6_type == "static"
        assert result[0].ipv6_address == "fd00::1"
        assert result[0].ipv6_subnet == 64

    def test_dual_stack_parses(self) -> None:
        result = interface_assignment_configs_from_resources(
            [
                _resource(
                    "opt5",
                    device="em0",
                    ipv4={"type": "static", "address": "192.0.2.1", "subnet": 24},
                    ipv6={"type": "track-interface", "track": "wan"},
                )
            ]
        )
        assert result[0].ipv4_type == "static"
        assert result[0].ipv6_type == "track-interface"

    def test_lock_field(self) -> None:
        result = interface_assignment_configs_from_resources([_resource("lan", lock=True)])
        assert result[0].lock is True

    def test_spoof_mac_field(self) -> None:
        result = interface_assignment_configs_from_resources(
            [_resource("opt5", spoof_mac="aa:bb:cc:dd:ee:ff")]
        )
        assert result[0].spoof_mac == "aa:bb:cc:dd:ee:ff"

    # ------------------------------------------------------------------
    # Validation rejections
    # ------------------------------------------------------------------

    def test_missing_device_rejected(self) -> None:
        bad = ResourceConfig(
            name="lan",
            type="interfaces.assignments",
            provider="opnsense",
            config={"description": "lan"},
        )
        with pytest.raises(ValueError, match="device"):
            interface_assignment_configs_from_resources([bad])

    def test_empty_device_rejected(self) -> None:
        bad = _resource("lan", device="")
        with pytest.raises(ValueError, match="device"):
            interface_assignment_configs_from_resources([bad])

    def test_non_string_description_rejected(self) -> None:
        bad = ResourceConfig(
            name="lan",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "description": 123},
        )
        with pytest.raises(ValueError, match="description"):
            interface_assignment_configs_from_resources([bad])

    def test_non_bool_enabled_rejected(self) -> None:
        bad = ResourceConfig(
            name="lan",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "enabled": "yes"},
        )
        with pytest.raises(ValueError, match="enabled"):
            interface_assignment_configs_from_resources([bad])

    def test_non_bool_lock_rejected(self) -> None:
        bad = ResourceConfig(
            name="lan",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "lock": "yes"},
        )
        with pytest.raises(ValueError, match="lock"):
            interface_assignment_configs_from_resources([bad])

    def test_non_string_spoof_mac_rejected(self) -> None:
        bad = ResourceConfig(
            name="lan",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "spoof_mac": 12345},
        )
        with pytest.raises(ValueError, match="spoof_mac"):
            interface_assignment_configs_from_resources([bad])

    def test_non_dict_config_rejected(self) -> None:
        # Pydantic forbids non-dict config at construction time; mutate
        # post-construction to drive the defensive branch.
        bad = _resource("lan")
        object.__setattr__(bad, "config", "not-a-dict")
        with pytest.raises(ValueError, match="non-dict config"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv4_static_missing_address(self) -> None:
        bad = _resource("opt5", ipv4={"type": "static", "subnet": 24})
        with pytest.raises(ValueError, match=r"ipv4\.address"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv4_subnet_out_of_range(self) -> None:
        bad = _resource("opt5", ipv4={"type": "static", "address": "192.0.2.1", "subnet": 64})
        with pytest.raises(ValueError, match="out of range 1-32"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv4_invalid_type(self) -> None:
        bad = _resource("opt5", ipv4={"type": "pppoe"})
        with pytest.raises(ValueError, match=r"ipv4\.type"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv4_address_with_dhcp_rejected(self) -> None:
        bad = _resource("opt5", ipv4={"type": "dhcp", "address": "192.0.2.1"})
        with pytest.raises(ValueError, match=r"only valid"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv6_track_missing_track_field(self) -> None:
        bad = _resource("opt5", ipv6={"type": "track-interface"})
        with pytest.raises(ValueError, match=r"ipv6\.track"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv6_static_missing_subnet(self) -> None:
        bad = _resource("opt5", ipv6={"type": "static", "address": "fd00::1"})
        with pytest.raises(ValueError, match=r"ipv6\.subnet"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv6_subnet_out_of_range(self) -> None:
        bad = _resource("opt5", ipv6={"type": "static", "address": "fd00::1", "subnet": 200})
        with pytest.raises(ValueError, match="out of range 1-128"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv6_invalid_type(self) -> None:
        bad = _resource("opt5", ipv6={"type": "pppoe-v6"})
        with pytest.raises(ValueError, match=r"ipv6\.type"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv4_block_must_be_mapping(self) -> None:
        bad = ResourceConfig(
            name="opt5",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "ipv4": "static"},
        )
        with pytest.raises(ValueError, match="ipv4 must be a mapping"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv4_none_treated_as_empty(self) -> None:
        # YAML "ipv4:" with no value parses as None.
        bad = ResourceConfig(
            name="opt5",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "ipv4": None},
        )
        result = interface_assignment_configs_from_resources([bad])
        assert result[0].ipv4_type is None

    def test_ipv6_block_must_be_mapping(self) -> None:
        bad = ResourceConfig(
            name="opt5",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "ipv6": "track6"},
        )
        with pytest.raises(ValueError, match="ipv6 must be a mapping"):
            interface_assignment_configs_from_resources([bad])

    def test_ipv6_none_treated_as_empty(self) -> None:
        bad = ResourceConfig(
            name="opt5",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "ipv6": None},
        )
        result = interface_assignment_configs_from_resources([bad])
        assert result[0].ipv6_type is None


# ---------------------------------------------------------------------------
# _row_to_live_assignment
# ---------------------------------------------------------------------------


class TestRowToLiveAssignment:
    def test_normal_row(self) -> None:
        row = _row(
            identifier="lan",
            device="vtnet1",
            description="LAN",
            is_physical=True,
            ipv4={"ipaddr": "192.0.2.1", "subnet": "24"},
            mtu=1500,
        )
        live = _row_to_live_assignment(row)
        assert live.identifier == "lan"
        assert live.device == "vtnet1"
        assert live.ipv4["ipaddr"] == "192.0.2.1"
        assert live.mtu == 1500

    def test_string_mtu_coerced(self) -> None:
        live = _row_to_live_assignment(_row(mtu="9000"))
        assert live.mtu == 9000

    def test_invalid_mtu_falls_back_to_zero(self) -> None:
        live = _row_to_live_assignment(_row(mtu="not-a-number"))
        assert live.mtu == 0

    def test_missing_keys_default(self) -> None:
        live = _row_to_live_assignment({"identifier": "lan"})
        assert live.device == ""
        assert live.description == ""
        assert live.is_physical is False
        assert live.ipv4 == {}
        assert live.ipv6 == {}
        assert live.mtu == 0

    def test_non_dict_ipv4_normalized_to_empty(self) -> None:
        row = _row()
        row["ipv4"] = "garbage"
        live = _row_to_live_assignment(row)
        assert live.ipv4 == {}


# ---------------------------------------------------------------------------
# InterfaceAssignmentService — REST CRUD
# ---------------------------------------------------------------------------


class TestServiceList:
    def test_calls_get_interfacesinfo(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"rows": []}
        service = InterfaceAssignmentService(client)
        result = service.list()
        assert client.request.call_args_list == [
            call("GET", "interfaces/overview/interfacesInfo"),
            call("POST", "interfaces/assign_settings/searchItem"),
        ]
        assert result == []

    def test_search_alias(self) -> None:
        # `search` is a VLAN-style alias for `list` — must call the same
        # underlying endpoint.
        client = opnsense_client_mock()
        client.request.return_value = {"rows": []}
        service = InterfaceAssignmentService(client)
        service.search()
        assert client.request.call_args_list == [
            call("GET", "interfaces/overview/interfacesInfo"),
            call("POST", "interfaces/assign_settings/searchItem"),
        ]

    def test_skips_rows_with_empty_identifier(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                _row(identifier="lan", device="vtnet1"),
                _row(identifier="", device="vtnet2"),
                _row(identifier="wan", device="vtnet0"),
            ]
        }
        service = InterfaceAssignmentService(client)
        result = service.list()
        assert {r.identifier for r in result} == {"lan", "wan"}

    def test_handles_non_dict_response(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = "garbage"
        service = InterfaceAssignmentService(client)
        assert service.list() == []

    def test_handles_non_list_rows(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"rows": "garbage"}
        service = InterfaceAssignmentService(client)
        assert service.list() == []

    def test_filters_non_dict_rows(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [_row(identifier="lan"), "not-a-dict", _row(identifier="wan", device="vtnet0")]
        }
        service = InterfaceAssignmentService(client)
        result = service.list()
        assert len(result) == 2


def _search_row(
    name: str = "opt2",
    device: str = "wg0",
    **extra: Any,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "name": name,
        "uuid": name,
        "device": device,
        "description": "tunnel",
        "enable": True,
        "spoofMac": None,
        "ipv4Type": "none",
        "ipv4Address": None,
        "ipv4Subnet": None,
        "ipv6Type": "none",
        "ipv6Address": None,
        "ipv6Subnet": None,
        "ipv6Track": None,
    }
    row.update(extra)
    return row


def _routed_client(info: Any, search: Any) -> Any:
    """Client whose reply depends on the path; an exception instance is raised."""
    client = opnsense_client_mock()

    def _request(method: str, path: str, **_: Any) -> Any:
        reply = search if path.endswith("searchItem") else info
        if isinstance(reply, Exception):
            raise reply
        return reply

    client.request.side_effect = _request
    return client


class TestServiceListAbsentDevice:
    def test_merges_assignment_missing_from_interfaces_info(self) -> None:
        client = _routed_client(
            {"rows": [_row("lan", "vtnet1")]},
            {"rows": [_search_row("lan", "vtnet1"), _search_row("opt2", "wg0")]},
        )
        result = InterfaceAssignmentService(client).list()
        assert [r.identifier for r in result] == ["lan", "opt2"]
        opt2 = result[1]
        assert opt2.device == "wg0"
        assert opt2.description == "tunnel"
        assert opt2.is_physical is False
        assert opt2.ipv4 == {}
        assert opt2.ipv6 == {}

    def test_interfaces_info_row_wins_without_duplicate(self) -> None:
        info_row = _row("opt1", "em1", description="live", mtu=1400)
        client = _routed_client({"rows": [info_row]}, {"rows": [_search_row("opt1", "em9")]})
        result = InterfaceAssignmentService(client).list()
        assert result == [_row_to_live_assignment(info_row)]

    def test_non_assignment_names_are_not_added(self) -> None:
        client = _routed_client(
            {"rows": []},
            {"rows": [_search_row("openvpn", "ovpns1"), _search_row("lo0", "lo0")]},
        )
        assert InterfaceAssignmentService(client).list() == []

    @pytest.mark.parametrize(
        "error", [APIError("not found", status_code=404), AuthenticationError("denied", 403)]
    )
    def test_search_failure_falls_back_with_warning(
        self, error: APIError, caplog: pytest.LogCaptureFixture
    ) -> None:
        client = _routed_client({"rows": [_row("lan", "vtnet1")]}, error)
        with caplog.at_level("WARNING"):
            result = InterfaceAssignmentService(client).list()
        assert [r.identifier for r in result] == ["lan"]
        assert "stays invisible" in caplog.text

    @pytest.mark.parametrize("reply", ["oops", {"rows": "x"}, {}])
    def test_malformed_search_reply_falls_back(self, reply: Any) -> None:
        client = _routed_client({"rows": [_row("lan", "vtnet1")]}, reply)
        result = InterfaceAssignmentService(client).list()
        assert [r.identifier for r in result] == ["lan"]

    def test_interfaces_info_error_propagates(self) -> None:
        client = _routed_client(APIError("boom", status_code=500), {"rows": []})
        with pytest.raises(APIError):
            InterfaceAssignmentService(client).list()

    def test_compute_diff_sees_absent_device_assignment(self) -> None:
        client = _routed_client({"rows": []}, {"rows": [_search_row("opt2", "wg0")]})
        live = InterfaceAssignmentService(client).list()
        desired = [_cfg("opt2", device="wg0", description="tunnel")]
        diff = compute_diff(desired, live)
        assert diff.is_empty

    def test_lockout_conflict_on_absent_device(self) -> None:
        client = _routed_client({"rows": []}, {"rows": [_search_row("opt2", "wg0")]})
        live = InterfaceAssignmentService(client).list()
        diff = compute_diff([_cfg("opt3", device="wg0", description="x")], live)
        assert find_lockout_conflicts(diff, live)


class TestSearchRowProjection:
    def test_static_dual_stack_and_spoof(self) -> None:
        row = _search_row(
            ipv4Type="static",
            ipv4Address="198.51.100.1",
            ipv4Subnet=24,
            ipv6Type="static",
            ipv6Address="2001:db8::1",
            ipv6Subnet=64,
            spoofMac="02:00:00:00:00:01",
        )
        live = _search_row_to_live_assignment(row)
        assert live.ipv4 == {
            "ipaddr": "198.51.100.1",
            "subnet": "24",
            "spoofmac": "02:00:00:00:00:01",
        }
        assert live.ipv6 == {"ipaddrv6": "2001:db8::1", "subnetv6": "64"}
        cfg = _parse_live_to_config(live)
        assert cfg.ipv4_address == "198.51.100.1"
        assert cfg.ipv4_subnet == 24
        assert cfg.ipv6_subnet == 64

    def test_dhcp_and_dhcp6(self) -> None:
        live = _search_row_to_live_assignment(_search_row(ipv4Type="dhcp", ipv6Type="dhcp"))
        assert live.ipv4 == {"ipaddr": "dhcp"}
        assert live.ipv6 == {"ipaddrv6": "dhcp6"}
        cfg = _parse_live_to_config(live)
        assert cfg.ipv4_type == "dhcp"
        assert cfg.ipv6_type == "dhcp"

    def test_track_interface(self) -> None:
        live = _search_row_to_live_assignment(
            _search_row(ipv6Type="track-interface", ipv6Track="wan")
        )
        assert live.ipv6 == {"ipaddrv6": "track6", "track6-interface": "wan"}
        assert _parse_live_to_config(live).ipv6_track == "wan"

    def test_unsupported_mode_raises(self) -> None:
        live = _search_row_to_live_assignment(
            _search_row(ipv4Type="static", ipv4Address="pppoe", ipv4Subnet=None)
        )
        with pytest.raises(ValueError, match="unsupported IPv4 mode"):
            _parse_live_to_config(live)


class TestServiceWriteCRUD:
    def test_add_calls_add_item_endpoint(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved", "ifname": "opt5"}
        service = InterfaceAssignmentService(client)
        cfg = _cfg("opt5", device="em0", description="x")
        result = service.add(cfg)
        client.request.assert_called_once_with(
            "POST", "interfaces/assign_settings/addItem", data=cfg.to_payload()
        )
        assert result["result"] == "saved"

    def test_update_calls_set_item_with_identifier(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = InterfaceAssignmentService(client)
        cfg = _cfg("opt3", device="em1", description="x")
        service.update("opt3", cfg)
        client.request.assert_called_once_with(
            "POST", "interfaces/assign_settings/setItem/opt3", data=cfg.to_payload()
        )

    def test_delete_calls_del_item_with_identifier(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "deleted"}
        service = InterfaceAssignmentService(client)
        service.delete("opt3")
        client.request.assert_called_once_with("POST", "interfaces/assign_settings/delItem/opt3")

    def test_get_calls_get_item_with_identifier(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "ok"}
        service = InterfaceAssignmentService(client)
        service.get("opt3")
        client.request.assert_called_once_with("GET", "interfaces/assign_settings/getItem/opt3")


# ---------------------------------------------------------------------------
# compute_diff
# ---------------------------------------------------------------------------


class TestComputeDiff:
    def test_no_changes(self) -> None:
        # Live row matches the desired typed config exactly (after projection).
        desired = [_cfg("opt3", device="em0", description="x")]
        current = [_live("opt3", device="em0", description="x")]
        diff = compute_diff(desired, current)
        assert diff.is_empty
        assert diff.adds == []
        assert diff.updates == []
        assert diff.deletes == []

    def test_add_only(self) -> None:
        desired = [_cfg("opt3", device="em0")]
        diff = compute_diff(desired, [])
        assert len(diff.adds) == 1
        assert diff.adds[0].name == "opt3"

    def test_delete_only(self) -> None:
        current = [_live("opt5", device="em0")]
        diff = compute_diff([], current)
        assert len(diff.deletes) == 1
        assert diff.deletes[0].identifier == "opt5"

    def test_update_when_device_differs(self) -> None:
        desired = [_cfg("opt3", device="em1", description="x")]
        current = [_live("opt3", device="em0", description="x")]
        diff = compute_diff(desired, current)
        assert len(diff.updates) == 1
        live, want = diff.updates[0]
        assert live.device == "em0"
        assert want.device == "em1"

    def test_update_when_description_differs(self) -> None:
        desired = [_cfg("opt3", device="em0", description="new")]
        current = [_live("opt3", device="em0", description="old")]
        diff = compute_diff(desired, current)
        assert len(diff.updates) == 1

    def test_locked_yaml_with_match(self) -> None:
        desired = [_cfg("lan", device="vtnet0", description="LAN", lock=True)]
        current = [_live("lan", device="vtnet0", description="LAN")]
        diff = compute_diff(desired, current)
        assert diff.adds == []
        assert diff.updates == []
        assert diff.deletes == []
        assert len(diff.locked) == 1
        want, have = diff.locked[0]
        assert want.lock is True
        assert have is not None

    def test_locked_yaml_without_match(self) -> None:
        desired = [_cfg("opt99", device="missing-nic", lock=True)]
        diff = compute_diff(desired, [])
        assert len(diff.locked) == 1
        _, have = diff.locked[0]
        assert have is None

    def test_locked_protects_live_resource_from_delete(self) -> None:
        desired = [
            _cfg("lan", device="vtnet0", description="LAN", lock=True),
            _cfg("opt3", device="em0", description="new"),
        ]
        current = [
            _live("lan", device="vtnet0", description="LAN"),
            _live("opt5", device="em1", description="going-away"),
        ]
        diff = compute_diff(desired, current)
        assert len(diff.adds) == 1
        assert diff.adds[0].name == "opt3"
        assert len(diff.deletes) == 1
        assert diff.deletes[0].identifier == "opt5"
        assert len(diff.locked) == 1

    def test_add_only_suppresses_deletes(self) -> None:
        desired = [_cfg("opt3", device="em0")]
        current = [_live("opt5", device="em1")]
        diff = compute_diff(desired, current, add_only=True)
        assert len(diff.adds) == 1
        assert len(diff.deletes) == 0
        assert not diff.is_empty

    def test_add_only_still_updates(self) -> None:
        desired = [_cfg("opt3", device="em0", description="new")]
        current = [_live("opt3", device="em0", description="old")]
        diff = compute_diff(desired, current, add_only=True)
        assert len(diff.updates) == 1


# ---------------------------------------------------------------------------
# _needs_update — deep equality across all writable fields
# ---------------------------------------------------------------------------


class TestNeedsUpdate:
    """Twelve+ scenarios driving the typed-comparison projector."""

    def test_no_change(self) -> None:
        # device + description + ipv4-none + ipv6-none.
        assert _needs_update(_live(), _cfg()) is False

    def test_device_change(self) -> None:
        assert _needs_update(_live(device="em0"), _cfg(device="em1")) is True

    def test_description_change(self) -> None:
        assert _needs_update(_live(description="old"), _cfg(description="new")) is True

    def test_ipv4_type_change_none_to_static(self) -> None:
        live = _live()  # ipv4 = {}
        want = _cfg(ipv4_type="static", ipv4_address="192.0.2.1", ipv4_subnet=24)
        assert _needs_update(live, want) is True

    def test_ipv4_type_change_dhcp_to_static(self) -> None:
        live = _live(ipv4={"ipaddr": "dhcp"})
        want = _cfg(ipv4_type="static", ipv4_address="192.0.2.1", ipv4_subnet=24)
        assert _needs_update(live, want) is True

    def test_ipv4_type_change_static_to_dhcp(self) -> None:
        live = _live(ipv4={"ipaddr": "192.0.2.1", "subnet": "24"})
        want = _cfg(ipv4_type="dhcp")
        assert _needs_update(live, want) is True

    def test_ipv4_address_change(self) -> None:
        live = _live(ipv4={"ipaddr": "192.0.2.1", "subnet": "24"})
        want = _cfg(ipv4_type="static", ipv4_address="192.0.2.2", ipv4_subnet=24)
        assert _needs_update(live, want) is True

    def test_ipv4_subnet_change(self) -> None:
        live = _live(ipv4={"ipaddr": "192.0.2.1", "subnet": "24"})
        want = _cfg(ipv4_type="static", ipv4_address="192.0.2.1", ipv4_subnet=28)
        assert _needs_update(live, want) is True

    def test_ipv6_type_change_none_to_track(self) -> None:
        live = _live()
        want = _cfg(ipv6_type="track-interface", ipv6_track="wan")
        assert _needs_update(live, want) is True

    def test_ipv6_track_change(self) -> None:
        live = _live(ipv6={"ipaddrv6": "track6", "track6-interface": "wan"})
        want = _cfg(ipv6_type="track-interface", ipv6_track="opt0")
        assert _needs_update(live, want) is True

    def test_ipv6_static_address_change(self) -> None:
        live = _live(ipv6={"ipaddrv6": "fd00::1", "subnetv6": "64"})
        want = _cfg(ipv6_type="static", ipv6_address="fd00::2", ipv6_subnet=64)
        assert _needs_update(live, want) is True

    def test_ipv6_subnet_change(self) -> None:
        live = _live(ipv6={"ipaddrv6": "fd00::1", "subnetv6": "64"})
        want = _cfg(ipv6_type="static", ipv6_address="fd00::1", ipv6_subnet=56)
        assert _needs_update(live, want) is True

    def test_spoof_mac_change(self) -> None:
        live = _live(ipv4={"spoofmac": "aa:bb:cc:dd:ee:ff"})
        want = _cfg(spoof_mac="aa:bb:cc:dd:ee:00")
        assert _needs_update(live, want) is True

    def test_round_trip_after_parse_no_change(self) -> None:
        # Project the live row to a config, build a `want` from it,
        # and confirm _needs_update reports no change. Closes the
        # gap explicitly flagged in the spike's docstring.
        live = _live(
            ipv4={"ipaddr": "192.0.2.1", "subnet": "24"},
            ipv6={"ipaddrv6": "track6", "track6-interface": "wan"},
        )
        # Manually construct `want` to mirror the live state exactly.
        want = _cfg(
            ipv4_type="static",
            ipv4_address="192.0.2.1",
            ipv4_subnet=24,
            ipv6_type="track-interface",
            ipv6_track="wan",
        )
        assert _needs_update(live, want) is False

    def test_unmapped_ipv4_mode_raises(self) -> None:
        # PPPoE / L2TP / GIF / GRE etc. must surface as ValueError per
        # the #720 plan.
        live = _live(ipv4={"ipaddr": "pppoe"})
        want = _cfg()
        with pytest.raises(ValueError, match="unsupported IPv4 mode"):
            _needs_update(live, want)

    def test_unmapped_ipv6_mode_raises(self) -> None:
        live = _live(ipv6={"ipaddrv6": "gif0"})
        want = _cfg()
        with pytest.raises(ValueError, match="unsupported IPv6 mode"):
            _needs_update(live, want)


# ---------------------------------------------------------------------------
# _parse_live_to_config
# ---------------------------------------------------------------------------


class TestParseLiveToConfig:
    def test_static_v4_only(self) -> None:
        live = _live(ipv4={"ipaddr": "192.0.2.1", "subnet": "24"})
        cfg = _parse_live_to_config(live)
        assert cfg.ipv4_type == "static"
        assert cfg.ipv4_address == "192.0.2.1"
        assert cfg.ipv4_subnet == 24
        assert cfg.ipv6_type == "none"

    def test_static_v6_only(self) -> None:
        live = _live(ipv6={"ipaddrv6": "fd00::1", "subnetv6": "64"})
        cfg = _parse_live_to_config(live)
        assert cfg.ipv6_type == "static"
        assert cfg.ipv6_address == "fd00::1"
        assert cfg.ipv6_subnet == 64
        assert cfg.ipv4_type == "none"

    def test_dual_stack(self) -> None:
        live = _live(
            ipv4={"ipaddr": "192.0.2.1", "subnet": "24"},
            ipv6={"ipaddrv6": "fd00::1", "subnetv6": "64"},
        )
        cfg = _parse_live_to_config(live)
        assert cfg.ipv4_type == "static"
        assert cfg.ipv6_type == "static"

    def test_dhcp_v4(self) -> None:
        live = _live(ipv4={"ipaddr": "dhcp"})
        cfg = _parse_live_to_config(live)
        assert cfg.ipv4_type == "dhcp"
        assert cfg.ipv4_address is None
        assert cfg.ipv4_subnet is None

    def test_dhcp_v6(self) -> None:
        live = _live(ipv6={"ipaddrv6": "dhcp6"})
        cfg = _parse_live_to_config(live)
        assert cfg.ipv6_type == "dhcp"

    def test_old_dhcp_keyword_in_ipaddrv6_raises(self) -> None:
        # A node written before #2148 must not look converged against 'type: dhcp'.
        live = _live(ipv6={"ipaddrv6": "dhcp"})
        with pytest.raises(ValueError, match="unsupported IPv6 mode 'dhcp'"):
            _needs_update(live, _cfg(ipv4_type=None, ipv6_type="dhcp"))

    def test_old_dhcp_keyword_blocks_the_cutover_check_after_another_change(self) -> None:
        live = _live(ipv6={"ipaddrv6": "dhcp"})
        want = _cfg(description="changed", ipv4_type=None, ipv6_type="dhcp")
        diff = compute_diff([want], [live])
        assert len(diff.updates) == 1
        with pytest.raises(ValueError, match="unsupported IPv6 mode 'dhcp'"):
            management_update(diff, set())

    def test_track_interface(self) -> None:
        live = _live(ipv6={"ipaddrv6": "track6", "track6-interface": "wan"})
        cfg = _parse_live_to_config(live)
        assert cfg.ipv6_type == "track-interface"
        assert cfg.ipv6_track == "wan"

    def test_none(self) -> None:
        live = _live()
        cfg = _parse_live_to_config(live)
        assert cfg.ipv4_type == "none"
        assert cfg.ipv6_type == "none"

    def test_unmapped_v4_mode_raises(self) -> None:
        live = _live(ipv4={"ipaddr": "pppoe"})
        with pytest.raises(ValueError, match="unsupported IPv4 mode"):
            _parse_live_to_config(live)

    def test_unmapped_v6_mode_raises(self) -> None:
        live = _live(ipv6={"ipaddrv6": "l2tp"})
        with pytest.raises(ValueError, match="unsupported IPv6 mode"):
            _parse_live_to_config(live)

    def test_track_interface_missing_track6_field_raises(self) -> None:
        live = _live(ipv6={"ipaddrv6": "track6"})
        with pytest.raises(ValueError, match="track6-interface"):
            _parse_live_to_config(live)

    def test_static_v4_missing_subnet_raises(self) -> None:
        live = _live(ipv4={"ipaddr": "192.0.2.1"})
        with pytest.raises(ValueError, match="subnet"):
            _parse_live_to_config(live)

    def test_static_v6_missing_subnet_raises(self) -> None:
        live = _live(ipv6={"ipaddrv6": "fd00::1"})
        with pytest.raises(ValueError, match="subnetv6"):
            _parse_live_to_config(live)


# ---------------------------------------------------------------------------
# find_lockout_conflicts
# ---------------------------------------------------------------------------


class TestLockoutPrevention:
    def test_no_conflicts_returns_empty(self) -> None:
        diff = compute_diff([_cfg("opt3", device="em0")], [])
        assert find_lockout_conflicts(diff, []) == []

    def test_add_to_already_bound_device_flagged(self) -> None:
        # Want to add opt3 -> em0, but em0 is already bound to opt5.
        desired = [_cfg("opt3", device="em0")]
        current = [_live("opt5", device="em0")]
        diff = Diff(adds=desired, updates=[], deletes=[], locked=[])
        msgs = find_lockout_conflicts(diff, current)
        assert len(msgs) == 1
        assert "opt3" in msgs[0]
        assert "em0" in msgs[0]
        assert "opt5" in msgs[0]

    def test_update_to_already_bound_device_flagged(self) -> None:
        # opt3 wants to move from em0 to em1, but em1 is bound to opt7.
        live_to_update = _live("opt3", device="em0")
        want = _cfg("opt3", device="em1")
        current = [live_to_update, _live("opt7", device="em1")]
        diff = Diff(
            adds=[],
            updates=[(live_to_update, want)],
            deletes=[],
            locked=[],
        )
        msgs = find_lockout_conflicts(diff, current)
        assert len(msgs) == 1
        assert "opt7" in msgs[0]

    def test_update_no_device_change_is_safe(self) -> None:
        live_to_update = _live("opt3", device="em0", description="old")
        want = _cfg("opt3", device="em0", description="new")
        diff = Diff(
            adds=[],
            updates=[(live_to_update, want)],
            deletes=[],
            locked=[],
        )
        assert find_lockout_conflicts(diff, [live_to_update]) == []


# ---------------------------------------------------------------------------
# apply_diff
# ---------------------------------------------------------------------------


class TestApplyDiff:
    def test_empty_diff_returns_zero_counts(self) -> None:
        client = opnsense_client_mock()
        service = InterfaceAssignmentService(client)
        result = service.apply_diff(Diff())
        assert result.created == 0
        assert result.updated == 0
        assert result.deleted == 0
        assert result.succeeded is True
        client.request.assert_not_called()

    def test_apply_dispatches_adds(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved", "ifname": "opt5"}
        service = InterfaceAssignmentService(client)
        cfg = _cfg("opt5", device="em0")
        result = service.apply_diff(Diff(adds=[cfg]))
        assert result.created == 1
        assert result.succeeded is True
        # POST hit addItem.
        call = client.request.call_args
        assert call.args[0] == "POST"
        assert call.args[1] == "interfaces/assign_settings/addItem"

    def test_apply_dispatches_updates(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = InterfaceAssignmentService(client)
        live = _live("opt3", device="em0")
        want = _cfg("opt3", device="em1", description="new")
        result = service.apply_diff(Diff(updates=[(live, want)]))
        assert result.updated == 1
        # POST hit setItem with the live identifier.
        assert "setItem/opt3" in client.request.call_args.args[1]

    def test_apply_dispatches_deletes(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "deleted"}
        service = InterfaceAssignmentService(client)
        live = _live("opt9", device="em7")
        result = service.apply_diff(Diff(deletes=[live]))
        assert result.deleted == 1
        assert "delItem/opt9" in client.request.call_args.args[1]

    def test_apply_mixed_sequence(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = InterfaceAssignmentService(client)
        live_update = _live("opt3", device="em0")
        want = _cfg("opt3", device="em1", description="new")
        live_delete = _live("opt9", device="em7")

        # Adds dispatch first, then updates, then deletes.
        result = service.apply_diff(
            Diff(
                adds=[_cfg("opt5", device="em0")],
                updates=[(live_update, want)],
                deletes=[live_delete],
            )
        )
        assert result.created == 1
        assert result.updated == 1
        # delItem returns "deleted" but we mock all responses to "saved";
        # the success-token check accepts "saved"/"deleted"/"ok" so the
        # delete still counts.

    def test_first_failure_stops_further_ops(self) -> None:
        # Per ADR-0014 §6 (option-c rollback), the first HTTP 400 stops
        # further ops. We mock the controller to fail on the second
        # add — first add must have succeeded, second must be the
        # last call.
        client = opnsense_client_mock()
        client.request.side_effect = [
            {"result": "saved"},  # add opt5 succeeds
            {"result": "failed", "errorMessage": "device collision"},  # add opt6 fails
        ]
        service = InterfaceAssignmentService(client)
        result = service.apply_diff(
            Diff(
                adds=[
                    _cfg("opt5", device="em0"),
                    _cfg("opt6", device="em1"),
                ]
            )
        )
        assert result.created == 1
        assert result.succeeded is False
        assert result.failure_message is not None
        assert "device collision" in result.failure_message
        assert "opt6" in result.failure_message
        # Only two requests fired; the second's failure stopped further work.
        assert client.request.call_count == 2

    def test_failure_without_error_message_falls_back_to_response(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "failed"}
        service = InterfaceAssignmentService(client)
        result = service.apply_diff(Diff(adds=[_cfg("opt5", device="em0")]))
        assert result.succeeded is False
        assert result.failure_message is not None
        assert "opt5" in result.failure_message

    def test_failure_with_non_dict_response(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = "garbage"
        service = InterfaceAssignmentService(client)
        result = service.apply_diff(Diff(adds=[_cfg("opt5", device="em0")]))
        assert result.succeeded is False


# ---------------------------------------------------------------------------
# ApplyDiffResult
# ---------------------------------------------------------------------------


class TestApplyDiffResult:
    def test_succeeded_true_by_default(self) -> None:
        assert ApplyDiffResult().succeeded is True

    def test_succeeded_false_when_failure_message_set(self) -> None:
        r = ApplyDiffResult(failure_message="boom")
        assert r.succeeded is False


# ---------------------------------------------------------------------------
# export_to_yaml
# ---------------------------------------------------------------------------


class TestExportToYaml:
    """Nested ``opnsense:`` schema per ADR-0016 (#793 Phase 4)."""

    def test_round_trip_structure(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                _row(
                    identifier="lan",
                    device="vtnet1",
                    description="LAN",
                    ipv4={"ipaddr": "192.0.2.1", "subnet": "24"},
                ),
                _row(
                    identifier="wan",
                    device="vtnet0",
                    description="WAN trunk",
                    ipv4={"ipaddr": "dhcp"},
                ),
            ]
        }
        service = InterfaceAssignmentService(client)
        rendered = service.export_to_yaml()
        parsed = yaml.safe_load(rendered)
        # Nested format: assignments at opnsense.interfaces.assignments.
        assignments = parsed["opnsense"]["interfaces"]["assignments"]
        names = {r["name"] for r in assignments}
        assert names == {"lan", "wan"}

    def test_export_with_no_assignments(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"rows": []}
        service = InterfaceAssignmentService(client)
        parsed = yaml.safe_load(service.export_to_yaml())
        assert parsed == {"opnsense": {"interfaces": {"assignments": []}}}

    def test_export_skips_unassigned_interfaces(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [_row(identifier="lan"), _row(identifier="", device="vtnet5")]
        }
        service = InterfaceAssignmentService(client)
        parsed = yaml.safe_load(service.export_to_yaml())
        assignments = parsed["opnsense"]["interfaces"]["assignments"]
        assert len(assignments) == 1


# ---------------------------------------------------------------------------
# Unmanaged address stacks and config-node reads (#1902)
# ---------------------------------------------------------------------------


def _info_row(
    identifier: str = "opt1",
    *,
    config: dict[str, Any] | None = None,
    description: str = "x",
    device: str = "em0",
    enabled: bool = True,
) -> dict[str, Any]:
    """An ``interfacesInfo`` row in the real shape: runtime CIDR lists plus ``config``.

    The ``config`` node carries ``enable`` for an enabled interface and leaves it out
    for a disabled one, as ``config.xml`` does.
    """
    row: dict[str, Any] = {
        "identifier": identifier,
        "device": device,
        "description": description,
        "is_physical": True,
        "ipv4": [
            {"ipaddr": "192.0.2.1/24"},
            {"ipaddr": "192.0.2.254/24", "vhid": "1", "status": "MASTER", "peer": "192.0.2.2"},
        ],
        "ipv6": [{"ipaddr": "2001:db8::1/64"}],
        "macaddr": "02:00:00:00:00:01",
        "mtu": "1500",
    }
    if config is not None:
        row["config"] = {"enable": "1", **config} if enabled else dict(config)
    return row


_STATIC_CONFIG: dict[str, Any] = {"ipaddr": "192.0.2.1", "subnet": "24"}


class TestRowReadsConfigNode:
    def test_list_shaped_ipv4_without_config_is_ignored(self) -> None:
        live = _row_to_live_assignment(_info_row())
        assert live.ipv4 == {}
        assert live.ipv6 == {}

    def test_config_node_subset(self) -> None:
        config = {
            "ipaddr": "192.0.2.1",
            "subnet": "24",
            "ipaddrv6": "idassoc6",
            "subnetv6": "64",
            "track6-interface": "wan",
            "track6-prefix-id": "0",
            "gateway": "GW",
        }
        live = _row_to_live_assignment(_info_row(config=config))
        assert live.ipv4 == {"ipaddr": "192.0.2.1", "subnet": "24"}
        assert live.ipv6 == {
            "ipaddrv6": "idassoc6",
            "subnetv6": "64",
            "track6-interface": "wan",
            "track6-prefix-id": "0",
        }

    def test_spoofmac_reaches_ipv4(self) -> None:
        live = _row_to_live_assignment(
            _info_row(config={**_STATIC_CONFIG, "spoofmac": "02:00:00:00:00:09"})
        )
        assert live.ipv4["spoofmac"] == "02:00:00:00:00:09"

    def test_non_dict_config_falls_back_to_dict_only_path(self) -> None:
        row = _row(ipv4={"ipaddr": "dhcp"})
        row["config"] = "oops"
        assert _row_to_live_assignment(row).ipv4 == {"ipaddr": "dhcp"}

    def test_list_projects_static_from_config(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"rows": [_info_row(config=_STATIC_CONFIG)]}
        live = InterfaceAssignmentService(client).list()[0]
        cfg = _parse_live_to_config(live)
        assert (cfg.ipv4_type, cfg.ipv4_address, cfg.ipv4_subnet) == ("static", "192.0.2.1", 24)

    def test_list_projects_dhcp_and_static_v6(self) -> None:
        dhcp = _row_to_live_assignment(_info_row(config={"ipaddr": "dhcp"}))
        assert _parse_live_to_config(dhcp).ipv4_type == "dhcp"
        v6 = _row_to_live_assignment(
            _info_row(config={"ipaddrv6": "2001:db8::1", "subnetv6": "64"})
        )
        cfg = _parse_live_to_config(v6)
        assert (cfg.ipv6_type, cfg.ipv6_address, cfg.ipv6_subnet) == (
            "static",
            "2001:db8::1",
            64,
        )


class TestParserUnmanaged:
    @pytest.mark.parametrize("block", [None, {}])
    def test_absent_none_or_empty_is_unmanaged(self, block: Any) -> None:
        resource = _resource("opt1")
        resource.config["ipv4"] = block
        resource.config["ipv6"] = block
        cfg = interface_assignment_configs_from_resources([resource])[0]
        assert cfg.ipv4_type is None
        assert cfg.ipv6_type is None

    def test_explicit_none_stays_none(self) -> None:
        cfg = interface_assignment_configs_from_resources(
            [_resource("opt1", ipv4={"type": "none"}, ipv6={"type": "none"})]
        )[0]
        assert cfg.ipv4_type == "none"
        assert cfg.ipv6_type == "none"


class TestNeedsUpdateUnmanaged:
    def test_unmanaged_ipv4_ignores_live_static(self) -> None:
        live = _row_to_live_assignment(_info_row(config=_STATIC_CONFIG))
        want = _cfg("opt1", ipv4_type=None, ipv6_type=None)
        assert _needs_update(live, want) is False

    def test_unmanaged_stacks_never_project_unsupported_modes(self) -> None:
        live = _row_to_live_assignment(
            _info_row(config={"ipaddr": "pppoe", "ipaddrv6": "idassoc6", "subnetv6": "64"})
        )
        assert _needs_update(live, _cfg("opt1", ipv4_type=None, ipv6_type=None)) is False
        changed = _cfg("opt1", description="y", ipv4_type=None, ipv6_type=None)
        assert _needs_update(live, changed) is True

    def test_managed_unsupported_ipv6_stays_loud(self) -> None:
        live = _row_to_live_assignment(
            _info_row(config={"ipaddrv6": "idassoc6", "track6-interface": "wan"})
        )
        want = _cfg("opt1", ipv4_type=None, ipv6_type="track-interface", ipv6_track="wan")
        with pytest.raises(ValueError, match="unsupported IPv6 mode"):
            _needs_update(live, want)

    def test_explicit_none_clears_live_static(self) -> None:
        live = _row_to_live_assignment(_info_row(config=_STATIC_CONFIG))
        assert _needs_update(live, _cfg("opt1", ipv4_type="none", ipv6_type=None)) is True

    def test_unset_spoof_mac_is_not_compared(self) -> None:
        live = _row_to_live_assignment(
            _info_row(config={**_STATIC_CONFIG, "spoofmac": "02:00:00:00:00:09"})
        )
        want = _cfg("opt1", ipv4_type=None, ipv6_type=None, spoof_mac=None)
        assert _needs_update(live, want) is False
        differing = _cfg("opt1", ipv4_type=None, ipv6_type=None, spoof_mac="02:00:00:00:00:0a")
        assert _needs_update(live, differing) is True


class TestPayloadUnmanaged:
    def test_unmanaged_add_sends_none(self) -> None:
        assign = _cfg("opt1", ipv4_type=None, ipv6_type=None).to_payload()["assign"]
        assert assign["ipv4Type"] == "none"
        assert assign["ipv6Type"] == "none"

    def test_unmanaged_update_sends_keep_without_address_keys(self) -> None:
        assign = _cfg("opt1", ipv4_type=None, ipv6_type=None).to_payload(for_update=True)["assign"]
        assert assign["ipv4Type"] == "keep"
        assert assign["ipv6Type"] == "keep"
        for key in ("ipv4Address", "ipv4Subnet", "ipv6Address", "ipv6Subnet", "ipv6Track"):
            assert key not in assign

    def test_explicit_none_survives_update(self) -> None:
        assign = _cfg("opt1").to_payload(for_update=True)["assign"]
        assert assign["ipv4Type"] == "none"
        assert assign["ipv6Type"] == "none"

    def test_static_unchanged_on_update(self) -> None:
        cfg = _cfg("opt1", ipv4_type="static", ipv4_address="192.0.2.1", ipv4_subnet=24)
        assign = cfg.to_payload(for_update=True)["assign"]
        assert assign["ipv4Type"] == "static"
        assert assign["ipv4Address"] == "192.0.2.1"


class TestWipeRegression:
    """The issue's reproduction: ``ipv4: {}`` plus a description change."""

    def _live(self) -> list[LiveInterfaceAssignment]:
        return [_row_to_live_assignment(_info_row(config=_STATIC_CONFIG, description="old"))]

    def test_description_change_sends_keep_never_none(self) -> None:
        want = interface_assignment_configs_from_resources(
            [_resource("opt1", device="em0", description="new")]
        )
        diff = compute_diff(want, self._live())
        assert len(diff.updates) == 1
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        InterfaceAssignmentService(client).apply_diff(diff)
        call = client.request.call_args
        assert call.args[1] == "interfaces/assign_settings/setItem/opt1"
        assign = call.kwargs["data"]["assign"]
        assert assign["ipv4Type"] == "keep"
        assert assign["ipv6Type"] == "keep"

    def test_unchanged_description_plans_nothing(self) -> None:
        want = interface_assignment_configs_from_resources(
            [_resource("opt1", device="em0", description="old")]
        )
        assert compute_diff(want, self._live()).is_empty


class TestExportTypedBlocks:
    def _export(self, config: dict[str, Any]) -> dict[str, Any]:
        client = opnsense_client_mock()
        client.request.return_value = {"rows": [_info_row(config=config)]}
        parsed = yaml.safe_load(InterfaceAssignmentService(client).export_to_yaml())
        entry: dict[str, Any] = parsed["opnsense"]["interfaces"]["assignments"][0]
        config_out: dict[str, Any] = entry["config"]
        return config_out

    def test_static_dhcp_and_track(self) -> None:
        cfg = self._export({"ipaddr": "192.0.2.1", "subnet": "24", "ipaddrv6": "dhcp6"})
        assert cfg["ipv4"] == {"type": "static", "address": "192.0.2.1", "subnet": 24}
        assert cfg["ipv6"] == {"type": "dhcp"}
        cfg = self._export({"ipaddr": "dhcp", "ipaddrv6": "track6", "track6-interface": "wan"})
        assert cfg["ipv4"] == {"type": "dhcp"}
        assert cfg["ipv6"] == {"type": "track-interface", "track": "wan"}

    def test_none_and_unsupported_are_left_out(self) -> None:
        cfg = self._export({"ipaddr": "pppoe", "ipaddrv6": "idassoc6", "subnetv6": "64"})
        assert "ipv4" not in cfg
        assert "ipv6" not in cfg
        assert "ipv4" not in self._export({})

    def test_export_round_trips_to_no_update(self) -> None:
        config = {"ipaddr": "192.0.2.1", "subnet": "24", "ipaddrv6": "dhcp6"}
        client = opnsense_client_mock()
        client.request.return_value = {"rows": [_info_row(config=config)]}
        service = InterfaceAssignmentService(client)
        parsed = yaml.safe_load(service.export_to_yaml())
        entry = parsed["opnsense"]["interfaces"]["assignments"][0]
        resource = ResourceConfig(
            name=entry["name"],
            type="interfaces.assignments",
            provider="opnsense",
            config=entry["config"],
        )
        want = interface_assignment_configs_from_resources([resource])[0]
        assert _needs_update(service.list()[0], want) is False


# ---------------------------------------------------------------------------
# setAddress and the management cutover (#1903)
# ---------------------------------------------------------------------------


def _static_live(
    identifier: str = "lan",
    address: str = "192.0.2.1",
    subnet: str = "24",
    *,
    ipv6: dict[str, Any] | None = None,
) -> LiveInterfaceAssignment:
    return _live(identifier, "em0", ipv4={"ipaddr": address, "subnet": subnet}, ipv6=ipv6)


def _static_cfg(
    name: str = "lan", address: str = "198.51.100.1", subnet: int = 24, **kwargs: Any
) -> InterfaceAssignmentConfig:
    return _cfg(
        name,
        ipv4_type="static",
        ipv4_address=address,
        ipv4_subnet=subnet,
        ipv6_type=kwargs.pop("ipv6_type", None),
        **kwargs,
    )


class TestIsAddressOnlyChange:
    def test_static_address_change(self) -> None:
        assert is_address_only_change(_static_live(), _static_cfg())

    def test_static_subnet_change(self) -> None:
        assert is_address_only_change(_static_live(), _static_cfg(address="192.0.2.1", subnet=25))

    def test_same_address_is_not_a_change(self) -> None:
        assert not is_address_only_change(_static_live(), _static_cfg(address="192.0.2.1"))

    def test_description_change_is_not_address_only(self) -> None:
        assert not is_address_only_change(_static_live(), _static_cfg(description="other"))

    def test_device_change_is_not_address_only(self) -> None:
        assert not is_address_only_change(_static_live(), _static_cfg(device="em9"))

    def test_managed_ipv6_difference_is_not_address_only(self) -> None:
        want = _static_cfg(ipv6_type="dhcp")
        assert not is_address_only_change(_static_live(), want)

    def test_dhcp_to_static_is_not_address_only(self) -> None:
        live = _live("lan", "em0", ipv4={"ipaddr": "dhcp"})
        assert not is_address_only_change(live, _static_cfg())

    def test_live_not_static_is_not_address_only(self) -> None:
        live = _live("lan", "em0", ipv4={})
        assert not is_address_only_change(live, _static_cfg())


class TestSetAddressWrite:
    def test_set_address_payload(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        InterfaceAssignmentService(client).set_address("lan", "198.51.100.1", 24, detach=True)
        client.request.assert_called_once_with(
            "POST",
            "interfaces/assign_settings/setAddress/lan",
            data={
                "assign": {
                    "ipv4Address": "198.51.100.1",
                    "ipv4Subnet": 24,
                    "detach": True,
                }
            },
        )

    @pytest.mark.parametrize("name", ["lan", "wan", "opt1"])
    def test_address_only_update_uses_set_address(self, name: str) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        diff = Diff(updates=[(_static_live(name), _static_cfg(name))])
        result = InterfaceAssignmentService(client).apply_diff(diff)
        assert result.updated == 1
        call = client.request.call_args
        assert call.args[1] == f"interfaces/assign_settings/setAddress/{name}"
        assert call.kwargs["data"]["assign"]["detach"] is False

    @pytest.mark.parametrize("name", ["lan", "wan", "opt1"])
    def test_mixed_update_uses_set_item(self, name: str) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        diff = Diff(updates=[(_static_live(name), _static_cfg(name, description="other"))])
        InterfaceAssignmentService(client).apply_diff(diff)
        assert client.request.call_args.args[1] == f"interfaces/assign_settings/setItem/{name}"

    def test_set_address_failure_stops_with_label(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "failed", "errorMessage": "nope"}
        diff = Diff(updates=[(_static_live("opt1"), _static_cfg("opt1"))])
        result = InterfaceAssignmentService(client).apply_diff(diff)
        assert result.updated == 0
        assert result.failure_message is not None
        assert result.failure_message.startswith("setAddress opt1")


class TestManagementUpdate:
    def test_finds_update_carrying_the_connect_address(self) -> None:
        pair = (_static_live("lan"), _static_cfg("lan"))
        other = (_static_live("opt1", "192.0.2.77"), _static_cfg("opt1", "192.0.2.78"))
        found = management_update(Diff(updates=[other, pair]), {"192.0.2.1"})
        assert found == pair

    def test_normalises_addresses(self) -> None:
        live = _static_live(
            "lan", "192.0.2.9", ipv6={"ipaddrv6": "2001:db8:0:0::1", "subnetv6": "64"}
        )
        want = _static_cfg(
            "lan", "192.0.2.9", ipv6_type="static", ipv6_address="2001:db8::2", ipv6_subnet=64
        )
        pair = (live, want)
        assert management_update(Diff(updates=[pair]), {"2001:db8::1"}) == pair

    def test_none_when_connect_address_is_on_no_updated_interface(self) -> None:
        pair = (_static_live("opt1", "192.0.2.77"), _static_cfg("opt1", "192.0.2.78"))
        assert management_update(Diff(updates=[pair]), {"192.0.2.1"}) is None

    def test_none_when_address_is_unchanged(self) -> None:
        pair = (
            _static_live("lan"),
            _static_cfg("lan", address="192.0.2.1", description="other"),
        )
        assert management_update(Diff(updates=[pair]), {"192.0.2.1"}) is None

    def test_static_to_dhcp_raises(self) -> None:
        want = _cfg("lan", ipv4_type="dhcp", ipv6_type=None)
        with pytest.raises(ValueError, match="static-to-static"):
            management_update(Diff(updates=[(_static_live(), want)]), {"192.0.2.1"})

    def test_static_ipv6_connect_address_names_follow_up(self) -> None:
        live = _static_live("lan", "192.0.2.9", ipv6={"ipaddrv6": "2001:db8::1", "subnetv6": "64"})
        want = _static_cfg(
            "lan",
            "192.0.2.9",
            ipv6_type="static",
            ipv6_address="2001:db8::2",
            ipv6_subnet=64,
        )
        pair = (live, want)
        assert management_update(Diff(updates=[pair]), {"2001:db8::1"}) == pair

    def test_static_ipv6_to_dhcp_raises(self) -> None:
        want = _static_cfg("lan", "192.0.2.9", ipv6_type="dhcp")
        with pytest.raises(ValueError, match="static-to-static IPv6"):
            management_update(Diff(updates=[(_v6_live(), want)]), {"2001:db8::1"})

    def test_static_ipv6_to_track_raises(self) -> None:
        want = _static_cfg("lan", "192.0.2.9", ipv6_type="track-interface", ipv6_track="wan")
        with pytest.raises(ValueError, match="static-to-static IPv6"):
            management_update(Diff(updates=[(_v6_live(), want)]), {"2001:db8::1"})

    def test_both_families_carrying_and_changing_raises(self) -> None:
        pair = (_v6_live(), _v6_cfg())
        with pytest.raises(ValueError, match="one management address per run"):
            management_update(Diff(updates=[pair]), {"192.0.2.9", "2001:db8::1"})

    def test_v6_change_with_v4_connect_address_is_not_a_cutover(self) -> None:
        live = _v6_live(v4="192.0.2.1")
        want = _v6_cfg(v4="192.0.2.1")
        assert management_update(Diff(updates=[(live, want)]), {"192.0.2.1"}) is None


def _v6_live(v4: str = "192.0.2.9", v6: str = "2001:db8::1") -> LiveInterfaceAssignment:
    return _static_live("lan", v4, ipv6={"ipaddrv6": v6, "subnetv6": "64"})


def _v6_cfg(v4: str = "198.51.100.1", v6: str = "2001:db8::2") -> InterfaceAssignmentConfig:
    return _static_cfg("lan", v4, ipv6_type="static", ipv6_address=v6, ipv6_subnet=64)


class TestManagementFamily:
    def test_ipv4(self) -> None:
        assert management_family(_static_live(), _static_cfg(), {"192.0.2.1"}) == "ipv4"

    def test_ipv6(self) -> None:
        assert management_family(_v6_live(), _v6_cfg("192.0.2.9"), {"2001:db8::1"}) == "ipv6"

    def test_none(self) -> None:
        assert management_family(_v6_live(), _v6_cfg("192.0.2.9"), {"192.0.2.77"}) is None


class TestIpv6Normalisation:
    def test_parse_compresses_static_address(self) -> None:
        block = {"type": "static", "address": "2001:db8:0:0::1", "subnet": 64}
        assert _parse_ipv6_block(block, "lan") == ("static", "2001:db8::1", 64, None)

    @pytest.mark.parametrize("bad", ["not-an-ip", "192.0.2.1"])
    def test_parse_rejects_non_ipv6(self, bad: str) -> None:
        with pytest.raises(ValueError, match="is not an IPv6 address"):
            _parse_ipv6_block({"type": "static", "address": bad, "subnet": 64}, "lan")

    def test_project_compresses_live_address(self) -> None:
        live = _v6_live(v6="2001:db8:0:0::1")
        assert _project_live_ipv6(live) == ("static", "2001:db8::1", 64, None)

    def test_expanded_live_equals_compressed_desired(self) -> None:
        live = _v6_live(v6="2001:db8:0:0:0:0:0:1")
        want = _static_cfg(
            "lan",
            "192.0.2.9",
            ipv6_type="static",
            ipv6_address="2001:db8::1",
            ipv6_subnet=64,
        )
        assert not _needs_update(live, want)


class TestSetAddressIpv6:
    def test_ipv6_payload_has_no_v4_keys(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        InterfaceAssignmentService(client).set_address("lan", "2001:db8::2", 64, detach=True)
        client.request.assert_called_once_with(
            "POST",
            "interfaces/assign_settings/setAddress/lan",
            data={"assign": {"ipv6Address": "2001:db8::2", "ipv6Subnet": 64, "detach": True}},
        )

    @pytest.mark.parametrize("name", ["lan", "wan", "opt1"])
    def test_v6_only_change_uses_set_address(self, name: str) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        live = _static_live(
            name, "198.51.100.1", ipv6={"ipaddrv6": "2001:db8::1", "subnetv6": "64"}
        )
        want = _static_cfg(
            name,
            "198.51.100.1",
            ipv6_type="static",
            ipv6_address="2001:db8::2",
            ipv6_subnet=64,
        )
        InterfaceAssignmentService(client).apply_diff(Diff(updates=[(live, want)]))
        call = client.request.call_args
        assert call.args[1] == f"interfaces/assign_settings/setAddress/{name}"
        assert call.kwargs["data"]["assign"]["ipv6Address"] == "2001:db8::2"
        assert "ipv4Address" not in call.kwargs["data"]["assign"]

    def test_both_families_changing_uses_set_item(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        InterfaceAssignmentService(client).apply_diff(Diff(updates=[(_v6_live(), _v6_cfg())]))
        assert client.request.call_args.args[1] == "interfaces/assign_settings/setItem/lan"

    def test_static_to_track_uses_set_item(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        want = _static_cfg("lan", "192.0.2.9", ipv6_type="track-interface", ipv6_track="wan")
        InterfaceAssignmentService(client).apply_diff(Diff(updates=[(_v6_live(), want)]))
        assert client.request.call_args.args[1] == "interfaces/assign_settings/setItem/lan"


def test_cutover_note_ipv6() -> None:
    pair = (_v6_live(), _v6_cfg("192.0.2.9"))
    diff = Diff(updates=[pair], cutover=pair, cutover_family="ipv6")
    assert diff.cutover_note == (
        "lan: 2001:db8::1/64 -> 2001:db8::2/64 last (management address cutover)"
    )


def test_cutover_note_text() -> None:
    pair = (_static_live("lan"), _static_cfg("lan"))
    diff = Diff(updates=[pair], cutover=pair)
    assert diff.cutover_note == (
        "lan: 192.0.2.1/24 -> 198.51.100.1/24 last (management address cutover)"
    )
    assert Diff().cutover_note is None


# ---------------------------------------------------------------------------
# The enabled flag is compared (#2042)
# ---------------------------------------------------------------------------


class TestEnabledFlag:
    def test_interfaces_info_enable_element_means_enabled(self) -> None:
        empty = {**_info_row(), "config": {}}
        assert _row_to_live_assignment(empty).enabled is None  # an empty node says nothing
        assert _row_to_live_assignment(_info_row(config={"ipaddr": "dhcp"})).enabled is True
        row = _info_row(config={"ipaddr": "dhcp"}, enabled=False)
        assert _row_to_live_assignment(row).enabled is False

    def test_row_without_config_node_is_unknown(self) -> None:
        assert _row_to_live_assignment(_info_row(config=None)).enabled is None

    def test_search_row_carries_enable(self) -> None:
        row = {"name": "opt1", "device": "em0", "enable": False}
        assert _search_row_to_live_assignment(row).enabled is False
        assert _search_row_to_live_assignment({**row, "enable": True}).enabled is True
        assert _search_row_to_live_assignment({"name": "opt1"}).enabled is None

    def test_enabled_change_alone_is_an_update(self) -> None:
        live = _live("opt1", "em0")
        live_on = LiveInterfaceAssignment(**{**live.__dict__, "enabled": True})
        want = _cfg("opt1", enabled=False)
        diff = compute_diff([want], [live_on])
        assert diff.updates == [(live_on, want)]
        assert compute_diff([_cfg("opt1")], [live_on]).is_empty

    def test_hand_disabled_interface_is_reported(self) -> None:
        live = _row_to_live_assignment(_info_row(config={"ipaddr": "dhcp"}, enabled=False))
        want = _cfg("opt1", ipv4_type="dhcp", ipv6_type=None, enabled=True)
        assert compute_diff([want], [live]).updates == [(live, want)]

    def test_unknown_live_value_plans_no_diff_and_warns(self) -> None:
        live = _live("opt1", "em0")
        assert live.enabled is None
        diff = compute_diff([_cfg("opt1", enabled=False)], [live])
        assert diff.is_empty
        assert len(diff.warnings) == 1
        assert "'opt1'" in diff.warnings[0]
        assert "not readable" in diff.warnings[0]

    def test_enabled_change_is_not_an_address_only_update(self) -> None:
        live = LiveInterfaceAssignment(**{**_static_live("opt1").__dict__, "enabled": True})
        assert is_address_only_change(live, _static_cfg("opt1")) is True
        assert is_address_only_change(live, _static_cfg("opt1", enabled=False)) is False

    def test_enabled_false_is_sent_on_update(self) -> None:
        assert _cfg("opt1", enabled=False).to_payload(for_update=True)["assign"]["enable"] is False

    def test_export_keeps_a_disabled_interface_disabled(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [_info_row(config={"ipaddr": "dhcp"}, enabled=False)]
        }
        parsed = yaml.safe_load(InterfaceAssignmentService(client).export_to_yaml())
        assert parsed["opnsense"]["interfaces"]["assignments"][0]["config"]["enabled"] is False


class TestDisableLockout:
    def _diff(self, enabled: bool = True, address: str = "192.0.2.1") -> Diff:
        live = LiveInterfaceAssignment(**{**_static_live("lan", address).__dict__, "enabled": True})
        return Diff(updates=[(live, _static_cfg("lan", address, enabled=enabled))])

    def test_disabling_the_connect_interface_is_refused(self) -> None:
        msgs = find_disable_lockouts(self._diff(enabled=False), {"192.0.2.1"})
        assert len(msgs) == 1
        assert "'lan'" in msgs[0]

    def test_disabling_another_interface_is_allowed(self) -> None:
        assert find_disable_lockouts(self._diff(enabled=False), {"192.0.2.99"}) == []

    def test_enabling_is_allowed(self) -> None:
        assert find_disable_lockouts(self._diff(enabled=True), {"192.0.2.1"}) == []


# ---------------------------------------------------------------------------
# lan/wan device changes and the connection lockout (#2147)
# ---------------------------------------------------------------------------


def _conn_live(
    name: str = "lan",
    *,
    ipv4: dict[str, Any] | None = None,
    ipv6: dict[str, Any] | None = None,
    runtime: dict[str, Any] | None = None,
    device: str = "em0",
) -> LiveInterfaceAssignment:
    return dataclasses.replace(
        _live(
            name,
            device,
            ipv4=ipv4 if ipv4 is not None else {"ipaddr": "192.0.2.1", "subnet": "24"},
            ipv6=ipv6,
        ),
        raw=runtime or {},
    )


def _conn_cfg(name: str = "lan", **kwargs: Any) -> InterfaceAssignmentConfig:
    kwargs.setdefault("ipv4_type", None)
    kwargs.setdefault("ipv6_type", None)
    return _cfg(name, **kwargs)


def _conn_diff(live: LiveInterfaceAssignment, want: InterfaceAssignmentConfig) -> Diff:
    return Diff(updates=[(live, want)])


class TestRuntimeAddresses:
    def test_dict_and_string_entries_prefix_and_zone(self) -> None:
        live = _conn_live(
            runtime={
                "ipv4": [{"ipaddr": "192.0.2.1/24"}, "192.0.2.5/32"],
                "ipv6": [{"ipaddr": "fe80::1%em0/64"}, {"ipaddr": "2001:db8::1/64"}],
            }
        )
        assert live.runtime_addresses == ("192.0.2.1", "192.0.2.5", "fe80::1", "2001:db8::1")

    def test_missing_lists_and_junk_values(self) -> None:
        assert _conn_live().runtime_addresses == ()
        live = _conn_live(
            runtime={"ipv4": [{"ipaddr": "nope"}, {"x": 1}, 5, None, "dhcp"], "ipv6": "x"}
        )
        assert live.runtime_addresses == ()

    def test_row_fills_raw_from_runtime_lists(self) -> None:
        live = _row_to_live_assignment(_info_row("lan", config=_STATIC_CONFIG))
        assert "192.0.2.254" in live.runtime_addresses
        assert "2001:db8::1" in live.runtime_addresses

    def test_rows_differing_only_in_runtime_addresses_are_equal(self) -> None:
        one = _row_to_live_assignment(_info_row("lan", config=_STATIC_CONFIG))
        row = _info_row("lan", config=_STATIC_CONFIG)
        row["ipv4"] = [{"ipaddr": "192.0.2.77/24"}]
        two = _row_to_live_assignment(row)
        assert one.runtime_addresses != two.runtime_addresses
        assert one == two
        want = _conn_cfg(ipv4_type="static", ipv4_address="192.0.2.1", ipv4_subnet=24)
        assert compute_diff([want], [one]) == compute_diff([want], [two])


class TestFindConnectionLockouts:
    @pytest.mark.parametrize("name", ["lan", "wan", "opt1"])
    def test_device_change_on_static_match_is_refused(self, name: str) -> None:
        diff = _conn_diff(_conn_live(name), _conn_cfg(name, device="em9"))
        msgs = find_connection_lockouts(diff, {"192.0.2.1"})
        assert len(msgs) == 1
        assert name in msgs[0]
        assert "'em0'" in msgs[0]
        assert "'em9'" in msgs[0]
        assert "192.0.2.1" in msgs[0]
        assert "--connect-address" in msgs[0]

    def test_device_change_on_dhcp_runtime_match_is_refused(self) -> None:
        live = _conn_live(ipv4={"ipaddr": "dhcp"}, runtime={"ipv4": [{"ipaddr": "192.0.2.50/24"}]})
        msgs = find_connection_lockouts(_conn_diff(live, _conn_cfg(device="em9")), {"192.0.2.50"})
        assert len(msgs) == 1

    def test_device_change_on_ipv6_matches(self) -> None:
        live = _conn_live(
            ipv4={}, ipv6={"ipaddrv6": "dhcp6"}, runtime={"ipv6": [{"ipaddr": "2001:db8::9/64"}]}
        )
        msgs = find_connection_lockouts(_conn_diff(live, _conn_cfg(device="em9")), {"2001:db8::9"})
        assert len(msgs) == 1

    def test_static_ipv6_match(self) -> None:
        live = _conn_live(ipv4={}, ipv6={"ipaddrv6": "2001:db8::1", "subnetv6": "64"})
        msgs = find_connection_lockouts(_conn_diff(live, _conn_cfg(device="em9")), {"2001:db8::1"})
        assert len(msgs) == 1

    def test_other_interface_or_no_address_is_allowed(self) -> None:
        diff = _conn_diff(_conn_live(), _conn_cfg(device="em9"))
        assert find_connection_lockouts(diff, {"192.0.2.99"}) == []
        assert find_connection_lockouts(diff, set()) == []

    def test_address_only_change_is_not_reported(self) -> None:
        want = _conn_cfg(ipv4_type="static", ipv4_address="198.51.100.1", ipv4_subnet=24)
        assert find_connection_lockouts(_conn_diff(_conn_live(), want), {"192.0.2.1"}) == []

    def test_unmanaged_pppoe_stack_does_not_raise(self) -> None:
        live = _conn_live(ipv4={"ipaddr": "192.0.2.1", "subnet": "24"}, ipv6={"ipaddrv6": "pppoe"})
        want = _conn_cfg(description="other")
        assert find_connection_lockouts(_conn_diff(live, want), {"192.0.2.1"}) == []
        moved = _conn_cfg(device="em9")
        assert len(find_connection_lockouts(_conn_diff(live, moved), {"192.0.2.1"})) == 1

    def _dhcp_live(self) -> LiveInterfaceAssignment:
        return _conn_live(ipv4={"ipaddr": "dhcp"}, runtime={"ipv4": [{"ipaddr": "192.0.2.50/24"}]})

    def test_dhcp_to_static_at_another_address_is_refused(self) -> None:
        want = _conn_cfg(ipv4_type="static", ipv4_address="192.0.2.60", ipv4_subnet=24)
        msgs = find_connection_lockouts(_conn_diff(self._dhcp_live(), want), {"192.0.2.50"})
        assert len(msgs) == 1
        assert "'dhcp'" in msgs[0]
        assert "'static'" in msgs[0]

    def test_dhcp_to_static_at_the_same_address_is_allowed(self) -> None:
        want = _conn_cfg(ipv4_type="static", ipv4_address="192.0.2.50", ipv4_subnet=24)
        assert find_connection_lockouts(_conn_diff(self._dhcp_live(), want), {"192.0.2.50"}) == []

    def test_dhcp_to_none_is_refused(self) -> None:
        want = _conn_cfg(ipv4_type="none")
        assert (
            len(find_connection_lockouts(_conn_diff(self._dhcp_live(), want), {"192.0.2.50"})) == 1
        )

    def test_mode_change_of_the_other_family_is_allowed(self) -> None:
        live = dataclasses.replace(self._dhcp_live(), ipv6={"ipaddrv6": "dhcp6"})
        want = _conn_cfg(ipv4_type="dhcp", ipv6_type="none")
        assert find_connection_lockouts(_conn_diff(live, want), {"192.0.2.50"}) == []

    def test_ipv6_track_interface_change_is_refused(self) -> None:
        live = _conn_live(
            ipv4={},
            ipv6={"ipaddrv6": "track6", "track6-interface": "wan"},
            runtime={"ipv6": [{"ipaddr": "2001:db8::7/64"}]},
        )
        want = _conn_cfg(ipv6_type="track-interface", ipv6_track="opt2")
        msgs = find_connection_lockouts(_conn_diff(live, want), {"2001:db8::7"})
        assert len(msgs) == 1
        assert "ipv6" in msgs[0]


class TestDeviceChangeDispatch:
    @pytest.mark.parametrize("name", ["lan", "wan"])
    def test_device_and_address_change_sends_one_set_item(self, name: str) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        diff = Diff(updates=[(_static_live(name), _static_cfg(name, device="em9"))])
        result = InterfaceAssignmentService(client).apply_diff(diff)
        assert result.updated == 1
        assert client.request.call_count == 1
        call = client.request.call_args
        assert call.args[1] == f"interfaces/assign_settings/setItem/{name}"
        assert call.kwargs["data"]["assign"]["device"] == "em9"

    def test_address_only_change_still_sends_set_address(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        diff = Diff(updates=[(_static_live("lan"), _static_cfg("lan"))])
        InterfaceAssignmentService(client).apply_diff(diff)
        assert client.request.call_args.args[1] == "interfaces/assign_settings/setAddress/lan"


# ---------------------------------------------------------------------------
# Static address verification and controller warnings (#2154)
# ---------------------------------------------------------------------------


def _with_runtime(
    live: LiveInterfaceAssignment, ipv4: list[str] | None = None, ipv6: list[str] | None = None
) -> LiveInterfaceAssignment:
    raw: dict[str, Any] = {}
    if ipv4 is not None:
        raw["ipv4"] = [{"ipaddr": a} for a in ipv4]
    if ipv6 is not None:
        raw["ipv6"] = [{"ipaddr": a} for a in ipv6]
    return dataclasses.replace(live, raw=raw)


class _Clock:
    """A fake clock: ``sleep`` advances it, so no test waits."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps = 0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self.now += seconds


def _dhcp_to_static_diff(name: str = "opt1") -> Diff:
    live = _live(name, "em0", ipv4={"ipaddr": "dhcp"})
    want = _cfg(name, ipv4_type="static", ipv4_address="192.0.2.4", ipv4_subnet=24)
    return Diff(updates=[(live, want)])


def _run_apply(
    diff: Diff,
    rows_per_read: list[list[LiveInterfaceAssignment]],
    response: dict[str, Any] | None = None,
) -> tuple[ApplyDiffResult, _Clock, Any]:
    client = opnsense_client_mock()
    client.request.return_value = response or {"result": "saved"}
    service = InterfaceAssignmentService(client)
    reads = iter(rows_per_read)
    last: list[LiveInterfaceAssignment] = rows_per_read[-1] if rows_per_read else []

    def fake_list() -> list[LiveInterfaceAssignment]:
        return next(reads, last)

    service.list = fake_list  # type: ignore[method-assign]
    clock = _Clock()
    result = service.apply_diff(diff, sleep=clock.sleep, monotonic=clock.monotonic)
    return result, clock, client


class TestStaticVerification:
    def test_success_when_the_row_shows_the_address(self) -> None:
        row = _with_runtime(_live("opt1", "em0"), ipv4=["192.0.2.4/24"])
        result, clock, _ = _run_apply(_dhcp_to_static_diff(), [[row]])
        assert result.succeeded is True
        assert result.updated == 1
        assert clock.sleeps == 0

    def test_waits_until_the_address_appears(self) -> None:
        old = _with_runtime(_live("opt1", "em0"), ipv4=["192.0.2.128/24"])
        new = _with_runtime(_live("opt1", "em0"), ipv4=["192.0.2.4/24"])
        result, clock, _ = _run_apply(_dhcp_to_static_diff(), [[old], [old], [new]])
        assert result.succeeded is True
        assert clock.sleeps == 2

    def test_fails_naming_interface_address_and_held_addresses(self) -> None:
        row = _with_runtime(_live("opt1", "em0"), ipv4=["192.0.2.128/24"])
        result, clock, _ = _run_apply(_dhcp_to_static_diff(), [[row]])
        assert result.succeeded is False
        message = result.failure_message or ""
        assert "'opt1'" in message
        assert "192.0.2.4" in message
        assert "192.0.2.128" in message
        assert result.updated == 1
        assert clock.now >= 15.0

    def test_unknown_addresses_do_not_fail(self) -> None:
        row = _live("opt1", "em0")  # no runtime addresses reported
        result, _, _ = _run_apply(_dhcp_to_static_diff(), [[row]])
        assert result.succeeded is True

    def test_controller_warning_skips_the_check(self) -> None:
        row = _with_runtime(_live("opt1", "em0"), ipv4=["192.0.2.128/24"])
        result, clock, client = _run_apply(
            _dhcp_to_static_diff(),
            [[row]],
            response={"result": "saved", "warning": "may keep its old address"},
        )
        assert result.succeeded is True
        assert result.warnings == ["opt1: may keep its old address"]
        assert clock.sleeps == 0
        assert client.request.call_count == 1

    def test_ipv6_is_compared_in_compressed_form(self) -> None:
        live = _live("opt1", "em0", ipv6={"ipaddrv6": "dhcp6"})
        want = _cfg(
            "opt1", ipv6_type="static", ipv6_address="2001:0db8:0:0:0:0:0:4", ipv6_subnet=64
        )
        row = _with_runtime(_live("opt1", "em0"), ipv6=["2001:db8::4/64"])
        result, _, _ = _run_apply(Diff(updates=[(live, want)]), [[row]])
        assert result.succeeded is True

    def test_ipv6_missing_address_fails(self) -> None:
        live = _live("opt1", "em0", ipv6={"ipaddrv6": "dhcp6"})
        want = _cfg("opt1", ipv6_type="static", ipv6_address="2001:db8::4", ipv6_subnet=64)
        row = _with_runtime(_live("opt1", "em0"), ipv6=["2001:db8::99/64"])
        result, _, _ = _run_apply(Diff(updates=[(live, want)]), [[row]])
        assert result.succeeded is False
        assert "2001:db8::4" in (result.failure_message or "")

    def test_static_to_static_is_not_checked(self) -> None:
        diff = Diff(updates=[(_static_live("opt1"), _static_cfg("opt1", device="em9"))])
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = InterfaceAssignmentService(client)
        service.list = lambda: pytest.fail("list must not be read")  # type: ignore[method-assign]
        assert service.apply_diff(diff).succeeded is True

    def test_disabled_interface_is_not_checked(self) -> None:
        live = _live("opt1", "em0", ipv4={"ipaddr": "dhcp"})
        want = _cfg(
            "opt1", enabled=False, ipv4_type="static", ipv4_address="192.0.2.4", ipv4_subnet=24
        )
        result, clock, _ = _run_apply(Diff(updates=[(live, want)]), [[]])
        assert result.succeeded is True
        assert clock.sleeps == 0

    def test_read_error_while_polling_is_retried(self) -> None:
        client = opnsense_client_mock()
        client.request.return_value = {"result": "saved"}
        service = InterfaceAssignmentService(client)
        good = _with_runtime(_live("opt1", "em0"), ipv4=["192.0.2.4/24"])
        calls = {"n": 0}

        def flaky() -> list[LiveInterfaceAssignment]:
            calls["n"] += 1
            if calls["n"] == 1:
                raise APIError("boom")
            return [good]

        service.list = flaky  # type: ignore[method-assign]
        clock = _Clock()
        result = service.apply_diff(
            _dhcp_to_static_diff(), sleep=clock.sleep, monotonic=clock.monotonic
        )
        assert result.succeeded is True
        assert calls["n"] == 2
