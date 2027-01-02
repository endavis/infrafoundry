"""Fingerprints of the direct runners' plans (#2083).

Every runner that supports it returns a ``fingerprint`` when it is given a ``plan_key``: two
plans of the same state match, a different change or key does not, and a runner without a
key is unchanged.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.aiqum_rest_runner import AiqumRestRunner
from infrafoundry.core.runners.mikrotik_rest_runner import MikroTikRestRunner
from infrafoundry.core.runners.omv_rpc_runner import OmvRpcRunner
from infrafoundry.core.runners.ontap_rest_runner import OntapRestRunner
from infrafoundry.core.runners.openwrt_ansible_runner import OpenWrtAnsibleRunner
from infrafoundry.core.runners.proxmox_backup_runner import ProxmoxBackupRunner
from infrafoundry.core.runners.proxmox_corosync_runner import ProxmoxCorosyncRunner
from infrafoundry.core.runners.proxmox_node_address_runner import ProxmoxNodeAddressRunner
from infrafoundry.core.runners.proxmox_node_network_runner import ProxmoxNodeNetworkRunner
from infrafoundry.core.runners.proxmox_ova_power_runner import ProxmoxOvaPowerRunner
from infrafoundry.core.runners.proxmox_storage_runner import (
    ProxmoxStorageRunner,
    ProxmoxStorageVerifyRunner,
)
from infrafoundry.core.runners.qnap_rest_runner import QnapRestRunner
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.aiqum import AiqumProvider
from infrafoundry.providers.aiqum.components.manager import AiqumPlan
from infrafoundry.providers.aiqum.components.manager import Step as AiqumStep
from infrafoundry.providers.aiqum.schema import DesiredSource
from infrafoundry.providers.mikrotik import MikroTikProvider
from infrafoundry.providers.mikrotik.components.manager import MikroTikPlan
from infrafoundry.providers.mikrotik.components.ordering import Step as MikroTikStep
from infrafoundry.providers.omv import OmvProvider
from infrafoundry.providers.omv.components.nfs_share import NfsPlan
from infrafoundry.providers.omv.components.nfs_share import Step as OmvStep
from infrafoundry.providers.ontap import OntapProvider
from infrafoundry.providers.ontap.components.manager import OntapPlan
from infrafoundry.providers.ontap.components.manager import Step as OntapStep
from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.openwrt.components.results import OpenWrtRunResult
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.backup.plan import BackupPlan, ExcludeChange, JobCreate
from infrafoundry.providers.proxmox.backup.spec import BackupSpec
from infrafoundry.providers.proxmox.corosync.plan import CorosyncPlan
from infrafoundry.providers.proxmox.node_address.plan import NodeAddressPlan
from infrafoundry.providers.proxmox.node_address.plan import Step as NodeAddressStep
from infrafoundry.providers.proxmox.node_network.plan import NodeNetworkPlan
from infrafoundry.providers.proxmox.node_network.plan import Step as NodeNetworkStep
from infrafoundry.providers.proxmox.ova_power import OvaPowerAction, OvaPowerPlan
from infrafoundry.providers.proxmox.storage_move.plan import StorageMove, StorageMovePlan
from infrafoundry.providers.qnap import QnapProvider
from infrafoundry.providers.qnap.components.manager import QnapPlan
from infrafoundry.providers.qnap.components.ordering import Step as QnapStep

pytestmark = pytest.mark.unit

KEY = b"k" * 32

#: ``(plan with variant 0, 1, 2)``: variant 0 and a rebuilt variant 0 are the same state.
Planner = Callable[[Path, int, bytes | None], dict[str, Any]]


def _console() -> Console:
    return Console(file=io.StringIO(), width=200, no_color=True)


def _options(key: bytes | None) -> dict[str, Any]:
    return {"plan_key": key} if key is not None else {}


def _mikrotik(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    body = {"address": f"192.0.2.{variant + 1}/24"}
    steps = [MikroTikStep("a", "create", "ip.address", ("x",), "r", None, body)]
    plan = MikroTikPlan(steps=steps)
    provider = MikroTikProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(MikroTikRestRunner, "_load_resources", return_value=[]),
        patch.object(MikroTikProvider, "rest_plan", return_value=plan),
    ):
        return dict(MikroTikRestRunner(_console()).plan(provider, **_options(key)))


def _qnap(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    steps = [QnapStep("a", "create", "vlan", (1,), "r", "POST", "/vlan", {"id": variant})]
    provider = QnapProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(QnapRestRunner, "_load_resources", return_value=[]),
        patch.object(QnapProvider, "rest_plan", return_value=QnapPlan(steps=steps)),
    ):
        return dict(QnapRestRunner(_console()).plan(provider, **_options(key)))


def _omv(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    params = {"uuid": "u", "options": f"rw{variant}"}
    steps = [OmvStep("update", "r", ("data", "192.0.2.1"), "u", params, "d")]
    provider = OmvProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(OmvRpcRunner, "_load_resources", return_value=[]),
        patch.object(OmvProvider, "rpc_plan", return_value=NfsPlan(steps=steps)),
    ):
        return dict(OmvRpcRunner(_console()).plan(provider, **_options(key)))


def _ontap(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    steps = [OntapStep("update", "r", ("lif",), "settings", fields={"mtu": str(1500 + variant)})]
    provider = OntapProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(OntapRestRunner, "_load_resources", return_value=[]),
        patch.object(OntapProvider, "rest_plan", return_value=OntapPlan(steps=steps)),
    ):
        return dict(OntapRestRunner(_console()).plan(provider, **_options(key)))


def _aiqum(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    desired = DesiredSource("r", f"192.0.2.{variant + 1}", None, False, password_ref="secret://x/y")
    # live records carry status that changes on its own: only their keys count
    records = ({"key": "k1", "status": f"ok-{variant}", "counter": variant},)
    plan = AiqumPlan(steps=[AiqumStep("create", "r", "192.0.2.1", records, desired)])
    if variant == 2:
        plan.steps.append(AiqumStep("delete", "q", "192.0.2.9"))
    provider = AiqumProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(AiqumRestRunner, "_load_resources", return_value=[]),
        patch.object(AiqumProvider, "rest_plan", return_value=plan),
    ):
        return dict(AiqumRestRunner(_console()).plan(provider, **_options(key)))


def _corosync(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    plan = CorosyncPlan(add_links={1: None}, add_addresses={"pve1": {1: f"198.51.100.{variant}"}})
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    resource = ResourceConfig(name="c", type="corosync", provider="proxmox", config={})
    with (
        patch.object(ProxmoxCorosyncRunner, "_load_resources", return_value=[resource]),
        patch.object(ProxmoxProvider, "corosync_plan", return_value=plan),
    ):
        return dict(ProxmoxCorosyncRunner(_console()).plan(provider, **_options(key)))


def _ova_power(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    plan = OvaPowerPlan(actions=[OvaPowerAction("vm1", "pve1", 100 + variant, "start")])
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    resource = ResourceConfig(name="vm1", type="vm", provider="proxmox", config={})
    with (
        patch.object(ProxmoxOvaPowerRunner, "_load_resources", return_value=[resource]),
        patch.object(ProxmoxProvider, "ova_power_plan", return_value=plan),
    ):
        return dict(ProxmoxOvaPowerRunner(_console()).plan(provider, **_options(key)))


def _backup(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    spec = BackupSpec(storage="backup-store", schedule="02:00")
    plan = BackupPlan(
        creates=[JobCreate("infrafoundry-101", "vm/app-server", 101 + variant, spec, "c")],
        excludes=[ExcludeChange("job-a", add=(102,))],
    )
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    resource = ResourceConfig(name="app-server", type="vm", provider="proxmox", config={})
    with (
        patch.object(ProxmoxBackupRunner, "_load_resources", return_value=[resource]),
        patch.object(ProxmoxProvider, "backup_plan", return_value=plan),
    ):
        return dict(ProxmoxBackupRunner(_console()).plan(provider, **_options(key)))


def _node_network(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    params = {"type": "vlan", "mtu": 1500 + variant}
    steps = [NodeNetworkStep("update", "r", "pve1", "vmbr0.60", params, "d")]
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    resource = ResourceConfig(name="r", type="node_vlan", provider="proxmox", config={})
    with (
        patch.object(ProxmoxNodeNetworkRunner, "_load_resources", return_value=[resource]),
        patch.object(
            ProxmoxProvider, "node_network_plan", return_value=NodeNetworkPlan(steps=steps)
        ),
    ):
        return dict(ProxmoxNodeNetworkRunner(_console()).plan(provider, **_options(key)))


def _node_address(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    steps = [NodeAddressStep("hosts", "r", "pve1", f"192.0.2.11 -> 192.0.2.2{variant}")]
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    resource = ResourceConfig(name="r", type="node_address", provider="proxmox", config={})
    with (
        patch.object(ProxmoxNodeAddressRunner, "_load_resources", return_value=[resource]),
        patch.object(
            ProxmoxProvider, "node_address_plan", return_value=NodeAddressPlan(steps=steps)
        ),
    ):
        return dict(ProxmoxNodeAddressRunner(_console()).plan(provider, **_options(key)))


def _openwrt(tmp_path: Path, variant: int, key: bytes | None) -> dict[str, Any]:
    ansible = tmp_path / "ansible"
    ansible.mkdir(exist_ok=True)
    (ansible / "openwrt.yml").write_text(f"- hosts: all\n  vars: {{mtu: {1500 + variant}}}\n")
    run = SimpleNamespace(ansible_dir=ansible, playbook="openwrt.yml", tags=[])
    result = OpenWrtRunResult(
        counts={"create": 0, "update": 1, "delete": 0},
        changed=["x|opt"],
        diffs={"x|opt": {"before": {"a": "1"}, "after": {"a": "2"}}},
        outcomes=[ResourceOutcome(address="a", action="update", resource_name="r")],
    )
    provider = OpenWrtProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(OpenWrtAnsibleRunner, "_check_pass", return_value=(run, result, None, [])),
        patch.object(OpenWrtAnsibleRunner, "_tailscale_plan", return_value=([], 0)),
    ):
        return dict(OpenWrtAnsibleRunner(_console()).plan(provider, **_options(key)))


PLANNERS: dict[str, Planner] = {
    "mikrotik": _mikrotik,
    "qnap": _qnap,
    "omv": _omv,
    "ontap": _ontap,
    "aiqum": _aiqum,
    "corosync": _corosync,
    "ova_power": _ova_power,
    "backup": _backup,
    "openwrt": _openwrt,
    "node_network": _node_network,
    "node_address": _node_address,
}
# the live-only differences of the aiqum records must not count
CHANGES = [name for name in PLANNERS if name != "aiqum"]


@pytest.fixture(params=sorted(PLANNERS))
def planner(request: pytest.FixtureRequest) -> Planner:
    return PLANNERS[request.param]


def test_a_runner_without_a_key_has_no_fingerprint(planner: Planner, tmp_path: Path) -> None:
    result = planner(tmp_path, 0, None)
    assert result["success"], result
    assert "fingerprint" not in result


def test_two_plans_of_the_same_state_match(planner: Planner, tmp_path: Path) -> None:
    first = planner(tmp_path, 0, KEY)
    second = planner(tmp_path, 0, KEY)
    assert first["success"], first
    assert first["fingerprint"] == second["fingerprint"]
    assert len(first["fingerprint"]) == 64


def test_another_key_gives_another_fingerprint(planner: Planner, tmp_path: Path) -> None:
    assert (
        planner(tmp_path, 0, KEY)["fingerprint"] != planner(tmp_path, 0, b"o" * 32)["fingerprint"]
    )


@pytest.mark.parametrize("name", CHANGES)
def test_a_different_change_does_not_match(name: str, tmp_path: Path) -> None:
    planner = PLANNERS[name]
    assert planner(tmp_path, 0, KEY)["fingerprint"] != planner(tmp_path, 1, KEY)["fingerprint"]


def test_aiqum_an_added_step_does_not_match(tmp_path: Path) -> None:
    one = _aiqum(tmp_path, 0, KEY)["fingerprint"]
    assert one == _aiqum(tmp_path, 0, KEY)["fingerprint"]
    assert one != _aiqum(tmp_path, 2, KEY)["fingerprint"]


def test_aiqum_live_record_status_is_not_part_of_it(tmp_path: Path) -> None:
    def fingerprint(status: str) -> str:
        desired = DesiredSource("r", "192.0.2.1", None, False, password_ref="secret://x/y")
        records = ({"key": "k1", "status": status},)
        plan = AiqumPlan(steps=[AiqumStep("create", "r", "192.0.2.1", records, desired)])
        provider = AiqumProvider(tmp_path, tmp_path / "generated")
        provider.set_environment("test")
        with (
            patch.object(AiqumRestRunner, "_load_resources", return_value=[]),
            patch.object(AiqumProvider, "rest_plan", return_value=plan),
        ):
            return str(AiqumRestRunner(_console()).plan(provider, plan_key=KEY)["fingerprint"])

    assert fingerprint("ok") == fingerprint("error")


def test_a_refused_plan_has_no_fingerprint_and_still_fails(tmp_path: Path) -> None:
    plan = MikroTikPlan(refusals=["would cut the connection"])
    provider = MikroTikProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(MikroTikRestRunner, "_load_resources", return_value=[]),
        patch.object(MikroTikProvider, "rest_plan", return_value=plan),
    ):
        result = MikroTikRestRunner(_console()).plan(provider, plan_key=KEY)
    assert not result["success"]
    assert "fingerprint" not in result


def test_a_plan_that_cannot_be_fingerprinted_fails_without_the_value(tmp_path: Path) -> None:
    class Odd:
        pass

    steps = [MikroTikStep("a", "create", "t", ("x",), "r", None, {"k": Odd()})]  # type: ignore[dict-item]
    provider = MikroTikProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(MikroTikRestRunner, "_load_resources", return_value=[]),
        patch.object(MikroTikProvider, "rest_plan", return_value=MikroTikPlan(steps=steps)),
    ):
        result = MikroTikRestRunner(_console()).plan(provider, plan_key=KEY)
    assert not result["success"]
    assert "TypeError" in result["error"] and "0x" not in result["error"]


def _storage_move(tmp_path: Path, server: str, key: bytes | None) -> dict[str, Any]:
    move = StorageMove("data-share", "nfs", "192.0.2.10:/e", f"{server}:/e", ("pve1",), "/p", False)
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(ProxmoxStorageRunner, "_load_resources", return_value=[]),
        patch.object(
            ProxmoxProvider, "storage_move_plan", return_value=StorageMovePlan(moves=[move])
        ),
    ):
        return dict(ProxmoxStorageRunner(_console()).plan(provider, **_options(key)))


def test_a_storage_move_fingerprint_is_stable_and_follows_the_target(tmp_path: Path) -> None:
    first = _storage_move(tmp_path, "198.51.100.10", KEY)["fingerprint"]

    assert _storage_move(tmp_path, "198.51.100.10", KEY)["fingerprint"] == first
    assert _storage_move(tmp_path, "198.51.100.11", KEY)["fingerprint"] != first
    assert "fingerprint" not in _storage_move(tmp_path, "198.51.100.10", None)


def test_the_storage_verify_runner_plans_nothing(tmp_path: Path) -> None:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    result = ProxmoxStorageVerifyRunner(_console()).plan(provider, plan_key=KEY)
    assert not result["has_changes"]
    assert "fingerprint" not in result
