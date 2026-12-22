"""Unit tests for Orchestrator class."""

import os
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, Mock, patch

import pytest

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.events import EventManager, EventType
from infrafoundry.core.exceptions import ResourceFilterError
from infrafoundry.core.health.event_notify import EventNotifier
from infrafoundry.core.orchestrator import Orchestrator, OrchestratorStrictConfig
from infrafoundry.core.policy import PolicyEngine
from infrafoundry.core.provider import ProviderBase
from infrafoundry.core.state import StateManager


class TestOrchestratorInit:
    """Tests for Orchestrator initialization."""

    def test_init_with_defaults(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test initialization with default parameters.

        Runs in a clean cwd: the default root resolves symlinks, and a worktree's
        ``generated`` links to the main checkout's (#1716).
        """
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("INFRAFOUNDRY_OUTPUT_DIR", raising=False)
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path

        orchestrator = Orchestrator(
            config_manager=config_manager,
        )

        assert orchestrator.config_manager == config_manager
        assert orchestrator.output_dir == tmp_path.resolve() / "generated"
        assert isinstance(orchestrator.state_manager, StateManager)
        assert isinstance(orchestrator.event_manager, EventManager)
        assert isinstance(orchestrator.policy_engine, PolicyEngine)
        assert isinstance(orchestrator.event_notifier, EventNotifier)
        assert orchestrator.providers == {}

    def test_event_manager_resolves_handler_env_through_the_config_manager(
        self, tmp_path: Path
    ) -> None:
        """Handler env secret:// values load the environment via the config manager (#1833)."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path

        orchestrator = Orchestrator(config_manager=config_manager, output_dir=tmp_path / "out")

        assert orchestrator.event_manager.env_config_loader == config_manager.load_environment

    def test_init_with_custom_output_dir(self, tmp_path: Path) -> None:
        """Test initialization with custom output directory."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        output_dir = tmp_path / "custom_output"

        orchestrator = Orchestrator(
            config_manager=config_manager,
            output_dir=output_dir,
        )

        assert orchestrator.output_dir == output_dir
        assert output_dir.exists()

    def test_init_with_custom_managers(self, tmp_path: Path) -> None:
        """Test initialization with custom manager instances."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        state_manager = Mock(spec=StateManager)
        state_manager.SessionLocal = Mock()  # Required for AuditLogger initialization
        event_manager = Mock(spec=EventManager)

        orchestrator = Orchestrator(
            config_manager=config_manager,
            state_manager=state_manager,
            event_manager=event_manager,
        )

        assert orchestrator.state_manager == state_manager
        assert orchestrator.event_manager == event_manager

    def test_init_creates_output_directory(self, tmp_path: Path) -> None:
        """Test that initialization creates output directory if it doesn't exist."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        output_dir = tmp_path / "nested" / "output" / "dir"

        assert not output_dir.exists()

        Orchestrator(
            config_manager=config_manager,
            output_dir=output_dir,
        )

        assert output_dir.exists()

    def test_init_sets_current_user(self, tmp_path: Path) -> None:
        """Test that initialization captures current user from environment."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path

        with patch.dict(os.environ, {"USER": "testuser"}):
            orchestrator = Orchestrator(
                config_manager=config_manager,
            )
            assert orchestrator._get_current_user() == "testuser"

    def test_init_fallback_user(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test user fallback when USER env var not set."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path

        monkeypatch.delenv("USER", raising=False)
        monkeypatch.delenv("USERNAME", raising=False)

        orchestrator = Orchestrator(
            config_manager=config_manager,
        )
        assert orchestrator._get_current_user() == "unknown"


class TestOrchestratorNotifications:
    """Tests for the event notifier wiring (#1895)."""

    def test_event_notifier_is_subscribed_to_drift_events(self, tmp_path: Path) -> None:
        """The orchestrator subscribes the event notifier to the events notifiers opt in to."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path

        orchestrator = Orchestrator(config_manager=config_manager, output_dir=tmp_path / "out")

        callbacks = orchestrator.event_manager._callbacks[EventType.DRIFT_DETECTED]
        assert orchestrator.event_notifier.handle in callbacks


class TestOrchestratorProviderManagement:
    """Tests for provider registration and management."""

    def test_register_provider(self, tmp_path: Path) -> None:
        """Test registering a provider."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        provider = Mock(spec=ProviderBase)
        provider.name = "test_provider"

        orchestrator.register_provider(provider)

        assert "test_provider" in orchestrator.providers
        assert orchestrator.providers["test_provider"] == provider

    def test_register_multiple_providers(self, tmp_path: Path) -> None:
        """Test registering multiple providers."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        provider1 = Mock(spec=ProviderBase)
        provider1.name = "proxmox"
        provider2 = Mock(spec=ProviderBase)
        provider2.name = "opnsense"

        orchestrator.register_provider(provider1)
        orchestrator.register_provider(provider2)

        assert len(orchestrator.providers) == 2
        assert orchestrator.providers["proxmox"] == provider1
        assert orchestrator.providers["opnsense"] == provider2

    def test_register_provider_overwrites_existing(self, tmp_path: Path) -> None:
        """Test that registering a provider with same name overwrites."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        provider1 = Mock(spec=ProviderBase)
        provider1.name = "test"
        provider2 = Mock(spec=ProviderBase)
        provider2.name = "test"

        orchestrator.register_provider(provider1)
        orchestrator.register_provider(provider2)

        assert orchestrator.providers["test"] == provider2

    def test_register_provider_applies_strict_snippet_flag(self, tmp_path: Path) -> None:
        """Provider inherits strict snippet config when registered."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(
            config_manager,
            strict_config=OrchestratorStrictConfig(fail_on_missing_snippets=True),
        )
        provider = Mock()
        provider.name = "proxmox"
        provider.fail_on_missing_snippets = False

        orchestrator.register_provider(provider)

        assert provider.fail_on_missing_snippets is True


class TestFindManagedOnlyProviders:
    """Tests for ``Orchestrator._find_managed_only_providers`` (#1601)."""

    @staticmethod
    def _orchestrator(tmp_path: Path, environment: Any) -> tuple[Orchestrator, MagicMock]:
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        if isinstance(environment, Exception):
            config_manager.load_environment.side_effect = environment
        else:
            config_manager.load_environment.return_value = environment
        orchestrator = Orchestrator(config_manager)
        console = MagicMock()
        orchestrator.console = console
        return orchestrator, console

    def test_warns_with_prune_suggestion_for_unconfigured_provider(self, tmp_path: Path) -> None:
        env = Mock(providers=["proxmox"], provider_settings={})
        orchestrator, console = self._orchestrator(tmp_path, env)

        with patch("infrafoundry.core.orchestrator.find_managed_only_providers") as finder:
            finder.return_value = []
            orchestrator._find_managed_only_providers("dev", {}, provider_filter=["opnsense"])
            kwargs = finder.call_args.kwargs
            assert kwargs["configured"] == {"proxmox"}
            assert kwargs["provider_filter"] == ["opnsense"]
            kwargs["on_unconfigured"]("opnsense", 3)

        printed = str(console.print.call_args.args[0])
        assert "WARNING" in printed
        assert "opnsense" in printed
        assert "3 managed row(s)" in printed
        assert "foundry state prune --env dev --provider opnsense" in printed

    def test_provider_settings_keys_count_as_configured(self, tmp_path: Path) -> None:
        env = Mock(providers=None, provider_settings={"opnsense": {}})
        orchestrator, _ = self._orchestrator(tmp_path, env)

        with patch("infrafoundry.core.orchestrator.find_managed_only_providers") as finder:
            finder.return_value = []
            orchestrator._find_managed_only_providers("dev", {})

        assert finder.call_args.kwargs["configured"] == {"opnsense"}

    def test_missing_environment_keeps_legacy_behavior(self, tmp_path: Path) -> None:
        orchestrator, _ = self._orchestrator(tmp_path, FileNotFoundError("dev"))

        with patch("infrafoundry.core.orchestrator.find_managed_only_providers") as finder:
            finder.return_value = ["opnsense"]
            result = orchestrator._find_managed_only_providers("dev", {})

        assert result == ["opnsense"]
        assert finder.call_args.kwargs["configured"] is None


class TestOrchestratorValidateResources:
    """Tests for resource validation."""

    def test_validate_resources_all_valid(self, tmp_path: Path) -> None:
        """Test validation succeeds when all resources are valid."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        # Register provider
        provider = Mock(spec=ProviderBase)
        provider.name = "proxmox"
        provider.get_resource_types.return_value = ["vm", "network"]
        orchestrator.register_provider(provider)

        # Create resources
        resource1 = Mock()
        resource1.provider = "proxmox"
        resource1.type = "vm"
        resource1.name = "test-vm"

        resource2 = Mock()
        resource2.provider = "proxmox"
        resource2.type = "network"
        resource2.name = "test-net"

        # Should not raise
        orchestrator.validate_resources([resource1, resource2])

    def test_validate_resources_provider_not_registered(self, tmp_path: Path) -> None:
        """Test validation fails when provider not registered."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        resource = Mock()
        resource.provider = "nonexistent"
        resource.type = "vm"
        resource.name = "test-vm"

        with pytest.raises(ValueError, match="Provider 'nonexistent' not registered"):
            orchestrator.validate_resources([resource])

    def test_validate_resources_type_not_supported(self, tmp_path: Path) -> None:
        """Test validation fails when resource type not supported."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        provider = Mock(spec=ProviderBase)
        provider.name = "proxmox"
        provider.get_resource_types.return_value = ["vm"]
        orchestrator.register_provider(provider)

        resource = Mock()
        resource.provider = "proxmox"
        resource.type = "unsupported_type"
        resource.name = "test-resource"

        with pytest.raises(
            ValueError,
            match="Provider 'proxmox' does not support resource type 'unsupported_type'",
        ):
            orchestrator.validate_resources([resource])

    def test_validate_resources_unsupported_type_reports_reason(self, tmp_path: Path) -> None:
        """A type in get_unsupported_resource_types raises with the reason (#1149)."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        provider = Mock(spec=ProviderBase)
        provider.name = "proxmox"
        provider.get_resource_types.return_value = ["vm"]
        provider.get_unsupported_resource_types.return_value = {"old": "gone on 26.1"}
        orchestrator.register_provider(provider)

        resource = Mock()
        resource.provider = "proxmox"
        resource.type = "old"
        resource.name = "r1"

        with pytest.raises(ValueError, match=r"Resource 'r1' has type 'old'.*gone on 26\.1"):
            orchestrator.validate_resources([resource])

    def test_validate_resources_mock_hook_falls_back_to_generic(self, tmp_path: Path) -> None:
        """A non-dict hook result (Mock) leaves the generic message unchanged."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        provider = Mock(spec=ProviderBase)
        provider.name = "proxmox"
        provider.get_resource_types.return_value = ["vm"]
        orchestrator.register_provider(provider)

        resource = Mock()
        resource.provider = "proxmox"
        resource.type = "nope"
        resource.name = "r1"

        with pytest.raises(ValueError, match="does not support resource type 'nope'"):
            orchestrator.validate_resources([resource])

    def test_validate_resources_real_opnsense_provider(self, tmp_path: Path) -> None:
        """system.dns is rejected with its reason; system.tuning passes (#1149)."""
        from infrafoundry.providers.opnsense import OPNsenseProvider

        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)
        orchestrator.register_provider(OPNsenseProvider(tmp_path, tmp_path))

        good = Mock()
        good.provider = "opnsense"
        good.type = "system.tuning"
        good.name = "settings"
        orchestrator.validate_resources([good])

        bad = Mock()
        bad.provider = "opnsense"
        bad.type = "system.dns"
        bad.name = "dns"
        with pytest.raises(ValueError, match=r"not supported through the OPNsense API on 26\.1"):
            orchestrator.validate_resources([bad])

    @pytest.mark.parametrize(
        "resource_type",
        ["system.hostname", "system.dns", "system.ssh", "system.webgui", "system.remotebackup"],
    )
    def test_validate_resources_rejects_each_retired_opnsense_type(
        self, tmp_path: Path, resource_type: str
    ) -> None:
        """Each retired system type fails plan-time validation with the #1149 message."""
        from infrafoundry.core.provider import unsupported_resource_message
        from infrafoundry.providers.opnsense import OPNsenseProvider

        provider = OPNsenseProvider(tmp_path, tmp_path)
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)
        orchestrator.register_provider(provider)

        bad = Mock()
        bad.provider = "opnsense"
        bad.type = resource_type
        bad.name = "retired"
        expected = unsupported_resource_message(
            "opnsense",
            "retired",
            resource_type,
            provider.get_unsupported_resource_types()[resource_type],
        )
        with pytest.raises(ValueError) as excinfo:
            orchestrator.validate_resources([bad])
        assert str(excinfo.value) == expected

    def test_validate_resources_empty_list(self, tmp_path: Path) -> None:
        """Test validation succeeds with empty resource list."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        # Should not raise
        orchestrator.validate_resources([])


class TestOrchestratorValidateProviderFilter:
    """Orchestrator.validate forwards the provider filter (#1176)."""

    def test_validate_forwards_provider_filter(self, tmp_path: Path) -> None:
        """provider_filter reaches the validation orchestrator."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)
        validation = MagicMock()
        validation.validate.return_value = {}
        orchestrator.validation_orchestrator = validation

        orchestrator.validate("dev", ["r1"], True, provider_filter=["opnsense"])

        validation.validate.assert_called_once_with(
            "dev", ["r1"], True, provider_filter=["opnsense"]
        )

    def test_validate_provider_filter_defaults_to_none(self, tmp_path: Path) -> None:
        """Without a provider filter, None is forwarded."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)
        validation = MagicMock()
        orchestrator.validation_orchestrator = validation

        orchestrator.validate("dev")

        validation.validate.assert_called_once_with("dev", None, False, provider_filter=None)


class TestOrchestratorBuildDependencyGraph:
    """Tests for dependency graph building."""

    def test_build_dependency_graph_basic(self, tmp_path: Path) -> None:
        """Test building a basic dependency graph."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        # Register provider with dependencies
        provider = Mock(spec=ProviderBase)
        provider.name = "proxmox"
        provider.get_resource_types.return_value = ["template", "vm"]
        provider.get_dependencies.return_value = {"vm": ["template"]}
        orchestrator.register_provider(provider)

        # Mock resources
        template = Mock()
        template.provider = "proxmox"
        template.type = "template"
        template.name = "ubuntu-template"

        vm = Mock()
        vm.provider = "proxmox"
        vm.type = "vm"
        vm.name = "web-server"

        config_manager.get_all_resources_all_providers.return_value = [template, vm]

        graph = orchestrator.build_dependency_graph("dev")

        # Verify graph structure - nodes are keyed by "provider:name"
        assert "proxmox:ubuntu-template" in graph.nodes
        assert "proxmox:web-server" in graph.nodes

    def test_build_dependency_graph_multi_provider(self, tmp_path: Path) -> None:
        """Test building dependency graph with multiple providers."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        orchestrator = Orchestrator(config_manager)

        # Register multiple providers
        proxmox = Mock(spec=ProviderBase)
        proxmox.name = "proxmox"
        proxmox.get_resource_types.return_value = ["vm"]
        proxmox.get_dependencies.return_value = {}
        orchestrator.register_provider(proxmox)

        opnsense = Mock(spec=ProviderBase)
        opnsense.name = "opnsense"
        opnsense.get_resource_types.return_value = ["firewall_rule"]
        opnsense.get_dependencies.return_value = {}
        orchestrator.register_provider(opnsense)

        # Mock resources from different providers
        vm = Mock()
        vm.provider = "proxmox"
        vm.type = "vm"
        vm.name = "web-server"

        firewall = Mock()
        firewall.provider = "opnsense"
        firewall.type = "firewall_rule"
        firewall.name = "allow-http"

        config_manager.get_all_resources_all_providers.return_value = [vm, firewall]

        graph = orchestrator.build_dependency_graph("dev")

        # Nodes are keyed by "provider:name"
        assert "proxmox:web-server" in graph.nodes
        assert "opnsense:allow-http" in graph.nodes


class TestOrchestratorStatus:
    """Tests for status reporting."""

    def test_status_no_resources(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Test status when no resources exist."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        config_manager.get_all_resources_all_providers.return_value = []

        orchestrator = Orchestrator(config_manager)

        orchestrator.status("dev")

        # Verify config manager was called
        config_manager.get_all_resources_all_providers.assert_called_once_with("dev")

    def test_status_with_resources(self, tmp_path: Path) -> None:
        """Test status with resources."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path

        # Mock resource
        vm = Mock()
        vm.provider = "proxmox"
        vm.type = "vm"
        vm.name = "web-server"

        config_manager.get_all_resources_all_providers.return_value = [vm]

        orchestrator = Orchestrator(config_manager)

        # Register provider with terraform_dir
        provider = Mock(spec=ProviderBase)
        provider.name = "proxmox"
        provider.terraform_dir = Path("/tmp/terraform/proxmox")
        orchestrator.register_provider(provider)

        orchestrator.status("dev")

        config_manager.get_all_resources_all_providers.assert_called_once_with("dev")

    def test_status_with_unregistered_provider(self, tmp_path: Path) -> None:
        """Test status with resource from unregistered provider."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path

        # Mock resource from unregistered provider
        vm = Mock()
        vm.provider = "proxmox"
        vm.type = "vm"
        vm.name = "web-server"

        config_manager.get_all_resources_all_providers.return_value = [vm]

        orchestrator = Orchestrator(config_manager)
        # Don't register the provider

        orchestrator.status("dev")

        # Should still work, just show "Not registered"
        config_manager.get_all_resources_all_providers.assert_called_once_with("dev")


class TestPreviewDestroyTailnetCleanup:
    """The destroy prompt's tailnet preview reads config only (#1776)."""

    @staticmethod
    def _orchestrator(tmp_path: Path) -> Orchestrator:
        from infrafoundry.core.provider import ResourceConfig

        def _node(name: str, provider: str) -> ResourceConfig:
            return ResourceConfig(
                name=name,
                type="instance",
                provider=provider,
                config={
                    "tailscale": {
                        "advertise_tags": ["tag:example"],
                        "cleanup_devices": [{"hostname": f"{name}-app", "tags": ["tag:k8s"]}],
                        "auth": {
                            "oauth": {
                                "client_id_secret": "tailscale.id",
                                "client_secret_secret": "tailscale.secret",
                            }
                        },
                    }
                },
            )

        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        config_manager.get_all_resources_all_providers.return_value = [
            _node("node-a", "oci"),
            _node("node-b", "aws"),
        ]
        return Orchestrator(config_manager)

    def test_lists_every_device_without_filters(self, tmp_path: Path) -> None:
        lines = self._orchestrator(tmp_path).preview_destroy_tailnet_cleanup("dev")
        assert len(lines) == 4

    def test_resource_filter(self, tmp_path: Path) -> None:
        lines = self._orchestrator(tmp_path).preview_destroy_tailnet_cleanup(
            "dev", resource_filter=["node-a"]
        )
        assert len(lines) == 2
        assert all("node-b" not in line for line in lines)

    def test_provider_filter(self, tmp_path: Path) -> None:
        lines = self._orchestrator(tmp_path).preview_destroy_tailnet_cleanup(
            "dev", provider_filter=["aws"]
        )
        assert len(lines) == 2
        assert all("node-a" not in line for line in lines)


class TestPlanOrchestratorStrictMode:
    """Tests for PlanOrchestrator — secrets are now passed via env vars, not files."""

    pass


class TestIterProviderBatchesResourceFilter:
    """Tests for resource filter validation in _iter_provider_batches."""

    def _make_orchestrator(self, tmp_path: Path) -> Orchestrator:
        """Create a minimal Orchestrator for testing _iter_provider_batches."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        config_manager.load_environment.return_value = None
        config_manager.get_all_resources_all_providers.return_value = []
        return Orchestrator(config_manager)

    def _resource(self, name: Any, provider: Any = "proxmox", type_: Any = "vm") -> Any:
        from infrafoundry.core.provider import ResourceConfig

        return ResourceConfig(name=name, provider=provider, type=type_, config={"id": name})

    def test_no_filter_returns_all_batches(self, tmp_path: Path) -> None:
        """No resource filter returns all provider batches."""
        orchestrator = self._make_orchestrator(tmp_path)
        resources_by_provider = {
            "proxmox": [self._resource("vm1"), self._resource("vm2")],
        }

        batches = orchestrator._iter_provider_batches(resources_by_provider, None)

        assert len(batches) == 1
        assert len(batches[0].resources) == 2

    def test_full_match_returns_filtered_batches(self, tmp_path: Path) -> None:
        """Filter matching all names returns those resources without error."""
        orchestrator = self._make_orchestrator(tmp_path)
        resources_by_provider = {
            "proxmox": [self._resource("vm1"), self._resource("vm2")],
        }

        batches = orchestrator._iter_provider_batches(resources_by_provider, ["vm1", "vm2"])

        assert len(batches) == 1
        assert {r.name for r in batches[0].resources} == {"vm1", "vm2"}

    def test_zero_matches_raises_resource_filter_error(self, tmp_path: Path) -> None:
        """Filter matching zero resources raises ResourceFilterError."""
        orchestrator = self._make_orchestrator(tmp_path)
        resources_by_provider = {
            "proxmox": [self._resource("vm1"), self._resource("vm2")],
        }

        with pytest.raises(ResourceFilterError, match="No resources matched filter"):
            orchestrator._iter_provider_batches(resources_by_provider, ["nonexistent"])

    def test_zero_matches_error_includes_available_names(self, tmp_path: Path) -> None:
        """Error message includes unmatched and available resource names."""
        orchestrator = self._make_orchestrator(tmp_path)
        resources_by_provider = {
            "proxmox": [self._resource("vm1"), self._resource("vm2")],
        }

        with pytest.raises(ResourceFilterError, match="nonexistent") as exc_info:
            orchestrator._iter_provider_batches(resources_by_provider, ["nonexistent"])

        error_msg = str(exc_info.value)
        assert "nonexistent" in error_msg
        assert "vm1" in error_msg
        assert "vm2" in error_msg

    def test_partial_match_warns_but_succeeds(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Partial filter match warns about unmatched names but returns results."""
        orchestrator = self._make_orchestrator(tmp_path)
        resources_by_provider = {
            "proxmox": [self._resource("vm1"), self._resource("vm2")],
        }

        batches = orchestrator._iter_provider_batches(resources_by_provider, ["vm1", "nonexistent"])

        assert len(batches) == 1
        assert batches[0].resources[0].name == "vm1"

    def test_partial_match_across_providers(self, tmp_path: Path) -> None:
        """Partial match works across multiple providers."""
        orchestrator = self._make_orchestrator(tmp_path)
        resources_by_provider = {
            "proxmox": [self._resource("vm1", provider="proxmox")],
            "opnsense": [self._resource("fw1", provider="opnsense", type_="firewall")],
        }

        batches = orchestrator._iter_provider_batches(resources_by_provider, ["vm1", "fw1"])

        assert len(batches) == 2
        all_names = {r.name for b in batches for r in b.resources}
        assert all_names == {"vm1", "fw1"}


class TestOrchestratorLocking:
    """Tests for environment locking around apply/destroy."""

    def _make_orchestrator(self, tmp_path: Path) -> Orchestrator:
        from infrafoundry.core.state import StateManager

        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        # No packages, so no blueprint requirements for the preflight to check (#1046).
        config_manager.list_package_manifests.return_value = []
        state_manager = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
        state_manager.initialize()
        orchestrator = Orchestrator(
            config_manager=config_manager,
            state_manager=state_manager,
        )
        # Stub sub-orchestrators to avoid running real workflows.
        orchestrator.plan_orchestrator = Mock()
        orchestrator.plan_orchestrator.plan = Mock(return_value={})
        orchestrator.apply_orchestrator = Mock()
        orchestrator.apply_orchestrator.apply = Mock(return_value={})
        orchestrator.destroy_orchestrator = Mock()
        orchestrator.destroy_orchestrator.destroy = Mock(return_value={})
        return orchestrator

    def test_apply_acquires_lock_around_workflow(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)

        captured = {}

        def record_apply(**kwargs: Any) -> dict[str, Any]:
            captured["lock"] = orchestrator.state_manager.get_lock("dev")
            return {}

        cast(MagicMock, orchestrator.apply_orchestrator.apply).side_effect = record_apply

        orchestrator.apply("dev", auto_approve=True)

        assert captured["lock"] is not None
        assert orchestrator.state_manager.get_lock("dev") is None

    def test_apply_releases_lock_on_failure(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)
        cast(MagicMock, orchestrator.apply_orchestrator.apply).side_effect = RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            orchestrator.apply("dev", auto_approve=True)

        assert orchestrator.state_manager.get_lock("dev") is None

    def test_apply_fails_when_locked(self, tmp_path: Path) -> None:
        from infrafoundry.core.exceptions import LockAcquisitionError

        orchestrator = self._make_orchestrator(tmp_path)
        orchestrator.state_manager.acquire_lock("dev", ttl_seconds=60, locked_by="someone@else:99")

        with pytest.raises(LockAcquisitionError):
            orchestrator.apply("dev", auto_approve=True)

        # Pre-existing lock untouched.
        lock = orchestrator.state_manager.get_lock("dev")
        assert lock is not None
        assert lock.locked_by == "someone@else:99"

    def test_destroy_acquires_lock_around_workflow(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)

        captured = {}

        def record_destroy(*args: Any, **kwargs: Any) -> dict[str, Any]:
            captured["lock"] = orchestrator.state_manager.get_lock("dev")
            return {}

        cast(MagicMock, orchestrator.destroy_orchestrator.destroy).side_effect = record_destroy

        orchestrator.destroy("dev", auto_approve=True)

        assert captured["lock"] is not None
        assert orchestrator.state_manager.get_lock("dev") is None

    def test_apply_default_ttl_is_600(self, tmp_path: Path) -> None:
        from datetime import UTC

        orchestrator = self._make_orchestrator(tmp_path)

        captured: dict[str, Any] = {}

        def record_apply(**kwargs: Any) -> dict[str, Any]:
            captured["lock"] = orchestrator.state_manager.get_lock("dev")
            return {}

        cast(MagicMock, orchestrator.apply_orchestrator.apply).side_effect = record_apply

        orchestrator.apply("dev", auto_approve=True)

        lock = captured["lock"]
        assert lock is not None
        acquired = lock.acquired_at
        expires = lock.expires_at
        if acquired.tzinfo is None:
            acquired = acquired.replace(tzinfo=UTC)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        delta = (expires - acquired).total_seconds()
        # Default TTL is 600s; allow a small tolerance for heartbeat
        # extensions that might have fired before we captured the row.
        assert 590 <= delta <= 1200

    def test_apply_max_workers_defaults_to_cpu_count(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("infrafoundry.core.deployment_executor.os.cpu_count", lambda: 6)
        orchestrator = self._make_orchestrator(tmp_path)

        orchestrator.apply("dev", auto_approve=True)

        apply_mock = cast(MagicMock, orchestrator.apply_orchestrator.apply)
        assert apply_mock.call_args.kwargs["max_workers"] == 6

    def test_apply_explicit_max_workers_wins(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("infrafoundry.core.deployment_executor.os.cpu_count", lambda: 6)
        orchestrator = self._make_orchestrator(tmp_path)

        orchestrator.apply("dev", auto_approve=True, max_workers=2)

        apply_mock = cast(MagicMock, orchestrator.apply_orchestrator.apply)
        assert apply_mock.call_args.kwargs["max_workers"] == 2

    def test_plan_does_not_acquire_lock(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)
        # Pre-seed an active lock; plan should still proceed.
        orchestrator.state_manager.acquire_lock("dev", ttl_seconds=60, locked_by="someone@else:99")

        result = orchestrator.plan("dev")
        assert result == {}
        cast(MagicMock, orchestrator.plan_orchestrator.plan).assert_called_once()

    def test_apply_skips_the_instances_the_plan_skipped(self, tmp_path: Path) -> None:
        """An instance the plan found offline is left out of the apply (#1753)."""
        orchestrator = self._make_orchestrator(tmp_path)
        cast(MagicMock, orchestrator.plan_orchestrator.plan).return_value = {
            "openwrt": {"resources": 1},
            "openwrt@travel-router": {"skipped": "offline", "reason": "connection timed out"},
        }

        orchestrator.apply("dev", auto_approve=True)

        apply_mock = cast(MagicMock, orchestrator.apply_orchestrator.apply)
        assert apply_mock.call_args.kwargs["skip_providers"] == ["openwrt@travel-router"]

    def test_apply_without_skips_passes_no_skip_providers(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)
        cast(MagicMock, orchestrator.plan_orchestrator.plan).return_value = MagicMock()

        orchestrator.apply("dev", auto_approve=True)

        apply_mock = cast(MagicMock, orchestrator.apply_orchestrator.apply)
        assert "skip_providers" not in apply_mock.call_args.kwargs

    def test_apply_passes_the_plans_deletes_to_the_apply(self, tmp_path: Path) -> None:
        """Instances the plan deletes or replaces reach the apply (#1771)."""
        orchestrator = self._make_orchestrator(tmp_path)
        cast(MagicMock, orchestrator.plan_orchestrator.plan).return_value = {
            "aws": {"resources": 1, "planned_deletes": ["node-a"]}
        }

        orchestrator.apply("dev", auto_approve=True)

        apply_mock = cast(MagicMock, orchestrator.apply_orchestrator.apply)
        assert apply_mock.call_args.kwargs["planned_deletes"] == {"aws": ["node-a"]}

    def test_apply_without_planned_deletes_passes_none(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)
        cast(MagicMock, orchestrator.plan_orchestrator.plan).return_value = MagicMock()

        orchestrator.apply("dev", auto_approve=True)

        apply_mock = cast(MagicMock, orchestrator.apply_orchestrator.apply)
        assert "planned_deletes" not in apply_mock.call_args.kwargs

    def test_apply_enforce_policies_reaches_the_plan(self, tmp_path: Path) -> None:
        """The policy check runs in the plan step, which precedes the apply (#2041)."""
        orchestrator = self._make_orchestrator(tmp_path)

        orchestrator.apply("dev", auto_approve=True, enforce_policies=True)

        plan_mock = cast(MagicMock, orchestrator.plan_orchestrator.plan)
        assert plan_mock.call_args.args[3] is True

    def test_apply_does_not_enforce_policies_by_default(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)

        orchestrator.apply("dev", auto_approve=True)

        plan_mock = cast(MagicMock, orchestrator.plan_orchestrator.plan)
        assert plan_mock.call_args.args[3] is False

    def test_apply_stops_when_the_enforced_policy_check_fails(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)
        cast(MagicMock, orchestrator.plan_orchestrator.plan).side_effect = Exception(
            "Policy check failed with 1 error(s)."
        )

        with pytest.raises(Exception, match="Policy check failed"):
            orchestrator.apply("dev", auto_approve=True, enforce_policies=True)

        cast(MagicMock, orchestrator.apply_orchestrator.apply).assert_not_called()

    def test_destroy_enforce_policies_reaches_the_destroy(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)

        orchestrator.destroy("dev", auto_approve=True, enforce_policies=True)

        destroy_mock = cast(MagicMock, orchestrator.destroy_orchestrator.destroy)
        assert destroy_mock.call_args.kwargs["enforce_policies"] is True

    def test_destroy_does_not_pass_enforce_policies_by_default(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)

        orchestrator.destroy("dev", auto_approve=True)

        destroy_mock = cast(MagicMock, orchestrator.destroy_orchestrator.destroy)
        assert "enforce_policies" not in destroy_mock.call_args.kwargs

    def test_destroy_aiqum_leftover_reaches_the_destroy_only_when_set(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)
        destroy_mock = cast(MagicMock, orchestrator.destroy_orchestrator.destroy)

        orchestrator.destroy("dev", auto_approve=True, allow_aiqum_leftover=True)
        assert destroy_mock.call_args.kwargs["allow_aiqum_leftover"] is True

        orchestrator.destroy("dev", auto_approve=True)
        assert "allow_aiqum_leftover" not in destroy_mock.call_args.kwargs

    def test_strict_reaches_the_plan(self, tmp_path: Path) -> None:
        orchestrator = self._make_orchestrator(tmp_path)

        orchestrator.apply("dev", auto_approve=True, strict=True)

        plan_mock = cast(MagicMock, orchestrator.plan_orchestrator.plan)
        assert plan_mock.call_args.kwargs["strict"] is True


class TestOutputRefOrdering:
    """A provider reading another's outputs runs after it (#1536)."""

    def test_producer_batch_precedes_consumer(self, tmp_path: Path) -> None:
        from infrafoundry.core.provider import ProviderBase, ResourceConfig

        config_manager = Mock(spec=ConfigManager)
        config_manager.base_dir = tmp_path
        config_manager.load_environment.return_value = None
        orchestrator = Orchestrator(config_manager)
        consumer = Mock(spec=ProviderBase)
        consumer.get_terraform_output_refs.return_value = ["outputs.tailscale.some_output"]
        producer = Mock(spec=ProviderBase)
        producer.get_terraform_output_refs.return_value = []
        orchestrator.providers = {"kubernetes": consumer, "tailscale": producer}
        resources = {
            "kubernetes": [
                ResourceConfig(name="s", type="secrets", provider="kubernetes", config={})
            ],
            "tailscale": [
                ResourceConfig(name="k", type="oauth_client", provider="tailscale", config={})
            ],
        }

        with patch.object(orchestrator, "build_dependency_graph", return_value=None):
            apply_order = [
                b.name for b in orchestrator._iter_provider_batches(resources, None, env_name="e")
            ]
            destroy_order = [
                b.name
                for b in orchestrator._iter_provider_batches(
                    resources, None, reverse=True, env_name="e"
                )
            ]

        assert apply_order == ["tailscale", "kubernetes"]
        assert destroy_order == ["kubernetes", "tailscale"]
