"""Unit tests for ProxmoxProvider."""

from pathlib import Path

import pytest

from infrafoundry.providers.proxmox import ProxmoxProvider


@pytest.mark.unit
class TestProxmoxProvider:
    """Tests for ProxmoxProvider."""

    def test_init(self, temp_dir: Path) -> None:
        """Test ProxmoxProvider initialization."""
        config_dir = temp_dir / "config"
        config_dir.mkdir()
        output_dir = temp_dir / "output"

        provider = ProxmoxProvider(
            config_dir=config_dir,
            output_dir=output_dir,
        )
        assert provider.name == "proxmox"

    def test_get_resource_types(self, temp_dir: Path) -> None:
        """Test getting supported resource types."""
        config_dir = temp_dir / "config"
        config_dir.mkdir()

        provider = ProxmoxProvider(
            config_dir=config_dir,
            output_dir=temp_dir / "output",
        )
        types = provider.get_resource_types()
        assert "vm" in types
        assert "template" in types

    def test_terraform_parallelism_defaults_to_one(self, temp_dir: Path) -> None:
        """Proxmox serializes terraform operations to avoid CFS lock timeouts."""
        config_dir = temp_dir / "config"
        config_dir.mkdir()
        provider = ProxmoxProvider(config_dir=config_dir, output_dir=temp_dir / "output")
        assert provider.terraform_parallelism == 1

    def test_get_dependencies(self, temp_dir: Path) -> None:
        """Test dependency resolution."""
        config_dir = temp_dir / "config"
        config_dir.mkdir()

        provider = ProxmoxProvider(
            config_dir=config_dir,
            output_dir=temp_dir / "output",
        )
        deps = provider.get_dependencies()
        assert "vm" in deps
        # VMs depend on templates
        assert "template" in deps["vm"]

    def test_corosync_is_a_resource_type_with_no_dependencies(self, temp_dir: Path) -> None:
        """The corosync type is declared and has no dependencies (#1830)."""
        config_dir = temp_dir / "config"
        config_dir.mkdir()
        provider = ProxmoxProvider(config_dir=config_dir, output_dir=temp_dir / "output")
        assert "corosync" in provider.get_resource_types()
        assert provider.get_dependencies()["corosync"] == []
        assert "corosync" not in provider.get_terraform_resource_types()

    def test_generate_terraform_writes_nothing_for_corosync(self, temp_dir: Path) -> None:
        """A corosync resource emits no terraform content (#1830)."""
        from infrafoundry.core.provider import ResourceConfig

        config_dir = temp_dir / "config"
        config_dir.mkdir()
        output_dir = temp_dir / "output"
        provider = ProxmoxProvider(config_dir=config_dir, output_dir=output_dir)
        provider.set_environment("test")
        resource = ResourceConfig(
            name="cluster",
            type="corosync",
            provider="proxmox",
            config={
                "links": [{"link": 0}],
                "nodes": {"pve1": {"ring0_addr": "192.0.2.11"}},
            },
        )
        provider.generate_terraform([resource])
        written = "".join(p.read_text() for p in output_dir.rglob("*.tf"))
        assert "corosync" not in written
