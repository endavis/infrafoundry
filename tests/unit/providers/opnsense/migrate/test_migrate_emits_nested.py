"""End-to-end golden tests: ``Manager.migrate(...)`` emits nested-format YAML.

Per ADR-0016 (#793 Phase 4), every direct-OPNsense component manager's
``migrate()`` method must emit the new nested ``opnsense:`` schema rather
than the legacy flat resource-centric format. The CLI (``foundry config
migrate --provider opnsense --component <type>``) writes whatever each
manager returns verbatim, so the ``migrate()`` output must round-trip
through :class:`PackageLoader` cleanly to land at the documented dotted
``ResourceConfig.type``.

Each test below:

1. Mocks the live OPNsense API (each manager's ``Service.from_environment``
   factory) to return a small set of records.
2. Calls ``Manager.migrate(env_name, provider_name=...)``.
3. Asserts the YAML output has the nested ``opnsense:`` namespace at the
   expected dotted path (e.g. ``opnsense.firewall.aliases``).
4. Loads the YAML back through :func:`_parse_nested_provider_format` and
   verifies the resulting ``ResourceConfig`` list matches the mocked-live
   records by name and dotted type — this is the operator-facing contract:
   ``migrate`` output must be re-readable by the loader.

The 14 nominal direct-OPNsense resource types (per the ADR-0016 mapping
table) are covered across 12 manager classes — :class:`KeaDHCPManager`
emits all four Kea types in one document, so a single test exercises the
full Kea quartet with assertions per type.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yaml

from infrafoundry.core.config.package_loader import (
    DOTTED_RESOURCE_SHAPES,
    NESTED_PROVIDER_NAMESPACE,
    PackageLoader,
)
from infrafoundry.core.provider import ResourceConfig
from tests.helpers.mocks import opnsense_client_mock

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _round_trip(yaml_text: str, source_filename: str) -> list[ResourceConfig]:
    """Parse a nested YAML document the way the loader does at runtime.

    Equivalent to a single env-load step for the opnsense provider.
    Returns the list of ``ResourceConfig`` items the loader would emit
    if this were a real ``envs/<env>/<...>.yaml`` file.
    """
    data = yaml.safe_load(yaml_text)
    assert isinstance(data, dict), f"top-level YAML must be a mapping, got {type(data).__name__}"
    nested = data.get(NESTED_PROVIDER_NAMESPACE)
    assert isinstance(nested, dict), (
        f"top-level '{NESTED_PROVIDER_NAMESPACE}:' must be a mapping; got {type(nested).__name__}"
    )
    loader = PackageLoader(base_dir=Path("/tmp/unused"))
    return loader._parse_nested_provider_format(nested, NESTED_PROVIDER_NAMESPACE, source_filename)


def _assert_nested_path_present(yaml_text: str, dotted_type: str, *, expected_shape: str) -> Any:
    """Assert the YAML has the expected dotted path under ``opnsense:``.

    Returns the leaf value at the path so per-type tests can make
    further assertions on its shape and contents.
    """
    data = yaml.safe_load(yaml_text)
    assert NESTED_PROVIDER_NAMESPACE in data, (
        f"expected top-level '{NESTED_PROVIDER_NAMESPACE}:' in YAML; got "
        f"{sorted(data) if isinstance(data, dict) else type(data).__name__}"
    )
    cursor: Any = data[NESTED_PROVIDER_NAMESPACE]
    parts = dotted_type.split(".")
    for key in parts[:-1]:
        assert isinstance(cursor, dict) and key in cursor, (
            f"missing intermediate key '{key}' on path "
            f"'{NESTED_PROVIDER_NAMESPACE}.{dotted_type}': cursor={cursor!r}"
        )
        cursor = cursor[key]
    leaf_key = parts[-1]
    assert isinstance(cursor, dict) and leaf_key in cursor, (
        f"missing leaf key '{leaf_key}' under "
        f"'{NESTED_PROVIDER_NAMESPACE}.{dotted_type}': cursor={cursor!r}"
    )
    leaf = cursor[leaf_key]
    if expected_shape == "list":
        assert isinstance(leaf, list), (
            f"'{NESTED_PROVIDER_NAMESPACE}.{dotted_type}' must be a list "
            f"(got {type(leaf).__name__})"
        )
    elif expected_shape == "dict":
        assert isinstance(leaf, dict), (
            f"'{NESTED_PROVIDER_NAMESPACE}.{dotted_type}' must be a dict "
            f"(got {type(leaf).__name__})"
        )
    return leaf


def _assert_no_flat_resources_key(yaml_text: str) -> None:
    """Sanity check: no flat-format ``resources:`` top-level survivor."""
    data = yaml.safe_load(yaml_text)
    assert isinstance(data, dict)
    assert "resources" not in data, (
        "Nested-format output should not contain the flat 'resources:' key. "
        f"Got top-level keys: {sorted(data)}"
    )


# ---------------------------------------------------------------------------
# 1. interfaces.vlans -- VlanManager
# ---------------------------------------------------------------------------


class TestMigrateVlansEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.vlan.VlanService"

    def test_vlans_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.vlan import VlanManager

        # Build a mock that has a real ``export_to_yaml`` (which is what
        # we're testing) — patch only ``from_environment``.
        from infrafoundry.providers.opnsense.services.vlan import VlanService

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {"uuid": "u1", "if": "igb0", "tag": "10", "descr": "vlan10", "pcp": "0"},
                {"uuid": "u2", "if": "igb1", "tag": "20", "descr": "vlan20", "pcp": "0"},
            ]
        }
        real_service = VlanService(client)

        manager = VlanManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = real_service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "interfaces.vlans", expected_shape="list")
        assert len(leaf) == 2
        assert leaf[0]["name"] == "vlan-igb0-10"
        assert leaf[0]["config"]["device"] == "igb0"
        assert leaf[0]["config"]["tag"] == 10
        assert leaf[1]["name"] == "vlan-igb1-20"
        _assert_no_flat_resources_key(yaml_text)

        # Round-trip through the loader.
        parsed = _round_trip(yaml_text, "vlans.yaml")
        assert [(r.name, r.type) for r in parsed] == [
            ("vlan-igb0-10", "interfaces.vlans"),
            ("vlan-igb1-20", "interfaces.vlans"),
        ]


# ---------------------------------------------------------------------------
# 2. interfaces.assignments -- InterfaceAssignmentManager
# ---------------------------------------------------------------------------


class TestMigrateInterfaceAssignmentsEmitsNested:
    SERVICE_PATH = (
        "infrafoundry.providers.opnsense.components.interface_assignment.InterfaceAssignmentService"
    )

    def test_interface_assignments_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.interface_assignment import (
            InterfaceAssignmentManager,
        )
        from infrafoundry.providers.opnsense.services.interface_assignment import (
            InterfaceAssignmentService,
        )

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {
                    "identifier": "lan",
                    "device": "igb1",
                    "description": "LAN",
                    "ipv4": [{"ipaddr": "198.51.100.1", "subnet": "24"}],
                    "ipv6": [],
                    "is_physical": True,
                },
                {
                    "identifier": "wan",
                    "device": "igb0",
                    "description": "WAN",
                    "ipv4": [{"ipaddr": "dhcp"}],
                    "ipv6": [],
                    "is_physical": True,
                },
            ]
        }
        real_service = InterfaceAssignmentService(client)

        manager = InterfaceAssignmentManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = real_service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(
            yaml_text, "interfaces.assignments", expected_shape="list"
        )
        names = sorted(entry["name"] for entry in leaf)
        assert names == ["lan", "wan"]
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "interface_assignments.yaml")
        assert {(r.name, r.type) for r in parsed} == {
            ("lan", "interfaces.assignments"),
            ("wan", "interfaces.assignments"),
        }

    def test_config_node_exports_typed_static_block(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.interface_assignment import (
            InterfaceAssignmentManager,
        )
        from infrafoundry.providers.opnsense.services.interface_assignment import (
            InterfaceAssignmentService,
        )

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {
                    "identifier": "lan",
                    "device": "igb1",
                    "description": "LAN",
                    "ipv4": [{"ipaddr": "198.51.100.1/24"}],
                    "ipv6": [],
                    "config": {"ipaddr": "198.51.100.1", "subnet": "24"},
                    "is_physical": True,
                },
            ]
        }
        manager = InterfaceAssignmentManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = InterfaceAssignmentService(client)
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(
            yaml_text, "interfaces.assignments", expected_shape="list"
        )
        assert leaf[0]["config"]["ipv4"] == {
            "type": "static",
            "address": "198.51.100.1",
            "subnet": 24,
        }
        parsed = _round_trip(yaml_text, "interface_assignments.yaml")
        assert [r.name for r in parsed] == ["lan"]


# ---------------------------------------------------------------------------
# 3. firewall.aliases -- AliasManager
# ---------------------------------------------------------------------------


class TestMigrateAliasesEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.alias.AliasService"

    def test_aliases_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.alias import AliasManager
        from infrafoundry.providers.opnsense.services.alias import AliasService

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {
                    "uuid": "u1",
                    "name": "web_servers",
                    "type": {"host": {"value": "Host(s)", "selected": 1}},
                    "description": "Web tier",
                    "content": "198.51.100.1\n198.51.100.2",
                    "enabled": "1",
                },
                {
                    "uuid": "u2",
                    "name": "trusted_nets",
                    "type": {"network": {"value": "Network(s)", "selected": 1}},
                    "description": "Trusted",
                    "content": "198.51.100.0/24",
                    "enabled": "1",
                },
            ]
        }
        real_service = AliasService(client)

        manager = AliasManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = real_service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "firewall.aliases", expected_shape="list")
        assert len(leaf) == 2
        names = [entry["name"] for entry in leaf]
        assert "web_servers" in names
        assert "trusted_nets" in names
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "aliases.yaml")
        assert {(r.name, r.type) for r in parsed} == {
            ("web_servers", "firewall.aliases"),
            ("trusted_nets", "firewall.aliases"),
        }


# ---------------------------------------------------------------------------
# 4. firewall.nat -- NATRuleManager
# ---------------------------------------------------------------------------


class TestMigrateNATRulesEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.nat_rule.NATRuleService"

    def test_nat_rules_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.nat_rule import NATRuleManager

        # NATRuleService.search_all_tolerant() returns ``list[LiveNATRule]``.
        # We mock that directly to keep the test focused on the migrate
        # path's nested wrapping (rather than re-validating the search
        # parser, which has its own dedicated tests).
        from infrafoundry.providers.opnsense.services.nat_rule import (
            LiveNATRule,
            NATRuleService,
        )

        live_rules = [
            LiveNATRule(
                uuid="u1",
                kind="outbound",
                description="WAN nat [infrafoundry:wan-nat]",
                managed_name="wan-nat",
                raw={
                    "uuid": "u1",
                    "description": "WAN nat [infrafoundry:wan-nat]",
                    "interface": "wan",
                    "enabled": "1",
                },
            ),
            LiveNATRule(
                uuid="u2",
                kind="port_forward",
                description="ssh fwd [infrafoundry:ssh-fwd]",
                managed_name="ssh-fwd",
                raw={
                    "uuid": "u2",
                    "description": "ssh fwd [infrafoundry:ssh-fwd]",
                    "interface": "wan",
                    "enabled": "1",
                },
            ),
        ]
        service = NATRuleService(MagicMock())
        with patch.object(service, "search_all_tolerant", return_value=live_rules):
            manager = NATRuleManager(tmp_path)
            with patch(self.SERVICE_PATH) as svc_cls:
                svc_cls.from_environment.return_value = service
                yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "firewall.nat", expected_shape="list")
        names = sorted(entry["name"] for entry in leaf)
        assert names == ["ssh-fwd", "wan-nat"]
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "nat_rules.yaml")
        assert {(r.name, r.type) for r in parsed} == {
            ("wan-nat", "firewall.nat"),
            ("ssh-fwd", "firewall.nat"),
        }


# ---------------------------------------------------------------------------
# 5. firewall.rules -- FirewallRuleManager
# ---------------------------------------------------------------------------


class TestMigrateFirewallRulesEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.firewall_rule.FirewallRuleService"

    def test_firewall_rules_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.firewall_rule import (
            FirewallRuleManager,
        )
        from infrafoundry.providers.opnsense.services.firewall_rule import (
            FirewallRuleService,
        )

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {
                    "uuid": "u1",
                    "description": "lan-allow [infrafoundry:lan-allow]",
                    "interface": "lan",
                    "action": "pass",
                    "enabled": "1",
                },
            ]
        }
        service = FirewallRuleService(client)
        # Prime the marker so unmanaged rules with no infrafoundry tag
        # are filtered correctly.
        service._category_uuid = "marker-uuid"

        manager = FirewallRuleManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "firewall.rules", expected_shape="list")
        names = [entry["name"] for entry in leaf]
        assert "lan-allow" in names
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "firewall_rules.yaml")
        assert {(r.name, r.type) for r in parsed} == {("lan-allow", "firewall.rules")}


class TestMigrateFirewallCategoriesEmitsNested:
    SERVICE_PATH = (
        "infrafoundry.providers.opnsense.components.firewall_categories.FirewallCategoryService"
    )

    def test_firewall_categories_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.firewall_categories import (
            FirewallCategoryManager,
        )
        from infrafoundry.providers.opnsense.services.firewall_categories import (
            FirewallCategoryService,
        )

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {"uuid": "u0", "name": "infrafoundry", "auto": "0", "color": ""},
                {"uuid": "u1", "name": "Lab Servers", "auto": "1", "color": "336699"},
            ]
        }
        manager = FirewallCategoryManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = FirewallCategoryService(client)
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "firewall.categories", expected_shape="list")
        assert [entry["name"] for entry in leaf] == ["lab-servers"]
        assert leaf[0]["config"] == {"name": "Lab Servers", "auto": True, "color": "336699"}
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "firewall_categories.yaml")
        assert {(r.name, r.type) for r in parsed} == {("lab-servers", "firewall.categories")}


class TestMigrateTailscaleEmitsNested:
    """Migrate emits each Tailscale type at its nested path (#787)."""

    PATH = "infrafoundry.providers.opnsense.components.{module}.{service}"

    def _migrate(
        self, tmp_path: Path, module: str, manager: type, service: type, response: Any
    ) -> str:
        client = opnsense_client_mock()
        client.request.return_value = response
        with patch(self.PATH.format(module=module, service=service.__name__)) as svc_cls:
            svc_cls.from_environment.return_value = service(client)
            return str(manager(tmp_path).migrate("test-env"))

    def test_settings_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.tailscale_settings import (
            TailscaleSettingsManager,
        )
        from infrafoundry.providers.opnsense.services.tailscale_settings import (
            TailscaleSettingsService,
        )

        yaml_text = self._migrate(
            tmp_path,
            "tailscale_settings",
            TailscaleSettingsManager,
            TailscaleSettingsService,
            {"settings": {"enabled": "0", "disableSNAT": "1", "subnets": {"subnet4": []}}},
        )
        leaf = _assert_nested_path_present(yaml_text, "tailscale.settings", expected_shape="dict")
        assert leaf == {"enabled": False, "enable_snat": False}
        _assert_no_flat_resources_key(yaml_text)
        parsed = _round_trip(yaml_text, "tailscale_settings.yaml")
        assert {(r.name, r.type) for r in parsed} == {("tailscale.settings", "tailscale.settings")}

    def test_auth_emit_nested_placeholder_only(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.tailscale_auth import TailscaleAuthManager
        from infrafoundry.providers.opnsense.services.tailscale_auth import TailscaleAuthService

        sentinel = "tskey-auth-SENTINEL-0001"
        yaml_text = self._migrate(
            tmp_path,
            "tailscale_auth",
            TailscaleAuthManager,
            TailscaleAuthService,
            {"authentication": {"loginServer": "https://c.example.com", "preAuthKey": sentinel}},
        )
        assert sentinel not in yaml_text
        leaf = _assert_nested_path_present(yaml_text, "tailscale.auth", expected_shape="dict")
        assert leaf["pre_auth_key"].startswith("secret://")
        parsed = _round_trip(yaml_text, "tailscale_auth.yaml")
        assert {(r.name, r.type) for r in parsed} == {("tailscale.auth", "tailscale.auth")}

    def test_subnets_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.tailscale_subnets import (
            TailscaleSubnetManager,
        )
        from infrafoundry.providers.opnsense.services.tailscale_subnets import (
            TailscaleSubnetService,
        )

        yaml_text = self._migrate(
            tmp_path,
            "tailscale_subnets",
            TailscaleSubnetManager,
            TailscaleSubnetService,
            {"rows": [{"uuid": "u1", "subnet": "192.0.2.0/24", "description": "Lab Net"}]},
        )
        leaf = _assert_nested_path_present(yaml_text, "tailscale.subnets", expected_shape="list")
        assert [e["name"] for e in leaf] == ["lab-net"]
        assert leaf[0]["config"] == {"subnet": "192.0.2.0/24", "description": "Lab Net"}
        parsed = _round_trip(yaml_text, "tailscale_subnets.yaml")
        assert {(r.name, r.type) for r in parsed} == {("lab-net", "tailscale.subnets")}


class TestMigrateMonitEmitsNested:
    """Migrate emits each monit type at its nested path and round-trips (#791)."""

    @staticmethod
    def _box() -> Any:
        from tests.helpers.opnsense_monit import FakeMonitBox

        box = FakeMonitBox()
        test_uuid = box.seed(
            "test",
            {"name": "LoadAvg1", "type": "SystemResource", "condition": "c", "action": "alert"},
        )
        box.seed("service", {"name": "$HOST", "type": "system", "tests": test_uuid})
        box.seed("alert", {"recipient": "ops@example.com", "enabled": "0"})
        return box

    def _migrate(self, tmp_path: Path, manager_name: str, service_name: str) -> str:
        from infrafoundry.providers.opnsense.components import monit as comp
        from infrafoundry.providers.opnsense.services import monit as svc

        manager = getattr(comp, manager_name)
        service = getattr(svc, service_name)
        client = opnsense_client_mock()
        client.request.side_effect = self._box().request
        with patch.object(service, "from_environment", return_value=service(client)):
            return str(manager(tmp_path).migrate("test-env"))

    def test_settings_emit_nested_dict(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.monit_settings import (
            MonitSettingsManager,
        )
        from infrafoundry.providers.opnsense.services.monit_settings import MonitSettingsService

        client = opnsense_client_mock()
        client.request.side_effect = self._box().request
        with patch.object(
            MonitSettingsService, "from_environment", return_value=MonitSettingsService(client)
        ):
            yaml_text = MonitSettingsManager(tmp_path).migrate("test-env")
        leaf = _assert_nested_path_present(yaml_text, "monit.settings", expected_shape="dict")
        assert leaf["enabled"] is False and leaf["httpd_password"] == ""
        _assert_no_flat_resources_key(yaml_text)
        parsed = _round_trip(yaml_text, "monit_settings.yaml")
        assert {(r.name, r.type) for r in parsed} == {("monit.settings", "monit.settings")}

    @pytest.mark.parametrize(
        ("manager", "service", "dotted", "name"),
        [
            ("MonitAlertsManager", "MonitAlertsService", "monit.alerts", "ops-example-com"),
            ("MonitTestsManager", "MonitTestsService", "monit.tests", "load-avg-1"),
            ("MonitServicesManager", "MonitServicesService", "monit.services", "host"),
        ],
    )
    def test_lists_emit_nested_list_and_round_trip(
        self, tmp_path: Path, manager: str, service: str, dotted: str, name: str
    ) -> None:
        yaml_text = self._migrate(tmp_path, manager, service)
        leaf = _assert_nested_path_present(yaml_text, dotted, expected_shape="list")
        assert [entry["name"] for entry in leaf] == [name]
        _assert_no_flat_resources_key(yaml_text)
        parsed = _round_trip(yaml_text, f"{dotted}.yaml")
        assert {(r.name, r.type) for r in parsed} == {(name, dotted)}

    def test_service_rows_reference_tests_by_handle(self, tmp_path: Path) -> None:
        yaml_text = self._migrate(tmp_path, "MonitServicesManager", "MonitServicesService")
        leaf = _assert_nested_path_present(yaml_text, "monit.services", expected_shape="list")
        assert leaf[0]["config"]["service_name"] == "$HOST"
        assert leaf[0]["config"]["tests"] == ["load-avg-1"]


# ---------------------------------------------------------------------------
# 6. routing.gateways -- GatewayManager
# ---------------------------------------------------------------------------


class TestMigrateGatewaysEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.gateway.GatewayService"

    def test_gateways_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.gateway import GatewayManager
        from infrafoundry.providers.opnsense.services.gateway import GatewayService

        # The service issues a search + per-gateway get; mock both.
        client = opnsense_client_mock()
        # ``search`` response is a {"rows": [...]} dict.
        # ``get`` response is a {"gateway_item": {...}} envelope.
        client.request.side_effect = [
            {
                "rows": [
                    {
                        "uuid": "u1",
                        "name": "WAN_GW",
                        "interface": "wan",
                        "ipprotocol": "inet",
                        "gateway": "198.51.100.1",
                        "priority": "200",
                        "is_dynamic": "0",
                        "is_disabled": "0",
                        "default_gw": "1",
                    },
                ]
            },
            # getGateway/u1
            {
                "gateway_item": {
                    "name": "WAN_GW",
                    "interface": {"wan": {"value": "WAN", "selected": 1}},
                    "ipprotocol": {"inet": {"value": "IPv4", "selected": 1}},
                    "gateway": "198.51.100.1",
                    "priority": "200",
                    "disabled": "0",
                    "monitor_disable": "0",
                    "fargw": "0",
                    "force_down": "0",
                    "nonlocalgateway": "0",
                    "monitor": "",
                    "monitor_noroute": "0",
                    "weight": "1",
                    "data_payload": "1",
                    "descr": "",
                }
            },
        ]
        service = GatewayService(client)

        manager = GatewayManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "routing.gateways", expected_shape="list")
        assert leaf
        assert leaf[0]["name"] == "WAN_GW"
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "gateways.yaml")
        assert [(r.name, r.type) for r in parsed] == [("WAN_GW", "routing.gateways")]


# ---------------------------------------------------------------------------
# 7. routing.static -- StaticRouteManager
# ---------------------------------------------------------------------------


class TestMigrateStaticRoutesEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.static_route.StaticRouteService"

    def test_static_routes_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.static_route import (
            StaticRouteManager,
        )
        from infrafoundry.providers.opnsense.services.static_route import StaticRouteService

        client = opnsense_client_mock()
        client.request.side_effect = [
            # searchroute
            {
                "rows": [
                    {
                        "uuid": "u1",
                        "network": "203.0.113.0/24",
                        "gateway": "WAN_GW",
                        "descr": "internal",
                        "disabled": "0",
                    },
                ]
            },
            # getroute/u1
            {
                "route": {
                    "network": "203.0.113.0/24",
                    "gateway": {
                        "WAN_GW": {"value": "WAN_GW - 198.51.100.1", "selected": 1},
                    },
                    "descr": "internal",
                    "disabled": "0",
                }
            },
        ]
        service = StaticRouteService(client)

        manager = StaticRouteManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "routing.static", expected_shape="list")
        assert leaf
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "static_routes.yaml")
        assert len(parsed) == 1
        assert parsed[0].type == "routing.static"


# ---------------------------------------------------------------------------
# 8. interfaces.virtual_ips -- VirtualIPManager
# ---------------------------------------------------------------------------


class TestMigrateVirtualIPsEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.virtual_ip.VirtualIPService"

    def test_virtual_ips_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.virtual_ip import VirtualIPManager
        from infrafoundry.providers.opnsense.services.virtual_ip import VirtualIPService

        client = opnsense_client_mock()
        client.request.side_effect = [
            # searchItem
            {
                "rows": [
                    {
                        "uuid": "u1",
                        "interface": "lan",
                        "mode": "ipalias",
                        "address": "198.51.100.10",
                        "vhid": "",
                        "subnet_bits": "24",
                        "subnet": "198.51.100.10/24",
                        "descr": "alias",
                    },
                ]
            },
            # getItem/u1
            {
                "vip": {
                    "interface": {"lan": {"value": "LAN", "selected": 1}},
                    "mode": {"ipalias": {"value": "IP Alias", "selected": 1}},
                    "address": "198.51.100.10",
                    "subnet_bits": "24",
                    "vhid": "",
                    "advbase": "1",
                    "advskew": "0",
                    "descr": "alias",
                    "password": "",
                    "nobind": "0",
                    "peer": "",
                    "peer6": "",
                }
            },
        ]
        service = VirtualIPService(client)

        manager = VirtualIPManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(
            yaml_text, "interfaces.virtual_ips", expected_shape="list"
        )
        assert leaf
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "virtual_ips.yaml")
        assert len(parsed) == 1
        assert parsed[0].type == "interfaces.virtual_ips"


# ---------------------------------------------------------------------------
# 9. unbound.host_overrides -- UnboundHostOverrideManager
# ---------------------------------------------------------------------------


class TestMigrateUnboundHostOverridesEmitsNested:
    SERVICE_PATH = (
        "infrafoundry.providers.opnsense.components.unbound_host_override"
        ".UnboundHostOverrideService"
    )

    def test_unbound_host_overrides_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.unbound_host_override import (
            UnboundHostOverrideManager,
        )
        from infrafoundry.providers.opnsense.services.unbound_host_override import (
            UnboundHostOverrideService,
        )

        client = opnsense_client_mock()
        client.request.return_value = {
            "rows": [
                {
                    "uuid": "u1",
                    "hostname": "web",
                    "domain": "example.com",
                    "rr": "A",
                    "server": "198.51.100.1",
                    "description": "",
                    "enabled": "1",
                },
                {
                    "uuid": "u2",
                    "hostname": "mail",
                    "domain": "example.com",
                    "rr": "A",
                    "server": "198.51.100.2",
                    "description": "",
                    "enabled": "1",
                },
            ]
        }
        service = UnboundHostOverrideService(client)

        manager = UnboundHostOverrideManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(
            yaml_text, "unbound.host_overrides", expected_shape="list"
        )
        names = sorted(entry["name"] for entry in leaf)
        assert names == ["mail-example-com", "web-example-com"]
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "unbound_host_overrides.yaml")
        assert {(r.name, r.type) for r in parsed} == {
            ("web-example-com", "unbound.host_overrides"),
            ("mail-example-com", "unbound.host_overrides"),
        }


# ---------------------------------------------------------------------------
# 10. unbound.host_aliases -- UnboundHostAliasManager
# ---------------------------------------------------------------------------


class TestMigrateUnboundHostAliasesEmitsNested:
    SERVICE_PATH = (
        "infrafoundry.providers.opnsense.components.unbound_host_alias.UnboundHostAliasService"
    )

    def test_unbound_host_aliases_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.unbound_host_alias import (
            UnboundHostAliasManager,
        )
        from infrafoundry.providers.opnsense.services.unbound_host_alias import (
            UnboundHostAliasService,
        )

        client = opnsense_client_mock()
        # Sequence: searchHostAlias, then per-uuid getHostAlias, then
        # searchHostOverride for the parent label map.
        client.request.side_effect = [
            # searchHostAlias
            {
                "rows": [
                    {
                        "uuid": "a1",
                        "host": {"u_parent": {"value": "web", "selected": 1}},
                        "hostname": "www",
                        "domain": "example.com",
                        "description": "",
                    },
                ]
            },
            # searchHostOverride
            {
                "rows": [
                    {
                        "uuid": "u_parent",
                        "hostname": "web",
                        "domain": "example.com",
                    },
                ]
            },
            # getHostAlias/a1
            {
                "alias": {
                    "host": {"u_parent": {"value": "web", "selected": 1}},
                    "hostname": "www",
                    "domain": "example.com",
                    "description": "",
                    "enabled": "1",
                }
            },
        ]
        service = UnboundHostAliasService(client)

        manager = UnboundHostAliasManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "unbound.host_aliases", expected_shape="list")
        assert leaf
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "unbound_host_aliases.yaml")
        assert len(parsed) == 1
        assert parsed[0].type == "unbound.host_aliases"


# ---------------------------------------------------------------------------
# 11. unbound.forwards -- UnboundForwardManager
# ---------------------------------------------------------------------------


class TestMigrateUnboundForwardsEmitsNested:
    SERVICE_PATH = (
        "infrafoundry.providers.opnsense.components.unbound_forward.UnboundForwardService"
    )

    def test_unbound_forwards_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.unbound_forward import (
            UnboundForwardManager,
        )
        from infrafoundry.providers.opnsense.services.unbound_forward import (
            UnboundForwardService,
        )

        client = opnsense_client_mock()
        client.request.side_effect = [
            # searchForward
            {
                "rows": [
                    {
                        "uuid": "u1",
                        "type": "forward",
                        "domain": "example.com",
                        "server": "1.1.1.1",
                        "port": "53",
                        "verify": "",
                        "description": "",
                        "enabled": "1",
                    },
                ]
            },
            # getForward/u1
            {
                "dot": {
                    "type": {"forward": {"value": "Forward", "selected": 1}},
                    "domain": "example.com",
                    "server": "1.1.1.1",
                    "port": "53",
                    "verify": "",
                    "description": "",
                    "enabled": "1",
                }
            },
        ]
        service = UnboundForwardService(client)

        manager = UnboundForwardManager(tmp_path)
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "unbound.forwards", expected_shape="list")
        assert leaf
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "unbound_forwards.yaml")
        assert len(parsed) == 1
        assert parsed[0].type == "unbound.forwards"


# ---------------------------------------------------------------------------
# 12-15. KeaDHCPManager emits all four kea types in one call:
#   kea.dhcp4.subnets, kea.dhcp4.reservations,
#   kea.dhcp6.subnets, kea.dhcp6.reservations.
# ---------------------------------------------------------------------------


class TestMigrateKeaDHCPEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.kea_dhcp.KeaDHCPService"

    @pytest.fixture
    def manager_with_service(self, tmp_path: Path) -> tuple[Any, Any]:
        from infrafoundry.providers.opnsense.components.kea_dhcp import KeaDHCPManager
        from infrafoundry.providers.opnsense.services.kea_dhcp import KeaDHCPService

        # Build a *real* KeaDHCPService so ``export_to_yaml`` runs the
        # nested-emit code path. Replace only the four search methods.
        # Using ``MagicMock()`` for the whole service auto-mocks
        # ``export_to_yaml`` to return a MagicMock, which downstream
        # ``yaml.safe_load`` then reads from indefinitely (allocates
        # tens of GB and hangs).
        service = KeaDHCPService(MagicMock())
        service.search_dhcpv4_subnets = MagicMock(  # type: ignore[method-assign]
            return_value=[
                {
                    "description": "lan",
                    "subnet": "198.51.100.0/24",
                    "pools": "198.51.100.10-198.51.100.99",
                },
            ]
        )
        service.search_dhcpv4_reservations = MagicMock(  # type: ignore[method-assign]
            return_value=[
                {
                    "subnet": "198.51.100.0/24",
                    "hw_address": "aa:bb:cc:dd:ee:ff",
                    "ip_address": "198.51.100.50",
                    "hostname": "fileserver",
                    "description": "FS",
                },
            ]
        )
        service.search_dhcpv6_subnets = MagicMock(  # type: ignore[method-assign]
            return_value=[
                {"description": "lan", "subnet": "2001:db8::/64"},
            ]
        )
        service.search_dhcpv6_reservations = MagicMock(  # type: ignore[method-assign]
            return_value=[
                {
                    "subnet": "2001:db8::/64",
                    "duid": "00:01:00:01:aa:bb",
                    "ip_address": "2001:db8::50",
                    "hostname": "fileserver",
                    "description": "FS6",
                },
            ]
        )

        manager = KeaDHCPManager(tmp_path)
        return manager, service

    def test_kea_emits_all_four_types_under_nested_namespace(
        self, manager_with_service: tuple[Any, MagicMock]
    ) -> None:
        manager, service = manager_with_service
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        # All four leaves must be present even if some are empty.
        for dotted in (
            "kea.dhcp4.subnets",
            "kea.dhcp4.reservations",
            "kea.dhcp6.subnets",
            "kea.dhcp6.reservations",
        ):
            leaf = _assert_nested_path_present(yaml_text, dotted, expected_shape="list")
            assert isinstance(leaf, list)
        _assert_no_flat_resources_key(yaml_text)

    def test_kea_dhcp4_subnets_round_trip(
        self, manager_with_service: tuple[Any, MagicMock]
    ) -> None:
        manager, service = manager_with_service
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        parsed = _round_trip(yaml_text, "kea_dhcp.yaml")
        v4_subnets = [r for r in parsed if r.type == "kea.dhcp4.subnets"]
        assert len(v4_subnets) == 1
        assert v4_subnets[0].name == "lan"
        assert v4_subnets[0].config["subnet"] == "198.51.100.0/24"

    def test_kea_dhcp4_reservations_round_trip(
        self, manager_with_service: tuple[Any, MagicMock]
    ) -> None:
        manager, service = manager_with_service
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        parsed = _round_trip(yaml_text, "kea_dhcp.yaml")
        v4_res = [r for r in parsed if r.type == "kea.dhcp4.reservations"]
        assert len(v4_res) == 1
        assert v4_res[0].name == "fileserver"

    def test_kea_dhcp6_subnets_round_trip(
        self, manager_with_service: tuple[Any, MagicMock]
    ) -> None:
        manager, service = manager_with_service
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        parsed = _round_trip(yaml_text, "kea_dhcp.yaml")
        v6_subnets = [r for r in parsed if r.type == "kea.dhcp6.subnets"]
        assert len(v6_subnets) == 1
        assert v6_subnets[0].name == "lan_v6"

    def test_kea_dhcp6_reservations_round_trip(
        self, manager_with_service: tuple[Any, MagicMock]
    ) -> None:
        manager, service = manager_with_service
        with patch(self.SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            yaml_text = manager.migrate("test-env")

        parsed = _round_trip(yaml_text, "kea_dhcp.yaml")
        v6_res = [r for r in parsed if r.type == "kea.dhcp6.reservations"]
        assert len(v6_res) == 1
        assert v6_res[0].name == "fileserver_v6"


# ---------------------------------------------------------------------------
# Cross-cutting: all 14 dotted paths declared by the loader's shape table
# match what the `migrate` paths currently emit. If a manager forgot to
# wire its new dotted type into either ``DOTTED_RESOURCE_SHAPES`` or its
# own ``export_to_yaml``, the round-trip tests above would fail per-type;
# this guard catches a stale registration in one place.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 16. cron.jobs -- CronJobsManager (#789)
# ---------------------------------------------------------------------------


class TestMigrateCronJobsEmitsNested:
    SERVICE_PATH = "infrafoundry.providers.opnsense.components.cron_jobs.CronJobsService"

    def test_cron_jobs_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.cron_jobs import CronJobsManager
        from infrafoundry.providers.opnsense.services.cron_jobs import (
            CronJobsService,
            LiveCronJob,
        )

        live_job = LiveCronJob(
            uuid="uuid-1",
            managed_name="acme-renew",
            description="[infrafoundry:acme-renew]",
            origin="AcmeClient",
            raw={
                "uuid": "uuid-1",
                "description": "[infrafoundry:acme-renew]",
                "enabled": "1",
                "minutes": "0",
                "hours": "2",
                "days": "*",
                "months": "*",
                "weekdays": "*",
                "who": "root",
                "command": "acmeclient cron-auto-renew",
                "parameters": "",
                "origin": "AcmeClient",
            },
        )
        # Use a real service so export_to_yaml exercises the real emit path.
        service = CronJobsService(MagicMock())
        with patch.object(service, "search", return_value=[live_job]):
            manager = CronJobsManager(tmp_path)
            with patch(self.SERVICE_PATH) as svc_cls:
                svc_cls.from_environment.return_value = service
                yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "cron.jobs", expected_shape="list")
        assert len(leaf) == 1
        assert leaf[0]["name"] == "acme-renew"
        _assert_no_flat_resources_key(yaml_text)

        parsed = _round_trip(yaml_text, "cron_jobs.yaml")
        assert [(r.name, r.type) for r in parsed] == [("acme-renew", "cron.jobs")]

    def test_cron_jobs_unmanaged_excluded(self, tmp_path: Path) -> None:
        """Unmanaged live jobs (no identity suffix) are NOT exported."""
        from infrafoundry.providers.opnsense.components.cron_jobs import CronJobsManager
        from infrafoundry.providers.opnsense.services.cron_jobs import (
            CronJobsService,
            LiveCronJob,
        )

        unmanaged = LiveCronJob(
            uuid="uuid-unmanaged",
            managed_name=None,
            description="unmanaged box cron",
            origin="OPNsense",
            raw={
                "uuid": "uuid-unmanaged",
                "description": "unmanaged box cron",
                "enabled": "1",
                "minutes": "5",
                "hours": "*",
                "days": "*",
                "months": "*",
                "weekdays": "*",
                "who": "root",
                "command": "/usr/local/sbin/whatever",
                "parameters": "",
                "origin": "OPNsense",
            },
        )
        service = CronJobsService(MagicMock())
        with patch.object(service, "search", return_value=[unmanaged]):
            manager = CronJobsManager(tmp_path)
            with patch(self.SERVICE_PATH) as svc_cls:
                svc_cls.from_environment.return_value = service
                yaml_text = manager.migrate("test-env")

        leaf = _assert_nested_path_present(yaml_text, "cron.jobs", expected_shape="list")
        assert leaf == []


class TestDottedTypeRegistrySanity:
    """The 15 list-shape resource types (phase-1 + cron.jobs) are all accounted for."""

    EXPECTED_LIST_TYPES: tuple[str, ...] = (
        "interfaces.vlans",
        "interfaces.assignments",
        "firewall.aliases",
        "firewall.nat",
        "firewall.rules",
        "routing.gateways",
        "routing.static",
        "interfaces.virtual_ips",
        "unbound.host_overrides",
        "unbound.host_aliases",
        "unbound.forwards",
        "kea.dhcp4.subnets",
        "kea.dhcp4.reservations",
        "kea.dhcp6.subnets",
        "kea.dhcp6.reservations",
        "cron.jobs",
        "trust.cas",
        "trust.certs",
        "openvpn.instances",
        "openvpn.static_keys",
        "firewall.categories",
        "acmeclient.accounts",
        "acmeclient.validations",
        "acmeclient.actions",
        "acmeclient.certs",
        "tailscale.subnets",
        "kea.dhcp4.ha_peers",
        "kea.dhcp6.ha_peers",
    )

    def test_each_phase_1_dotted_type_registered_as_list(self) -> None:
        for dotted in self.EXPECTED_LIST_TYPES:
            assert dotted in DOTTED_RESOURCE_SHAPES, (
                f"{dotted!r} is not in DOTTED_RESOURCE_SHAPES — the loader "
                "won't accept its nested-format YAML."
            )
            assert DOTTED_RESOURCE_SHAPES[dotted] == "list", (
                f"{dotted!r} declared as {DOTTED_RESOURCE_SHAPES[dotted]!r}, expected 'list'."
            )


class TestMigrateKeaHAEmitsNested:
    """Migrate emits the Kea DHCPv4 HA types at their nested paths (#1392)."""

    PATH = "infrafoundry.providers.opnsense.components.{module}.{service}"

    def _migrate(
        self, tmp_path: Path, module: str, manager: type, service: type, responses: list[Any]
    ) -> str:
        client = opnsense_client_mock()
        client.request.side_effect = responses
        with patch(self.PATH.format(module=module, service=service.__name__)) as svc_cls:
            svc_cls.from_environment.return_value = service(client)
            return str(manager(tmp_path).migrate("test-env"))

    def test_settings_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.kea_dhcp4_ha import KeaDHCPv4HAManager
        from infrafoundry.providers.opnsense.services.kea_dhcp4_ha import KeaHASettingsService

        response = {
            "dhcpv4": {
                "ha": {
                    "enabled": "1",
                    "this_server_name": "",
                    "%this_server_name": "fw-a",
                    "max_unacked_clients": "2",
                }
            }
        }
        yaml_text = self._migrate(
            tmp_path, "kea_dhcp4_ha", KeaDHCPv4HAManager, KeaHASettingsService, [response]
        )
        leaf = _assert_nested_path_present(yaml_text, "kea.dhcp4.ha", expected_shape="dict")
        assert leaf == {"enabled": True, "this_server_name": "", "max_unacked_clients": 2}
        _assert_no_flat_resources_key(yaml_text)
        parsed = _round_trip(yaml_text, "kea_dhcp4_ha.yaml")
        assert {(r.name, r.type) for r in parsed} == {("kea.dhcp4.ha", "kea.dhcp4.ha")}

    def test_peers_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.kea_dhcp4_ha_peers import (
            KeaDHCPv4HAPeerManager,
        )
        from infrafoundry.providers.opnsense.services.kea_dhcp4_ha import KeaHAPeerService

        responses: list[Any] = [
            {"rows": [{"uuid": "u1", "name": "fw-a"}]},
            {"peer": {"name": "fw-a", "role": "primary", "url": "http://192.0.2.1:8001/"}},
        ]
        with patch(
            "infrafoundry.providers.opnsense.components.kea_dhcp4_ha_peers.env_provider_resources",
            return_value=[],
        ):
            yaml_text = self._migrate(
                tmp_path, "kea_dhcp4_ha_peers", KeaDHCPv4HAPeerManager, KeaHAPeerService, responses
            )
        leaf = _assert_nested_path_present(yaml_text, "kea.dhcp4.ha_peers", expected_shape="list")
        assert [e["name"] for e in leaf] == ["fw-a"]
        assert leaf[0]["config"] == {
            "name": "fw-a",
            "role": "primary",
            "url": "http://192.0.2.1:8001/",
        }
        parsed = _round_trip(yaml_text, "kea_dhcp4_ha_peers.yaml")
        assert {(r.name, r.type) for r in parsed} == {("fw-a", "kea.dhcp4.ha_peers")}


class TestMigrateKeaDHCPv6HAEmitsNested:
    """Migrate emits the Kea DHCPv6 HA types at their nested paths (#2176)."""

    def test_settings_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.kea_dhcp6_ha import KeaDHCPv6HAManager
        from infrafoundry.providers.opnsense.services.kea_dhcp6_ha import KeaHASettingsV6Service

        response = {
            "dhcpv6": {"ha": {"enabled": "1", "this_server_name": "", "max_unacked_clients": "2"}}
        }
        yaml_text = TestMigrateKeaHAEmitsNested()._migrate(
            tmp_path, "kea_dhcp6_ha", KeaDHCPv6HAManager, KeaHASettingsV6Service, [response]
        )
        leaf = _assert_nested_path_present(yaml_text, "kea.dhcp6.ha", expected_shape="dict")
        assert leaf == {"enabled": True, "this_server_name": "", "max_unacked_clients": 2}
        parsed = _round_trip(yaml_text, "kea_dhcp6_ha.yaml")
        assert {(r.name, r.type) for r in parsed} == {("kea.dhcp6.ha", "kea.dhcp6.ha")}

    def test_peers_emit_handles_that_load_beside_dhcp4(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components._migrate_names import (
            env_provider_resources,
        )
        from infrafoundry.providers.opnsense.components.kea_dhcp4_ha_peers import (
            KeaDHCPv4HAPeerManager,
        )
        from infrafoundry.providers.opnsense.components.kea_dhcp6_ha_peers import (
            KeaDHCPv6HAPeerManager,
        )
        from infrafoundry.providers.opnsense.services.kea_dhcp4_ha import KeaHAPeerService
        from infrafoundry.providers.opnsense.services.kea_dhcp6_ha import KeaHAPeerV6Service

        resources_dir = tmp_path / "test-env" / "resources"
        resources_dir.mkdir(parents=True)
        texts: dict[str, str] = {}
        for module, manager, service, port in (
            ("kea_dhcp4_ha_peers", KeaDHCPv4HAPeerManager, KeaHAPeerService, 8001),
            ("kea_dhcp6_ha_peers", KeaDHCPv6HAPeerManager, KeaHAPeerV6Service, 8002),
        ):
            responses: list[Any] = [
                {"rows": [{"uuid": "u1", "name": "fw-a"}]},
                {
                    "peer": {
                        "name": "fw-a",
                        "role": "primary",
                        "url": f"http://192.0.2.1:{port}/",
                    }
                },
            ]
            texts[module] = TestMigrateKeaHAEmitsNested()._migrate(
                tmp_path, module, manager, service, responses
            )
            (resources_dir / f"{module}.yaml").write_text(texts[module], encoding="utf-8")

        leaf = _assert_nested_path_present(
            texts["kea_dhcp6_ha_peers"], "kea.dhcp6.ha_peers", expected_shape="list"
        )
        assert [(e["name"], e["config"]["name"]) for e in leaf] == [("fw-a-v6", "fw-a")]
        loaded = env_provider_resources(tmp_path, "test-env", "opnsense")
        assert sorted((r.type, r.name) for r in loaded) == [
            ("kea.dhcp4.ha_peers", "fw-a"),
            ("kea.dhcp6.ha_peers", "fw-a-v6"),
        ]


class TestMigrateHasyncEmitsNested:
    """Migrate emits ``hasync.settings`` at its nested path, password as a placeholder (#1389)."""

    def test_settings_emit_nested(self, tmp_path: Path) -> None:
        from infrafoundry.providers.opnsense.components.hasync_settings import (
            HasyncSettingsManager,
        )
        from infrafoundry.providers.opnsense.services.hasync_settings import (
            HasyncSettingsService,
        )

        fake_password = "FAKE-LIVE-PASSWORD-0001"
        response = {
            "hasync": {
                "disablepreempt": "0",
                "pfsyncinterface": {"": {"selected": 0}, "lan": {"selected": 1}},
                "pfsyncpeerip": "192.0.2.2",
                "pfsyncversion": {"1301": {"selected": 0}, "1400": {"selected": 1}},
                "syncitems": {"rules": {"selected": 1}, "aliases": {"selected": 1}},
                "username": "fw-test-sync",
                "password": fake_password,
            }
        }
        client = opnsense_client_mock()
        client.request.side_effect = [response]
        with patch(
            "infrafoundry.providers.opnsense.components.hasync_settings.HasyncSettingsService"
        ) as svc_cls:
            svc_cls.from_environment.return_value = HasyncSettingsService(client)
            yaml_text = str(HasyncSettingsManager(tmp_path).migrate("test-env"))
        leaf = _assert_nested_path_present(yaml_text, "hasync.settings", expected_shape="dict")
        assert leaf["password"] == "secret://sops/opnsense/hasync/password"
        assert leaf["sync_items"] == ["aliases", "rules"]
        assert leaf["pfsync_version"] == "1400"
        assert leaf["pfsync_interface"] == "lan"
        assert leaf["disable_preempt"] is False
        assert fake_password not in yaml_text
        _assert_no_flat_resources_key(yaml_text)
        parsed = _round_trip(yaml_text, "hasync.yaml")
        assert {(r.name, r.type) for r in parsed} == {("hasync.settings", "hasync.settings")}
