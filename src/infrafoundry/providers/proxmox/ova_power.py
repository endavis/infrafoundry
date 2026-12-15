"""Power state of OVA and disk-image VMs, reconciled through the Proxmox API (#1946).

``ova_vms.tf`` builds these VMs with ``terraform_data`` and ``qm``, so Terraform has no power
state for them. This module compares the declared state with the live one and starts (or, only
when ``started: false`` is set, gracefully shuts down) the VMs that differ. A VM that does not
exist yet is left alone: Terraform creates it, and its blueprint bootstrap boots it.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig

from .api_client import ProxmoxClient

logger = logging.getLogger(__name__)

PowerState = Literal["running", "stopped"]
PowerAction = Literal["start", "stop"]

START_TIMEOUT = 60.0
STOP_TIMEOUT = 180.0
POLL_INTERVAL = 2.0


def declared_power(config: dict[str, Any]) -> PowerState | None:
    """Return the declared power state of a VM, or None to leave it alone.

    ``started`` wins. Without it, a truthy ``oncreate`` means running and a falsy one means
    leave alone. With neither, the VM should be running.

    Args:
        config: The VM's configuration.
    """
    if "started" in config:
        return "running" if config["started"] else "stopped"
    if "oncreate" in config:
        return "running" if config["oncreate"] else None
    return "running"


@dataclass(frozen=True)
class OvaPowerAction:
    """One power change of one VM."""

    vm: str
    node: str
    vmid: int
    action: PowerAction


@dataclass
class OvaPowerPlan:
    """The power changes a run would make."""

    actions: list[OvaPowerAction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        """True when a VM would be started or stopped."""
        return bool(self.actions)

    @property
    def counts(self) -> dict[str, int]:
        """Number of starts and stops."""
        return {
            "start": sum(a.action == "start" for a in self.actions),
            "stop": sum(a.action == "stop" for a in self.actions),
        }

    def summary_lines(self) -> list[str]:
        """Human-readable lines such as ``1 to start: vm1``."""
        lines: list[str] = []
        for action, label in (("start", "to start"), ("stop", "to stop")):
            names = [a.vm for a in self.actions if a.action == action]
            if names:
                lines.append(f"{len(names)} {label}: {', '.join(names)}")
        return lines or ["No changes"]


@dataclass
class OvaPowerApplyResult:
    """What an apply did."""

    completed: list[OvaPowerAction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    error: str | None = None
    outcomes: list[Any] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """True when nothing was refused and every action ran."""
        return not self.refusals and self.error is None

    @property
    def counts(self) -> dict[str, int]:
        """Number of VMs started and stopped."""
        return {
            "start": sum(a.action == "start" for a in self.completed),
            "stop": sum(a.action == "stop" for a in self.completed),
        }


def _vm_target(vm: ResourceConfig) -> tuple[str, int] | None:
    node = vm.config.get("target_node")
    vmid = vm.config.get("vmid")
    if not isinstance(node, str) or not node:
        return None
    if isinstance(vmid, bool) or not isinstance(vmid, (int, str)) or not str(vmid).isdigit():
        return None
    return node, int(vmid)


def plan_ova_power(client: ProxmoxClient, vms: list[ResourceConfig]) -> OvaPowerPlan:
    """Compare the declared power state of VMs with the live one.

    One ``GET nodes/<node>/qemu`` per node. A VMID absent from the listing gets no action.

    Args:
        client: An authenticated Proxmox API client.
        vms: The OVA and disk-image VMs in scope.
    """
    plan = OvaPowerPlan()
    by_node: dict[str, list[tuple[ResourceConfig, int]]] = {}
    for vm in vms:
        target = _vm_target(vm)
        if target is None:
            plan.warnings.append(
                f"power state of {vm.name} unknown: it needs target_node and a numeric vmid"
            )
            continue
        by_node.setdefault(target[0], []).append((vm, target[1]))
    for node, entries in by_node.items():
        try:
            listing = client.get_json(f"nodes/{node}/qemu").get("data") or []
        except APIError as exc:
            for vm, _ in entries:
                plan.warnings.append(f"power state of {vm.name} unknown: {exc.message}")
            continue
        live = {
            str(item.get("vmid")): item.get("status") for item in listing if isinstance(item, dict)
        }
        for vm, vmid in entries:
            status = live.get(str(vmid))
            wanted = declared_power(vm.config)
            if status is None or wanted is None:
                continue
            if wanted == "running" and status != "running":
                plan.actions.append(OvaPowerAction(vm.name, node, vmid, "start"))
            elif wanted == "stopped" and status == "running":
                plan.actions.append(OvaPowerAction(vm.name, node, vmid, "stop"))
    return plan


def _wait_for(
    client: ProxmoxClient,
    action: OvaPowerAction,
    *,
    sleep: Callable[[float], None],
    timeout: float,
) -> bool:
    """Poll ``status/current`` until the VM reaches the state the action targets."""
    target = "running" if action.action == "start" else "stopped"
    waited = 0.0
    while True:
        data = client.get_json(f"nodes/{action.node}/qemu/{action.vmid}/status/current")
        if (data.get("data") or {}).get("status") == target:
            return True
        if waited >= timeout:
            return False
        sleep(POLL_INTERVAL)
        waited += POLL_INTERVAL


def apply_ova_power(
    client: ProxmoxClient,
    vms: list[ResourceConfig],
    *,
    sleep: Callable[[float], None] = time.sleep,
    start_timeout: float = START_TIMEOUT,
    stop_timeout: float = STOP_TIMEOUT,
) -> OvaPowerApplyResult:
    """Start (or gracefully shut down) the VMs whose live state differs from the declared one.

    Stops at the first failure.

    Args:
        client: An authenticated Proxmox API client.
        vms: The OVA and disk-image VMs in scope.
        sleep: Injected for tests.
        start_timeout: Seconds to wait for a VM to be running.
        stop_timeout: Seconds to wait for a VM to be stopped.
    """
    plan = plan_ova_power(client, vms)
    result = OvaPowerApplyResult(warnings=list(plan.warnings))
    for action in plan.actions:
        verb = "start" if action.action == "start" else "shutdown"
        timeout = start_timeout if action.action == "start" else stop_timeout
        try:
            client.post_json(f"nodes/{action.node}/qemu/{action.vmid}/status/{verb}", {})
            settled = _wait_for(client, action, sleep=sleep, timeout=timeout)
        except APIError as exc:
            result.error = f"{verb} of VM {action.vm} failed: {exc.message}"
            return result
        if not settled:
            result.error = f"VM {action.vm} did not finish its {verb} within {timeout:g}s"
            return result
        logger.info("%s of VM %s (%s) done", verb, action.vm, action.vmid)
        result.completed.append(action)
    return result
