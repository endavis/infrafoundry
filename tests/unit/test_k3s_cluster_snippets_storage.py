"""The ``cloud_init_snippets_storage`` input of the k3s-cluster Proxmox provider (#1978).

Unset, the key stays out of every VM config so ``vms.tf.j2`` keeps its own
default; set, the server and every agent carry it.
"""

import textwrap
from pathlib import Path

import pytest

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.package_loader import PackageLoader
from infrafoundry.core.provider import ResourceConfig

VARIABLES = """\
cluster_name: demo
disk_storage: local-lvm
dhcp_subnet: demonet
server_name: demo-server
server_vmid: 230
server_target: node1
server_mac: "02:00:00:00:07:00"
server_ip: "192.0.2.70"
agents:
  - name: demo-agent-1
    vmid: 231
    target_node: node1
    mac: "02:00:00:00:07:01"
    ip: "192.0.2.71"
  - name: demo-agent-2
    vmid: 232
    target_node: node1
    mac: "02:00:00:00:07:02"
    ip: "192.0.2.72"
"""


def _vms(tmp_path: Path, extra: str) -> list[ResourceConfig]:
    envs = tmp_path / "envs"
    package = envs / "test" / "proxmox" / "demo"
    package.mkdir(parents=True)
    (package / "infrafoundry.yml").write_text(
        "name: demo\nblueprint: k3s-cluster\nvariables:\n"
        + textwrap.indent(VARIABLES + extra, "  ")
    )
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))
    resources, _events, _variables = loader.load_package(
        package, provider="proxmox", env_name="test"
    )
    return [r for r in resources if r.type == "vm"]


@pytest.mark.unit
class TestK3sSnippetsStorage:
    def test_set_reaches_server_and_every_agent(self, tmp_path: Path) -> None:
        vms = _vms(tmp_path, "cloud_init_snippets_storage: pool1\n")
        assert len(vms) == 3
        assert [vm.config["cloud_init_snippets_storage"] for vm in vms] == ["pool1"] * 3

    def test_unset_leaves_the_key_out(self, tmp_path: Path) -> None:
        vms = _vms(tmp_path, "")
        assert len(vms) == 3
        assert all("cloud_init_snippets_storage" not in vm.config for vm in vms)

    def test_empty_leaves_the_key_out(self, tmp_path: Path) -> None:
        vms = _vms(tmp_path, 'cloud_init_snippets_storage: ""\n')
        assert all("cloud_init_snippets_storage" not in vm.config for vm in vms)
