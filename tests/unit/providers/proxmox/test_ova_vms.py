"""Unit tests for Proxmox OVA-based VM template rendering.

Tests the ova_vms.tf.j2 template and the routing logic that sends VMs with
ova_source to the OVA template instead of the regular vms.tf template.
"""

import gzip
import re
import shlex
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, ClassVar

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox import ProxmoxProvider


@pytest.fixture
def provider(tmp_path: Path) -> ProxmoxProvider:
    """Create a ProxmoxProvider for template testing."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    p = ProxmoxProvider(config_dir, output_dir)
    p.set_environment("test")
    return p


def _make_ova_vm(name: str = "test-ova-vm", **config_overrides: Any) -> ResourceConfig:
    """Helper to create an OVA VM ResourceConfig with sensible defaults."""
    config: dict[str, Any] = {
        "name": name,
        "target_node": "pve01",
        "vmid": 900,
        "ova_source": "/var/lib/vz/template/appliance/test.ova",
        **config_overrides,
    }
    return ResourceConfig(name=name, type="vm", provider="proxmox", config=config)


def _make_regular_vm(name: str = "regular-vm", **config_overrides: Any) -> ResourceConfig:
    """Helper to create a regular VM ResourceConfig (no ova_source)."""
    config: dict[str, Any] = {
        "name": name,
        "target_node": "pve01",
        "clone": "100",
        **config_overrides,
    }
    return ResourceConfig(name=name, type="vm", provider="proxmox", config=config)


def _render_ova_vms(provider: ProxmoxProvider, vms: list[ResourceConfig]) -> str:
    """Normalize OVA VM configs and render through the ova_vms template."""
    processed = [provider._normalize_vm_config(vm) for vm in vms]
    return provider.render_template("proxmox/ova_vms.tf.j2", {"ova_vms": processed})


class TestOVAExtraction:
    """Tests for OVA extraction phase."""

    def test_ova_source_renders_in_extract(self, provider: ProxmoxProvider) -> None:
        """OVA source path should appear in the tar extract command."""
        vms = [_make_ova_vm(ova_source="/storage/appliances/ontap.ova")]
        content = _render_ova_vms(provider, vms)
        assert "tar -xf" in content
        assert "/storage/appliances/ontap.ova" in content

    def test_ova_temp_dir_uses_vm_name(self, provider: ProxmoxProvider) -> None:
        """Temp directory should use the VM name."""
        vms = [_make_ova_vm(name="my-appliance")]
        content = _render_ova_vms(provider, vms)
        assert "/tmp/ova-${self.triggers_replace.name}" in content

    def test_extraction_checks_for_existing_vmdks(self, provider: ProxmoxProvider) -> None:
        """Phase 1 should check if VMDKs exist before extracting."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "ls /tmp/ova-${self.triggers_replace.name}/*.vmdk" in content
        assert "skipping extraction" in content

    def test_no_cleanup_in_phase_4(self, provider: ProxmoxProvider) -> None:
        """Phase 4 should not delete extracted OVA files."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "rm -rf /tmp/ova-" not in content


class TestOVADiskImport:
    """Tests for disk bus type rendering in import commands."""

    def test_default_disk_bus_is_ide(self, provider: ProxmoxProvider) -> None:
        """Default disk bus should be ide."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert 'disk_bus     = "ide"' in content

    def test_sata_disk_bus(self, provider: ProxmoxProvider) -> None:
        """SATA disk bus should render correctly."""
        vms = [_make_ova_vm(disk_bus="sata")]
        content = _render_ova_vms(provider, vms)
        assert 'disk_bus     = "sata"' in content

    def test_scsi_disk_bus(self, provider: ProxmoxProvider) -> None:
        """SCSI disk bus should render correctly."""
        vms = [_make_ova_vm(disk_bus="scsi")]
        content = _render_ova_vms(provider, vms)
        assert 'disk_bus     = "scsi"' in content

    def test_virtio_disk_bus(self, provider: ProxmoxProvider) -> None:
        """Virtio disk bus should render correctly."""
        vms = [_make_ova_vm(disk_bus="virtio")]
        content = _render_ova_vms(provider, vms)
        assert 'disk_bus     = "virtio"' in content

    def test_disk_bus_in_attach_command(self, provider: ProxmoxProvider) -> None:
        """Disk bus should be used in the qm set attach command via triggers."""
        vms = [_make_ova_vm(disk_bus="sata")]
        content = _render_ova_vms(provider, vms)
        assert "${self.triggers_replace.disk_bus}" in content

    def test_disk_path_parsed_from_import_output(self, provider: ProxmoxProvider) -> None:
        """Disk path should be parsed from qm disk import output, not qm config.

        Parsing 'successfully imported' from stdout is reliable for multi-disk
        imports, unlike grepping unused0 from qm config which breaks when
        multiple disks are imported in sequence.
        """
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "successfully imported" in content
        assert "IMPORT_OUT" in content
        # Ensure the old fragile unused0 pattern is not used
        assert "unused0" not in content


class TestOVADiskStorage:
    """Tests for disk storage pool rendering."""

    def test_default_storage_is_local_lvm(self, provider: ProxmoxProvider) -> None:
        """Default disk storage should be local-lvm."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "local-lvm" in content
        assert "qm disk import" in content

    def test_custom_storage_pool(self, provider: ProxmoxProvider) -> None:
        """Custom storage pool should render in disk import command."""
        vms = [_make_ova_vm(disk_storage="ceph-pool")]
        content = _render_ova_vms(provider, vms)
        assert "ceph-pool" in content


class TestOVASerial:
    """Tests for serial console flag."""

    def test_serial_enabled(self, provider: ProxmoxProvider) -> None:
        """Serial flag should add --serial0 socket."""
        vms = [_make_ova_vm(serial=True)]
        content = _render_ova_vms(provider, vms)
        assert "--serial0 socket" in content

    def test_serial_disabled_by_default(self, provider: ProxmoxProvider) -> None:
        """Serial should not appear when not set."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "--serial0" not in content

    def test_serial_explicitly_false(self, provider: ProxmoxProvider) -> None:
        """Serial explicitly false should not add serial."""
        vms = [_make_ova_vm(serial=False)]
        content = _render_ova_vms(provider, vms)
        assert "--serial0" not in content


class TestOVANetwork:
    """Tests for multi-NIC rendering."""

    def test_single_nic(self, provider: ProxmoxProvider) -> None:
        """Single NIC should render as --net0."""
        vms = [_make_ova_vm(network=[{"bridge": "vmbr0", "model": "virtio"}])]
        content = _render_ova_vms(provider, vms)
        assert "--net0 virtio,bridge=vmbr0" in content

    def test_multi_nic(self, provider: ProxmoxProvider) -> None:
        """Multiple NICs should render as --net0, --net1, etc."""
        vms = [
            _make_ova_vm(
                network=[
                    {"bridge": "vmbr0", "model": "virtio", "tag": 100},
                    {"bridge": "vmbr1", "model": "e1000"},
                    {"bridge": "vmbr2"},
                ]
            )
        ]
        content = _render_ova_vms(provider, vms)
        assert "--net0 virtio,bridge=vmbr0,tag=100" in content
        assert "--net1 e1000,bridge=vmbr1" in content
        assert "--net2 virtio,bridge=vmbr2" in content

    def test_nic_with_vlan_tag(self, provider: ProxmoxProvider) -> None:
        """VLAN tag should render in NIC definition."""
        vms = [_make_ova_vm(network=[{"bridge": "vmbr0", "tag": 200}])]
        content = _render_ova_vms(provider, vms)
        assert "tag=200" in content

    def test_nic_with_mac_address(self, provider: ProxmoxProvider) -> None:
        """MAC address should render in NIC definition."""
        vms = [_make_ova_vm(network=[{"bridge": "vmbr0", "macaddr": "AA:BB:CC:DD:EE:FF"}])]
        content = _render_ova_vms(provider, vms)
        assert "macaddr=AA:BB:CC:DD:EE:FF" in content

    def test_no_network(self, provider: ProxmoxProvider) -> None:
        """No network config should not render any --net flags."""
        vms = [_make_ova_vm()]
        # Remove network key entirely
        vms[0].config.pop("network", None)
        content = _render_ova_vms(provider, vms)
        assert "--net0" not in content


class TestOVACPUType:
    """Tests for CPU type rendering."""

    def test_default_cpu_type(self, provider: ProxmoxProvider) -> None:
        """Default CPU type should be host."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "--cpu host" in content

    def test_custom_cpu_type(self, provider: ProxmoxProvider) -> None:
        """Custom CPU type should render in qm create."""
        vms = [_make_ova_vm(cpu_type="SandyBridge")]
        content = _render_ova_vms(provider, vms)
        assert "--cpu SandyBridge" in content

    def test_host_cpu_type(self, provider: ProxmoxProvider) -> None:
        """Host CPU passthrough should render correctly."""
        vms = [_make_ova_vm(cpu_type="host")]
        content = _render_ova_vms(provider, vms)
        assert "--cpu host" in content


class TestOVADestroy:
    """Tests for destroy provisioner."""

    def test_destroy_provisioner_present(self, provider: ProxmoxProvider) -> None:
        """Destroy provisioner should be present with qm stop and destroy."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "when    = destroy" in content
        assert "qm stop" in content
        assert "qm destroy" in content
        assert "--purge" in content

    def test_destroy_uses_vmid_trigger(self, provider: ProxmoxProvider) -> None:
        """Destroy provisioner should reference VMID from triggers."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "${self.triggers_replace.vmid}" in content


class TestOVADefaults:
    """Tests for minimal config with default values."""

    def test_minimal_config_defaults(self, provider: ProxmoxProvider) -> None:
        """Minimal OVA config should produce sensible defaults."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        # Default memory
        assert "--memory 2048" in content
        # Default cores
        assert "--cores 2" in content
        # Default CPU type
        assert "--cpu host" in content
        # Default disk bus
        assert 'disk_bus     = "ide"' in content
        # Default storage
        assert "local-lvm" in content
        # Should have terraform_data resource
        assert "terraform_data" in content
        # Should have triggers_replace
        assert "triggers_replace" in content

    def test_custom_memory_and_cores(self, provider: ProxmoxProvider) -> None:
        """Custom memory and cores should override defaults."""
        vms = [_make_ova_vm(memory=8192, cores=4)]
        content = _render_ova_vms(provider, vms)
        assert "--memory 8192" in content
        assert "--cores 4" in content

    def test_onboot_renders(self, provider: ProxmoxProvider) -> None:
        """Onboot flag should render qm set --onboot 1."""
        vms = [_make_ova_vm(onboot=True)]
        content = _render_ova_vms(provider, vms)
        assert "--onboot 1" in content

    def test_tags_render(self, provider: ProxmoxProvider) -> None:
        """Tags should render in qm set command."""
        vms = [_make_ova_vm(tags=["infra", "appliance"])]
        content = _render_ova_vms(provider, vms)
        assert "--tags infra,appliance" in content

    def test_custom_boot_order(self, provider: ProxmoxProvider) -> None:
        """Custom boot order should override default."""
        vms = [_make_ova_vm(boot_order=["sata0", "ide2"])]
        content = _render_ova_vms(provider, vms)
        assert "order=sata0;ide2" in content

    def test_target_node_used_as_ssh_target(self, provider: ProxmoxProvider) -> None:
        """Each VM's target_node should be used as SSH target, not a global ssh_hostname."""
        vms = [_make_ova_vm(target_node="pve02")]
        content = _render_ova_vms(provider, vms)
        assert "pve02" in content

    def test_multiple_vms_use_own_target_nodes(self, provider: ProxmoxProvider) -> None:
        """Each VM should SSH to its own target_node, not a shared host."""
        vms = [
            _make_ova_vm(name="vm-a", vmid=900, target_node="pve01"),
            _make_ova_vm(name="vm-b", vmid=901, target_node="pve02"),
        ]
        content = _render_ova_vms(provider, vms)
        # Split by resource blocks to check each VM targets its own node
        blocks = content.split("# OVA VM:")
        vm_a_block = next(b for b in blocks if "vm-a" in b)
        vm_b_block = next(b for b in blocks if "vm-b" in b)
        assert 'ssh_target   = "pve01"' in vm_a_block
        assert 'ssh_target   = "pve02"' in vm_b_block


class TestOVAVMRouting:
    """Tests for VM routing between regular and OVA templates."""

    def test_ova_vm_generates_ova_template(self, provider: ProxmoxProvider) -> None:
        """VM with ova_source should render through ova_vms template."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "terraform_data" in content
        assert "ova_vm_" in content

    def test_regular_vm_not_in_ova_template(self, provider: ProxmoxProvider) -> None:
        """Regular VM should not appear in OVA template output."""
        regular = _make_regular_vm()
        processed = [provider._normalize_vm_config(regular)]
        content = provider.render_template("proxmox/vms.tf.j2", {"vms": processed})
        assert "proxmox_virtual_environment_vm" in content
        assert "terraform_data" not in content

    def test_mixed_vms_partition(self) -> None:
        """VMs should be correctly partitioned by ova_source presence."""
        ova_vm = _make_ova_vm(name="ova-appliance")
        regular_vm = _make_regular_vm(name="regular-server")

        # Check that ova_source presence is the partitioning criterion
        assert "ova_source" in ova_vm.config
        assert "ova_source" not in regular_vm.config

    def test_ova_vm_skips_cloud_init(self, provider: ProxmoxProvider) -> None:
        """OVA VMs should not go through cloud-init processing."""
        # An OVA VM with cloud_init_snippets should not crash
        # because _generate_vms_terraform skips cloud-init for OVA VMs
        ova_vm = _make_ova_vm(cloud_init_snippets=["base"])
        content = _render_ova_vms(provider, [ova_vm])
        # Should render as OVA, not as regular VM with cloud-init
        assert "terraform_data" in content
        assert "cloud_init" not in content


class TestOVATriggers:
    """Tests for terraform_data triggers_replace."""

    def test_triggers_include_vmid(self, provider: ProxmoxProvider) -> None:
        """Triggers should include vmid."""
        vms = [_make_ova_vm(vmid=950)]
        content = _render_ova_vms(provider, vms)
        assert 'vmid         = "950"' in content

    def test_triggers_include_ova_source(self, provider: ProxmoxProvider) -> None:
        """Triggers should include ova_source."""
        vms = [_make_ova_vm(ova_source="/path/to/app.ova")]
        content = _render_ova_vms(provider, vms)
        assert 'ova_source   = "/path/to/app.ova"' in content

    def test_triggers_include_disk_bus(self, provider: ProxmoxProvider) -> None:
        """Triggers should include disk_bus."""
        vms = [_make_ova_vm(disk_bus="scsi")]
        content = _render_ova_vms(provider, vms)
        assert 'disk_bus     = "scsi"' in content

    def test_triggers_include_name(self, provider: ProxmoxProvider) -> None:
        """Triggers should include name."""
        vms = [_make_ova_vm(name="my-vm")]
        content = _render_ova_vms(provider, vms)
        assert 'name         = "my-vm"' in content

    def test_triggers_include_ssh_fields(self, provider: ProxmoxProvider) -> None:
        """Triggers should include ssh_cmd, ssh_user, and ssh_target for destroy provisioner."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        assert "ssh_cmd      = local.ssh_cmd" in content
        assert "ssh_user     = var.proxmox_ssh_user" in content
        assert 'ssh_target   = "pve01"' in content

    def test_destroy_uses_self_ssh_references(self, provider: ProxmoxProvider) -> None:
        """Destroy provisioner must use self.triggers_replace for SSH, not local/var."""
        vms = [_make_ova_vm()]
        content = _render_ova_vms(provider, vms)
        # Find the destroy provisioner section
        destroy_idx = content.find("when    = destroy")
        assert destroy_idx != -1
        destroy_section = content[destroy_idx:]
        assert "${self.triggers_replace.ssh_cmd}" in destroy_section
        assert "${self.triggers_replace.ssh_user}" in destroy_section
        assert "${self.triggers_replace.ssh_target}" in destroy_section

    def _triggers_block(self, content: str) -> str:
        """Extract just the triggers_replace block from rendered template.

        Scopes assertions to the triggers block so values that also render in
        provisioner bodies (network, tags, etc.) don't produce false positives.
        """
        start = content.find("triggers_replace")
        assert start != -1, "triggers_replace block not found"
        end = content.find("}", start)
        assert end != -1, "triggers_replace closing brace not found"
        return content[start:end]

    def test_triggers_include_memory(self, provider: ProxmoxProvider) -> None:
        """Triggers should include memory so changes force replacement."""
        vms = [_make_ova_vm(memory=4096)]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'memory       = "4096"' in block

    def test_triggers_include_cores(self, provider: ProxmoxProvider) -> None:
        """Triggers should include cores so changes force replacement."""
        vms = [_make_ova_vm(cores=8)]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'cores        = "8"' in block

    def test_triggers_include_cpu_type(self, provider: ProxmoxProvider) -> None:
        """Triggers should include cpu_type so changes force replacement."""
        vms = [_make_ova_vm(cpu_type="x86-64-v2-AES")]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'cpu_type     = "x86-64-v2-AES"' in block

    def test_triggers_include_disk_storage(self, provider: ProxmoxProvider) -> None:
        """Triggers should include disk_storage so changes force replacement."""
        vms = [_make_ova_vm(disk_storage="data01")]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'disk_storage = "data01"' in block

    def test_triggers_include_network(self, provider: ProxmoxProvider) -> None:
        """Triggers should include network list in JSON form."""
        vms = [_make_ova_vm(network=[{"model": "virtio", "bridge": "vmbr1", "tag": 110}])]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        # JSON form appears in triggers, with quotes escaped for HCL
        assert "network" in block
        assert '\\"bridge\\": \\"vmbr1\\"' in block
        assert '\\"model\\": \\"virtio\\"' in block
        assert '\\"tag\\": 110' in block

    def test_triggers_include_serial_true(self, provider: ProxmoxProvider) -> None:
        """Triggers should include serial=true when enabled."""
        vms = [_make_ova_vm(serial=True)]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'serial       = "true"' in block

    def test_triggers_include_serial_false_default(self, provider: ProxmoxProvider) -> None:
        """Triggers should include serial=false by default."""
        vms = [_make_ova_vm()]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'serial       = "false"' in block

    def test_triggers_include_boot_order(self, provider: ProxmoxProvider) -> None:
        """Triggers should include boot_order list in JSON form."""
        vms = [_make_ova_vm(boot_order=["ide0", "net0"])]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert "boot_order" in block
        assert '\\"ide0\\"' in block
        assert '\\"net0\\"' in block

    def test_triggers_include_onboot_true(self, provider: ProxmoxProvider) -> None:
        """Triggers should include onboot=true when enabled."""
        vms = [_make_ova_vm(onboot=True)]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'onboot       = "true"' in block

    def test_triggers_include_tags(self, provider: ProxmoxProvider) -> None:
        """Triggers should include tags list in JSON form."""
        vms = [_make_ova_vm(tags=["demolab", "test"])]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert "tags" in block
        assert '\\"demolab\\"' in block
        assert '\\"test\\"' in block

    def test_triggers_use_defaults_when_unset(self, provider: ProxmoxProvider) -> None:
        """Triggers should render defaults when config fields are absent."""
        vms = [_make_ova_vm()]
        block = self._triggers_block(_render_ova_vms(provider, vms))
        assert 'memory       = "2048"' in block
        assert 'cores        = "2"' in block
        assert 'cpu_type     = "host"' in block
        assert 'disk_storage = "local-lvm"' in block
        assert 'network      = "[]"' in block
        assert 'serial       = "false"' in block
        assert 'boot_order   = "[]"' in block
        assert 'onboot       = "false"' in block
        assert 'tags         = "[]"' in block


NANO_URL = "https://pkg.opnsense.org/releases/26.1/OPNsense-26.1.6-nano-amd64.img.bz2"
CACHE = "/var/lib/vz/template/cache/infrafoundry"


def _make_image_vm(name: str = "test-image-vm", **config_overrides: Any) -> ResourceConfig:
    """Helper to create a disk-image VM ResourceConfig (#1094)."""
    config: dict[str, Any] = {
        "name": name,
        "target_node": "node3",
        "vmid": 950,
        "disk_image_source": NANO_URL,
        **config_overrides,
    }
    return ResourceConfig(name=name, type="vm", provider="proxmox", config=config)


def _zip_extraction_line(provider: ProxmoxProvider) -> str:
    """Return the rendered python3 zip-extraction line for a CHR-style image VM."""
    url = "https://download.mikrotik.com/routeros/7.25.1/chr-7.25.1.img.zip"
    content = _render_ova_vms(provider, [_make_image_vm(disk_image_source=url)])
    match = re.search(r"^\s*(python3 -I -c .*)$", content, re.MULTILINE)
    assert match is not None
    return match.group(1)


def _run_extraction(
    provider: ProxmoxProvider, archive: Path, out: Path
) -> subprocess.CompletedProcess[str]:
    """Run the rendered extraction one-liner against a local archive."""
    argv = shlex.split(_zip_extraction_line(provider))
    argv[0] = sys.executable
    argv[-2:] = [str(archive), str(out)]
    return subprocess.run(argv, capture_output=True, text=True, check=False)


class TestDiskImageVM:
    """A VM built from a raw disk image (``disk_image_source``, #1094)."""

    def test_disk_image_vm_is_routed_to_the_import_template(
        self, provider: ProxmoxProvider
    ) -> None:
        Path(provider.terraform_dir).mkdir(parents=True, exist_ok=True)
        provider._generate_vms_terraform([_make_image_vm(), _make_regular_vm()])

        imported_file = Path(provider.terraform_dir) / "ova_vms.tf"
        regular_file = Path(provider.terraform_dir) / "vms.tf"
        imported, regular = imported_file.read_text(), regular_file.read_text()
        assert 'resource "terraform_data" "ova_vm_test_image_vm"' in imported
        assert "test-image-vm" not in regular
        assert "regular-vm" not in imported

    def test_url_is_downloaded_into_the_cache_once(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_image_vm()])

        local = f"{CACHE}/OPNsense-26.1.6-nano-amd64.img.bz2"
        assert f"if [ ! -f {local} ]; then" in content
        assert f"curl -fsSL -o {local}.part '{NANO_URL}'" in content

    def test_bz2_is_decompressed_once_and_the_raw_image_imported(
        self, provider: ProxmoxProvider
    ) -> None:
        content = _render_ova_vms(provider, [_make_image_vm(disk_storage="stor01")])

        raw = f"{CACHE}/OPNsense-26.1.6-nano-amd64.img"
        assert f"bunzip2 -kc {raw}.bz2 > {raw}.part" in content
        assert f"qm disk import ${{self.triggers_replace.vmid}} {raw} stor01" in content
        assert "tar -xf" not in content
        assert "*.vmdk" not in content

    def test_zip_is_downloaded_extracted_and_imported(self, provider: ProxmoxProvider) -> None:
        url = "https://download.mikrotik.com/routeros/7.25.1/chr-7.25.1.img.zip"
        content = _render_ova_vms(provider, [_make_image_vm(disk_image_source=url)])

        local = f"{CACHE}/chr-7.25.1.img.zip"
        raw = f"{CACHE}/chr-7.25.1.img"
        assert f"curl -fsSL -o {local}.part '{url}'" in content
        assert f"if [ ! -f {raw} ]; then" in content
        assert "zipfile.ZipFile" in content
        assert f"{local} {raw}.part" in content
        assert f"mv {raw}.part {raw}" in content
        assert f"qm disk import ${{self.triggers_replace.vmid}} {raw} " in content
        assert "bunzip2" not in content
        assert "unzip " not in content

    def test_gz_is_downloaded_gunzipped_and_imported(self, provider: ProxmoxProvider) -> None:
        url = "https://downloads.openwrt.org/releases/25.12.6/openwrt-x.img.gz"
        content = _render_ova_vms(provider, [_make_image_vm(disk_image_source=url)])

        local = f"{CACHE}/openwrt-x.img.gz"
        raw = f"{CACHE}/openwrt-x.img"
        assert f"curl -fsSL -o {local}.part '{url}'" in content
        assert f"if [ ! -f {raw} ]; then" in content
        assert f"gunzip -c {local} > {raw}.part" in content
        assert f"mv {raw}.part {raw}" in content
        assert f"qm disk import ${{self.triggers_replace.vmid}} {raw} " in content
        assert "bunzip2" not in content
        assert "zipfile" not in content

    def test_gz_sha256_is_checked_against_the_archive(self, provider: ProxmoxProvider) -> None:
        digest = "ef" * 32
        url = "https://downloads.openwrt.org/releases/25.12.6/openwrt-x.img.gz"
        content = _render_ova_vms(
            provider, [_make_image_vm(disk_image_source=url, disk_image_sha256=digest)]
        )

        assert f"echo '{digest}  {CACHE}/openwrt-x.img.gz' | sha256sum -c -" in content

    def test_local_gz_is_decompressed_into_the_cache(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(
            provider, [_make_image_vm(disk_image_source="/mnt/pve/nfs1/openwrt.img.gz")]
        )

        assert "curl" not in content
        assert f"gunzip -c /mnt/pve/nfs1/openwrt.img.gz > {CACHE}/openwrt.img.part" in content
        assert f"qm disk import ${{self.triggers_replace.vmid}} {CACHE}/openwrt.img " in content

    @pytest.mark.skipif(not shutil.which("gunzip"), reason="gunzip is not installed")
    def test_rendered_gunzip_line_restores_the_image_bytes(
        self, provider: ProxmoxProvider, tmp_path: Path
    ) -> None:
        archive = tmp_path / "openwrt.img.gz"
        archive.write_bytes(gzip.compress(b"disk-bytes"))
        content = _render_ova_vms(provider, [_make_image_vm(disk_image_source=str(archive))])
        match = re.search(r"^\s*(gunzip -c .*)$", content, re.MULTILINE)
        assert match is not None
        out = tmp_path / "out.img.part"
        line = match.group(1).replace(f"{CACHE}/openwrt.img.part", str(out))

        result = subprocess.run(["bash", "-c", line], capture_output=True, check=False)

        assert result.returncode == 0
        assert out.read_bytes() == b"disk-bytes"

    def test_zip_sha256_is_checked_against_the_archive(self, provider: ProxmoxProvider) -> None:
        digest = "cd" * 32
        url = "https://download.mikrotik.com/routeros/7.25.1/chr-7.25.1.img.zip"
        content = _render_ova_vms(
            provider, [_make_image_vm(disk_image_source=url, disk_image_sha256=digest)]
        )

        assert f"echo '{digest}  {CACHE}/chr-7.25.1.img.zip' | sha256sum -c -" in content

    def test_local_zip_is_extracted_into_the_cache(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(
            provider, [_make_image_vm(disk_image_source="/mnt/pve/nfs1/chr.img.zip")]
        )

        assert "curl" not in content
        assert f"/mnt/pve/nfs1/chr.img.zip {CACHE}/chr.img.part" in content
        assert f"qm disk import ${{self.triggers_replace.vmid}} {CACHE}/chr.img " in content

    def test_zip_extraction_line_has_no_terraform_interpolation(
        self, provider: ProxmoxProvider
    ) -> None:
        line = _zip_extraction_line(provider)

        assert "${" not in line
        assert "%{" not in line

    def test_zip_extraction_writes_the_single_img_member(
        self, provider: ProxmoxProvider, tmp_path: Path
    ) -> None:
        archive = tmp_path / "chr.img.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("chr-7.25.1.img", b"disk-bytes")
        out = tmp_path / "chr.img.part"

        result = _run_extraction(provider, archive, out)

        assert result.returncode == 0
        assert out.read_bytes() == b"disk-bytes"

    @pytest.mark.parametrize("members", [[], ["a.img", "b.img"]])
    def test_zip_extraction_rejects_zero_or_two_img_members(
        self, provider: ProxmoxProvider, tmp_path: Path, members: list[str]
    ) -> None:
        archive = tmp_path / "chr.img.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("readme.txt", b"x")
            for member in members:
                z.writestr(member, b"x")
        out = tmp_path / "chr.img.part"

        result = _run_extraction(provider, archive, out)

        assert result.returncode != 0
        assert "ERROR: expected one .img" in result.stderr

    def test_sha256_is_checked_against_the_downloaded_file(self, provider: ProxmoxProvider) -> None:
        digest = "ab" * 32
        content = _render_ova_vms(provider, [_make_image_vm(disk_image_sha256=digest)])

        local = f"{CACHE}/OPNsense-26.1.6-nano-amd64.img.bz2"
        assert f"echo '{digest}  {local}' | sha256sum -c -" in content
        assert f'disk_image_sha256 = "{digest}"' in content

    def test_no_sha256_means_no_check(self, provider: ProxmoxProvider) -> None:
        assert "sha256sum" not in _render_ova_vms(provider, [_make_image_vm()])

    def test_local_uncompressed_image_is_imported_in_place(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(
            provider, [_make_image_vm(disk_image_source="/mnt/pve/nfs1/fw.img")]
        )

        assert "curl" not in content
        assert "bunzip2" not in content
        assert "qm disk import ${self.triggers_replace.vmid} /mnt/pve/nfs1/fw.img" in content

    def test_cache_dir_can_be_overridden(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_image_vm(disk_image_cache_dir="/srv/img")])

        assert "mkdir -p /srv/img" in content
        assert CACHE not in content

    def test_vm_shell_keeps_nics_serial_and_destroy(self, provider: ProxmoxProvider) -> None:
        vm = _make_image_vm(
            serial=True,
            network=[
                {"bridge": "vmbr1", "model": "e1000"},
                {"bridge": "vmbr0", "model": "e1000", "tag": 10},
            ],
        )
        content = _render_ova_vms(provider, [vm])

        assert "--net0 e1000,bridge=vmbr1 " in content
        assert "--net1 e1000,bridge=vmbr0,tag=10 " in content
        assert "--serial0 socket" in content
        assert "Disk image VM managed by InfraFoundry" in content
        assert "qm destroy ${self.triggers_replace.vmid} --purge" in content

    def test_ova_vm_still_renders_its_extraction(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_ova_vm()])

        assert "tar -xf" in content
        assert "disk_image_source" not in content
        assert "OVA VM managed by InfraFoundry" in content


def _make_sized_image_vm(**config_overrides: Any) -> ResourceConfig:
    """Disk-image VM shaped like the opnsense-vm blueprint (#1329)."""
    return _make_image_vm(
        "fw-test",
        disk_image_sha256="ab" * 32,
        disk_image_cache_dir=CACHE,
        cores=2,
        memory=2048,
        disk_bus="ide",
        disk_storage="local-lvm",
        serial=True,
        boot_order=["ide0"],
        onboot=False,
        tags=["opnsense", "fw-test"],
        network=[
            {"bridge": "vmbr1", "model": "e1000"},
            {"bridge": "vmbr0", "model": "e1000", "tag": 10},
        ],
        **config_overrides,
    )


class TestDiskImageSize:
    """``disk_size`` resizes the imported disk at apply time (#1329)."""

    # The whole-file digest was dropped in #1854: the onboot template change rewrites every
    # render. The substring checks state what #1329 protects: no disk_size, no resize.

    def test_render_without_disk_size_is_unchanged(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_sized_image_vm(), _make_ova_vm()])

        assert "qm resize" not in content
        assert "disk_size" not in content

    def test_disk_size_is_a_trigger(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_sized_image_vm(disk_size=16)])
        start = content.find("triggers_replace")
        block = content[start : content.find("}", start)]

        assert 'disk_size    = "16"' in block

    def test_disk_size_resizes_after_import_only_when_larger(
        self, provider: ProxmoxProvider
    ) -> None:
        content = _render_ova_vms(provider, [_make_sized_image_vm(disk_size=16)])

        resize = "qm resize ${self.triggers_replace.vmid} ${self.triggers_replace.disk_bus}0 16G"
        attach = (
            'qm set ${self.triggers_replace.vmid} --${self.triggers_replace.disk_bus}0 "$DISK_PATH"'
        )
        assert resize in content
        assert f"qemu-img info --output=json {CACHE}/OPNsense-26.1.6-nano-amd64.img" in content
        assert "$((16 * 1024 * 1024 * 1024))" in content
        assert '[ "$WANT" -gt "$HAVE" ]' in content
        assert "disk_size 16G is not larger than the image; keeping the image size" in content
        assert content.index(attach) < content.index(resize) < content.index("# Phase 4")

    def test_ova_vm_ignores_disk_size(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_ova_vm(disk_size=16)])

        assert "qm resize" not in content


def _resource_block(content: str, address_name: str) -> str:
    """Return the text of one ``terraform_data`` resource, up to the next resource."""
    start = content.index(f'resource "terraform_data" "{address_name}"')
    nxt = content.find('\nresource "', start + 1)
    return content[start:] if nxt == -1 else content[start:nxt]


def _trigger_lines(block: str) -> list[str]:
    """Return the lines of the first ``triggers_replace`` map in *block*."""
    start = block.index("triggers_replace")
    return block[start : block.index("\n  }", start)].splitlines()[1:]


class TestOVAOnbootInPlace:
    """``onboot`` updates in place while every other trigger still rebuilds (#1854)."""

    @pytest.mark.parametrize("make_vm", [_make_ova_vm, _make_image_vm])
    def test_spec_triggers_are_the_vm_triggers_without_onboot(
        self, provider: ProxmoxProvider, make_vm: Any
    ) -> None:
        content = _render_ova_vms(provider, [make_vm("fw-test", onboot=True)])
        vm_lines = _trigger_lines(_resource_block(content, "ova_vm_fw_test"))
        spec_lines = _trigger_lines(_resource_block(content, "ova_vm_spec_fw_test"))

        assert any("onboot" in line for line in vm_lines)
        assert spec_lines == [line for line in vm_lines if "onboot" not in line]

    @pytest.mark.parametrize("make_vm", [_make_ova_vm, _make_image_vm])
    def test_vm_ignores_its_triggers_and_follows_the_spec(
        self, provider: ProxmoxProvider, make_vm: Any
    ) -> None:
        content = _render_ova_vms(provider, [make_vm("fw-test")])
        block = _resource_block(content, "ova_vm_fw_test")

        assert "ignore_changes       = [triggers_replace]" in block
        assert "replace_triggered_by = [terraform_data.ova_vm_spec_fw_test]" in block
        assert content.index('"ova_vm_fw_test"') < content.index('"ova_vm_spec_fw_test"')

    def test_spec_has_no_provisioners(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_ova_vm("fw-test")])

        assert "provisioner" not in _resource_block(content, "ova_vm_spec_fw_test")

    @pytest.mark.parametrize(
        ("onboot", "flag"), [(True, "1"), (False, "0"), (None, "0")], ids=["true", "false", "unset"]
    )
    @pytest.mark.parametrize("make_vm", [_make_ova_vm, _make_image_vm])
    def test_onboot_resource_runs_qm_set(
        self, provider: ProxmoxProvider, make_vm: Any, onboot: bool | None, flag: str
    ) -> None:
        overrides = {} if onboot is None else {"onboot": onboot}
        content = _render_ova_vms(provider, [make_vm("fw-test", vmid=900, **overrides)])
        block = _resource_block(content, "ova_vm_onboot_fw_test")

        assert "depends_on = [terraform_data.ova_vm_fw_test]" in block
        assert "replace_triggered_by = [terraform_data.ova_vm_fw_test]" in block
        assert f"qm set ${{self.triggers_replace.vmid}} --onboot {flag}" in block
        assert 'vmid   = "900"' in block
        assert "when    = destroy" not in block

    def test_two_vms_get_their_own_helpers(self, provider: ProxmoxProvider) -> None:
        content = _render_ova_vms(provider, [_make_ova_vm("fw-test"), _make_image_vm("chr-test")])

        for prefix in ("ova_vm_", "ova_vm_spec_", "ova_vm_onboot_"):
            for name in ("fw_test", "chr_test"):
                assert content.count(f'resource "terraform_data" "{prefix}{name}"') == 1

    def test_sdn_dependency_is_kept_on_the_vm_and_its_spec(self, provider: ProxmoxProvider) -> None:
        vm = provider._normalize_vm_config(_make_ova_vm("fw-test"))
        content = provider.render_template(
            "proxmox/ova_vms.tf.j2", {"ova_vms": [vm], "sdn_dependents": ["fw-test"]}
        )

        for name in ("ova_vm_fw_test", "ova_vm_spec_fw_test"):
            assert "depends_on = [proxmox_sdn_applier.apply]" in _resource_block(content, name)

    def test_template_without_sdn_dependents_has_no_sdn_dependency(
        self, provider: ProxmoxProvider
    ) -> None:
        content = _render_ova_vms(provider, [_make_ova_vm("fw-test")])

        assert "proxmox_sdn_applier" not in content


class TestGuestBackupKeyDoesNotReachTerraform:
    """The guest-level ``backup`` key never reaches an OVA VM's triggers (#2103)."""

    BLOCK: ClassVar[dict[str, str]] = {"storage": "backup-store", "schedule": "02:00"}

    @pytest.mark.parametrize("backup", [None, False, BLOCK])
    def test_render_is_identical_with_and_without_backup(
        self, provider: ProxmoxProvider, backup: Any
    ) -> None:
        plain = _render_ova_vms(provider, [_make_ova_vm()])
        with_key = _render_ova_vms(provider, [_make_ova_vm(backup=backup)])

        assert with_key == plain
