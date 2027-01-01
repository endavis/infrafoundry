"""Unit tests for OPNsenseDirectRunner.

Coverage:
    - Protocol conformance against ADR-0010 protocols.
    - Tool metadata (name, priority, IaC flag, availability).
    - Initialize is a no-op.
    - Resource filtering (per-type and legacy VLAN-specific helper).
    - Plan/apply/destroy iterate the dispatch table and delegate.
    - get_resource_ids surface for StateAware integration.
    - Aggregation across multiple registered components.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import UnsupportedVersionError
from infrafoundry.core.protocols import (
    Applyable,
    Destroyable,
    Plannable,
    StateAware,
)
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.opnsense.components.openvpn_instances import OpenVpnInstanceManager
from infrafoundry.providers.opnsense.services.vlan import Diff, VlanConfig

# ---------------------------------------------------------------------------
# Protocol conformance
# ---------------------------------------------------------------------------


class TestProtocolConformance:
    """OPNsenseDirectRunner implements the ADR-0010 protocols it claims."""

    def test_implements_plannable(self) -> None:
        runner = OPNsenseDirectRunner()
        assert isinstance(runner, Plannable)

    def test_implements_applyable(self) -> None:
        runner = OPNsenseDirectRunner()
        assert isinstance(runner, Applyable)

    def test_implements_destroyable(self) -> None:
        runner = OPNsenseDirectRunner()
        assert isinstance(runner, Destroyable)

    def test_implements_stateaware(self) -> None:
        runner = OPNsenseDirectRunner()
        assert isinstance(runner, StateAware)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------


class TestRunnerMetadata:
    """Tool name, priority, IaC flag — all wired correctly."""

    def test_tool_name_uses_underscore(self) -> None:
        # ``getattr(provider, "generate_<tool_name>", None)`` requires a
        # Python identifier — the issue body's "opnsense-direct" would have
        # broken dispatch.
        runner = OPNsenseDirectRunner()
        assert runner.tool_name == "opnsense_direct"

    def test_priority_runs_before_terraform(self) -> None:
        # Terraform = 0, OPNsense direct = -10 so VLAN apply happens first.
        runner = OPNsenseDirectRunner()
        assert runner.priority == -10

    def test_is_iac_runner(self) -> None:
        runner = OPNsenseDirectRunner()
        assert runner.is_iac_runner is True

    def test_is_available_when_opnsense_openapi_imports(self) -> None:
        # opnsense_openapi is a project dependency; it should always import
        # in CI. The branch covers the negative case via ImportError.
        runner = OPNsenseDirectRunner()
        assert runner.is_available() is True


# ---------------------------------------------------------------------------
# Initialize
# ---------------------------------------------------------------------------


class TestInitialize:
    """No-op initialization since direct API has nothing to provision."""

    def test_initialize_returns_success(self, tmp_path: Path) -> None:
        runner = OPNsenseDirectRunner()
        result = runner.initialize(tmp_path)
        assert result == {"success": True, "output": "no init required"}


# ---------------------------------------------------------------------------
# Helper logic
# ---------------------------------------------------------------------------


def _vlan_resource(name: str, device: str, tag: int) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="interfaces.vlans",
        provider="opnsense",
        config={
            "device": device,
            "tag": tag,
            "description": "test",
            "priority": 0,
        },
    )


def _alias_resource(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="firewall.aliases",
        provider="opnsense",
        config={"name": name},
    )


class TestFilterVlans:
    """``_filter_vlans`` picks out only ``type='interfaces.vlans'`` resources."""

    def test_picks_only_vlan_resources(self) -> None:
        resources = [
            _vlan_resource("v1", "igb0", 10),
            _alias_resource("a1"),
            _vlan_resource("v2", "igb0", 20),
        ]
        result = OPNsenseDirectRunner._filter_vlans(resources, target_resources=None)
        assert len(result) == 2
        assert {r.name for r in result} == {"v1", "v2"}

    def test_target_resources_filters_by_name(self) -> None:
        resources = [
            _vlan_resource("v1", "igb0", 10),
            _vlan_resource("v2", "igb0", 20),
        ]
        result = OPNsenseDirectRunner._filter_vlans(resources, target_resources=["v1"])
        assert len(result) == 1
        assert result[0].name == "v1"

    def test_no_target_returns_all_vlans(self) -> None:
        resources = [_vlan_resource("v1", "igb0", 10), _vlan_resource("v2", "igb0", 20)]
        result = OPNsenseDirectRunner._filter_vlans(resources, target_resources=None)
        assert len(result) == 2


class TestFilterByType:
    """``_filter_by_type`` is the generic dispatch-table primitive."""

    def test_picks_resources_by_type_name(self) -> None:
        resources = [
            _vlan_resource("v1", "igb0", 10),
            _alias_resource("a1"),
            _vlan_resource("v2", "igb0", 20),
        ]
        vlans = OPNsenseDirectRunner._filter_by_type(
            resources, "interfaces.vlans", target_resources=None
        )
        assert {r.name for r in vlans} == {"v1", "v2"}
        aliases = OPNsenseDirectRunner._filter_by_type(
            resources, "firewall.aliases", target_resources=None
        )
        assert {r.name for r in aliases} == {"a1"}

    def test_unknown_type_returns_empty(self) -> None:
        resources = [_vlan_resource("v1", "igb0", 10)]
        result = OPNsenseDirectRunner._filter_by_type(resources, "nonexistent", None)
        assert result == []

    def test_target_resources_scopes_within_type(self) -> None:
        resources = [
            _vlan_resource("v1", "igb0", 10),
            _vlan_resource("v2", "igb0", 20),
            _alias_resource("v1"),  # same name, different type
        ]
        result = OPNsenseDirectRunner._filter_by_type(resources, "interfaces.vlans", ["v1"])
        assert [r.type for r in result] == ["interfaces.vlans"]
        assert [r.name for r in result] == ["v1"]

    def test_singletons_selected_by_dotted_name(self) -> None:
        """Singletons carry their dotted type as name, so ``-r`` selects one (#1237)."""
        resources = [
            ResourceConfig(name=t, type=t, provider="opnsense", config={})
            for t in ("system.tuning", "system.firmware")
        ]
        result = OPNsenseDirectRunner._filter_by_type(resources, "system.tuning", ["system.tuning"])
        assert [r.name for r in result] == ["system.tuning"]
        assert OPNsenseDirectRunner._filter_by_type(resources, "system.tuning", ["settings"]) == []


class TestResolveDispatchTable:
    """``_resolve_dispatch_table`` survives providers that don't expose the hook."""

    def test_returns_provider_table_when_callable(self) -> None:
        provider = MagicMock()
        provider.get_direct_api_resource_types.return_value = {"interfaces.vlans": object}
        table = OPNsenseDirectRunner._resolve_dispatch_table(provider)
        assert table == {"interfaces.vlans": object}

    def test_returns_empty_when_attribute_missing(self) -> None:
        class _Bare:
            pass

        table = OPNsenseDirectRunner._resolve_dispatch_table(_Bare())  # type: ignore[arg-type]
        assert table == {}

    def test_returns_empty_when_attribute_not_callable(self) -> None:
        provider = MagicMock()
        provider.get_direct_api_resource_types = "not callable"
        table = OPNsenseDirectRunner._resolve_dispatch_table(provider)
        assert table == {}

    def test_returns_empty_when_table_not_a_dict(self) -> None:
        provider = MagicMock()
        provider.get_direct_api_resource_types.return_value = ["not", "a", "dict"]
        table = OPNsenseDirectRunner._resolve_dispatch_table(provider)
        assert table == {}


EXAMPLE_ENVS = Path(__file__).resolve().parents[4] / "example-config" / "envs"


class TestLoadProviderResources:
    """The runner sees every opnsense resource in the env, wherever it is declared (#1128)."""

    def _load(self) -> list[ResourceConfig]:
        provider = SimpleNamespace(
            name="opnsense", config_dir=EXAMPLE_ENVS, _current_environment="dev"
        )
        return OPNsenseDirectRunner._load_provider_resources(provider)  # type: ignore[arg-type]

    def test_includes_reservations_from_proxmox_packages(self) -> None:
        """example-config dev has no opnsense/ directory; its reservations live in
        proxmox blueprint packages, which the old per-directory load missed."""
        names = {r.name for r in self._load() if r.type == "kea.dhcp4.reservations"}

        assert {"k3s-dev-server-dhcp", "k3s-dev-agent-1-dhcp", "aiqum"} <= names

    def test_keeps_only_opnsense_resources(self) -> None:
        assert {r.provider for r in self._load()} == {"opnsense"}


class TestResolveEnvName:
    """``_resolve_env_name`` reads ``provider._current_environment``."""

    def test_returns_env_name(self) -> None:
        provider = MagicMock()
        provider._current_environment = "prod"
        assert OPNsenseDirectRunner._resolve_env_name(provider) == "prod"

    def test_raises_when_env_not_set(self) -> None:
        provider = MagicMock()
        provider._current_environment = None
        with pytest.raises(RuntimeError, match="set_environment"):
            OPNsenseDirectRunner._resolve_env_name(provider)


# ---------------------------------------------------------------------------
# Plan / apply / destroy delegation
# ---------------------------------------------------------------------------


@pytest.fixture
def provider_with_env(tmp_path: Path) -> MagicMock:
    """Provider whose dispatch table only registers ``vlans``.

    Most legacy tests assume a single-component dispatch; new tests
    cover multi-component aggregation explicitly via dedicated fixtures.
    """
    provider = MagicMock()
    provider._current_environment = "test-env"
    provider.config_dir = tmp_path
    provider.name = "opnsense"
    # Default to an empty dispatch; tests configure as needed.
    provider.get_direct_api_resource_types.return_value = {}
    return provider


class TestPlanDelegation:
    """``runner.plan`` iterates the dispatch table and delegates to each manager."""

    def test_returns_no_changes_when_no_vlans(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        # Even with VLAN registered, an empty resource list means no dispatch.
        manager_cls = MagicMock()
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            result = runner.plan(provider_with_env)
        assert result["success"] is True
        assert result.get("has_changes") is False
        manager_cls.assert_not_called()

    def test_returns_no_changes_when_dispatch_empty(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        # Dispatch table empty: nothing to plan even if resources exist.
        with patch.object(
            OPNsenseDirectRunner,
            "_load_provider_resources",
            return_value=[_vlan_resource("v1", "igb0", 10)],
        ):
            result = runner.plan(provider_with_env)
        assert result["success"] is True
        assert result.get("has_changes") is False

    def test_calls_manager_plan_with_add_only(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        diff = Diff(adds=[VlanConfig("v1", "igb0", 10, "test", 0)])

        manager_mock = MagicMock()
        manager_mock.plan.return_value = diff
        manager_cls = MagicMock(return_value=manager_mock)

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.plan(provider_with_env, add_only=True)

        manager_cls.assert_called_once_with(provider_with_env.config_dir)
        manager_mock.plan.assert_called_once_with("test-env", resources, add_only=True)
        assert result["success"] is True
        assert result.get("has_changes") is True
        assert "changes_summary" in result
        assert "1 to add" in result["changes_summary"]
        assert "add-only mode" in result["changes_summary"]

    def test_plan_failure_returns_error(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]

        manager_mock = MagicMock()
        manager_mock.plan.side_effect = RuntimeError("boom")
        manager_cls = MagicMock(return_value=manager_mock)

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.plan(provider_with_env)

        assert result["success"] is False
        assert "error" in result
        assert "boom" in result["error"]


class TestFilteredRunsNeverDelete:
    """A filtered run reaches the managers with only its targets, so it must not
    delete live resources outside the filter (#1128)."""

    def _setup(self, provider: MagicMock) -> tuple[MagicMock, list[ResourceConfig]]:
        resources = [_vlan_resource("v1", "igb0", 10), _vlan_resource("v2", "igb0", 20)]
        manager_mock = MagicMock()
        manager_mock.plan.return_value = Diff()
        manager_mock.apply.return_value = {
            "success": True,
            "resources_created": 0,
            "resources_updated": 0,
            "resources_deleted": 0,
            "resource_outcomes": [],
        }
        provider.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock(return_value=manager_mock)
        }
        return manager_mock, resources

    def test_filtered_plan_is_add_only(self, provider_with_env: MagicMock) -> None:
        manager_mock, resources = self._setup(provider_with_env)

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().plan(provider_with_env, target_resources=["v1"])

        manager_mock.plan.assert_called_once_with("test-env", [resources[0]], add_only=True)

    def test_filtered_apply_is_add_only(self, provider_with_env: MagicMock) -> None:
        manager_mock, resources = self._setup(provider_with_env)

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().apply(provider_with_env, target_resources=["v1"])

        manager_mock.apply.assert_called_once_with(
            "test-env", [resources[0]], auto_approve=True, add_only=True
        )

    def test_unfiltered_plan_still_reconciles(self, provider_with_env: MagicMock) -> None:
        manager_mock, resources = self._setup(provider_with_env)

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().plan(provider_with_env)

        manager_mock.plan.assert_called_once_with("test-env", resources, add_only=False)


class TestTypeWithNoYamlEntriesIsSkippedWithoutManagedSet:
    """A type with no YAML entries is not dispatched when no managed set is given (#1252).

    Without ``managed_resources`` the runner cannot tell managed objects from
    unmanaged ones, so reconciling the type would delete unmanaged live objects.
    With a managed set the type is dispatched only for its managed rows (#1256);
    see ``TestTypeWithNoYamlEntriesDispatchedWhenManaged``.
    """

    def _setup(self, provider: MagicMock) -> tuple[MagicMock, MagicMock, MagicMock]:
        vlan_manager = MagicMock()
        vlan_manager.plan.return_value = Diff()
        vlan_manager.apply.return_value = {
            "success": True,
            "resources_created": 0,
            "resources_updated": 0,
            "resources_deleted": 0,
            "resource_outcomes": [],
        }
        ifa_manager = MagicMock()
        # Live objects exist on the box; a reconcile would delete them.
        ifa_manager.plan.return_value = Diff(deletes=[MagicMock()])
        provider.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock(return_value=vlan_manager),
            "interfaces.assignments": MagicMock(return_value=ifa_manager),
        }
        return vlan_manager, ifa_manager, provider

    def test_plan_skips_type_without_yaml_entries(self, provider_with_env: MagicMock) -> None:
        vlan_manager, ifa_manager, _ = self._setup(provider_with_env)
        resources = [_vlan_resource("v1", "igb0", 10)]

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().plan(provider_with_env)

        vlan_manager.plan.assert_called_once()
        ifa_manager.plan.assert_not_called()

    def test_apply_skips_type_without_yaml_entries(self, provider_with_env: MagicMock) -> None:
        vlan_manager, ifa_manager, _ = self._setup(provider_with_env)
        resources = [_vlan_resource("v1", "igb0", 10)]

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().apply(provider_with_env, auto_approve=True)

        vlan_manager.apply.assert_called_once()
        ifa_manager.apply.assert_not_called()


class TestApplyDelegation:
    """``runner.apply`` iterates the dispatch table and threads ``add_only``."""

    def test_no_vlans_returns_zero_counts(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        manager_cls = MagicMock()
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            result = runner.apply(provider_with_env)
        assert result["success"] is True
        assert result.get("resources_created") == 0
        assert result.get("resources_updated") == 0
        assert result.get("resources_deleted") == 0
        assert result.get("resource_outcomes") == []
        manager_cls.assert_not_called()

    def test_outcomes_returned(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        outcome = ResourceOutcome(address="opnsense_vlan.v1", action="add", resource_name="v1")
        manager_mock = MagicMock()
        manager_mock.apply.return_value = {
            "success": True,
            "resources_created": 1,
            "resources_updated": 0,
            "resources_deleted": 0,
            "resource_outcomes": [outcome],
        }
        manager_cls = MagicMock(return_value=manager_mock)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.apply(provider_with_env, auto_approve=True, add_only=False)

        manager_mock.apply.assert_called_once_with(
            "test-env", resources, auto_approve=True, add_only=False
        )
        assert result.get("resources_created") == 1
        assert result.get("resource_outcomes") == [outcome]

    def test_apply_threads_add_only(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_mock = MagicMock()
        manager_mock.apply.return_value = {
            "success": True,
            "resources_created": 1,
            "resources_updated": 0,
            "resources_deleted": 0,
            "resource_outcomes": [],
        }
        manager_cls = MagicMock(return_value=manager_mock)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env, add_only=True)
        # add_only kwarg propagated.
        assert manager_mock.apply.call_args.kwargs["add_only"] is True

    def test_apply_failure_returns_error(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_mock = MagicMock()
        manager_mock.apply.side_effect = RuntimeError("api down")
        manager_cls = MagicMock(return_value=manager_mock)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.apply(provider_with_env)
        assert result["success"] is False
        assert "error" in result
        assert "api down" in result["error"]


class TestDestroyDelegation:
    """``runner.destroy`` iterates the dispatch table and aggregates counts."""

    def test_no_vlans_returns_zero(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        manager_cls = MagicMock()
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            result = runner.destroy(provider_with_env)
        assert result["success"] is True
        assert result.get("resources_destroyed") == 0

    def test_calls_manager_destroy(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_mock = MagicMock()
        manager_mock.destroy.return_value = {
            "success": True,
            "resources_destroyed": 1,
            "locked_skipped": 0,
        }
        manager_cls = MagicMock(return_value=manager_mock)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.destroy(provider_with_env, auto_approve=True)
        assert result.get("resources_destroyed") == 1
        manager_mock.destroy.assert_called_once_with("test-env", resources, auto_approve=True)


class TestGetResourceIds:
    """``get_resource_ids`` merges UUID maps across all registered components."""

    def test_returns_uuid_map(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_mock = MagicMock()
        manager_mock.get_resource_ids.return_value = {"v1": "uuid-1"}
        manager_cls = MagicMock(return_value=manager_mock)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            ids = runner.get_resource_ids(provider_with_env)
        assert ids == {"v1": "uuid-1"}

    def test_empty_when_no_vlans(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        manager_cls = MagicMock()
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            ids = runner.get_resource_ids(provider_with_env)
        assert ids == {}

    def test_swallows_errors(self, provider_with_env: MagicMock) -> None:
        # Failures here are non-fatal — we don't want a state-lookup blip
        # to abort an apply that already succeeded. Per-component failures
        # are skipped so other components can still report their IDs.
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_mock = MagicMock()
        manager_mock.get_resource_ids.side_effect = RuntimeError("transient")
        manager_cls = MagicMock(return_value=manager_mock)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            ids = runner.get_resource_ids(provider_with_env)
        assert ids == {}


# ---------------------------------------------------------------------------
# Multi-component dispatch
# ---------------------------------------------------------------------------


def _ifa_resource(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="interfaces.assignments",
        provider="opnsense",
        config={"device": "igb0", "description": name},
    )


class TestMultiComponentDispatch:
    """Runner aggregates plan/apply/destroy/IDs across every registered type."""

    def test_plan_aggregates_summaries_across_types(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10), _ifa_resource("lan")]

        vlan_manager = MagicMock()
        vlan_manager.plan.return_value = Diff(adds=[VlanConfig("v1", "igb0", 10, "x", 0)])

        # Simulate a read-only manager: a Diff-shaped value with read_only=True
        # and a message attribute. The runner must surface the message and
        # NOT count the result toward has_changes.
        readonly_diff = Diff()
        readonly_diff.read_only = True  # type: ignore[attr-defined]
        readonly_diff.message = "interface_assignments are read-only on this OPNsense version"  # type: ignore[attr-defined]
        ifa_manager = MagicMock()
        ifa_manager.plan.return_value = readonly_diff

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock(return_value=vlan_manager),
            "interfaces.assignments": MagicMock(return_value=ifa_manager),
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.plan(provider_with_env)

        assert result["success"] is True
        # vlans diff has an add → has_changes is True overall.
        assert result.get("has_changes") is True
        assert "changes_summary" in result
        summary = result["changes_summary"]
        assert "interfaces.vlans:" in summary
        assert "interfaces.assignments:" in summary
        assert "read-only" in summary

    def test_apply_aggregates_counts_and_outcomes(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10), _ifa_resource("lan")]

        outcome = ResourceOutcome(address="opnsense_vlan.v1", action="add", resource_name="v1")
        vlan_manager = MagicMock()
        vlan_manager.apply.return_value = {
            "success": True,
            "resources_created": 1,
            "resources_updated": 0,
            "resources_deleted": 0,
            "resource_outcomes": [outcome],
        }

        ifa_manager = MagicMock()
        ifa_manager.apply.return_value = {
            "success": True,
            "resources_created": 0,
            "resources_updated": 0,
            "resources_deleted": 0,
            "resource_outcomes": [],
            "message": "1 assignment described, manual GUI configuration required",
        }

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock(return_value=vlan_manager),
            "interfaces.assignments": MagicMock(return_value=ifa_manager),
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.apply(provider_with_env)

        assert result.get("resources_created") == 1
        assert result.get("resource_outcomes") == [outcome]
        # Each manager dispatched exactly once.
        vlan_manager.apply.assert_called_once()
        ifa_manager.apply.assert_called_once()

    def test_destroy_sums_destroyed_counts(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10), _ifa_resource("lan")]

        vlan_manager = MagicMock()
        vlan_manager.destroy.return_value = {
            "success": True,
            "resources_destroyed": 1,
            "locked_skipped": 0,
        }
        ifa_manager = MagicMock()
        ifa_manager.destroy.return_value = {
            "success": True,
            "resources_destroyed": 0,
            "message": "interface_assignments are read-only; nothing destroyed",
        }

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock(return_value=vlan_manager),
            "interfaces.assignments": MagicMock(return_value=ifa_manager),
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.destroy(provider_with_env)

        assert result.get("resources_destroyed") == 1

    def test_get_resource_ids_merges_across_components(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10), _ifa_resource("lan")]

        vlan_manager = MagicMock()
        vlan_manager.get_resource_ids.return_value = {"v1": "uuid-vlan"}
        ifa_manager = MagicMock()
        ifa_manager.get_resource_ids.return_value = {"lan": "lan"}

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock(return_value=vlan_manager),
            "interfaces.assignments": MagicMock(return_value=ifa_manager),
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            ids = runner.get_resource_ids(provider_with_env)
        assert ids == {"v1": "uuid-vlan", "lan": "lan"}

    def test_unregistered_resource_types_ignored(self, provider_with_env: MagicMock) -> None:
        # A resource type missing from the dispatch table is silently
        # ignored — terraform/other paths still see it; the direct-API
        # runner just doesn't dispatch it.
        runner = OPNsenseDirectRunner()
        resources = [
            _alias_resource(
                "a1"
            ),  # "firewall.aliases" is intentionally absent from THIS test's mock dispatch
            _vlan_resource("v1", "igb0", 10),
        ]
        vlan_manager = MagicMock()
        vlan_manager.plan.return_value = Diff()
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock(return_value=vlan_manager),
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.plan(provider_with_env)
        assert result["success"] is True
        # vlan_manager.plan called with only the VLAN resource, never the alias.
        vlan_manager.plan.assert_called_once()
        passed_resources = vlan_manager.plan.call_args.args[1]
        assert all(r.type == "interfaces.vlans" for r in passed_resources)


# ---------------------------------------------------------------------------
# Finalization-hook plumbing (#758)
# ---------------------------------------------------------------------------


def _hook_manager(
    *,
    hook_key: str | None,
    created: int = 0,
    updated: int = 0,
    deleted: int = 0,
) -> tuple[MagicMock, MagicMock]:
    """Build a manager_cls + manager_instance pair with a configurable hook key.

    The first element is the dispatch-table value (a callable returning the
    instance); the second is the manager instance. Tests assert on the
    instance's apply-call shape and on the runner's hook firing.
    """
    instance = MagicMock()
    instance.apply.return_value = {
        "success": True,
        "resources_created": created,
        "resources_updated": updated,
        "resources_deleted": deleted,
        "resource_outcomes": [],
    }

    cls = MagicMock(return_value=instance)
    if hook_key is not None:
        cls.FINALIZATION_HOOK = hook_key
    else:
        # Manager class explicitly without the attribute.
        if hasattr(cls, "FINALIZATION_HOOK"):
            del cls.FINALIZATION_HOOK
    return cls, instance


class TestFinalizationHookPlumbing:
    """Apply collects ``FINALIZATION_HOOK`` keys from changed managers and fires them once."""

    def test_hook_fires_when_manager_had_changes(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_cls, _ = _hook_manager(hook_key="my_hook", created=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"my_hook": hook}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)
        hook.assert_called_once_with("test-env")

    def test_hook_skipped_when_manager_had_no_changes(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_cls, _ = _hook_manager(hook_key="my_hook", created=0)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"my_hook": hook}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)
        hook.assert_not_called()

    def test_shared_hook_key_fires_once(self, provider_with_env: MagicMock) -> None:
        # Two different manager classes both declare the same FINALIZATION_HOOK
        # key — the runner must dedupe and call the hook exactly once.
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10), _ifa_resource("lan")]

        cls_a, _ = _hook_manager(hook_key="shared_hook", created=1)
        cls_b, _ = _hook_manager(hook_key="shared_hook", updated=1)

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": cls_a,
            "interfaces.assignments": cls_b,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"shared_hook": hook}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)

        hook.assert_called_once_with("test-env")

    def test_distinct_hook_keys_fire_each_once(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10), _ifa_resource("lan")]

        cls_a, _ = _hook_manager(hook_key="hook_a", created=1)
        cls_b, _ = _hook_manager(hook_key="hook_b", deleted=1)

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": cls_a,
            "interfaces.assignments": cls_b,
        }
        hook_a = MagicMock()
        hook_b = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {
            "hook_a": hook_a,
            "hook_b": hook_b,
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)

        hook_a.assert_called_once_with("test-env")
        hook_b.assert_called_once_with("test-env")

    def test_manager_without_hook_key_does_not_trigger(self, provider_with_env: MagicMock) -> None:
        # A manager that simply doesn't declare ``FINALIZATION_HOOK`` is
        # unaffected — the runner skips it without touching ``hooks``.
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_cls, _ = _hook_manager(hook_key=None, created=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        # Provider exposes a hooks dict — but the manager didn't trigger any key.
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"unrelated": hook}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)
        hook.assert_not_called()

    def test_provider_without_get_finalization_hooks_is_graceful_noop(self) -> None:
        # When the provider doesn't expose ``get_finalization_hooks`` at all,
        # the runner must continue without raising. We construct a bare object
        # to avoid MagicMock auto-attributes.
        runner = OPNsenseDirectRunner()
        manager_cls, _ = _hook_manager(hook_key="my_hook", created=1)

        class _BareProvider:
            name = "opnsense"
            _current_environment = "test-env"
            config_dir = Path("/tmp")

            def generate_opnsense_direct(self, resources: Any) -> None:
                pass

            def get_direct_api_resource_types(self) -> dict[str, Any]:
                return {"interfaces.vlans": manager_cls}

        provider = _BareProvider()
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.apply(provider)  # type: ignore[arg-type]
        # No hooks dict, no error.
        assert result["success"] is True

    def test_hook_error_propagates_and_fails_apply(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_cls, _ = _hook_manager(hook_key="my_hook", created=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }

        def _boom(_env: str) -> None:
            raise RuntimeError("reconfigure failed")

        provider_with_env.get_finalization_hooks.return_value = {"my_hook": _boom}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.apply(provider_with_env)
        # A failing reload fails the apply through the result, so the written components'
        # outcomes and the owed reload reach the executor (#2033).
        assert result["success"] is False
        assert result["error"] == "reload my_hook failed: reconfigure failed"
        assert result["resources_created"] == 1

    def test_unregistered_hook_key_is_skipped(self, provider_with_env: MagicMock) -> None:
        # A manager declares a key the provider's hooks dict doesn't carry.
        # Runner logs and continues — does NOT raise.
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_cls, _ = _hook_manager(hook_key="missing_hook", created=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        provider_with_env.get_finalization_hooks.return_value = {}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.apply(provider_with_env)
        assert result["success"] is True

    def test_hooks_skip_on_destroy(self, provider_with_env: MagicMock) -> None:
        # Destroy must NOT fire finalization hooks — the contract is
        # apply-only.
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_cls, instance = _hook_manager(hook_key="my_hook", deleted=1)
        instance.destroy.return_value = {
            "success": True,
            "resources_destroyed": 1,
            "locked_skipped": 0,
        }
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"my_hook": hook}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.destroy(provider_with_env)
        hook.assert_not_called()

    def test_hooks_skip_on_plan(self, provider_with_env: MagicMock) -> None:
        # Plan must NOT fire finalization hooks — plan never mutates.
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_cls, instance = _hook_manager(hook_key="my_hook", created=1)
        instance.plan.return_value = Diff(adds=[VlanConfig("v1", "igb0", 10, "x", 0)])
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"my_hook": hook}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.plan(provider_with_env)
        hook.assert_not_called()


# ---------------------------------------------------------------------------
# Unbound reconfigure coalescing (#776)
# ---------------------------------------------------------------------------


def _uho_resource(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="unbound.host_overrides",
        provider="opnsense",
        config={"hostname": "web", "domain": "example.com", "server": "192.0.2.10"},
    )


def _uha_resource(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="unbound.host_aliases",
        provider="opnsense",
        config={"host": "web", "hostname": "alias", "domain": "example.com"},
    )


def _ufwd_resource(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="unbound.forwards",
        provider="opnsense",
        config={"server": "192.0.2.53"},
    )


class TestPostApplyHook:
    """The provider's ``post_apply_hook(env, changed)`` fires once, last, on success (#1390)."""

    def _setup(
        self, provider: MagicMock, *, created: int = 0, hook_key: str | None = None
    ) -> MagicMock:
        manager_cls, _ = _hook_manager(hook_key=hook_key, created=created)
        provider.get_direct_api_resource_types.return_value = {"interfaces.vlans": manager_cls}
        return manager_cls

    def _apply(self, provider: MagicMock) -> Any:
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return OPNsenseDirectRunner().apply(provider)

    def test_fires_once_with_changed_true_after_finalization_hooks(
        self, provider_with_env: MagicMock
    ) -> None:
        order: list[str] = []
        self._setup(provider_with_env, created=1, hook_key="my_hook")
        provider_with_env.get_finalization_hooks.return_value = {
            "my_hook": lambda _env: order.append("finalization")
        }

        def _post(_env: str, _changed: bool) -> str:
            order.append("post")
            return "x"

        provider_with_env.post_apply_hook.side_effect = _post
        self._apply(provider_with_env)
        provider_with_env.post_apply_hook.assert_called_once_with("test-env", True)
        assert order == ["finalization", "post"]

    def test_noop_apply_reports_changed_false(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env, created=0)
        self._apply(provider_with_env)
        provider_with_env.post_apply_hook.assert_called_once_with("test-env", False)

    def test_not_called_when_a_component_fails(self, provider_with_env: MagicMock) -> None:
        manager_cls = self._setup(provider_with_env, created=1)
        manager_cls.return_value.apply.side_effect = RuntimeError("boom")
        result = self._apply(provider_with_env)
        assert result["success"] is False
        provider_with_env.post_apply_hook.assert_not_called()

    def test_not_called_when_nothing_is_dispatched(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().apply(provider_with_env)
        provider_with_env.post_apply_hook.assert_not_called()

    def test_not_called_on_plan(self, provider_with_env: MagicMock) -> None:
        manager_cls = self._setup(provider_with_env)
        manager_cls.return_value.plan.return_value = Diff()
        manager_cls.return_value.destroy.return_value = {
            "success": True,
            "resources_deleted": 0,
        }
        resources = [_vlan_resource("v1", "igb0", 10)]
        runner = OPNsenseDirectRunner()
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.plan(provider_with_env)
        provider_with_env.post_apply_hook.assert_not_called()

    def test_hook_error_propagates(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env, created=1)
        provider_with_env.post_apply_hook.side_effect = RuntimeError("sync failed")
        result = self._apply(provider_with_env)
        # Returned as a failed result so the applied outcomes are not lost (#2033).
        assert result["success"] is False
        assert "sync failed" in result["error"]

    def test_str_result_is_printed_and_other_results_ignored(
        self, provider_with_env: MagicMock
    ) -> None:
        self._setup(provider_with_env, created=1)
        provider_with_env.post_apply_hook.return_value = "HA sync done"
        runner = OPNsenseDirectRunner()
        runner.console = MagicMock()
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)
        printed = [str(c.args[0]) for c in runner.console.print.call_args_list]
        assert any("HA sync done" in line for line in printed)

        provider_with_env.post_apply_hook.return_value = MagicMock()
        runner.console.reset_mock()
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)
        printed = [str(c.args[0]) for c in runner.console.print.call_args_list]
        assert not any("MagicMock" in line for line in printed)

    def test_provider_without_the_hook_is_a_noop(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env, created=1)
        del provider_with_env.post_apply_hook
        assert self._apply(provider_with_env)["success"] is True


class TestPostDestroyHook:
    """``destroy`` fires ``post_apply_hook(env, changed)`` once after all deletes (#1442)."""

    def _setup(self, provider: MagicMock, destroyed: int = 1) -> MagicMock:
        instance = MagicMock()
        instance.destroy.return_value = {"success": True, "resources_destroyed": destroyed}
        manager_cls = MagicMock(return_value=instance)
        provider.get_direct_api_resource_types.return_value = {"interfaces.vlans": manager_cls}
        return instance

    def _destroy(self, provider: MagicMock) -> Any:
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return OPNsenseDirectRunner().destroy(provider)

    def test_fires_once_with_changed_true_after_deletes(self, provider_with_env: MagicMock) -> None:
        instance = self._setup(provider_with_env, destroyed=2)
        order: list[str] = []

        def _destroy_effect(*_a: Any, **_k: Any) -> dict[str, Any]:
            order.append("destroy")
            return {"success": True, "resources_destroyed": 2}

        def _post_effect(*_a: Any) -> str:
            order.append("post")
            return ""

        instance.destroy.side_effect = _destroy_effect
        provider_with_env.post_apply_hook.side_effect = _post_effect
        result = self._destroy(provider_with_env)
        assert result.get("success") is True
        provider_with_env.post_apply_hook.assert_called_once_with("test-env", True)
        assert order == ["destroy", "post"]

    def test_noop_destroy_reports_changed_false(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env, destroyed=0)
        self._destroy(provider_with_env)
        provider_with_env.post_apply_hook.assert_called_once_with("test-env", False)

    def test_hook_failure_fails_the_destroy(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        provider_with_env.post_apply_hook.side_effect = RuntimeError("sync failed")
        result = self._destroy(provider_with_env)
        assert result.get("success") is False
        assert "sync failed" in str(result.get("error"))

    def test_provider_without_the_hook_is_a_noop(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        del provider_with_env.post_apply_hook
        assert self._destroy(provider_with_env).get("success") is True

    def test_not_called_when_a_component_fails(self, provider_with_env: MagicMock) -> None:
        instance = self._setup(provider_with_env)
        instance.destroy.side_effect = RuntimeError("boom")
        result = self._destroy(provider_with_env)
        assert result.get("success") is False
        provider_with_env.post_apply_hook.assert_not_called()

    def test_a_failed_component_leaves_the_ha_sync_owed(self, provider_with_env: MagicMock) -> None:
        # Earlier types are gone from the box and this one may be partly gone (#2034).
        instance = self._setup(provider_with_env)
        instance.destroy.side_effect = RuntimeError("boom")
        result = self._destroy(provider_with_env)
        assert result.get("pending_reloads") == ["post_apply_sync"]

    def test_a_failed_hook_leaves_the_ha_sync_owed(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        provider_with_env.post_apply_hook.side_effect = RuntimeError("sync failed")
        assert self._destroy(provider_with_env).get("pending_reloads") == ["post_apply_sync"]

    def test_an_owed_sync_runs_with_changed_true_and_is_cleared(
        self, provider_with_env: MagicMock
    ) -> None:
        self._setup(provider_with_env, destroyed=0)
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().destroy(
                provider_with_env, pending_reloads=["post_apply_sync", "kea_reconfigure"]
            )
        provider_with_env.post_apply_hook.assert_called_once_with("test-env", True)
        # Other owed work belongs to apply: it is carried, not run.
        assert result.get("pending_reloads") == ["kea_reconfigure"]

    def test_success_reports_nothing_owed(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        assert self._destroy(provider_with_env).get("pending_reloads") == []

    def test_not_called_when_nothing_is_dispatched(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().destroy(provider_with_env)
        provider_with_env.post_apply_hook.assert_not_called()


class TestUnboundReconfigureCoalescing:
    """All three unbound managers (host_override / host_alias / forward)
    declare ``FINALIZATION_HOOK = "unbound_reconfigure"`` (#776). The runner
    must coalesce the hook firing across them so a multi-unbound apply
    produces exactly one ``unbound/service/reconfigure`` call.

    These tests use the same ``unbound_reconfigure`` hook key as the
    production code so they verify the contract end-to-end through the
    runner's hook plumbing.
    """

    def test_apply_touching_all_three_unbound_types_fires_hook_once(
        self, provider_with_env: MagicMock
    ) -> None:
        runner = OPNsenseDirectRunner()
        resources = [
            _uho_resource("override-1"),
            _uha_resource("alias-1"),
            _ufwd_resource("forward-1"),
        ]
        # All three managers declare the same hook key and report changes.
        cls_uho, _ = _hook_manager(hook_key="unbound_reconfigure", created=1)
        cls_uha, _ = _hook_manager(hook_key="unbound_reconfigure", updated=1)
        cls_ufwd, _ = _hook_manager(hook_key="unbound_reconfigure", deleted=1)

        provider_with_env.get_direct_api_resource_types.return_value = {
            "unbound.host_overrides": cls_uho,
            "unbound.host_aliases": cls_uha,
            "unbound.forwards": cls_ufwd,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"unbound_reconfigure": hook}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)

        hook.assert_called_once_with("test-env")

    def test_forwards_and_advanced_both_changing_fire_hook_once(
        self, provider_with_env: MagicMock
    ) -> None:
        runner = OPNsenseDirectRunner()
        resources = [
            _ufwd_resource("forward-1"),
            ResourceConfig(
                name="unbound.advanced",
                type="unbound.advanced",
                provider="opnsense",
                config={"private_domains": ["a.example"]},
            ),
        ]
        cls_ufwd, _ = _hook_manager(hook_key="unbound_reconfigure", created=1)
        cls_uadv, _ = _hook_manager(hook_key="unbound_reconfigure", updated=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "unbound.forwards": cls_ufwd,
            "unbound.advanced": cls_uadv,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"unbound_reconfigure": hook}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)

        hook.assert_called_once_with("test-env")

    def test_apply_touching_only_one_unbound_type_fires_hook_once(
        self, provider_with_env: MagicMock
    ) -> None:
        runner = OPNsenseDirectRunner()
        resources = [_uho_resource("override-1")]
        cls_uho, _ = _hook_manager(hook_key="unbound_reconfigure", created=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "unbound.host_overrides": cls_uho,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"unbound_reconfigure": hook}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)

        hook.assert_called_once_with("test-env")

    def test_apply_touching_none_fires_hook_zero_times(self, provider_with_env: MagicMock) -> None:
        runner = OPNsenseDirectRunner()
        # Manager registered for the type but no resources of that type.
        # The dispatch table is iterated but no manager is instantiated.
        resources: list[ResourceConfig] = [_vlan_resource("v1", "igb0", 10)]
        cls_uho, _ = _hook_manager(hook_key="unbound_reconfigure", created=1)
        # Register a vlan manager that returns zero changes — apply walks
        # the dispatch table but no unbound manager fires.
        cls_vlan, _ = _hook_manager(hook_key=None, created=0)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": cls_vlan,
            "unbound.host_overrides": cls_uho,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"unbound_reconfigure": hook}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)

        hook.assert_not_called()

    def test_apply_with_unbound_changes_but_no_change_only_unbound_skips_hook(
        self, provider_with_env: MagicMock
    ) -> None:
        # If the unbound manager runs but reports no changes, the hook
        # must not fire (the runner only adds the key when the manager
        # actually mutated state).
        runner = OPNsenseDirectRunner()
        resources = [_uho_resource("override-1")]
        cls_uho, _ = _hook_manager(hook_key="unbound_reconfigure", created=0)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "unbound.host_overrides": cls_uho,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"unbound_reconfigure": hook}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)

        hook.assert_not_called()


# ---------------------------------------------------------------------------
# Sibling-resource threading (#802)
# ---------------------------------------------------------------------------


def _kea_subnet(name: str, *, subnet: str = "198.51.100.0/24") -> ResourceConfig:
    """Helper for ``kea.dhcp4.subnets`` resources."""
    return ResourceConfig(
        name=name,
        type="kea.dhcp4.subnets",
        provider="opnsense",
        config={"subnet": subnet},
    )


def _kea_reservation(name: str) -> ResourceConfig:
    """Helper for ``kea.dhcp4.reservations`` resources."""
    return ResourceConfig(
        name=name,
        type="kea.dhcp4.reservations",
        provider="opnsense",
        config={
            "subnet_ref": "lan-dhcp",
            "hw_address": "aa:bb:cc:dd:ee:01",
            "ip_address": "198.51.100.50",
            "hostname": name,
        },
    )


class TestSiblingResourceThreading:
    """Runner threads ``sibling_resources`` to managers that opt-in via
    ``SIBLING_RESOURCE_TYPE`` (#802). Managers without the attribute keep
    unchanged signatures.
    """

    def test_sibling_resources_for_returns_slice_when_attribute_set(self) -> None:
        # Build a fake manager class that opts in to the kea.dhcp4.subnets slice.
        class _OptedInManager:
            SIBLING_RESOURCE_TYPE = "kea.dhcp4.subnets"

        all_resources = [
            _kea_subnet("lan-dhcp", subnet="198.51.100.0/24"),
            _kea_subnet("guest-dhcp", subnet="203.0.113.0/24"),
            _kea_reservation("server1"),
            _vlan_resource("v1", "igb0", 10),
        ]
        sibling = OPNsenseDirectRunner._sibling_resources_for(_OptedInManager, all_resources)
        assert sibling is not None
        assert len(sibling) == 2
        assert {r.name for r in sibling} == {"lan-dhcp", "guest-dhcp"}

    def test_sibling_resources_for_returns_none_when_attribute_missing(self) -> None:
        class _BareManager:
            pass

        sibling = OPNsenseDirectRunner._sibling_resources_for(
            _BareManager, [_vlan_resource("v1", "igb0", 10)]
        )
        assert sibling is None

    def test_sibling_resources_for_returns_none_when_attribute_is_none(self) -> None:
        class _ExplicitNoneManager:
            SIBLING_RESOURCE_TYPE = None

        sibling = OPNsenseDirectRunner._sibling_resources_for(
            _ExplicitNoneManager, [_vlan_resource("v1", "igb0", 10)]
        )
        assert sibling is None

    def test_dispatch_passes_sibling_resources_to_kea_reservation_managers(
        self, provider_with_env: MagicMock
    ) -> None:
        """The runner threads kea.dhcp4.subnets into the reservation manager."""
        runner = OPNsenseDirectRunner()
        all_resources = [
            _kea_subnet("lan-dhcp", subnet="198.51.100.0/24"),
            _kea_reservation("server1"),
        ]

        # Build a manager class that opts in via SIBLING_RESOURCE_TYPE.
        manager_instance = MagicMock()
        manager_instance.plan.return_value = MagicMock(
            adds=[], updates=[], deletes=[], locked=[], is_empty=True
        )
        manager_cls = MagicMock(return_value=manager_instance)
        manager_cls.SIBLING_RESOURCE_TYPE = "kea.dhcp4.subnets"

        provider_with_env.get_direct_api_resource_types.return_value = {
            "kea.dhcp4.reservations": manager_cls,
        }

        with patch.object(
            OPNsenseDirectRunner, "_load_provider_resources", return_value=all_resources
        ):
            runner.plan(provider_with_env)

        manager_instance.plan.assert_called_once()
        call_kwargs = manager_instance.plan.call_args.kwargs
        # The runner must pass sibling_resources containing the sibling subnet slice.
        assert "sibling_resources" in call_kwargs
        passed_siblings = call_kwargs["sibling_resources"]
        assert len(passed_siblings) == 1
        assert passed_siblings[0].name == "lan-dhcp"
        assert passed_siblings[0].type == "kea.dhcp4.subnets"

    def test_dispatch_passes_interface_assignments_to_kea_subnet_manager(
        self, provider_with_env: MagicMock
    ) -> None:
        """The kea DHCPv4 subnet manager gets only interfaces.assignments as siblings (#2001)."""
        from infrafoundry.core.provider import ResourceConfig
        from infrafoundry.providers.opnsense.components.kea_dhcp4_subnet import (
            KeaDHCPv4SubnetManager,
        )

        assignment = ResourceConfig(
            name="opt1",
            type="interfaces.assignments",
            provider="opnsense",
            config={"device": "vtnet1", "ipv4": {"type": "static", "address": "192.0.2.1"}},
        )
        all_resources = [_kea_subnet("lan-dhcp", subnet="192.0.2.0/24"), assignment]
        manager_instance = MagicMock()
        manager_instance.plan.return_value = MagicMock(
            adds=[], updates=[], deletes=[], locked=[], is_empty=True
        )
        manager_cls = MagicMock(return_value=manager_instance)
        manager_cls.SIBLING_RESOURCE_TYPE = KeaDHCPv4SubnetManager.SIBLING_RESOURCE_TYPE
        provider_with_env.get_direct_api_resource_types.return_value = {
            "kea.dhcp4.subnets": manager_cls,
        }

        with patch.object(
            OPNsenseDirectRunner, "_load_provider_resources", return_value=all_resources
        ):
            OPNsenseDirectRunner().plan(provider_with_env)

        passed = manager_instance.plan.call_args.kwargs["sibling_resources"]
        assert [r.name for r in passed] == ["opt1"]
        assert passed[0].type == "interfaces.assignments"

    def test_dispatch_does_not_pass_sibling_resources_when_manager_does_not_opt_in(
        self, provider_with_env: MagicMock
    ) -> None:
        """Existing managers (no SIBLING_RESOURCE_TYPE) must keep unchanged kwargs."""
        runner = OPNsenseDirectRunner()
        resources = [_vlan_resource("v1", "igb0", 10)]

        manager_instance = MagicMock()
        manager_instance.plan.return_value = Diff(adds=[VlanConfig("v1", "igb0", 10, "x", 0)])
        # Bare manager class — no SIBLING_RESOURCE_TYPE attribute.
        manager_cls = MagicMock(spec=["__call__"], return_value=manager_instance)

        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls,
        }

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.plan(provider_with_env)

        manager_instance.plan.assert_called_once()
        call_kwargs = manager_instance.plan.call_args.kwargs
        # The runner must NOT pass sibling_resources to managers that don't opt in.
        assert "sibling_resources" not in call_kwargs


class TestPlanEndpointSupport:
    """``plan`` asks the provider whether the box's version serves the endpoints (#1239)."""

    def _run(
        self, provider: MagicMock, hook_result: Any
    ) -> tuple[Any, MagicMock, MagicMock, list[ResourceConfig]]:
        resources = [_vlan_resource("v1", "igb0", 10)]
        manager_mock = MagicMock()
        manager_mock.plan.return_value = Diff()
        manager_cls = MagicMock(return_value=manager_mock)
        provider.get_direct_api_resource_types.return_value = {"interfaces.vlans": manager_cls}
        provider.check_endpoint_support.return_value = hook_result
        runner = OPNsenseDirectRunner()
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = runner.plan(provider)
        return result, manager_mock, provider.check_endpoint_support, resources

    def test_errors_fail_plan_before_any_manager(self, provider_with_env: MagicMock) -> None:
        result, manager, _, _ = self._run(
            provider_with_env, {"errors": ["boom: needs X"], "warnings": []}
        )
        assert result["success"] is False
        assert "boom: needs X" in result["error"]
        manager.plan.assert_not_called()

    def test_warnings_are_printed_and_plan_proceeds(
        self, provider_with_env: MagicMock, capsys: pytest.CaptureFixture[str]
    ) -> None:
        result, manager, _, _ = self._run(
            provider_with_env, {"errors": [], "warnings": ["version unknown"]}
        )
        assert result["success"] is True
        manager.plan.assert_called_once()
        assert "version unknown" in capsys.readouterr().out

    def test_hook_receives_only_types_with_resources(self, provider_with_env: MagicMock) -> None:
        _, _, hook, _ = self._run(provider_with_env, {"errors": [], "warnings": []})
        hook.assert_called_once_with("test-env", ["interfaces.vlans"])

    def test_hook_not_called_without_resources(self, provider_with_env: MagicMock) -> None:
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": MagicMock()
        }
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env)
        provider_with_env.check_endpoint_support.assert_not_called()

    def test_non_dict_hook_result_is_ignored(self, provider_with_env: MagicMock) -> None:
        result, manager, _, _ = self._run(provider_with_env, MagicMock())
        assert result["success"] is True
        manager.plan.assert_called_once()


# ---------------------------------------------------------------------------
# Managed-set deletes (#1256, ADR-0018)
# ---------------------------------------------------------------------------


def _scoped_manager(
    scope: str | None, *, sibling_type: str | None = None, diff: Any = None
) -> tuple[Any, MagicMock]:
    """Build a manager class with the given ``DELETE_SCOPE`` and a mock instance."""
    instance = MagicMock()
    instance.plan.return_value = diff if diff is not None else Diff()
    instance.apply.return_value = {
        "success": True,
        "resources_created": 0,
        "resources_updated": 0,
        "resources_deleted": 1,
        "resource_outcomes": [],
    }
    attrs: dict[str, Any] = {}
    if scope is not None:
        attrs["DELETE_SCOPE"] = scope
    if sibling_type is not None:
        attrs["SIBLING_RESOURCE_TYPE"] = sibling_type
    cls = MagicMock(return_value=instance, **{})
    for key, value in attrs.items():
        setattr(cls, key, value)
    return cls, instance


def _managed(*pairs: tuple[str, str]) -> dict[str, list[ResourceConfig]]:
    """Build a managed-resources mapping from ``(type, name)`` pairs."""
    out: dict[str, list[ResourceConfig]] = {}
    for type_name, name in pairs:
        out.setdefault(type_name, []).append(
            ResourceConfig(name=name, type=type_name, provider="opnsense", config={"name": name})
        )
    return out


class TestTypeWithNoYamlEntriesDispatchedWhenManaged:
    """A type with no YAML entries is dispatched for its managed rows only (#1256)."""

    def test_plan_dispatches_scoped_type_with_managed_rows(
        self, provider_with_env: MagicMock
    ) -> None:
        cls, instance = _scoped_manager("managed_set", diff=Diff(deletes=[MagicMock()]))
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        managed = _managed(("unbound.forwards", "f1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            result = OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed)

        instance.plan.assert_called_once()
        assert instance.plan.call_args.args[1] == []
        assert result["has_changes"] is True
        assert "unbound.forwards: 0 to add, 0 to update, 1 to delete" in result["changes_summary"]

    def test_empty_managed_list_is_not_dispatched(self, provider_with_env: MagicMock) -> None:
        cls, instance = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env, managed_resources={})

        instance.plan.assert_not_called()

    def test_unscoped_manager_is_never_dispatched_without_yaml(
        self, provider_with_env: MagicMock
    ) -> None:
        cls, instance = _scoped_manager(None)
        provider_with_env.get_direct_api_resource_types.return_value = {"system.tuning": cls}
        managed = _managed(("system.tuning", "t1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed)
            OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)

        instance.plan.assert_not_called()
        instance.apply.assert_not_called()

    def test_plain_magicmock_class_is_not_scoped(self, provider_with_env: MagicMock) -> None:
        instance = MagicMock()
        provider_with_env.get_direct_api_resource_types.return_value = {
            "unbound.forwards": MagicMock(return_value=instance)
        }
        managed = _managed(("unbound.forwards", "f1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed)

        instance.plan.assert_not_called()

    def test_add_only_and_filtered_runs_never_dispatch_without_yaml(
        self, provider_with_env: MagicMock
    ) -> None:
        cls, instance = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        managed = _managed(("unbound.forwards", "f1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed, add_only=True)
            OPNsenseDirectRunner().apply(
                provider_with_env, managed_resources=managed, target_resources=["x"]
            )

        instance.plan.assert_not_called()
        instance.apply.assert_not_called()

    def test_no_managed_set_keeps_legacy_skip(self, provider_with_env: MagicMock) -> None:
        cls, instance = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env)

        instance.plan.assert_not_called()

    def test_endpoint_check_includes_types_dispatched_without_yaml(
        self, provider_with_env: MagicMock
    ) -> None:
        cls, _ = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        provider_with_env.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        managed = _managed(("unbound.forwards", "f1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed)

        provider_with_env.check_endpoint_support.assert_called_once_with(
            "test-env", ["unbound.forwards"]
        )

    def test_apply_dispatches_scoped_type_with_managed_rows(
        self, provider_with_env: MagicMock
    ) -> None:
        cls, instance = _scoped_manager("marker")
        provider_with_env.get_direct_api_resource_types.return_value = {"cron.jobs": cls}
        managed = _managed(("cron.jobs", "j1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)

        instance.apply.assert_called_once()
        assert result["resources_deleted"] == 1


class TestManagedResourcesThreading:
    """``managed_resources`` reaches only ``managed_set`` managers (#1256)."""

    def test_only_managed_set_managers_receive_managed_resources(
        self, provider_with_env: MagicMock
    ) -> None:
        set_cls, set_inst = _scoped_manager("managed_set")
        marker_cls, marker_inst = _scoped_manager("marker")
        bare_cls, bare_inst = _scoped_manager(None)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "unbound.forwards": set_cls,
            "cron.jobs": marker_cls,
            "system.tuning": bare_cls,
        }
        managed = _managed(("unbound.forwards", "f1"))
        resources = [
            ResourceConfig(name="j", type="cron.jobs", provider="opnsense", config={}),
            ResourceConfig(name="t", type="system.tuning", provider="opnsense", config={}),
        ]

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed)

        assert [r.name for r in set_inst.plan.call_args.kwargs["managed_resources"]] == ["f1"]
        assert "managed_resources" not in marker_inst.plan.call_args.kwargs
        assert "managed_resources" not in bare_inst.plan.call_args.kwargs

    def test_apply_threads_managed_resources(self, provider_with_env: MagicMock) -> None:
        cls, inst = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        managed = _managed(("unbound.forwards", "f1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)

        assert [r.name for r in inst.apply.call_args.kwargs["managed_resources"]] == ["f1"]

    def test_no_managed_resources_kwarg_when_runner_got_none(
        self, provider_with_env: MagicMock
    ) -> None:
        cls, inst = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        resources = [
            ResourceConfig(name="f", type="unbound.forwards", provider="opnsense", config={})
        ]

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().plan(provider_with_env)

        assert "managed_resources" not in inst.plan.call_args.kwargs


class TestManagedSiblingThreading:
    """``managed_sibling_resources`` reaches sibling-type managed_set managers (#1256)."""

    def test_sibling_managed_rows_are_threaded(self, provider_with_env: MagicMock) -> None:
        res_cls, res_inst = _scoped_manager("managed_set", sibling_type="kea.dhcp4.subnets")
        plain_cls, plain_inst = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {
            "kea.dhcp4.reservations": res_cls,
            "unbound.forwards": plain_cls,
        }
        managed = _managed(
            ("kea.dhcp4.reservations", "r1"),
            ("kea.dhcp4.subnets", "s1"),
            ("unbound.forwards", "f1"),
        )

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed)

        kwargs = res_inst.plan.call_args.kwargs
        assert [r.name for r in kwargs["managed_sibling_resources"]] == ["s1"]
        assert "managed_sibling_resources" not in plain_inst.plan.call_args.kwargs

    def test_sibling_threaded_even_without_managed_subnets(
        self, provider_with_env: MagicMock
    ) -> None:
        res_cls, res_inst = _scoped_manager("managed_set", sibling_type="kea.dhcp4.subnets")
        provider_with_env.get_direct_api_resource_types.return_value = {
            "kea.dhcp4.reservations": res_cls
        }
        managed = _managed(("kea.dhcp4.reservations", "r1"))

        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)

        assert res_inst.apply.call_args.kwargs["managed_sibling_resources"] == []


class TestReleasedResources:
    """Managed names that left YAML are reported as released after a full apply (#1256)."""

    def _apply(
        self,
        provider: MagicMock,
        managed: dict[str, list[ResourceConfig]],
        resources: list[ResourceConfig],
        scope: str | None = "managed_set",
        **kwargs: Any,
    ) -> Any:
        cls, _ = _scoped_manager(scope)
        provider.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return OPNsenseDirectRunner().apply(provider, managed_resources=managed, **kwargs)

    def _yaml(self, *names: str) -> list[ResourceConfig]:
        return [
            ResourceConfig(name=n, type="unbound.forwards", provider="opnsense", config={})
            for n in names
        ]

    def test_released_is_managed_minus_yaml(self, provider_with_env: MagicMock) -> None:
        managed = _managed(("unbound.forwards", "f1"), ("unbound.forwards", "f2"))
        result = self._apply(provider_with_env, managed, self._yaml("f2"))
        assert result["released_resources"] == [{"resource_type": "unbound.forwards", "name": "f1"}]

    def test_released_when_last_entry_removed(self, provider_with_env: MagicMock) -> None:
        managed = _managed(("unbound.forwards", "f1"))
        result = self._apply(provider_with_env, managed, [])
        assert result["released_resources"] == [{"resource_type": "unbound.forwards", "name": "f1"}]

    def test_nothing_released_when_all_still_in_yaml(self, provider_with_env: MagicMock) -> None:
        managed = _managed(("unbound.forwards", "f1"))
        result = self._apply(provider_with_env, managed, self._yaml("f1"))
        assert "released_resources" not in result

    def test_no_release_in_add_only_or_filtered_mode(self, provider_with_env: MagicMock) -> None:
        managed = _managed(("unbound.forwards", "f1"), ("unbound.forwards", "f2"))
        add_only = self._apply(provider_with_env, managed, self._yaml("f2"), add_only=True)
        filtered = self._apply(
            provider_with_env, managed, self._yaml("f2"), target_resources=["f2"]
        )
        assert "released_resources" not in add_only
        assert "released_resources" not in filtered

    def test_no_release_for_unscoped_manager(self, provider_with_env: MagicMock) -> None:
        managed = _managed(("unbound.forwards", "f1"))
        result = self._apply(provider_with_env, managed, self._yaml("f2"), scope=None)
        assert "released_resources" not in result

    def test_no_release_on_failure(self, provider_with_env: MagicMock) -> None:
        cls, inst = _scoped_manager("managed_set")
        inst.apply.side_effect = RuntimeError("boom")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        managed = _managed(("unbound.forwards", "f1"))
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)
        assert result["success"] is False
        assert "released_resources" not in result


class TestUnmanagedSummary:
    """The plan summary reports live objects kept because they are unmanaged (#1256)."""

    def test_summary_appends_unmanaged_count(self) -> None:
        diff = Diff(unmanaged=[MagicMock(), MagicMock()])
        summary = OPNsenseDirectRunner._format_plan_summary(
            "interfaces.vlans", diff, add_only=False
        )
        assert summary == (
            "interfaces.vlans: 0 to add, 0 to update, 0 to delete, 0 locked, 2 unmanaged (kept)."
        )

    def test_summary_unchanged_without_unmanaged(self) -> None:
        summary = OPNsenseDirectRunner._format_plan_summary(
            "interfaces.vlans", Diff(), add_only=False
        )
        assert summary == "interfaces.vlans: 0 to add, 0 to update, 0 to delete, 0 locked."

    def test_unmanaged_does_not_count_as_a_change(self) -> None:
        assert Diff(unmanaged=[MagicMock()]).is_empty is True


class TestUnresolvedManagedRowsAreNotReleased:
    """Managed rows a manager could not resolve stay managed and are retried (#1256)."""

    def _apply(
        self, provider: MagicMock, managed: dict[str, list[ResourceConfig]], unresolved: Any
    ) -> Any:
        cls, inst = _scoped_manager("managed_set")
        inst.apply.return_value = {
            "success": True,
            "resources_created": 0,
            "resources_updated": 0,
            "resources_deleted": 0,
            "resource_outcomes": [],
            "unresolved_managed": unresolved,
        }
        provider.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            return OPNsenseDirectRunner().apply(provider, managed_resources=managed)

    def test_unresolved_name_is_excluded_and_resolved_absent_name_is_released(
        self, provider_with_env: MagicMock
    ) -> None:
        managed = _managed(("unbound.forwards", "stuck"), ("unbound.forwards", "gone"))
        result = self._apply(provider_with_env, managed, ["stuck"])
        assert result["released_resources"] == [
            {"resource_type": "unbound.forwards", "name": "gone"}
        ]

    def test_nothing_released_when_every_name_is_unresolved(
        self, provider_with_env: MagicMock
    ) -> None:
        managed = _managed(("unbound.forwards", "stuck"))
        result = self._apply(provider_with_env, managed, ["stuck"])
        assert "released_resources" not in result

    def test_missing_or_malformed_report_releases_as_before(
        self, provider_with_env: MagicMock
    ) -> None:
        managed = _managed(("unbound.forwards", "gone"))
        result = self._apply(provider_with_env, managed, MagicMock())
        assert [r["name"] for r in result["released_resources"]] == ["gone"]


class TestNeedsManagedDispatch:
    """``needs_managed_dispatch`` tells the orchestrator to run with no YAML (#1260)."""

    def test_true_for_scoped_type_with_managed_rows(self, provider_with_env: MagicMock) -> None:
        cls, _ = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}

        managed = _managed(("unbound.forwards", "f1"))

        assert OPNsenseDirectRunner().needs_managed_dispatch(provider_with_env, managed) is True

    def test_false_for_type_without_delete_scope(self, provider_with_env: MagicMock) -> None:
        cls, _ = _scoped_manager(None)
        provider_with_env.get_direct_api_resource_types.return_value = {"system.tuning": cls}

        managed = _managed(("system.tuning", "t1"))

        assert OPNsenseDirectRunner().needs_managed_dispatch(provider_with_env, managed) is False

    def test_false_for_other_provider(self, provider_with_env: MagicMock) -> None:
        cls, _ = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        provider_with_env.name = "proxmox"

        managed = _managed(("unbound.forwards", "f1"))

        assert OPNsenseDirectRunner().needs_managed_dispatch(provider_with_env, managed) is False

    def test_false_for_empty_mapping(self, provider_with_env: MagicMock) -> None:
        cls, _ = _scoped_manager("managed_set")
        provider_with_env.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}

        assert OPNsenseDirectRunner().needs_managed_dispatch(provider_with_env, {}) is False


# ---------------------------------------------------------------------------
# Delete phase for kea parents and children (#1264)
# ---------------------------------------------------------------------------

_APPLY_OK = {
    "success": True,
    "resources_created": 0,
    "resources_updated": 0,
    "resources_deleted": 0,
    "resource_outcomes": [],
}


def _phase_manager(
    log: list[str],
    label: str,
    *,
    split: bool,
    dependent_type: str | None = None,
    result: dict[str, Any] | None = None,
) -> tuple[Any, MagicMock]:
    """Build a manager class whose apply/destroy calls are appended to ``log``."""
    instance = MagicMock()

    def _apply(env: str, resources: list[Any], **kwargs: Any) -> dict[str, Any]:
        if kwargs.get("deletes_only"):
            tag = "deletes_only"
        elif kwargs.get("add_only"):
            tag = "add_only"
        else:
            tag = "single"
        log.append(f"{label}.apply({tag})")
        return dict(result or _APPLY_OK)

    def _destroy(env: str, resources: list[Any], **kwargs: Any) -> dict[str, Any]:
        log.append(f"{label}.destroy")
        return {"success": True, "resources_destroyed": 1}

    instance.apply.side_effect = _apply
    instance.destroy.side_effect = _destroy
    cls = MagicMock(return_value=instance)
    cls.DELETE_SCOPE = "managed_set"
    if split:
        cls.SPLIT_DELETE_PHASE = True
    if dependent_type is not None:
        cls.DEPENDENT_RESOURCE_TYPE = dependent_type
    return cls, instance


def _yaml(type_name: str, name: str) -> ResourceConfig:
    return ResourceConfig(name=name, type=type_name, provider="opnsense", config={"name": name})


class TestDeletePhase:
    """Split types delete in reverse table order before the forward pass (#1264)."""

    def _setup(
        self, provider: MagicMock, log: list[str], **overrides: Any
    ) -> tuple[dict[str, MagicMock], list[ResourceConfig]]:
        sub_cls, sub = _phase_manager(
            log, "sub", split=True, dependent_type="kea.dhcp4.reservations", **overrides
        )
        res_cls, res = _phase_manager(log, "res", split=True)
        plain_cls, plain = _phase_manager(log, "plain", split=False)
        provider.get_direct_api_resource_types.return_value = {
            "kea.dhcp4.subnets": sub_cls,
            "kea.dhcp4.reservations": res_cls,
            "other.thing": plain_cls,
        }
        resources = [
            _yaml("kea.dhcp4.subnets", "s"),
            _yaml("kea.dhcp4.reservations", "r"),
            _yaml("other.thing", "o"),
        ]
        return {"sub": sub, "res": res, "plain": plain}, resources

    def test_full_apply_order(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        _, resources = self._setup(provider_with_env, log)
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        assert result["success"] is True
        assert log == [
            "res.apply(deletes_only)",
            "sub.apply(deletes_only)",
            "sub.apply(add_only)",
            "res.apply(add_only)",
            "plain.apply(single)",
        ]

    def _progress_lines(
        self, provider: MagicMock, delete_pass: dict[str, Any], forward_pass: dict[str, Any]
    ) -> list[str]:
        """Run one split type with distinct per-phase results; return its progress lines."""

        def _apply(env: str, resources: list[Any], **kwargs: Any) -> dict[str, Any]:
            return dict(delete_pass if kwargs.get("deletes_only") else forward_pass)

        instance = MagicMock()
        instance.apply.side_effect = _apply
        cls = MagicMock(return_value=instance)
        cls.DELETE_SCOPE = "managed_set"
        cls.SPLIT_DELETE_PHASE = True
        provider.get_direct_api_resource_types.return_value = {"unbound.forwards": cls}
        resources = [_yaml("unbound.forwards", "f")]
        runner = OPNsenseDirectRunner()
        runner.console = MagicMock()
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider, managed_resources={})
        printed = [str(c.args[0]) for c in runner.console.print.call_args_list]
        return [line for line in printed if "unbound.forwards" in line]

    def test_empty_delete_pass_prints_no_progress_line(self, provider_with_env: MagicMock) -> None:
        """A delete pass that deleted nothing is silent; only the forward line prints (#1877)."""
        lines = self._progress_lines(
            provider_with_env,
            {**_APPLY_OK},
            {**_APPLY_OK, "resources_updated": 1},
        )
        assert len(lines) == 1
        assert "applied 0 adds, 1 updates, 0 deletes" in lines[0]
        assert not any("applied 0 adds, 0 updates, 0 deletes" in line for line in lines)

    def test_delete_pass_with_deletions_prints_distinct_line(
        self, provider_with_env: MagicMock
    ) -> None:
        """A delete pass that deleted resources is labelled as the delete pass (#1877)."""
        lines = self._progress_lines(
            provider_with_env,
            {**_APPLY_OK, "resources_deleted": 2},
            {**_APPLY_OK},
        )
        assert any("deleted 2 (delete pass)" in line for line in lines)
        assert not any("applied 0 adds, 0 updates, 2 deletes" in line for line in lines)

    def test_assignment_deletes_before_vlan_delete(self, provider_with_env: MagicMock) -> None:
        """OPNsense refuses to delete an assigned VLAN, so the assignment goes first (#1271)."""
        log: list[str] = []
        vlan_cls, _ = _phase_manager(log, "vlan", split=False)
        asg_cls, _ = _phase_manager(log, "asg", split=True)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": vlan_cls,
            "interfaces.assignments": asg_cls,
        }
        resources = [_yaml("interfaces.vlans", "v"), _yaml("interfaces.assignments", "a")]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        assert result["success"] is True
        assert log == [
            "asg.apply(deletes_only)",
            "vlan.apply(single)",
            "asg.apply(add_only)",
        ]

    def test_radvd_deletes_before_assignment_delete(self, provider_with_env: MagicMock) -> None:
        """A radvd record goes before the assignment it uses, which goes before its VLAN (#1272)."""
        log: list[str] = []
        vlan_cls, _ = _phase_manager(log, "vlan", split=False)
        asg_cls, _ = _phase_manager(log, "asg", split=True)
        radvd_cls, _ = _phase_manager(log, "radvd", split=True)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": vlan_cls,
            "interfaces.assignments": asg_cls,
            "radvd": radvd_cls,
        }
        resources = [
            _yaml("interfaces.vlans", "v"),
            _yaml("interfaces.assignments", "a"),
            _yaml("radvd", "settings"),
        ]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        assert result["success"] is True
        assert log == [
            "radvd.apply(deletes_only)",
            "asg.apply(deletes_only)",
            "vlan.apply(single)",
            "asg.apply(add_only)",
            "radvd.apply(add_only)",
        ]

    def test_non_split_manager_gets_no_deletes_only(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        mocks, resources = self._setup(provider_with_env, log)
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        assert mocks["plain"].apply.call_count == 1
        assert "deletes_only" not in mocks["plain"].apply.call_args.kwargs

    @pytest.mark.parametrize("kwargs", [{"add_only": True}, {"target_resources": ["s", "r"]}])
    def test_add_only_and_filtered_runs_make_one_call(
        self, provider_with_env: MagicMock, kwargs: dict[str, Any]
    ) -> None:
        log: list[str] = []
        _, resources = self._setup(provider_with_env, log)
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().apply(provider_with_env, **kwargs)
        assert not any("deletes_only" in entry for entry in log)
        assert log.count("sub.apply(add_only)") == 1
        assert log.count("res.apply(add_only)") == 1

    def test_split_type_without_yaml_gets_only_the_delete_phase(
        self, provider_with_env: MagicMock
    ) -> None:
        log: list[str] = []
        _, resources = self._setup(provider_with_env, log)
        yaml_without_res = [r for r in resources if r.type != "kea.dhcp4.reservations"]
        managed = _managed(("kea.dhcp4.reservations", "gone"))
        with patch.object(
            OPNsenseDirectRunner, "_load_provider_resources", return_value=yaml_without_res
        ):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)
        assert log == [
            "res.apply(deletes_only)",
            "sub.apply(deletes_only)",
            "sub.apply(add_only)",
            "plain.apply(single)",
        ]
        assert result["released_resources"] == [
            {"resource_type": "kea.dhcp4.reservations", "name": "gone"}
        ]

    def test_release_comes_from_phase_one_and_honours_unresolved(
        self, provider_with_env: MagicMock
    ) -> None:
        log: list[str] = []
        _, resources = self._setup(
            provider_with_env, log, result={**_APPLY_OK, "unresolved_managed": ["kept-sub"]}
        )
        managed = _managed(("kea.dhcp4.subnets", "kept-sub"), ("kea.dhcp4.subnets", "old-sub"))
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)
        assert result["released_resources"] == [
            {"resource_type": "kea.dhcp4.subnets", "name": "old-sub"}
        ]

    def test_counts_are_summed_and_hook_fires_once(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        sub_cls, _ = _phase_manager(
            log, "sub", split=True, result={**_APPLY_OK, "resources_deleted": 1}
        )
        sub_cls.FINALIZATION_HOOK = "kea_reconfigure"
        res_cls, _ = _phase_manager(
            log, "res", split=True, result={**_APPLY_OK, "resources_created": 2}
        )
        res_cls.FINALIZATION_HOOK = "kea_reconfigure"
        provider_with_env.get_direct_api_resource_types.return_value = {
            "kea.dhcp4.subnets": sub_cls,
            "kea.dhcp4.reservations": res_cls,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"kea_reconfigure": hook}
        resources = [_yaml("kea.dhcp4.subnets", "s"), _yaml("kea.dhcp4.reservations", "r")]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        # sub: 1 delete in each of its two calls; res: 2 creates in each of its two calls.
        assert result["resources_deleted"] == 2
        assert result["resources_created"] == 4
        hook.assert_called_once_with("test-env")

    def test_phase_one_failure_skips_phase_two(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        mocks, resources = self._setup(provider_with_env, log)
        mocks["res"].apply.side_effect = RuntimeError("boom")
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        assert result["success"] is False
        assert "boom" in result["error"]
        assert log == []

    def test_plain_magicmock_class_is_not_split(self) -> None:
        assert OPNsenseDirectRunner._splits_deletes(MagicMock()) is False

    def test_apply_prints_manager_warnings(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        _, resources = self._setup(
            provider_with_env, log, result={**_APPLY_OK, "warnings": ["not deleting x"]}
        )
        runner = OPNsenseDirectRunner()
        runner.console = MagicMock()
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env, managed_resources={})
        printed = [str(c.args[0]) for c in runner.console.print.call_args_list]
        assert any("[yellow]" in line and "not deleting x" in line for line in printed)

    def test_plan_prints_diff_warnings_and_counts_blocked(
        self, provider_with_env: MagicMock
    ) -> None:
        diff = Diff()
        diff.blocked = [("u", "192.0.2.0/24", ["aa:bb 192.0.2.5"])]  # type: ignore[attr-defined]
        diff.warnings = ["not deleting y"]  # type: ignore[attr-defined]
        cls, _ = _scoped_manager("managed_set", diff=diff)
        provider_with_env.get_direct_api_resource_types.return_value = {"kea.dhcp4.subnets": cls}
        runner = OPNsenseDirectRunner()
        runner.console = MagicMock()
        with patch.object(
            OPNsenseDirectRunner,
            "_load_provider_resources",
            return_value=[_yaml("kea.dhcp4.subnets", "s")],
        ):
            result = runner.plan(provider_with_env, managed_resources={})
        assert "1 blocked (kept)." in result["changes_summary"]
        printed = [str(c.args[0]) for c in runner.console.print.call_args_list]
        assert any("[yellow]" in line and "not deleting y" in line for line in printed)

    def test_dependent_kwargs_only_for_managers_with_the_marker(
        self, provider_with_env: MagicMock
    ) -> None:
        log: list[str] = []
        mocks, resources = self._setup(provider_with_env, log)
        managed = _managed(("kea.dhcp4.reservations", "old"))
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().apply(provider_with_env, managed_resources=managed)
            sub_kwargs = mocks["sub"].apply.call_args.kwargs
            assert [r.name for r in sub_kwargs["dependent_resources"]] == ["r"]
            assert [r.name for r in sub_kwargs["managed_dependent_resources"]] == ["old"]
            assert "dependent_resources" not in mocks["res"].apply.call_args.kwargs
            assert "dependent_resources" not in mocks["plain"].apply.call_args.kwargs
            # Without a managed set only the YAML slice is passed.
            mocks["sub"].apply.reset_mock()
            OPNsenseDirectRunner().apply(provider_with_env)
            assert "managed_dependent_resources" not in mocks["sub"].apply.call_args.kwargs
            assert "dependent_resources" in mocks["sub"].apply.call_args.kwargs

    def test_destroy_order(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        _, resources = self._setup(provider_with_env, log)
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().destroy(provider_with_env)
        assert result["success"] is True
        assert log == ["res.destroy", "sub.destroy", "plain.destroy"]


class TestTupleSiblingTypes:
    """``SIBLING_RESOURCE_TYPE`` may be a tuple of types (#790)."""

    class _Multi:
        SIBLING_RESOURCE_TYPE = ("kea.dhcp4.subnets", "interfaces.vlans")
        DELETE_SCOPE = "managed_set"

    def test_tuple_slices_every_listed_type(self) -> None:
        all_resources = [
            _kea_subnet("lan-dhcp"),
            _vlan_resource("v1", "igb0", 10),
            _kea_reservation("server1"),
        ]
        sibling = OPNsenseDirectRunner._sibling_resources_for(self._Multi, all_resources)
        assert sibling is not None
        assert {r.name for r in sibling} == {"lan-dhcp", "v1"}

    def test_managed_siblings_concatenate_across_types(self) -> None:
        managed = _managed(("kea.dhcp4.subnets", "a"), ("interfaces.vlans", "b"), ("other", "c"))
        kwargs = OPNsenseDirectRunner()._managed_kwargs("x", self._Multi, managed)
        assert {r.name for r in kwargs["managed_sibling_resources"]} == {"a", "b"}

    def test_str_none_and_malformed_values_are_unchanged(self) -> None:
        class _Str:
            SIBLING_RESOURCE_TYPE = "kea.dhcp4.subnets"

        class _Empty:
            SIBLING_RESOURCE_TYPE = ()

        class _Bad:
            SIBLING_RESOURCE_TYPE = ("kea.dhcp4.subnets", 3)

        resources = [_kea_subnet("lan-dhcp")]
        assert OPNsenseDirectRunner._sibling_types(_Str) == ("kea.dhcp4.subnets",)
        assert OPNsenseDirectRunner._sibling_resources_for(_Empty, resources) is None
        assert OPNsenseDirectRunner._sibling_resources_for(_Bad, resources) is None
        assert OPNsenseDirectRunner._sibling_resources_for(object, resources) is None


class TestAcmeclientHookCoalescing:
    """Two ACME managers that change state fire ``acmeclient_reconfigure`` once (#790)."""

    def test_multi_type_apply_fires_the_shared_hook_once(
        self, provider_with_env: MagicMock
    ) -> None:
        resources = [
            ResourceConfig(name=n, type=t, provider="opnsense", config={})
            for n, t in (("a", "acmeclient.accounts"), ("c", "acmeclient.certs"))
        ]
        accounts, _ = _hook_manager(hook_key="acmeclient_reconfigure", created=1)
        certs, _ = _hook_manager(hook_key="acmeclient_reconfigure", updated=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "acmeclient.accounts": accounts,
            "acmeclient.certs": certs,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"acmeclient_reconfigure": hook}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().apply(provider_with_env)
        hook.assert_called_once_with("test-env")


class TestTailscaleHookCoalescing:
    """Two Tailscale managers that change state fire ``tailscale_reconfigure`` once (#787)."""

    def test_multi_type_apply_fires_the_shared_hook_once(
        self, provider_with_env: MagicMock
    ) -> None:
        resources = [
            ResourceConfig(name=n, type=t, provider="opnsense", config={})
            for n, t in (("a", "tailscale.settings"), ("s", "tailscale.subnets"))
        ]
        settings, _ = _hook_manager(hook_key="tailscale_reconfigure", updated=1)
        subnets, _ = _hook_manager(hook_key="tailscale_reconfigure", created=1)
        provider_with_env.get_direct_api_resource_types.return_value = {
            "tailscale.settings": settings,
            "tailscale.subnets": subnets,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"tailscale_reconfigure": hook}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            OPNsenseDirectRunner().apply(provider_with_env)
        hook.assert_called_once_with("test-env")


# ---------------------------------------------------------------------------
# Version-gated types and a firmware update in the same run (#1458)
# ---------------------------------------------------------------------------

_GATED_ERROR = "opnsense resource type 'firewall.source_nat' needs X, which 26.1.6 does not serve"


def _gated_setup(
    provider: MagicMock,
    *,
    update: Any,
    calls: list[str],
    gated_apply_raises_until_updated: bool = False,
    unsupported_after_update: bool = False,
) -> tuple[dict[str, MagicMock], list[ResourceConfig]]:
    """Dispatch table with a gated type listed before ``system.firmware``."""
    state = {"updated": False}
    managers: dict[str, MagicMock] = {}
    table: dict[str, Any] = {}
    resources: list[ResourceConfig] = []
    for type_name in ("firewall.source_nat", "system.firmware", "interfaces.vlans"):
        instance = MagicMock()
        instance.plan.return_value = Diff()

        def _apply(*_a: Any, _t: str = type_name, **_k: Any) -> dict[str, Any]:
            if _t == "system.firmware":
                state["updated"] = True
            if (
                _t == "firewall.source_nat"
                and gated_apply_raises_until_updated
                and not state["updated"]
            ):
                calls.append(f"{_t}:raised")
                raise UnsupportedVersionError("firewall.source_nat needs OPNsense 26.1 or later")
            calls.append(_t)
            return {"resources_created": 0, "resources_updated": 0, "resources_deleted": 0}

        instance.apply.side_effect = _apply
        managers[type_name] = instance
        table[type_name] = MagicMock(return_value=instance)
        config: dict[str, Any] = {}
        if type_name == "system.firmware" and update is not None:
            config["update"] = update
        resources.append(
            ResourceConfig(name=type_name, type=type_name, provider="opnsense", config=config)
        )
    provider.get_direct_api_resource_types.return_value = table

    def _hook(_env: str, types: list[str]) -> dict[str, list[str]]:
        gated = "firewall.source_nat" in types and (
            not state["updated"] or unsupported_after_update
        )
        return {"errors": [_GATED_ERROR] if gated else [], "warnings": []}

    provider.check_endpoint_support.side_effect = _hook
    return managers, resources


class TestVersionGatedDeferral:
    """A version-gated type waits for ``system.firmware`` with ``update: true`` (#1458)."""

    def _plan(self, provider: MagicMock, resources: list[ResourceConfig]) -> Any:
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return OPNsenseDirectRunner().plan(provider)

    def _apply(self, provider: MagicMock, resources: list[ResourceConfig]) -> Any:
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return OPNsenseDirectRunner().apply(provider)

    def test_plan_defers_unsupported_type_when_update_is_set(
        self, provider_with_env: MagicMock
    ) -> None:
        managers, resources = _gated_setup(provider_with_env, update=True, calls=[])
        result = self._plan(provider_with_env, resources)
        assert result["success"] is True
        assert (
            "firewall.source_nat: deferred until the firmware update" in result["changes_summary"]
        )
        managers["firewall.source_nat"].plan.assert_not_called()
        managers["system.firmware"].plan.assert_called_once()
        managers["interfaces.vlans"].plan.assert_called_once()

    def test_plan_fails_as_before_without_update(self, provider_with_env: MagicMock) -> None:
        managers, resources = _gated_setup(provider_with_env, update=None, calls=[])
        result = self._plan(provider_with_env, resources)
        assert result["success"] is False
        assert _GATED_ERROR in result["error"]
        managers["interfaces.vlans"].plan.assert_not_called()

    def test_plan_fails_when_update_is_false(self, provider_with_env: MagicMock) -> None:
        _, resources = _gated_setup(provider_with_env, update=False, calls=[])
        result = self._plan(provider_with_env, resources)
        assert result["success"] is False
        assert _GATED_ERROR in result["error"]

    def test_plan_defers_a_type_whose_manager_reports_an_old_version(
        self, provider_with_env: MagicMock
    ) -> None:
        managers, resources = _gated_setup(provider_with_env, update=True, calls=[])
        provider_with_env.check_endpoint_support.side_effect = None
        provider_with_env.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        managers["firewall.source_nat"].plan.side_effect = UnsupportedVersionError("old box")
        result = self._plan(provider_with_env, resources)
        assert result["success"] is True
        assert "firewall.source_nat: deferred" in result["changes_summary"]

    def test_plan_fails_on_manager_version_error_without_update(
        self, provider_with_env: MagicMock
    ) -> None:
        managers, resources = _gated_setup(provider_with_env, update=None, calls=[])
        provider_with_env.check_endpoint_support.side_effect = None
        provider_with_env.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        managers["firewall.source_nat"].plan.side_effect = UnsupportedVersionError("old box")
        result = self._plan(provider_with_env, resources)
        assert result["success"] is False
        assert "old box" in result["error"]

    def test_plan_does_not_defer_an_unsupported_firmware_type(
        self, provider_with_env: MagicMock
    ) -> None:
        _, resources = _gated_setup(provider_with_env, update=True, calls=[])
        provider_with_env.check_endpoint_support.side_effect = lambda _e, types: {
            "errors": ["firmware unsupported"] if "system.firmware" in types else [],
            "warnings": [],
        }
        result = self._plan(provider_with_env, resources)
        assert result["success"] is False
        assert "firmware unsupported" in result["error"]

    def test_apply_runs_deferred_type_after_the_firmware_update(
        self, provider_with_env: MagicMock
    ) -> None:
        calls: list[str] = []
        _, resources = _gated_setup(provider_with_env, update=True, calls=calls)
        result = self._apply(provider_with_env, resources)
        assert result["success"] is True
        assert calls == ["interfaces.vlans", "system.firmware", "firewall.source_nat"]

    def test_apply_fails_when_still_unsupported_after_the_update(
        self, provider_with_env: MagicMock
    ) -> None:
        calls: list[str] = []
        _, resources = _gated_setup(
            provider_with_env, update=True, calls=calls, unsupported_after_update=True
        )
        result = self._apply(provider_with_env, resources)
        assert result["success"] is False
        assert _GATED_ERROR in result["error"]
        assert "firewall.source_nat" not in calls

    def test_apply_retries_a_type_the_manager_rejected_before_the_update(
        self, provider_with_env: MagicMock
    ) -> None:
        calls: list[str] = []
        _, resources = _gated_setup(
            provider_with_env, update=True, calls=calls, gated_apply_raises_until_updated=True
        )
        provider_with_env.check_endpoint_support.side_effect = None
        provider_with_env.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        result = self._apply(provider_with_env, resources)
        assert result["success"] is True
        # The firmware update now runs before source_nat (#1458), so it is no longer
        # rejected first; the retry path only matters for a type listed ahead of it.
        assert calls == ["interfaces.vlans", "system.firmware", "firewall.source_nat"]

    def test_apply_reports_the_manager_error_when_still_rejected(
        self, provider_with_env: MagicMock
    ) -> None:
        managers, resources = _gated_setup(provider_with_env, update=True, calls=[])
        provider_with_env.check_endpoint_support.side_effect = None
        provider_with_env.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        managers["firewall.source_nat"].apply.side_effect = UnsupportedVersionError("still old")
        result = self._apply(provider_with_env, resources)
        assert result["success"] is False
        assert "still old" in result["error"]

    def test_apply_without_update_keeps_table_order_and_checks_nothing(
        self, provider_with_env: MagicMock
    ) -> None:
        calls: list[str] = []
        _, resources = _gated_setup(provider_with_env, update=None, calls=calls)
        result = self._apply(provider_with_env, resources)
        assert result["success"] is True
        assert calls == ["firewall.source_nat", "system.firmware", "interfaces.vlans"]
        provider_with_env.check_endpoint_support.assert_not_called()

    def test_apply_without_update_fails_on_manager_version_error(
        self, provider_with_env: MagicMock
    ) -> None:
        managers, resources = _gated_setup(provider_with_env, update=None, calls=[])
        managers["firewall.source_nat"].apply.side_effect = UnsupportedVersionError("old box")
        result = self._apply(provider_with_env, resources)
        assert result["success"] is False
        assert "old box" in result["error"]
        managers["system.firmware"].apply.assert_not_called()


# ---------------------------------------------------------------------------
# Forward order with a firmware update: gateway step, firmware, the rest (#1458)
# ---------------------------------------------------------------------------

_TABLE_ORDER = (
    "firewall.aliases",
    "firewall.rules",
    "routing.gateways",
    "system.firmware",
    "interfaces.assignments",
    "interfaces.vlans",
    "firewall.source_nat",
)


def _ordered_setup(
    provider: MagicMock,
    types: tuple[str, ...],
    *,
    update: Any,
    calls: list[str],
    deletes: list[str] | None = None,
) -> list[ResourceConfig]:
    """Dispatch table in ``types`` order; every manager records its apply (and delete) call."""
    table: dict[str, Any] = {}
    resources: list[ResourceConfig] = []
    for type_name in types:
        instance = MagicMock()
        instance.plan.return_value = Diff()

        def _apply(*_a: Any, _t: str = type_name, **kw: Any) -> dict[str, Any]:
            if kw.get("deletes_only") and deletes is not None:
                deletes.append(_t)
            else:
                calls.append(_t)
            return {"resources_created": 0, "resources_updated": 0, "resources_deleted": 0}

        instance.apply.side_effect = _apply
        table[type_name] = MagicMock(return_value=instance)
        config: dict[str, Any] = {}
        if type_name == "system.firmware" and update is not None:
            config["update"] = update
        resources.append(
            ResourceConfig(name=type_name, type=type_name, provider="opnsense", config=config)
        )
    provider.get_direct_api_resource_types.return_value = table
    provider.check_endpoint_support.return_value = {"errors": [], "warnings": []}
    return resources


class TestForwardOrderWithFirmwareUpdate:
    """``system.firmware`` with ``update: true`` runs the gateway step first (#1458)."""

    def _apply(self, provider: MagicMock, resources: list[ResourceConfig]) -> Any:
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return OPNsenseDirectRunner().apply(provider)

    def test_update_orders_gateway_step_then_firmware_then_table_order(
        self, provider_with_env: MagicMock
    ) -> None:
        calls: list[str] = []
        resources = _ordered_setup(provider_with_env, _TABLE_ORDER, update=True, calls=calls)
        assert self._apply(provider_with_env, resources)["success"] is True
        assert calls == [
            "interfaces.vlans",
            "interfaces.assignments",
            "routing.gateways",
            "system.firmware",
            "firewall.aliases",
            "firewall.rules",
            "firewall.source_nat",
        ]

    def test_without_update_keeps_table_order(self, provider_with_env: MagicMock) -> None:
        calls: list[str] = []
        resources = _ordered_setup(provider_with_env, _TABLE_ORDER, update=None, calls=calls)
        assert self._apply(provider_with_env, resources)["success"] is True
        assert calls == list(_TABLE_ORDER)

    def test_update_false_keeps_table_order(self, provider_with_env: MagicMock) -> None:
        calls: list[str] = []
        resources = _ordered_setup(provider_with_env, _TABLE_ORDER, update=False, calls=calls)
        assert self._apply(provider_with_env, resources)["success"] is True
        assert calls == list(_TABLE_ORDER)

    def test_update_with_only_some_pre_firmware_types(self, provider_with_env: MagicMock) -> None:
        calls: list[str] = []
        types = ("firewall.rules", "routing.gateways", "system.firmware", "firewall.aliases")
        resources = _ordered_setup(provider_with_env, types, update=True, calls=calls)
        assert self._apply(provider_with_env, resources)["success"] is True
        assert calls == [
            "routing.gateways",
            "system.firmware",
            "firewall.rules",
            "firewall.aliases",
        ]

    def test_update_orders_deferred_type_last(self, provider_with_env: MagicMock) -> None:
        calls: list[str] = []
        types = ("firewall.source_nat", "firewall.rules", "routing.gateways", "system.firmware")
        resources = _ordered_setup(provider_with_env, types, update=True, calls=calls)
        state = {"updated": False}
        inner = provider_with_env.get_direct_api_resource_types.return_value
        for name, factory in inner.items():
            real = factory.return_value.apply.side_effect

            def _wrapped(*a: Any, _n: str = name, _real: Any = real, **k: Any) -> Any:
                if _n == "system.firmware":
                    state["updated"] = True
                return _real(*a, _t=_n, **k)

            factory.return_value.apply.side_effect = _wrapped

        def _hook(_env: str, in_scope: list[str]) -> dict[str, list[str]]:
            gated = "firewall.source_nat" in in_scope and not state["updated"]
            return {"errors": ["source_nat gated"] if gated else [], "warnings": []}

        provider_with_env.check_endpoint_support.side_effect = _hook
        assert self._apply(provider_with_env, resources)["success"] is True
        assert calls == [
            "routing.gateways",
            "system.firmware",
            "firewall.rules",
            "firewall.source_nat",
        ]

    def test_delete_pass_order_is_unchanged_with_update(self, provider_with_env: MagicMock) -> None:
        calls: list[str] = []
        deletes: list[str] = []
        resources = _ordered_setup(
            provider_with_env, _TABLE_ORDER, update=True, calls=calls, deletes=deletes
        )
        for factory in provider_with_env.get_direct_api_resource_types.return_value.values():
            factory.splits_deletes = True
        with patch.object(OPNsenseDirectRunner, "_splits_deletes", return_value=True):
            assert self._apply(provider_with_env, resources)["success"] is True
        assert deletes == list(reversed(_TABLE_ORDER))


# ---------------------------------------------------------------------------
# Management address cutover (#1903)
# ---------------------------------------------------------------------------


def _cutover_manager(
    log: list[str],
    label: str,
    *,
    cutover: bool = False,
    after: bool = False,
    pending: bool = True,
    cutover_error: str | None = None,
    check_error: str | None = None,
    hook_key: str | None = None,
) -> tuple[Any, MagicMock]:
    """Manager class recording every call; ``cutover`` adds find/apply_cutover."""
    instance = MagicMock()

    def _apply(env: str, resources: list[Any], **kwargs: Any) -> dict[str, Any]:
        log.append(f"{label}.apply({'deletes_only' if kwargs.get('deletes_only') else 'fwd'})")
        return {"resources_created": 0, "resources_updated": 1, "resources_deleted": 0}

    def _find(env: str, resources: list[Any], **kwargs: Any) -> Any:
        log.append(f"{label}.find_cutover")
        if check_error is not None:
            raise RuntimeError(check_error)
        return object() if pending else None

    def _apply_cutover(env: str, resources: list[Any], **kwargs: Any) -> dict[str, Any]:
        log.append(f"{label}.apply_cutover")
        if cutover_error is not None:
            raise RuntimeError(cutover_error)
        return {"resources_created": 0, "resources_updated": 1, "resources_deleted": 0}

    instance.apply.side_effect = _apply
    instance.find_cutover.side_effect = _find
    instance.apply_cutover.side_effect = _apply_cutover
    cls = MagicMock(return_value=instance)
    cls.DELETE_SCOPE = "managed_set"
    cls.SPLIT_DELETE_PHASE = True
    if cutover:
        cls.CUTOVER = True
    if after:
        cls.AFTER_ADDRESS_CUTOVER = True
    if hook_key:
        cls.FINALIZATION_HOOK = hook_key
    return cls, instance


class TestAddressCutoverOrder:
    def _run(
        self,
        provider: MagicMock,
        log: list[str],
        *,
        assignments: dict[str, Any] | None = None,
        extra_resources: list[ResourceConfig] | None = None,
        vips_after: bool = True,
        with_openvpn: bool = False,
    ) -> Any:
        ifa_cls, _ = _cutover_manager(log, "ifa", cutover=True, **(assignments or {}))
        vip_cls, _ = _cutover_manager(log, "vip", after=vips_after, hook_key="vip_hook")
        provider.get_direct_api_resource_types.return_value = {
            "interfaces.assignments": ifa_cls,
            "interfaces.virtual_ips": vip_cls,
        }
        if with_openvpn:
            ovpn_cls, _ = _cutover_manager(
                log, "ovpn", after=OpenVpnInstanceManager.AFTER_ADDRESS_CUTOVER
            )
            provider.get_direct_api_resource_types.return_value["openvpn.instances"] = ovpn_cls
            extra_resources = [*(extra_resources or []), _yaml("openvpn.instances", "vpn")]
        provider.get_finalization_hooks.return_value = {
            "vip_hook": lambda _env: log.append("finalization")
        }

        def _post(_env: str, _changed: bool) -> str:
            log.append("post")
            return "x"

        provider.post_apply_hook.side_effect = _post
        provider.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        resources = [
            _yaml("interfaces.assignments", "lan"),
            _yaml("interfaces.virtual_ips", "vip1"),
            *(extra_resources or []),
        ]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return OPNsenseDirectRunner().apply(provider, managed_resources={})

    def test_order_with_pending_cutover(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        result = self._run(provider_with_env, log)
        assert result["success"] is True
        assert log == [
            "ifa.find_cutover",
            "vip.apply(deletes_only)",
            "ifa.apply(deletes_only)",
            "ifa.apply(fwd)",
            "ifa.apply_cutover",
            "vip.apply(fwd)",
            "finalization",
            "post",
        ]

    def test_openvpn_instances_follow_vips_after_the_cutover(
        self, provider_with_env: MagicMock
    ) -> None:
        log: list[str] = []
        result = self._run(provider_with_env, log, with_openvpn=True)
        assert result["success"] is True
        assert log.index("ifa.apply_cutover") < log.index("vip.apply(fwd)")
        assert log.index("vip.apply(fwd)") < log.index("ovpn.apply(fwd)")

    def test_without_pending_cutover_vips_keep_table_position(
        self, provider_with_env: MagicMock
    ) -> None:
        log: list[str] = []
        result = self._run(provider_with_env, log, assignments={"pending": False})
        assert result["success"] is True
        assert log == [
            "ifa.find_cutover",
            "vip.apply(deletes_only)",
            "ifa.apply(deletes_only)",
            "ifa.apply(fwd)",
            "vip.apply(fwd)",
            "finalization",
            "post",
        ]

    def test_find_cutover_error_fails_before_any_write(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        result = self._run(provider_with_env, log, assignments={"check_error": "use the option"})
        assert result["success"] is False
        assert "use the option" in result["error"]
        assert log == ["ifa.find_cutover"]

    def test_cutover_failure_skips_vips_and_post_apply(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        result = self._run(provider_with_env, log, assignments={"cutover_error": "no answer"})
        assert result["success"] is False
        assert "no answer" in result["error"]
        assert "vip.apply(fwd)" not in log
        assert "post" not in log
        provider_with_env.post_apply_hook.assert_not_called()

    def test_cutover_result_is_counted(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        result = self._run(provider_with_env, log)
        # ifa forward + ifa cutover + vip forward each report one update (deletes report one too)
        assert result["resources_updated"] >= 3


class TestAddressCutoverWithFirmwareUpdate:
    def test_firmware_is_skipped_and_cutover_runs(self, provider_with_env: MagicMock) -> None:
        log: list[str] = []
        ifa_cls, _ = _cutover_manager(log, "ifa", cutover=True)
        fw_cls, _ = _cutover_manager(log, "fw")
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.assignments": ifa_cls,
            "system.firmware": fw_cls,
        }
        provider_with_env.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        resources = [
            _yaml("interfaces.assignments", "lan"),
            ResourceConfig(
                name="fw", type="system.firmware", provider="opnsense", config={"update": True}
            ),
        ]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        # update: true is a standing setting, so refusing would block every cutover; the
        # firmware type is left out of this run instead and runs on the next apply.
        assert result["success"] is True
        assert not any(entry.startswith("fw.") for entry in log)
        assert "ifa.apply_cutover" in log


def test_plan_summary_appends_cutover_note() -> None:
    diff = SimpleNamespace(
        adds=[],
        updates=[object()],
        deletes=[],
        locked=[],
        cutover_note="lan: 192.0.2.1/24 -> 198.51.100.1/24 last (management address cutover)",
    )
    summary = OPNsenseDirectRunner._format_plan_summary(
        "interfaces.assignments", diff, add_only=False
    )
    assert summary.endswith("(management address cutover)")
    assert "1 to update" in summary


class TestMovedDhcpClients:
    """Moved DHCP clients and the lease-check flag are folded into the ApplyResult (#2000)."""

    _client: ClassVar[dict[str, Any]] = {
        "mac": "02:00:00:00:00:01",
        "address": "192.0.2.50",
        "hostname": "host-a",
        "subnet": "192.0.2.0/24",
        "new_subnet": "198.51.100.0/24",
        "interface": "opt1",
        "restart": True,
    }

    def _apply(
        self, provider_with_env: MagicMock, *, check: bool, created: int, moved: list[Any]
    ) -> dict[str, Any]:
        manager_cls, instance = _hook_manager(hook_key=None, created=created)
        instance.apply.return_value = {**instance.apply.return_value, "moved_dhcp_clients": moved}
        manager_cls.DHCP_LEASE_CHECK = check
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": manager_cls
        }
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return dict(OPNsenseDirectRunner().apply(provider_with_env))

    def test_clients_and_check_flag_are_aggregated(self, provider_with_env: MagicMock) -> None:
        result = self._apply(provider_with_env, check=True, created=1, moved=[self._client])
        assert result["moved_dhcp_clients"] == [self._client]
        assert result["dhcp_lease_check"] is True

    def test_flag_absent_when_no_check_manager_mutated(self, provider_with_env: MagicMock) -> None:
        result = self._apply(provider_with_env, check=True, created=0, moved=[])
        assert "dhcp_lease_check" not in result
        assert "moved_dhcp_clients" not in result

    def test_flag_absent_for_a_manager_without_the_check(
        self, provider_with_env: MagicMock
    ) -> None:
        result = self._apply(provider_with_env, check=False, created=1, moved=[])
        assert "dhcp_lease_check" not in result


# ---------------------------------------------------------------------------
# Reloads of written components survive a failed apply (#2033)
# ---------------------------------------------------------------------------


class TestReloadsAfterFailedApply:
    """A failed component never costs the written components their reloads."""

    def _setup(
        self,
        provider: MagicMock,
        *,
        first: dict[str, Any] | None = None,
        second_error: BaseException | None = None,
        first_key: str = "kea_reconfigure",
        second_key: str = "unbound_reconfigure",
        hooks: dict[str, Any] | None = None,
    ) -> dict[str, MagicMock]:
        """Table order: vlans (first) then assignments (second, fails when given an error)."""
        first_cls, _ = _hook_manager(hook_key=first_key, created=1)
        second_cls, second = _hook_manager(hook_key=second_key, created=1)
        if first is not None:
            first_cls.return_value.apply.return_value = first
        if second_error is not None:
            second.apply.side_effect = second_error
        provider.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": first_cls,
            "interfaces.assignments": second_cls,
        }
        mocks = {first_key: MagicMock(), second_key: MagicMock()}
        provider.get_finalization_hooks.return_value = hooks if hooks is not None else mocks
        provider.post_apply_hook.return_value = "synced"
        return mocks

    def _apply(self, provider: MagicMock, **kwargs: Any) -> dict[str, Any]:
        resources = [_vlan_resource("v1", "igb0", 10), _ifa_resource("lan")]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return dict(OPNsenseDirectRunner().apply(provider, **kwargs))

    def test_written_components_reload_and_the_original_error_comes_first(
        self, provider_with_env: MagicMock
    ) -> None:
        mocks = self._setup(provider_with_env, second_error=RuntimeError("rejected"))
        result = self._apply(provider_with_env)
        assert result["success"] is False
        assert result["error"] == "rejected"
        mocks["kea_reconfigure"].assert_called_once_with("test-env")
        # The failed component may be half written: its own reload is not fired.
        mocks["unbound_reconfigure"].assert_not_called()
        assert result["pending_reloads"] == ["post_apply_sync", "unbound_reconfigure"]
        assert result["resources_created"] == 1

    def test_outcomes_of_written_components_are_returned(
        self, provider_with_env: MagicMock
    ) -> None:
        outcome = ResourceOutcome(address="opnsense_vlan.v1", action="create", resource_name="v1")
        self._setup(
            provider_with_env,
            first={
                "resources_created": 1,
                "resources_updated": 0,
                "resources_deleted": 0,
                "resource_outcomes": [outcome],
            },
            second_error=RuntimeError("rejected"),
        )
        result = self._apply(provider_with_env)
        assert result["resource_outcomes"] == [outcome]

    def test_key_shared_with_the_failed_component_is_held_back(
        self, provider_with_env: MagicMock
    ) -> None:
        mocks = self._setup(
            provider_with_env,
            second_error=RuntimeError("rejected"),
            second_key="kea_reconfigure",
        )
        result = self._apply(provider_with_env)
        # The reload would also load what the failed component left half written.
        mocks["kea_reconfigure"].assert_not_called()
        assert "kea_reconfigure" in result["pending_reloads"]

    def test_failure_hook_of_the_failed_component_is_held_back(
        self, provider_with_env: MagicMock
    ) -> None:
        """A failed rule manager reloads by itself but shares the packet filter."""
        mocks = self._setup(
            provider_with_env, first_key="source_nat_apply", second_error=RuntimeError("rejected")
        )
        failing = provider_with_env.get_direct_api_resource_types.return_value[
            "interfaces.assignments"
        ]
        failing.FAILURE_HOOK = "source_nat_apply"
        result = self._apply(provider_with_env)
        mocks["source_nat_apply"].assert_not_called()
        assert "source_nat_apply" in result["pending_reloads"]

    def test_reload_owed_from_an_earlier_apply_waits_for_a_successful_one(
        self, provider_with_env: MagicMock, capsys: pytest.CaptureFixture[str]
    ) -> None:
        mocks = self._setup(provider_with_env, second_error=RuntimeError("rejected"))
        owed = MagicMock()
        mocks["source_nat_apply"] = owed
        result = self._apply(provider_with_env, pending_reloads=["source_nat_apply"])
        owed.assert_not_called()
        mocks["kea_reconfigure"].assert_called_once_with("test-env")
        assert "source_nat_apply" in result["pending_reloads"]
        assert "retrying reload" not in capsys.readouterr().out

    def test_packet_filter_managers_name_the_filter_reload(self) -> None:
        from infrafoundry.providers.opnsense.components.alias import AliasManager
        from infrafoundry.providers.opnsense.components.firewall_rule import FirewallRuleManager
        from infrafoundry.providers.opnsense.components.nat_rule import NATRuleManager
        from infrafoundry.providers.opnsense.components.source_nat import SourceNatManager

        for manager in (AliasManager, FirewallRuleManager, NATRuleManager):
            assert manager.FAILURE_HOOK == SourceNatManager.FINALIZATION_HOOK

    def test_a_failing_reload_is_added_to_the_error_and_the_others_run(
        self, provider_with_env: MagicMock
    ) -> None:
        mocks = self._setup(provider_with_env, second_error=RuntimeError("rejected"))
        mocks["kea_reconfigure"].side_effect = RuntimeError("kea down")
        provider_with_env.get_direct_api_resource_types.return_value[
            "interfaces.assignments"
        ].return_value.apply.side_effect = None
        # Both components written this time; both reloads owed, the first one fails.
        result = self._apply(provider_with_env)
        assert result["success"] is False
        assert result["error"] == "reload kea_reconfigure failed: kea down"
        mocks["unbound_reconfigure"].assert_called_once_with("test-env")
        assert result["pending_reloads"] == ["kea_reconfigure", "post_apply_sync"]
        provider_with_env.post_apply_hook.assert_not_called()

    def test_error_and_reload_error_are_joined_in_that_order(
        self, provider_with_env: MagicMock
    ) -> None:
        mocks = self._setup(provider_with_env, second_error=RuntimeError("rejected"))
        mocks["kea_reconfigure"].side_effect = RuntimeError("kea down")
        result = self._apply(provider_with_env)
        assert result["error"] == "rejected\nreload kea_reconfigure failed: kea down"

    def test_unreachable_firewall_skips_every_reload(self, provider_with_env: MagicMock) -> None:
        import httpx

        mocks = self._setup(provider_with_env, second_error=httpx.ConnectTimeout("timed out"))
        result = self._apply(provider_with_env)
        assert result["success"] is False
        for hook in mocks.values():
            hook.assert_not_called()
        assert result["pending_reloads"] == [
            "kea_reconfigure",
            "post_apply_sync",
            "unbound_reconfigure",
        ]

    def test_a_reload_that_finds_the_firewall_unreachable_ends_the_reloads(
        self, provider_with_env: MagicMock
    ) -> None:
        import httpx

        mocks = self._setup(provider_with_env)
        mocks["kea_reconfigure"].side_effect = httpx.ConnectError("refused")
        result = self._apply(provider_with_env)
        assert result["success"] is False
        mocks["unbound_reconfigure"].assert_not_called()
        assert result["pending_reloads"] == [
            "kea_reconfigure",
            "post_apply_sync",
            "unbound_reconfigure",
        ]

    def test_failed_apply_without_a_write_runs_no_reload_and_owes_nothing(
        self, provider_with_env: MagicMock
    ) -> None:
        first_cls, first = _hook_manager(hook_key="kea_reconfigure", created=0)
        first.apply.side_effect = RuntimeError("rejected")
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.vlans": first_cls
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"kea_reconfigure": hook}
        result = self._apply(provider_with_env)
        assert result["success"] is False
        hook.assert_not_called()
        provider_with_env.post_apply_hook.assert_not_called()
        # Only the failed component's own reload: the partial write may need it.
        assert result["pending_reloads"] == ["kea_reconfigure"]

    def test_success_reports_nothing_owed_and_keeps_the_order(
        self, provider_with_env: MagicMock
    ) -> None:
        order: list[str] = []
        self._setup(
            provider_with_env,
            hooks={
                "kea_reconfigure": lambda _e: order.append("kea"),
                "unbound_reconfigure": lambda _e: order.append("unbound"),
            },
        )
        provider_with_env.post_apply_hook.side_effect = lambda *_a: order.append("post")
        result = self._apply(provider_with_env)
        assert result["success"] is True
        assert result["pending_reloads"] == []
        assert order == ["kea", "unbound", "post"]

    def test_post_apply_hook_failure_returns_a_failed_result_with_outcomes(
        self, provider_with_env: MagicMock
    ) -> None:
        self._setup(provider_with_env)
        provider_with_env.post_apply_hook.side_effect = RuntimeError("sync failed")
        result = self._apply(provider_with_env)
        assert result["success"] is False
        assert result["error"] == "post-apply hook failed: sync failed"
        assert result["resources_created"] == 2
        assert result["pending_reloads"] == ["post_apply_sync"]

    def test_find_cutover_failure_on_an_unreachable_box_skips_owed_reloads(
        self, provider_with_env: MagicMock
    ) -> None:
        import httpx

        log: list[str] = []
        ifa_cls, ifa = _cutover_manager(log, "ifa", cutover=True)
        ifa.find_cutover.side_effect = httpx.ConnectError("refused")
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.assignments": ifa_cls
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"kea_reconfigure": hook}
        resources = [_yaml("interfaces.assignments", "lan")]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(
                provider_with_env, managed_resources={}, pending_reloads=["kea_reconfigure"]
            )
        assert result["success"] is False
        hook.assert_not_called()
        assert result["pending_reloads"] == ["kea_reconfigure"]

    def test_failed_cutover_skips_reloads_and_keeps_them_owed(
        self, provider_with_env: MagicMock
    ) -> None:
        log: list[str] = []
        ifa_cls, _ = _cutover_manager(log, "ifa", cutover=True, cutover_error="no answer")
        vip_cls, _ = _cutover_manager(log, "vip", after=True, hook_key="vip_hook")
        provider_with_env.get_direct_api_resource_types.return_value = {
            "interfaces.assignments": ifa_cls,
            "interfaces.virtual_ips": vip_cls,
        }
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"vip_hook": hook}
        provider_with_env.check_endpoint_support.return_value = {"errors": [], "warnings": []}
        resources = [_yaml("interfaces.assignments", "lan"), _yaml("interfaces.virtual_ips", "v")]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            result = OPNsenseDirectRunner().apply(provider_with_env, managed_resources={})
        assert result["error"] == "no answer"
        hook.assert_not_called()
        assert "vip_hook" in result["pending_reloads"]


class TestOwedReloads:
    """Reloads an earlier failed apply left owed run although nothing changed (#2033)."""

    def _manager(self, provider: MagicMock, created: int = 0) -> None:
        cls, _ = _hook_manager(hook_key="kea_reconfigure", created=created)
        provider.get_direct_api_resource_types.return_value = {"interfaces.vlans": cls}
        provider.post_apply_hook.return_value = "synced"

    def _apply(self, provider: MagicMock, **kwargs: Any) -> dict[str, Any]:
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return dict(OPNsenseDirectRunner().apply(provider, **kwargs))

    def test_owed_reload_and_sync_run_with_no_change(self, provider_with_env: MagicMock) -> None:
        self._manager(provider_with_env)
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"kea_reconfigure": hook}
        result = self._apply(
            provider_with_env, pending_reloads=["kea_reconfigure", "post_apply_sync"]
        )
        assert result["success"] is True
        hook.assert_called_once_with("test-env")
        provider_with_env.post_apply_hook.assert_called_once_with("test-env", True)
        assert result["pending_reloads"] == []

    def test_owed_reload_runs_when_nothing_is_dispatched(
        self, provider_with_env: MagicMock
    ) -> None:
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"kea_reconfigure": hook}
        provider_with_env.get_direct_api_resource_types.return_value = {}
        cls, _ = _hook_manager(hook_key="kea_reconfigure")
        provider_with_env.get_direct_api_resource_types.return_value = {"interfaces.vlans": cls}
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]):
            result = OPNsenseDirectRunner().apply(
                provider_with_env, pending_reloads=["kea_reconfigure"]
            )
        assert result["success"] is True
        hook.assert_called_once_with("test-env")

    def test_nothing_owed_and_nothing_changed_runs_no_reload(
        self, provider_with_env: MagicMock
    ) -> None:
        self._manager(provider_with_env)
        hook = MagicMock()
        provider_with_env.get_finalization_hooks.return_value = {"kea_reconfigure": hook}
        result = self._apply(provider_with_env)
        hook.assert_not_called()
        assert result["pending_reloads"] == []

    def test_owed_reload_that_fails_again_stays_owed(self, provider_with_env: MagicMock) -> None:
        self._manager(provider_with_env)
        provider_with_env.get_finalization_hooks.return_value = {
            "kea_reconfigure": MagicMock(side_effect=RuntimeError("kea down"))
        }
        result = self._apply(provider_with_env, pending_reloads=["kea_reconfigure"])
        assert result["success"] is False
        assert result["pending_reloads"] == ["kea_reconfigure"]

    def test_owed_reloads_are_announced(
        self, provider_with_env: MagicMock, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._manager(provider_with_env)
        provider_with_env.get_finalization_hooks.return_value = {"kea_reconfigure": MagicMock()}
        self._apply(provider_with_env, pending_reloads=["kea_reconfigure"])
        assert "left over from an earlier failed apply" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Lease subnet ID reconcile (#2105)
# ---------------------------------------------------------------------------


class TestLeaseSubnetReconcile:
    """The runner calls the provider's ``reconcile_dhcp_lease_subnets`` hook, warn-only."""

    def _setup(
        self, provider: MagicMock, *, flag: bool = True, created: int = 0
    ) -> tuple[MagicMock, MagicMock]:
        manager_cls, instance = _hook_manager(hook_key=None, created=created)
        manager_cls.LEASE_SUBNET_RECONCILE = flag
        instance.plan.return_value = Diff()
        provider.get_direct_api_resource_types.return_value = {"interfaces.vlans": manager_cls}
        provider.reconcile_dhcp_lease_subnets.return_value = {
            "report": ["lease moved"],
            "warnings": ["careful"],
        }
        return manager_cls, instance

    def _call(self, method: str, provider: MagicMock, **kwargs: Any) -> Any:
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            return getattr(OPNsenseDirectRunner(), method)(provider, **kwargs)

    def test_plan_calls_hook_read_only_and_keeps_result_and_fingerprint(
        self, provider_with_env: MagicMock
    ) -> None:
        self._setup(provider_with_env)
        with_hook = self._call("plan", provider_with_env, plan_key=b"k")
        provider_with_env.reconcile_dhcp_lease_subnets.assert_called_once_with("test-env", False)
        provider_with_env.reconcile_dhcp_lease_subnets.reset_mock()
        provider_with_env.reconcile_dhcp_lease_subnets.return_value = {
            "report": ["a", "b", "c"],
            "warnings": [],
        }
        again = self._call("plan", provider_with_env, plan_key=b"k")
        assert with_hook == again
        assert with_hook.get("has_changes") is False

    def test_plan_skips_without_the_flag_and_when_read_only(
        self, provider_with_env: MagicMock
    ) -> None:
        self._setup(provider_with_env, flag=False)
        self._call("plan", provider_with_env)
        provider_with_env.reconcile_dhcp_lease_subnets.assert_not_called()
        self._setup(provider_with_env, flag=True)
        self._call("plan", provider_with_env, read_only=True)
        provider_with_env.reconcile_dhcp_lease_subnets.assert_not_called()

    def test_no_change_apply_calls_hook_after_finalization_before_post_apply(
        self, provider_with_env: MagicMock
    ) -> None:
        self._setup(provider_with_env, created=0)
        order: list[str] = []

        def _reconcile(*_a: Any) -> dict[str, Any]:
            order.append("reconcile")
            return {}

        def _post(*_a: Any) -> str:
            order.append("post")
            return "x"

        provider_with_env.reconcile_dhcp_lease_subnets.side_effect = _reconcile
        provider_with_env.post_apply_hook.side_effect = _post
        result = self._call("apply", provider_with_env)
        provider_with_env.reconcile_dhcp_lease_subnets.assert_called_once_with("test-env", True)
        assert order == ["reconcile", "post"]
        assert result["success"] is True

    def test_apply_with_changes_runs_after_the_reload_hooks(
        self, provider_with_env: MagicMock
    ) -> None:
        manager_cls, _ = self._setup(provider_with_env, created=1)
        manager_cls.FINALIZATION_HOOK = "my_hook"
        order: list[str] = []

        def _final(_env: str) -> None:
            order.append("finalization")

        def _reconcile(*_a: Any) -> dict[str, Any]:
            order.append("reconcile")
            return {}

        provider_with_env.get_finalization_hooks.return_value = {"my_hook": _final}
        provider_with_env.reconcile_dhcp_lease_subnets.side_effect = _reconcile
        self._call("apply", provider_with_env)
        assert order == ["finalization", "reconcile"]

    def test_apply_does_not_call_after_a_component_failure(
        self, provider_with_env: MagicMock
    ) -> None:
        _, instance = self._setup(provider_with_env, created=1)
        instance.apply.side_effect = RuntimeError("boom")
        result = self._call("apply", provider_with_env)
        assert result["success"] is False
        provider_with_env.reconcile_dhcp_lease_subnets.assert_not_called()

    def test_apply_skips_without_the_flag(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env, flag=False)
        self._call("apply", provider_with_env)
        provider_with_env.reconcile_dhcp_lease_subnets.assert_not_called()

    @pytest.mark.parametrize("outcome", [RuntimeError("boom"), "text", None, ["x"]])
    def test_a_failing_or_odd_hook_leaves_success_true(
        self, provider_with_env: MagicMock, outcome: Any
    ) -> None:
        self._setup(provider_with_env)
        if isinstance(outcome, Exception):
            provider_with_env.reconcile_dhcp_lease_subnets.side_effect = outcome
        else:
            provider_with_env.reconcile_dhcp_lease_subnets.return_value = outcome
        assert self._call("apply", provider_with_env)["success"] is True
        assert self._call("plan", provider_with_env)["success"] is True

    def test_a_provider_without_the_hook_is_a_noop(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        del provider_with_env.reconcile_dhcp_lease_subnets
        assert self._call("apply", provider_with_env)["success"] is True
        assert self._call("plan", provider_with_env)["success"] is True

    def test_report_and_warnings_are_printed_escaped(self, provider_with_env: MagicMock) -> None:
        self._setup(provider_with_env)
        provider_with_env.reconcile_dhcp_lease_subnets.return_value = {
            "report": ["lease [red]x moved"],
            "warnings": ["careful"],
        }
        runner = OPNsenseDirectRunner()
        runner.console = MagicMock()
        resources = [_vlan_resource("v1", "igb0", 10)]
        with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
            runner.apply(provider_with_env)
        printed = " ".join(str(c.args[0]) for c in runner.console.print.call_args_list)
        assert "lease \\[red]x moved" in printed
        assert "careful" in printed


class TestSystemWatchdogDispatch:
    """The watchdog manager is dispatched for a managed row without YAML (#2123)."""

    def test_a_manager_that_raises_gives_a_failed_plan(self, provider_with_env: MagicMock) -> None:
        from infrafoundry.providers.opnsense.components.system_watchdog import (
            SystemWatchdogManager,
        )

        resource = ResourceConfig(
            name="system.watchdog", type="system.watchdog", provider="opnsense", config={}
        )
        provider_with_env.get_direct_api_resource_types.return_value = {
            "system.watchdog": SystemWatchdogManager
        }
        with (
            patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[resource]),
            patch(
                "infrafoundry.providers.opnsense.components.system_watchdog.svc.resolve_target",
                side_effect=RuntimeError("system.watchdog needs SSH to the firewall"),
            ),
        ):
            result = OPNsenseDirectRunner().plan(provider_with_env)

        assert result["success"] is False
        assert "needs SSH" in str(result["error"])

    def test_a_managed_row_without_yaml_dispatches_the_removal(
        self, provider_with_env: MagicMock
    ) -> None:
        from infrafoundry.providers.opnsense.components.system_watchdog import (
            SystemWatchdogManager,
        )

        provider_with_env.get_direct_api_resource_types.return_value = {
            "system.watchdog": SystemWatchdogManager
        }
        managed = _managed(("system.watchdog", "system.watchdog"))
        with (
            patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[]),
            patch(
                "infrafoundry.providers.opnsense.components.system_watchdog.svc.resolve_target",
                return_value="target",
            ),
            patch(
                "infrafoundry.providers.opnsense.components.system_watchdog.svc.read_state",
                return_value=_installed_watchdog_state(),
            ),
        ):
            result = OPNsenseDirectRunner().plan(provider_with_env, managed_resources=managed)

        assert result["has_changes"] is True
        assert "system.watchdog: 0 to add, 0 to update, 1 to delete" in result["changes_summary"]


def _installed_watchdog_state() -> Any:
    from infrafoundry.providers.opnsense.services import system_watchdog as svc

    config = svc.WatchdogConfig()
    return svc.WatchdogState(
        0,
        svc.FileState("file", 0o755, 0, 0, svc.render_check_script()),
        svc.FileState("file", 0o644, 0, 0, svc.render_rc_conf(config)),
        svc.FileState(),
        (svc.watchdog_flags(config),),
    )
