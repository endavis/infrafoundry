"""The ontap-cluster blueprint's ``onboot`` input (#1854).

Loads a package through PackageLoader so the real ``vm.yaml`` renders with the
real blueprint defaults. Both node VMs take the input.
"""

from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.package_loader import PackageLoader

BASE_VARIABLES = """\
  cluster_name: ontap-demo
  cluster_mgmt_ip: "192.0.2.80"
  data_lif1_ip: "192.0.2.83"
  data_lif2_ip: "192.0.2.84"
  node01_name: ontap-node-1
  node01_vmid: 1130
  node01_target: pve01
  node01_mgmt_ip: "192.0.2.81"
  node02_name: ontap-node-2
  node02_vmid: 1131
  node02_target: pve01
  node02_mgmt_ip: "192.0.2.82"
  ontap_password: test-password
"""


def _vm_configs(tmp_path: Path, extra_variables: str = "") -> list[dict[str, Any]]:
    envs = tmp_path / "envs"
    package = envs / "test" / "proxmox" / "ontap-cluster-demo"
    package.mkdir(parents=True)
    (package / "infrafoundry.yml").write_text(
        "name: ontap-cluster-demo\n"
        "blueprint: ontap-cluster\n"
        "variables:\n" + BASE_VARIABLES + extra_variables
    )
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))
    resources, _events, _variables = loader.load_package(
        package, provider="proxmox", env_name="test"
    )
    vms = [r for r in resources if r.type in ("vm", "ova_vm")]
    assert len(vms) == 2
    return [vm.config for vm in vms]


@pytest.mark.unit
def test_default_leaves_both_nodes_off_at_boot(tmp_path: Path) -> None:
    assert [config["onboot"] for config in _vm_configs(tmp_path)] == [False, False]


@pytest.mark.unit
def test_onboot_input_reaches_both_nodes(tmp_path: Path) -> None:
    configs = _vm_configs(tmp_path, "  onboot: true\n")

    assert [config["onboot"] for config in configs] == [True, True]
