"""The ontap-cluster blueprint declares its AIQUM data source as a resource (#1378).

Loads a package through PackageLoader so the real ``aiqum.yaml`` renders with the real
blueprint defaults. The data source is emitted only when ``aiqum_register`` is true, its
password is a package secret reference, and the removed ``aiqum_address`` input fails the
render with a pointer to ``provider_settings.aiqum``. The Console halves of the post-terraform
and destroy scripts keep working without the removed AIQUM script.
"""

import json
import os
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.package_loader import PackageLoader
from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.provider import ResourceConfig

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT = ROOT / "blueprints" / "ontap-cluster"
SCRIPTS = BLUEPRINT / "scripts"
SOURCE = "admin.datasources.cluster"

BASE_VARIABLES = """\
  cluster_name: ontap-demo
  cluster_mgmt_ip: "192.0.2.80"
  data_lif1_ip: "192.0.2.83"
  data_lif2_ip: "192.0.2.84"
  node01_name: ontap-node-1
  node01_vmid: 1130
  node01_target: node2
  node01_mgmt_ip: "192.0.2.81"
  node02_name: ontap-node-2
  node02_vmid: 1131
  node02_target: node3
  node02_mgmt_ip: "192.0.2.82"
  ontap_password: test-password
"""


def _load(tmp_path: Path, extra_variables: str = "") -> list[ResourceConfig]:
    envs = tmp_path / "envs"
    package = envs / "test" / "proxmox" / "ontap-cluster-demo"
    package.mkdir(parents=True)
    (package / "infrafoundry.yml").write_text(
        "name: ontap-cluster-demo\n"
        "blueprint: ontap-cluster\n"
        "variables:\n" + BASE_VARIABLES + textwrap.indent(extra_variables, "  ")
    )
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))
    resources, _events, _variables = loader.load_package(
        package, provider="proxmox", env_name="test"
    )
    return list(resources)


@pytest.mark.unit
@pytest.mark.parametrize("extra", ["", 'aiqum_register: "false"\n'], ids=["default", "false"])
def test_default_emits_no_aiqum_resource(tmp_path: Path, extra: str) -> None:
    resources = _load(tmp_path, extra)

    assert [r for r in resources if r.provider == "aiqum"] == []
    assert sum(r.type == "kea.dhcp4.reservations" for r in resources) == 5


@pytest.mark.unit
def test_aiqum_register_emits_one_data_source_with_a_package_secret_ref(tmp_path: Path) -> None:
    resources = _load(tmp_path, 'aiqum_register: "true"\naiqum_cluster_user: svc-aiqum\n')

    (source,) = [r for r in resources if r.provider == "aiqum"]
    assert source.type == SOURCE
    assert source.name == "ontap-demo-aiqum"
    assert source.config == {
        "address": "192.0.2.80",
        "name": "ontap-demo",
        "username": "svc-aiqum",
        "password": "package.ontap_password",
    }
    assert "test-password" not in json.dumps(source.config)


@pytest.mark.unit
def test_aiqum_address_fails_with_the_migration_message(tmp_path: Path) -> None:
    with pytest.raises(InvalidConfigurationError, match=r"provider_settings\.aiqum"):
        _load(tmp_path, 'aiqum_address: "aiqum.example.com"\n')


@pytest.mark.unit
def test_removed_inputs_are_gone_and_register_is_declared() -> None:
    bp = yaml.safe_load((BLUEPRINT / "blueprint.yaml").read_text())
    inputs = {i["name"]: i for i in bp["inputs"]}
    for removed in (
        "aiqum_admin_user",
        "aiqum_admin_password",
        "aiqum_ca_cert",
        "aiqum_tls_insecure",
    ):
        assert removed not in inputs
    assert inputs["aiqum_register"]["default"] == "false"
    assert inputs["aiqum_address"]["default"] == ""
    assert inputs["aiqum_cluster_user"]["default"] == "admin"
    assert "aiqum.yaml" in bp["resources"]


@pytest.mark.unit
def test_the_register_script_is_gone_and_unreferenced() -> None:
    assert not (SCRIPTS / "ontap-aiqum-register.py").exists()
    for script in SCRIPTS.glob("*.sh"):
        assert "ontap-aiqum-register" not in script.read_text()


@pytest.mark.unit
def test_destroy_events_keep_their_wiring() -> None:
    bp = yaml.safe_load((BLUEPRINT / "blueprint.yaml").read_text())
    (create,) = bp["events"]["on_create"]
    (pre,) = bp["events"]["on_destroying"]
    (destroy,) = bp["events"]["on_destroy"]
    assert pre["script"] == "scripts/ontap-predestroy-deregister.sh"
    assert destroy["script"] == "scripts/ontap-destroy-cleanup.sh"
    assert pre["continue_on_error"] is True and destroy["continue_on_error"] is True
    assert pre["requires"] == create["requires"] == destroy["requires"]


@pytest.mark.unit
@pytest.mark.skipif(os.name == "nt", reason="the event scripts need a POSIX shell")
def test_scripts_are_executable() -> None:
    for name in (
        "ontap-post-terraform.sh",
        "ontap-predestroy-deregister.sh",
        "ontap-destroy-cleanup.sh",
    ):
        assert os.access(SCRIPTS / name, os.X_OK)


def _run(script: str, package_vars: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "INFRAFOUNDRY_BLUEPRINT_DIR": str(BLUEPRINT),
        "INFRAFOUNDRY_PACKAGE_VARS": json.dumps(package_vars),
    }
    return subprocess.run(
        ["bash", str(SCRIPTS / script)], capture_output=True, text=True, env=env, check=False
    )


@pytest.mark.unit
@pytest.mark.skipif(os.name == "nt", reason="the event scripts need a POSIX shell")
@pytest.mark.parametrize("script", ["ontap-predestroy-deregister.sh", "ontap-destroy-cleanup.sh"])
def test_console_removal_skips_without_inputs(script: str) -> None:
    result = _run(script, {"cluster_mgmt_ip": "192.0.2.80"})

    assert result.returncode == 0, result.stderr
    assert "no console_* inputs set, skipping" in result.stdout
    assert "aiqum" not in result.stdout.lower()


@pytest.mark.unit
@pytest.mark.skipif(os.name == "nt", reason="the event scripts need a POSIX shell")
@pytest.mark.parametrize("script", ["ontap-predestroy-deregister.sh", "ontap-destroy-cleanup.sh"])
def test_console_removal_failure_exits_nonzero(script: str) -> None:
    result = _run(script, {"console_client_id": "x"})

    assert result.returncode == 1
    assert "NetApp Console" in result.stderr
