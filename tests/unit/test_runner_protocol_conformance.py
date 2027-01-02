"""Every runner satisfies the runner protocols it implements (#1073).

The runners returned ``dict[str, Any]`` and took ``auto_approve`` through
``**kwargs``, so none was assignable to ``Plannable``, ``Applyable`` or
``Destroyable`` under mypy. The runtime ``isinstance`` check only compares
attribute names and could not catch that. The ``_as_*`` helpers return each
runner typed as the protocol, so ``doit code_type_check`` fails here if an
implementation drifts again; the tests cover the runtime side.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.protocols import (
    Applyable,
    Destroyable,
    DispatchesManagedSet,
    DriftDetectable,
    Plannable,
    StateAware,
)
from infrafoundry.core.provider import ProviderBase
from infrafoundry.core.runners.aiqum_rest_runner import AiqumRestRunner
from infrafoundry.core.runners.ansible_runner import AnsibleRunner
from infrafoundry.core.runners.host_runner import HostRunner
from infrafoundry.core.runners.mikrotik_rest_runner import MikroTikRestRunner
from infrafoundry.core.runners.omv_rpc_runner import OmvRpcRunner
from infrafoundry.core.runners.ontap_rest_runner import OntapRestRunner
from infrafoundry.core.runners.opentofu_runner import OpenTofuRunner
from infrafoundry.core.runners.openwrt_ansible_runner import OpenWrtAnsibleRunner
from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner
from infrafoundry.core.runners.proxmox_backup_runner import ProxmoxBackupRunner
from infrafoundry.core.runners.proxmox_corosync_runner import ProxmoxCorosyncRunner
from infrafoundry.core.runners.proxmox_node_address_runner import ProxmoxNodeAddressRunner
from infrafoundry.core.runners.proxmox_node_network_runner import ProxmoxNodeNetworkRunner
from infrafoundry.core.runners.proxmox_ova_power_runner import ProxmoxOvaPowerRunner
from infrafoundry.core.runners.proxmox_storage_runner import (
    ProxmoxStorageRunner,
    ProxmoxStorageVerifyRunner,
)
from infrafoundry.core.runners.pulumi_runner import PulumiRunner
from infrafoundry.core.runners.pyinfra_runner import PyInfraRunner
from infrafoundry.core.runners.qnap_rest_runner import QnapRestRunner
from infrafoundry.core.runners.terraform_runner import TerraformRunner

PlanCapable = (
    TerraformRunner
    | OpenTofuRunner
    | AnsibleRunner
    | PyInfraRunner
    | PulumiRunner
    | OPNsenseDirectRunner
    | HostRunner
    | MikroTikRestRunner
    | OpenWrtAnsibleRunner
    | QnapRestRunner
    | OmvRpcRunner
    | OntapRestRunner
    | AiqumRestRunner
    | ProxmoxBackupRunner
    | ProxmoxCorosyncRunner
    | ProxmoxOvaPowerRunner
    | ProxmoxNodeNetworkRunner
    | ProxmoxNodeAddressRunner
)
DestroyCapable = (
    TerraformRunner
    | OpenTofuRunner
    | PulumiRunner
    | OPNsenseDirectRunner
    | HostRunner
    | OpenWrtAnsibleRunner
    | QnapRestRunner
    | OmvRpcRunner
    | OntapRestRunner
    | AiqumRestRunner
    | ProxmoxBackupRunner
    | ProxmoxCorosyncRunner
    | ProxmoxOvaPowerRunner
    | ProxmoxNodeNetworkRunner
    | ProxmoxNodeAddressRunner
)


def _as_plannable(runner: PlanCapable) -> Plannable:
    """Return the runner typed as ``Plannable``; mypy rejects this if one drifts."""
    return runner


def _as_applyable(runner: PlanCapable) -> Applyable:
    """Return the runner typed as ``Applyable``; mypy rejects this if one drifts."""
    return runner


def _as_destroyable(runner: DestroyCapable) -> Destroyable:
    """Return the runner typed as ``Destroyable``; mypy rejects this if one drifts."""
    return runner


def _as_dispatches_managed_set(runner: OPNsenseDirectRunner) -> DispatchesManagedSet:
    """Return the runner typed as ``DispatchesManagedSet``; mypy rejects drift (#1260)."""
    return runner


def _as_state_aware(runner: TerraformRunner | OpenTofuRunner) -> StateAware:
    """Return the runner typed as ``StateAware``; mypy rejects this if one drifts."""
    return runner


def _as_drift_detectable(
    runner: TerraformRunner
    | OpenTofuRunner
    | MikroTikRestRunner
    | OpenWrtAnsibleRunner
    | QnapRestRunner
    | OmvRpcRunner
    | OntapRestRunner
    | AiqumRestRunner
    | ProxmoxBackupRunner
    | ProxmoxCorosyncRunner
    | ProxmoxNodeNetworkRunner
    | ProxmoxNodeAddressRunner,
) -> DriftDetectable:
    """Return the runner typed as ``DriftDetectable``; mypy rejects this if one drifts."""
    return runner


ALL_RUNNERS = [
    TerraformRunner,
    OpenTofuRunner,
    AnsibleRunner,
    PyInfraRunner,
    PulumiRunner,
    OPNsenseDirectRunner,
    HostRunner,
    MikroTikRestRunner,
    OpenWrtAnsibleRunner,
    QnapRestRunner,
    OmvRpcRunner,
    OntapRestRunner,
    AiqumRestRunner,
    ProxmoxBackupRunner,
    ProxmoxCorosyncRunner,
    ProxmoxOvaPowerRunner,
    ProxmoxNodeNetworkRunner,
    ProxmoxNodeAddressRunner,
]
DESTROY_RUNNERS = [
    TerraformRunner,
    OpenTofuRunner,
    PulumiRunner,
    OPNsenseDirectRunner,
    HostRunner,
    OpenWrtAnsibleRunner,
    QnapRestRunner,
    OmvRpcRunner,
    OntapRestRunner,
    AiqumRestRunner,
    ProxmoxBackupRunner,
    ProxmoxCorosyncRunner,
    ProxmoxOvaPowerRunner,
    ProxmoxNodeNetworkRunner,
    ProxmoxNodeAddressRunner,
]


@pytest.mark.parametrize("cls", ALL_RUNNERS)
def test_runner_is_plannable_and_applyable(cls: type[PlanCapable]) -> None:
    runner = cls()

    assert isinstance(_as_plannable(runner), Plannable)
    assert isinstance(_as_applyable(runner), Applyable)


@pytest.mark.parametrize("cls", DESTROY_RUNNERS)
def test_runner_is_destroyable(cls: type[DestroyCapable]) -> None:
    assert isinstance(_as_destroyable(cls()), Destroyable)


def test_opnsense_direct_runner_dispatches_managed_set() -> None:
    assert isinstance(_as_dispatches_managed_set(OPNsenseDirectRunner()), DispatchesManagedSet)


def test_mikrotik_rest_runner_dispatches_managed_set_and_is_state_aware() -> None:
    runner = MikroTikRestRunner()
    assert isinstance(runner, DispatchesManagedSet)
    assert isinstance(runner, StateAware)


@pytest.mark.parametrize("cls", [TerraformRunner, AnsibleRunner, PyInfraRunner])
def test_other_runners_do_not_dispatch_managed_set(cls: type[Any]) -> None:
    assert not isinstance(cls(), DispatchesManagedSet)


@pytest.mark.parametrize("cls", [TerraformRunner, OpenTofuRunner])
def test_terraform_runner_is_state_aware(cls: type[TerraformRunner]) -> None:
    assert isinstance(_as_state_aware(cls()), StateAware)


@pytest.mark.parametrize("cls", [TerraformRunner, OpenTofuRunner])
def test_terraform_runner_is_drift_detectable(cls: type[TerraformRunner]) -> None:
    assert isinstance(_as_drift_detectable(cls()), DriftDetectable)


def test_mikrotik_rest_runner_is_drift_detectable() -> None:
    assert isinstance(_as_drift_detectable(MikroTikRestRunner()), DriftDetectable)


def test_qnap_rest_runner_dispatches_managed_set_and_is_state_aware() -> None:
    runner = QnapRestRunner()
    assert isinstance(runner, DispatchesManagedSet)
    assert isinstance(runner, StateAware)


def test_omv_rpc_runner_dispatches_managed_set_is_state_aware_and_drift_detectable() -> None:
    runner = OmvRpcRunner()
    assert isinstance(runner, DispatchesManagedSet)
    assert isinstance(runner, StateAware)
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)


def test_qnap_rest_runner_is_drift_detectable() -> None:
    assert isinstance(_as_drift_detectable(QnapRestRunner()), DriftDetectable)


def test_ontap_rest_runner_dispatches_managed_set_and_is_drift_detectable() -> None:
    runner = OntapRestRunner()
    assert isinstance(runner, DispatchesManagedSet)
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)


def test_aiqum_rest_runner_dispatches_managed_set_and_is_drift_detectable() -> None:
    runner = AiqumRestRunner()
    assert isinstance(runner, DispatchesManagedSet)
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)


def test_openwrt_ansible_runner_dispatches_managed_set_and_is_drift_detectable() -> None:
    runner = OpenWrtAnsibleRunner()
    assert isinstance(runner, DispatchesManagedSet)
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)


@pytest.mark.parametrize("method", ["apply", "destroy"])
def test_terraform_auto_approve_defaults_to_false(method: str) -> None:
    runner = TerraformRunner()
    provider = cast(ProviderBase, MagicMock())

    with patch.object(runner, "_run_terraform", return_value={"success": True}) as run:
        getattr(runner, method)(provider)

    assert run.call_args.kwargs["auto_approve"] is False


@pytest.mark.parametrize("method", ["apply", "destroy"])
def test_terraform_auto_approve_is_passed_through(method: str) -> None:
    runner = TerraformRunner()
    provider = cast(ProviderBase, MagicMock())

    with patch.object(runner, "_run_terraform", return_value={"success": True}) as run:
        getattr(runner, method)(provider, auto_approve=True)

    assert run.call_args.kwargs["auto_approve"] is True


def _pulumi_plan(tmp_path: Path, returncode: int, stderr: str = "") -> dict[str, Any]:
    (tmp_path / "pulumi" / "net").mkdir(parents=True)
    provider = cast(ProviderBase, SimpleNamespace(output_dir=tmp_path, name="net"))
    completed = SimpleNamespace(returncode=returncode, stdout="preview", stderr=stderr)

    with (
        patch("shutil.which", return_value="/usr/bin/pulumi"),
        patch("subprocess.run", return_value=completed),
    ):
        return dict(PulumiRunner().plan(provider))


def test_pulumi_plan_success_has_no_error_key(tmp_path: Path) -> None:
    result = _pulumi_plan(tmp_path, returncode=0)

    assert result == {"success": True, "exit_code": 0, "output": "preview"}


def test_pulumi_plan_failure_carries_stderr_as_error(tmp_path: Path) -> None:
    result = _pulumi_plan(tmp_path, returncode=1, stderr="stack not found")

    assert result["success"] is False
    assert result["exit_code"] == 1
    assert result["error"] == "stack not found"


def test_proxmox_corosync_runner_is_drift_detectable_and_not_managed_set() -> None:
    runner = ProxmoxCorosyncRunner()
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)
    assert not isinstance(runner, DispatchesManagedSet)


def test_proxmox_ova_power_runner_is_not_drift_detectable() -> None:
    """Drift detection takes the first DriftDetectable direct runner; this must not be it."""
    runner = ProxmoxOvaPowerRunner()
    assert not isinstance(runner, DriftDetectable)
    assert isinstance(_as_destroyable(runner), Destroyable)


def test_proxmox_backup_runner_is_drift_detectable_and_not_managed_set() -> None:
    runner = ProxmoxBackupRunner()
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)
    assert isinstance(_as_destroyable(runner), Destroyable)
    assert not isinstance(runner, DispatchesManagedSet)


def test_proxmox_node_network_runner_is_drift_detectable_and_not_managed_set() -> None:
    runner = ProxmoxNodeNetworkRunner()
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)
    assert isinstance(_as_destroyable(runner), Destroyable)
    assert not isinstance(runner, DispatchesManagedSet)


def test_proxmox_node_address_runner_is_drift_detectable_and_not_managed_set() -> None:
    runner = ProxmoxNodeAddressRunner()
    assert isinstance(_as_drift_detectable(runner), DriftDetectable)
    assert isinstance(_as_destroyable(runner), Destroyable)
    assert not isinstance(runner, DispatchesManagedSet)


def test_proxmox_storage_runners_satisfy_the_protocols() -> None:
    """Typed assignments: mypy rejects them if a runner drifts (#2189)."""
    for runner in (ProxmoxStorageRunner(), ProxmoxStorageVerifyRunner()):
        plannable: Plannable = runner
        applyable: Applyable = runner
        destroyable: Destroyable = runner
        assert isinstance(plannable, Plannable)
        assert isinstance(applyable, Applyable)
        assert isinstance(destroyable, Destroyable)
        assert not isinstance(runner, DriftDetectable)
        assert not isinstance(runner, DispatchesManagedSet)
