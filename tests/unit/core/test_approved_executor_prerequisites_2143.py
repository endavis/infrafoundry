"""A plan with ``prerequisites`` is installed after the first yes, then asked again (#2143)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.approved_plan import plan_fingerprint
from infrafoundry.core.exceptions import ApplyDeclinedError, DeploymentError, PlanChangedError
from infrafoundry.core.execution_planner import ProviderBatch
from tests.unit.core.test_approved_executor_2083 import KEY, _Rig

PACKAGES = ["ucode-mod-fs", "ucode-mod-uci"]


class _Device:
    """A device that lacks packages until they are installed; scripts plan and install."""

    def __init__(self, rig: _Rig, missing: list[str]) -> None:
        self.rig = rig
        self.missing = list(missing)
        self.installs: list[list[str]] = []
        self.install_ok = True
        runner: Any = rig.executor.runner_registry.create_runner("direct")
        runner.plan = MagicMock(side_effect=self.plan)
        runner.install_prerequisites = MagicMock(side_effect=self.install)
        self.runner: Any = runner

    def plan(self, provider: Any, **kwargs: Any) -> dict[str, Any]:
        self.rig.plan_calls.append((provider.name, kwargs))
        if provider.name != "opnsense":
            return {"success": True, "fingerprint": self.rig.fingerprint(provider.name)}
        material = {"provider": "opnsense", "packages": sorted(self.missing)}
        result: dict[str, Any] = {
            "success": True,
            "has_changes": True,
            "changes_summary": "install package" if self.missing else "uci: 2",
            "fingerprint": plan_fingerprint(KEY, material),
        }
        if self.missing:
            result["prerequisites"] = list(self.missing)
        return result

    def install(self, provider: Any, packages: list[str], **kwargs: Any) -> dict[str, Any]:
        self.rig.order.append("install")
        self.installs.append(list(packages))
        if not self.install_ok:
            return {"success": False, "error": "opkg update exited 1"}
        self.missing = []
        return {"success": True, "error": None}


@pytest.fixture
def rig(tmp_path: Path) -> _Rig:
    return _Rig(tmp_path)


def _approved(rig: _Rig, missing: list[str] = PACKAGES) -> _Device:
    device = _Device(rig, missing)
    for name, provider in rig.providers.items():
        result = device.plan(
            provider, **rig.approval.plan_options(name, "direct", saves_plan=False)
        )
        rig.approval.remember(name, "direct", result)
    rig.plan_calls.clear()
    return device


def test_the_approved_packages_are_installed_and_the_new_plan_is_asked_again(rig: _Rig) -> None:
    rig.answers = [True]
    device = _approved(rig)
    rig.run_serial()
    assert device.installs == [PACKAGES]
    assert rig.order[:3] == ["install", "before:opnsense", "apply:opnsense"]
    assert rig.questions == 1
    assert "Packages were installed on 'opnsense'" in rig.text()
    assert "uci: 2" in rig.text()
    assert rig.order[-1] == "apply:proxmox"


def test_a_no_applies_nothing_and_says_the_packages_stay(rig: _Rig) -> None:
    rig.answers = [False]
    device = _approved(rig)
    with pytest.raises(ApplyDeclinedError, match=r"installed packages .* stay"):
        rig.run_serial()
    assert device.installs == [PACKAGES]
    assert not any(step.startswith("apply:") for step in rig.order)


def test_a_failed_install_stops_before_any_apply(rig: _Rig) -> None:
    device = _approved(rig)
    device.install_ok = False
    with pytest.raises(DeploymentError, match="opkg update exited 1"):
        rig.run_serial()
    assert not any(step.startswith("apply:") for step in rig.order)
    assert rig.questions == 0


def test_a_package_list_that_differs_from_the_approved_one_stops_before_any_install(
    rig: _Rig,
) -> None:
    device = _approved(rig, ["ucode-mod-fs"])
    device.missing = list(PACKAGES)  # the device changed after the plan was shown
    with pytest.raises(PlanChangedError, match="'opnsense'"):
        rig.run_serial()
    assert device.installs == []
    assert rig.order == []


def test_a_plan_without_prerequisites_never_installs(rig: _Rig) -> None:
    device = _approved(rig, [])
    rig.run_serial()
    assert device.installs == []
    device.runner.install_prerequisites.assert_not_called()
    assert rig.questions == 0


def test_the_parallel_path_installs_and_asks_the_same_way(rig: _Rig) -> None:
    batches = [
        ProviderBatch(providers=[p], resources_by_provider={p: rig.by_provider[p]})
        for p in ("opnsense", "proxmox")
    ]
    rig.executor.execution_planner.plan_apply = MagicMock(return_value=batches)  # type: ignore[method-assign]
    rig.answers = [True]
    device = _approved(rig)
    rig.executor.apply_parallel(
        "dev",
        1,
        rig.by_provider,
        None,
        True,
        2,
        approval=rig.approval,
        before_provider=lambda pid, rs: rig.order.append(f"before:{pid}"),
    )
    assert device.installs == [PACKAGES]
    assert rig.questions == 1
    assert "apply:opnsense" in rig.order and "apply:proxmox" in rig.order
