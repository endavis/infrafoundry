"""Tests for the first-boot blueprint address input warning (#1928)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from infrafoundry.core.guest_address_inputs import (
    deployed_inputs,
    guest_address_input_changes,
    guest_address_input_warning,
    guest_address_metadata,
    report_guest_address_input_changes,
    with_deployed_inputs,
)
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.state import ResourceState, StateManager


def _vm(
    name: str = "vm-a",
    marked: dict[str, str | None] | None = None,
    variables: dict[str, Any] | None = None,
    package_path: str | None = "proxmox/pkg-a",
) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="vm",
        provider="proxmox",
        config={},
        package_variables=variables,
        guest_address_inputs={"mgmt_ip": None} if marked is None else marked,
        package_path=package_path,
        package_name="pkg-a",
    )


def _row(recorded: Any, name: str = "vm-a", key: str = "guest_addresses") -> Any:
    extra = recorded if not isinstance(recorded, dict) else {key: recorded}
    return SimpleNamespace(resource_type="vm", name=name, extra_data=extra)


@pytest.mark.unit
class TestMetadata:
    def test_none_without_marked_inputs(self) -> None:
        assert guest_address_metadata(_vm(marked={})) is None
        assert (
            guest_address_metadata(ResourceConfig(name="a", type="vm", provider="p", config={}))
            is None
        )

    def test_records_stripped_values_and_none_as_empty(self) -> None:
        resource = _vm(
            marked={"mgmt_ip": None, "other": "mikrotik", "gone": None},
            variables={"mgmt_ip": " 192.0.2.10 ", "other": 5},
        )
        assert guest_address_metadata(resource) == {
            "guest_addresses": {"mgmt_ip": "192.0.2.10", "other": "5", "gone": ""}
        }


@pytest.mark.unit
class TestChanges:
    def test_changed_value_is_reported(self) -> None:
        resource = _vm(variables={"mgmt_ip": "192.0.2.20"})
        changes = guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})])
        assert len(changes) == 1
        change = changes[0]
        assert (change.package, change.input_name) == ("proxmox/pkg-a", "mgmt_ip")
        assert (change.deployed, change.configured) == ("192.0.2.10", "192.0.2.20")
        assert change.in_place_provider is None

    def test_unchanged_value_is_silent(self) -> None:
        resource = _vm(variables={"mgmt_ip": "192.0.2.10 "})
        assert guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})]) == []

    def test_cleared_value_is_reported_as_empty(self) -> None:
        resource = _vm(variables={})
        changes = guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})])
        assert [c.configured for c in changes] == [""]
        assert "configured (empty) differs" in guest_address_input_warning("proxmox", changes)

    def test_empty_recorded_value_is_silent(self) -> None:
        resource = _vm(variables={"mgmt_ip": "192.0.2.20"})
        assert guest_address_input_changes([resource], [_row({"mgmt_ip": ""})]) == []

    @pytest.mark.parametrize(
        "rows",
        [
            [],
            [_row(None)],
            [_row("text")],
            [_row({}, key="other")],
            [_row({"another": "192.0.2.10"})],
            [_row({"mgmt_ip": "192.0.2.10"}, name="vm-b")],
            "not a list",
        ],
    )
    def test_nothing_recorded_is_silent(self, rows: Any) -> None:
        resource = _vm(variables={"mgmt_ip": "192.0.2.20"})
        assert guest_address_input_changes([resource], rows) == []

    def test_unmarked_resource_is_silent(self) -> None:
        resource = _vm(marked={}, variables={"mgmt_ip": "192.0.2.20"})
        assert guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})]) == []

    def test_in_place_provider_is_carried(self) -> None:
        resource = _vm(marked={"mgmt_ip": "mikrotik"}, variables={"mgmt_ip": "192.0.2.20"})
        changes = guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})])
        assert changes[0].in_place_provider == "mikrotik"

    def test_package_with_several_vms_is_reported_once(self) -> None:
        variables = {"mgmt_ip": "192.0.2.20"}
        resources = [_vm("vm-a", variables=variables), _vm("vm-b", variables=variables)]
        rows = [_row({"mgmt_ip": "192.0.2.10"}, "vm-a"), _row({"mgmt_ip": "192.0.2.10"}, "vm-b")]
        assert len(guest_address_input_changes(resources, rows)) == 1

    def test_package_key_falls_back_to_name(self) -> None:
        resource = _vm(variables={"mgmt_ip": "192.0.2.20"}, package_path=None)
        changes = guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})])
        assert changes[0].package == "pkg-a"


@pytest.mark.unit
class TestWarning:
    def test_redeploy_text(self) -> None:
        resource = _vm(variables={"mgmt_ip": "192.0.2.20"})
        changes = guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})])
        lines = guest_address_input_warning("proxmox", changes).splitlines()
        assert lines[0] == (
            "Warning: proxmox: these blueprint addresses are set only at first boot; "
            "this run does not change them:"
        )
        assert lines[1] == (
            "  package proxmox/pkg-a: mgmt_ip configured 192.0.2.20 differs from the "
            "deployed 192.0.2.10"
        )
        assert "redeploy the VM (destroy and recreate) to apply it" in lines[2]
        assert lines[-1].endswith("See docs/guides/renumbering.md.")
        assert "recorded when this apply succeeds" in lines[-1]

    def test_in_place_text(self) -> None:
        resource = _vm(marked={"mgmt_ip": "opnsense"}, variables={"mgmt_ip": "192.0.2.20"})
        changes = guest_address_input_changes([resource], [_row({"mgmt_ip": "192.0.2.10"})])
        message = guest_address_input_warning("proxmox", changes)
        assert "--connect-address opnsense[@<instance>]=<old address>" in message
        assert "redeploy the VM" not in message


@pytest.mark.unit
class TestReport:
    def test_prints_warning(self) -> None:
        console = Console(record=True, width=200)
        resource = _vm(variables={"mgmt_ip": "192.0.2.20"})
        report_guest_address_input_changes(
            console, "proxmox", [resource], [_row({"mgmt_ip": "192.0.2.10"})]
        )
        assert "set only at first boot" in console.export_text()

    def test_silent_for_unmarked_resources(self) -> None:
        console = MagicMock()
        resource = ResourceConfig(name="vm-a", type="vm", provider="proxmox", config={})
        report_guest_address_input_changes(console, "proxmox", [resource], MagicMock())
        console.print.assert_not_called()

    def test_silent_for_mock_rows(self) -> None:
        console = MagicMock()
        report_guest_address_input_changes(
            console, "proxmox", [_vm(variables={"mgmt_ip": "x"})], MagicMock()
        )
        console.print.assert_not_called()

    def test_markup_in_values_is_escaped(self) -> None:
        console = Console(record=True, width=200)
        resource = _vm(variables={"mgmt_ip": "[bold]x[/bold]"})
        report_guest_address_input_changes(
            console, "proxmox", [resource], [_row({"mgmt_ip": "192.0.2.10"})]
        )
        assert "[bold]x[/bold]" in console.export_text()


@pytest.mark.unit
def test_recorded_value_round_trips_through_the_state_database(tmp_path: Path) -> None:
    state = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    state.initialize()
    deployment_id = state.create_deployment("dev", "apply")
    resource = _vm(variables={"mgmt_ip": "192.0.2.10"})
    tracked = state.track_resource(
        deployment_id=deployment_id,
        environment="dev",
        provider="proxmox",
        resource_type="vm",
        name="vm-a",
        state=ResourceState.CREATING,
        config={},
        metadata=guest_address_metadata(resource),
    )
    state.update_resource_state(tracked.id, ResourceState.ACTIVE)

    rows = state.get_managed_resources("dev", "proxmox")
    assert rows[0].extra_data is not None
    assert rows[0].extra_data["guest_addresses"] == {"mgmt_ip": "192.0.2.10"}

    changed = _vm(variables={"mgmt_ip": "192.0.2.20"})
    assert len(guest_address_input_changes([changed], rows)) == 1
    assert guest_address_input_changes([resource], rows) == []


def _recorded_vm(name: str = "vm-a", package_path: str | None = "proxmox/pkg-a") -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="vm",
        provider="proxmox",
        config={},
        package_variables={"ip_address": " 192.0.2.5 ", "mgmt_ip": "192.0.2.10"},
        guest_address_inputs={"mgmt_ip": None},
        recorded_inputs=["ip_address"],
        package_path=package_path,
    )


@pytest.mark.unit
class TestRecordedInputs:
    def test_metadata_records_recorded_inputs_alone(self) -> None:
        resource = ResourceConfig(
            name="vm-a",
            type="vm",
            provider="p",
            config={},
            package_variables={"ip_address": " 192.0.2.5 "},
            recorded_inputs=["ip_address"],
        )
        assert guest_address_metadata(resource) == {"recorded_inputs": {"ip_address": "192.0.2.5"}}

    def test_metadata_records_both_kinds(self) -> None:
        assert guest_address_metadata(_recorded_vm()) == {
            "guest_addresses": {"mgmt_ip": "192.0.2.10"},
            "recorded_inputs": {"ip_address": "192.0.2.5"},
        }

    def test_metadata_none_without_either(self) -> None:
        resource = ResourceConfig(name="a", type="vm", provider="p", config={}, recorded_inputs=[])
        assert guest_address_metadata(resource) is None

    def test_deployed_inputs_merges_both_kinds_per_package(self) -> None:
        row = SimpleNamespace(
            resource_type="vm",
            name="vm-a",
            extra_data={
                "guest_addresses": {"mgmt_ip": "192.0.2.10", "gone": ""},
                "recorded_inputs": {"ip_address": "192.0.2.5"},
            },
        )
        assert deployed_inputs([_recorded_vm()], [row]) == {
            "proxmox/pkg-a": {"mgmt_ip": "192.0.2.10", "ip_address": "192.0.2.5"}
        }

    def test_deployed_inputs_ignores_unusable_rows(self) -> None:
        assert deployed_inputs([_recorded_vm()], "not a list") == {}
        bare = SimpleNamespace(resource_type="vm", name="vm-a", extra_data=None)
        assert deployed_inputs([_recorded_vm()], [bare]) == {}
        assert deployed_inputs([_recorded_vm()], []) == {}

    def test_with_deployed_inputs_reaches_every_resource_of_the_package(self) -> None:
        vm = _recorded_vm()
        other = ResourceConfig(
            name="rule",
            type="firewall_rule",
            provider="proxmox",
            config={},
            package_variables={"x": 1},
            package_path="proxmox/pkg-a",
        )
        elsewhere = ResourceConfig(
            name="rule2",
            type="firewall_rule",
            provider="proxmox",
            config={},
            package_variables={"x": 1},
            package_path="proxmox/pkg-b",
        )
        row = _row({"ip_address": "192.0.2.5"}, key="recorded_inputs")

        result = with_deployed_inputs([vm, other, elsewhere], [row])

        deployed = {"deployed_inputs": {"ip_address": "192.0.2.5"}}
        assert result[0].package_variables == {**(vm.package_variables or {}), **deployed}
        assert result[1].package_variables == {"x": 1, **deployed}
        assert result[2] is elsewhere
        assert "deployed_inputs" not in (vm.package_variables or {})
        assert "deployed_inputs" not in (other.package_variables or {})

    def test_with_deployed_inputs_without_records_returns_resources_unchanged(self) -> None:
        vm = _recorded_vm()
        assert with_deployed_inputs([vm], []) == [vm]
        assert with_deployed_inputs([vm], "x")[0] is vm

    def test_round_trips_through_the_state_database(self, tmp_path: Path) -> None:
        state = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
        state.initialize()
        deployment_id = state.create_deployment("dev", "apply")
        resource = _recorded_vm()
        tracked = state.track_resource(
            deployment_id=deployment_id,
            environment="dev",
            provider="proxmox",
            resource_type="vm",
            name="vm-a",
            state=ResourceState.CREATING,
            config={},
            metadata=guest_address_metadata(resource),
        )
        state.update_resource_state(tracked.id, ResourceState.ACTIVE)

        result = with_deployed_inputs([resource], state.get_managed_resources("dev", "proxmox"))

        assert (result[0].package_variables or {})["deployed_inputs"] == {
            "mgmt_ip": "192.0.2.10",
            "ip_address": "192.0.2.5",
        }
