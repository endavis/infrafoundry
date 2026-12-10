"""Opt-in cloud-init network config for Proxmox VMs (#1876)."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.terraform_runner import TerraformRunner
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.cloud_init_network import (
    build_network_data,
    fallback_reason,
)
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext
from infrafoundry.providers.proxmox.validators.vm_config_validator import VMConfigValidator

MAC = "02:00:00:00:00:01"
USER_DATA = "packages:\n- curl\n"

# The rendering of this VM before #1876, captured from the unchanged code.
BASELINE_VM: dict[str, Any] = {
    "name": "vm-01",
    "vmid": 101,
    "target_node": "node1",
    "clone": 9000,
    "ipconfig": "ip=192.0.2.10/24,gw=192.0.2.1",
    "cloud_init_extra": {"packages": ["curl"]},
    "cloud_init_dns": {"servers": ["192.0.2.53"]},
    "network": [{"bridge": "vmbr0", "macaddr": MAC}],
}
BASELINE_RENDER = """# Cloud-init user-data from merged snippets
resource "proxmox_virtual_environment_file" "cloud_init_user_data_vm_01" {
  content_type = "snippets"
  datastore_id = "stor01"
  node_name    = "node1"

  source_raw {
    data = <<-EOF
    #cloud-config
    packages:
    - curl

    EOF

    file_name = "cloud-init-user-data-vm-01.yml"
  }
}

resource "proxmox_virtual_environment_vm" "vm_01" {
  name        = "vm-01"
  node_name   = "node1"
  vm_id       = 101

  # Clone from existing template/VM
  clone {
    vm_id = 9000
  }



  # CPU Configuration
  cpu {
    cores   = 2
    sockets = 1
    type    = "host"
  }

  # Memory Configuration
  memory {
    dedicated = 2048
    floating  = 2048
  }




  # Network Configuration
  network_device {
    bridge      = "vmbr0"
    mac_address = "02:00:00:00:00:01"
  }


  # Cloud-init Configuration
  initialization {
    datastore_id = "local-lvm"

    # Network configuration via ip_config (rendered once, with or without custom user-data)
    ip_config {
      ipv4 {
        address = "192.0.2.10/24"
        gateway = "192.0.2.1"
      }
    }


    # Cloud-init user-data (from snippet merge or Tailscale module)
    user_data_file_id = proxmox_virtual_environment_file.cloud_init_user_data_vm_01.id

    dns {
      servers = ["192.0.2.53"]
    }
  }

  # Boot and startup

  # Tags
  tags = ["192.0.2.10"]
}

"""


def _config(**extra: Any) -> dict[str, Any]:
    """An eligible DHCP clone that opts in; ``extra`` overrides or adds keys."""
    base: dict[str, Any] = {
        "name": "vm-01",
        "target_node": "node1",
        "clone": 9000,
        "cloud_init_network": True,
        "cloud_init_user_data": USER_DATA,
        "network": [{"bridge": "vmbr0", "macaddr": MAC}],
    }
    base.update(extra)
    return base


def _data(**extra: Any) -> dict[str, Any]:
    text = build_network_data(_config(**extra))
    assert text is not None
    loaded: dict[str, Any] = yaml.safe_load(text)
    return loaded


def _generate(tmp_path: Path, vm_type: str, config: dict[str, Any]) -> dict[str, str]:
    provider = ProxmoxProvider(tmp_path / "config", tmp_path / "output")
    provider.set_environment("test")
    written: dict[str, str] = {}

    def capture(template: str, context: dict[str, Any], output_name: str) -> None:
        written[output_name] = provider.render_template(template, context)

    provider.render_and_write_terraform = capture  # type: ignore[method-assign, assignment]
    vm = ResourceConfig(name=config["name"], type=vm_type, provider="proxmox", config=config)
    provider._generate_vms_terraform([vm])
    return written


def _render(tmp_path: Path, **extra: Any) -> str:
    config = {k: v for k, v in BASELINE_VM.items() if k != "cloud_init_extra"}
    config["cloud_init_extra"] = {"packages": ["curl"]}
    config.update(extra)
    config = {k: v for k, v in config.items() if v is not None}
    return _generate(tmp_path, "vm", config)["vms.tf"]


def test_dhcp_clone_renders_mac_match_without_set_name() -> None:
    assert _data() == {
        "version": 2,
        "ethernets": {"net0": {"match": {"macaddress": MAC}, "dhcp4": True}},
    }


def test_text_has_no_set_name() -> None:
    assert "set-name" not in (build_network_data(_config()) or "")


def test_uppercase_mac_is_lowercased() -> None:
    data = _data(network=[{"macaddr": "02:00:00:AA:BB:CC"}])

    assert data["ethernets"]["net0"]["match"] == {"macaddress": "02:00:00:aa:bb:cc"}


def test_digit_only_mac_survives_yaml_round_trip() -> None:
    data = _data(network=[{"macaddr": "12:00:00:00:00:01"}])

    assert data["ethernets"]["net0"]["match"] == {"macaddress": "12:00:00:00:00:01"}


def test_dict_shaped_network_is_accepted() -> None:
    data = _data(network={"macaddr": MAC})

    assert data["ethernets"]["net0"]["match"] == {"macaddress": MAC}


def test_dhcp_with_dns_adds_nameservers() -> None:
    data = _data(
        ipconfig="ip=dhcp", cloud_init_dns={"servers": ["192.0.2.53"], "domain": "example.com"}
    )

    nic = data["ethernets"]["net0"]
    assert nic["dhcp4"] is True
    assert nic["nameservers"] == {"addresses": ["192.0.2.53"], "search": ["example.com"]}


def test_static_with_gateway_and_dns() -> None:
    data = _data(
        ipconfig="ip=192.0.2.10/24,gw=192.0.2.1", cloud_init_dns={"servers": ["192.0.2.53"]}
    )

    nic = data["ethernets"]["net0"]
    assert nic["addresses"] == ["192.0.2.10/24"]
    assert nic["routes"] == [{"to": "default", "via": "192.0.2.1"}]
    assert nic["nameservers"] == {"addresses": ["192.0.2.53"]}
    assert "dhcp4" not in nic


def test_static_without_gateway_has_no_routes() -> None:
    data = _data(ipconfig="ip=192.0.2.10/24", cloud_init_dns={"servers": ["192.0.2.53"]})

    assert "routes" not in data["ethernets"]["net0"]


def test_terraform_interpolation_is_escaped() -> None:
    text = build_network_data(
        _config(ipconfig="ip=dhcp", cloud_init_dns={"servers": [], "domain": "${x}.%{y}"})
    )

    assert text is not None
    assert "$${x}" in text
    assert "%%{y}" in text


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"cloud_init_network": False}, None),
        ({"ipconfig": "ip=192.0.2.10/24,gw=192.0.2.1"}, "cloud_init_dns"),
        (
            {"ipconfig": "ip=192.0.2.10", "cloud_init_dns": {"servers": ["192.0.2.53"]}},
            "prefix length",
        ),
        ({"ipconfig": "ip=manual"}, "ip=<ipv4>"),
        ({"ipconfig": "ip6=2001:db8::1/64"}, "neither dhcp"),
        ({"clone": None}, "not a clone"),
        ({"network": None}, "macaddr"),
        ({"network": [{"bridge": "vmbr0"}]}, "macaddr"),
        ({"iso": "local:iso/a.iso"}, "iso"),
        ({"cloud_init_user_data": None}, "user-data"),
    ],
)
def test_fallback_cases_render_nothing(overrides: dict[str, Any], reason: str | None) -> None:
    config = _config(**overrides)

    assert build_network_data(config) is None
    got = fallback_reason(config)
    if reason is None:
        assert got is None
    else:
        assert got is not None
        assert reason in got


def test_key_unset_renders_nothing() -> None:
    config = _config()
    del config["cloud_init_network"]

    assert build_network_data(config) is None
    assert fallback_reason(config) is None


def test_eligible_has_no_fallback_reason() -> None:
    assert fallback_reason(_config()) is None


def test_tailscale_user_data_counts() -> None:
    config = _config(cloud_init_user_data=None, tailscale_module_config={"module_name": "ts"})

    assert build_network_data(config) is not None


# --- template -------------------------------------------------------------------------------


def test_opted_in_vm_renders_file_id_and_lifecycle(tmp_path: Path) -> None:
    rendered = _render(tmp_path, cloud_init_network=True)

    assert 'resource "proxmox_virtual_environment_file" "cloud_init_network_data_vm_01"' in rendered
    assert 'file_name = "cloud-init-network-data-vm-01.yml"' in rendered
    assert (
        "network_data_file_id = proxmox_virtual_environment_file.cloud_init_network_data_vm_01.id"
    ) in rendered
    assert "ignore_changes = [initialization[0].network_data_file_id]" in rendered
    assert "set-name" not in rendered
    assert 'address = "192.0.2.10/24"' in rendered
    assert 'servers = ["192.0.2.53"]' in rendered


def test_opted_in_tailscale_vm_renders_network_file(tmp_path: Path) -> None:
    rendered = _render(
        tmp_path,
        cloud_init_network=True,
        cloud_init_extra=None,
        ipconfig="ip=dhcp",
        tailscale={"auth": {"auth_key_secret": "tailscale.auth_key"}},
    )

    assert "cloud_init_network_data_vm_01" in rendered


def test_vm_without_the_key_renders_exactly_as_before(tmp_path: Path) -> None:
    assert _render(tmp_path) == BASELINE_RENDER


def test_false_renders_exactly_as_before(tmp_path: Path) -> None:
    assert _render(tmp_path, cloud_init_network=False) == BASELINE_RENDER


def test_opt_in_that_falls_back_renders_exactly_as_before(tmp_path: Path) -> None:
    rendered = _render(tmp_path, cloud_init_network=True, cloud_init_dns=None)

    assert "network_data" not in rendered
    assert "lifecycle" not in rendered


def test_ova_vm_is_unaffected(tmp_path: Path) -> None:
    config = {
        "name": "ova-01",
        "vmid": 5,
        "target_node": "node1",
        "ova_source": "/var/lib/vz/a.ova",
        "cloud_init_network": True,
        "network": [{"macaddr": MAC}],
    }
    files = _generate(tmp_path, "vm", config)

    assert "vms.tf" not in files
    assert "network_data" not in files["ova_vms.tf"]


def test_runner_maps_network_file_back_to_the_vm() -> None:
    name = TerraformRunner._resolve_resource_name("cloud_init_network_data_vm_01", {"vm_01"})

    assert name == "vm-01"


# --- validator ------------------------------------------------------------------------------


def _results(**config: Any) -> list[tuple[ValidationLevel, str]]:
    report = ValidationReport()
    vm = ResourceConfig(
        name="vm1",
        type="vm",
        provider="proxmox",
        config={"name": "vm1", "target_node": "node1", **config},
    )
    VMConfigValidator(report).validate(ProxmoxConfigContext(vms=[vm]))
    return [
        (r.level, r.message)
        for r in report.results
        if not r.passed and "cloud_init_network" in r.message
    ]


@pytest.mark.parametrize("value", ["yes", 1, None, []])
def test_non_bool_is_error(value: Any) -> None:
    results = _results(cloud_init_network=value)

    assert len(results) == 1
    assert results[0][0] == ValidationLevel.ERROR


def test_opted_in_without_mac_warns_with_reason() -> None:
    results = _results(
        cloud_init_network=True,
        clone=9000,
        cloud_init_extra={"a": 1},
        network=[{"bridge": "vmbr0"}],
    )

    assert len(results) == 1
    assert results[0][0] == ValidationLevel.WARNING
    assert "macaddr" in results[0][1]


def test_opted_in_without_user_data_warns() -> None:
    results = _results(cloud_init_network=True, clone=9000, network=[{"macaddr": MAC}])

    assert len(results) == 1
    assert "user-data" in results[0][1]


def test_eligible_opt_in_does_not_warn() -> None:
    assert (
        _results(
            cloud_init_network=True,
            clone=9000,
            cloud_init_extra={"a": 1},
            network=[{"macaddr": MAC}],
        )
        == []
    )


def test_not_opted_in_does_not_warn() -> None:
    assert _results(cloud_init_network=False, network=[{"bridge": "vmbr0"}]) == []
    assert _results(network=[{"bridge": "vmbr0"}]) == []


def test_ova_vm_does_not_warn() -> None:
    assert _results(cloud_init_network=True, ova_source="/var/lib/vz/a.ova") == []
