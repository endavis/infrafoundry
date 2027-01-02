"""Unit tests for ProviderRegistryService."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.provider import ProviderBase
from infrafoundry.core.provider_registry_service import ProviderRegistryService
from infrafoundry.core.runners import RunnerRegistry


class TestProviderRegistryService:
    """Tests for ProviderRegistryService."""

    def test_init_with_defaults(self, tmp_path: Path) -> None:
        """Test initialization with default parameters."""
        config_manager = Mock(spec=ConfigManager)
        service = ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=config_manager,
        )

        assert service.base_output_dir == tmp_path
        assert service.config_manager == config_manager
        assert isinstance(service.runner_registry, RunnerRegistry)
        assert service.providers == {}

    def test_init_with_custom_runner_registry(self, tmp_path: Path) -> None:
        """Test initialization with custom runner registry factory."""
        config_manager = Mock(spec=ConfigManager)
        mock_registry = Mock(spec=RunnerRegistry)
        factory = Mock(return_value=mock_registry)

        service = ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=config_manager,
            runner_registry_factory=factory,
        )

        assert service.runner_registry == mock_registry
        factory.assert_called_once()

    def test_register_provider(self, tmp_path: Path) -> None:
        """Test registering a provider."""
        config_manager = Mock(spec=ConfigManager)
        service = ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=config_manager,
        )

        provider = Mock(spec=ProviderBase)
        provider.name = "test_provider"

        service.register_provider(provider)

        assert "test_provider" in service.providers
        assert service.providers["test_provider"] == provider

    def test_get_runner_priorities_with_config(self, tmp_path: Path) -> None:
        """Test fetching runner priorities when config exists."""
        config_manager = Mock(spec=ConfigManager)
        env_config = SimpleNamespace(runner_priorities={"terraform": 10, "ansible": 20})
        config_manager.load_environment.return_value = env_config

        service = ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=config_manager,
        )

        priorities = service.get_runner_priorities("dev")

        assert priorities == {"terraform": 10, "ansible": 20}
        config_manager.load_environment.assert_called_once_with("dev")

    def test_get_runner_priorities_no_config(self, tmp_path: Path) -> None:
        """Test fetching runner priorities when config is missing."""
        config_manager = Mock(spec=ConfigManager)
        config_manager.load_environment.return_value = None

        service = ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=config_manager,
        )

        priorities = service.get_runner_priorities("dev")

        assert priorities == {}
        config_manager.load_environment.assert_called_once_with("dev")

    def test_register_default_runners(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that default runners are registered on init."""
        config_manager = Mock(spec=ConfigManager)
        mock_registry = Mock(spec=RunnerRegistry)
        factory = Mock(return_value=mock_registry)

        monkeypatch.delenv("INFRA_ENABLE_EXPERIMENTAL", raising=False)
        ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=config_manager,
            runner_registry_factory=factory,
        )

        # Verify registration calls
        # We expect register to be called for OPNsenseDirectRunner, TerraformRunner,
        # OpenTofuRunner, AnsibleRunner, PyInfraRunner, HostRunner, MikroTikRestRunner,
        # OpenWrtAnsibleRunner, QnapRestRunner, OmvRpcRunner, OntapRestRunner, AiqumRestRunner,
        # ProxmoxCorosyncRunner, ProxmoxOvaPowerRunner, ProxmoxBackupRunner,
        # ProxmoxStorageRunner, ProxmoxStorageVerifyRunner, ProxmoxNodeNetworkRunner,
        # ProxmoxNodeAddressRunner
        assert mock_registry.register.call_count == 19

    def test_register_experimental_runners(self, tmp_path: Path) -> None:
        """Test that experimental runners are registered when enabled."""
        config_manager = Mock(spec=ConfigManager)
        mock_registry = Mock(spec=RunnerRegistry)
        factory = Mock(return_value=mock_registry)

        with patch.dict("os.environ", {"INFRA_ENABLE_EXPERIMENTAL": "1"}):
            ProviderRegistryService(
                base_output_dir=tmp_path,
                config_manager=config_manager,
                runner_registry_factory=factory,
            )

        # We expect register to be called for OPNsenseDirectRunner, TerraformRunner,
        # OpenTofuRunner, AnsibleRunner, PyInfraRunner, HostRunner, MikroTikRestRunner,
        # OpenWrtAnsibleRunner, QnapRestRunner, OmvRpcRunner, OntapRestRunner, AiqumRestRunner,
        # ProxmoxCorosyncRunner, ProxmoxOvaPowerRunner, ProxmoxBackupRunner, PulumiRunner,
        # ProxmoxStorageRunner, ProxmoxStorageVerifyRunner, ProxmoxNodeNetworkRunner,
        # ProxmoxNodeAddressRunner
        assert mock_registry.register.call_count == 20

    def test_node_network_runner_runs_first_and_is_destroyed_last(self, tmp_path: Path) -> None:
        """Node addresses come before their users, and go after them (#2186)."""
        service = ProviderRegistryService(
            base_output_dir=tmp_path, config_manager=Mock(spec=ConfigManager)
        )
        order = service.runner_registry.list_runners()
        runner = service.runner_registry.get("proxmox_node_network")

        assert order.index("proxmox_node_network") > order.index("proxmox_storage_verify")
        assert runner is not None
        assert runner().priority == -20

    def test_node_address_runner_runs_between_corosync_and_terraform(self, tmp_path: Path) -> None:
        """A node's address changes after the links and before the guests (#2188)."""
        service = ProviderRegistryService(
            base_output_dir=tmp_path, config_manager=Mock(spec=ConfigManager)
        )
        priorities = []
        for name in ("proxmox_corosync", "proxmox_node_address", "terraform"):
            runner = service.runner_registry.get(name)
            assert runner is not None
            priorities.append(runner().priority)

        assert priorities == [-10, -5, 0]

    def test_storage_runners_surround_terraform(self, tmp_path: Path) -> None:
        """Destroy walks registration order, so the storage runners surround Terraform (#2189)."""
        service = ProviderRegistryService(
            base_output_dir=tmp_path, config_manager=Mock(spec=ConfigManager)
        )

        order = service.runner_registry.list_runners()

        assert order.index("proxmox_storage") < order.index("terraform")
        assert order.index("proxmox_storage_verify") > order.index("opentofu")

    def test_both_iac_runners_registered(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that both TerraformRunner and OpenTofuRunner are registered."""
        from infrafoundry.core.runners import OpenTofuRunner, TerraformRunner

        config_manager = Mock(spec=ConfigManager)
        mock_registry = Mock(spec=RunnerRegistry)
        factory = Mock(return_value=mock_registry)

        monkeypatch.delenv("INFRA_ENABLE_EXPERIMENTAL", raising=False)
        ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=config_manager,
            runner_registry_factory=factory,
        )

        # Both IaC runners should be registered
        register_calls = [call[0][0] for call in mock_registry.register.call_args_list]
        assert TerraformRunner in register_calls
        assert OpenTofuRunner in register_calls


class TestProxmoxBackupRunnerRegistration:
    """The backup runner runs after the guests exist and is destroyed after them (#2103)."""

    def test_registered_after_terraform_and_opentofu(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Destroy walks the registry in registration order, so order matters."""
        from infrafoundry.core.runners import (
            OpenTofuRunner,
            ProxmoxBackupRunner,
            TerraformRunner,
        )

        mock_registry = Mock(spec=RunnerRegistry)
        monkeypatch.delenv("INFRA_ENABLE_EXPERIMENTAL", raising=False)
        ProviderRegistryService(
            base_output_dir=tmp_path,
            config_manager=Mock(spec=ConfigManager),
            runner_registry_factory=Mock(return_value=mock_registry),
        )

        registered = [call[0][0] for call in mock_registry.register.call_args_list]
        backup = registered.index(ProxmoxBackupRunner)
        assert backup > registered.index(TerraformRunner)
        assert backup > registered.index(OpenTofuRunner)

    def test_priority_is_after_terraform(self) -> None:
        from infrafoundry.core.runners import ProxmoxBackupRunner, TerraformRunner

        assert ProxmoxBackupRunner().priority > TerraformRunner().priority
