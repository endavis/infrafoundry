"""settle_dhcp_clients and its ApplyOrchestrator wiring (#2000)."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from infrafoundry.core.dhcp_clients import DhcpGuestRestart, settle_dhcp_clients
from infrafoundry.core.orchestrator_workflows import ApplyOrchestrator
from infrafoundry.core.provider import ProviderBase, ResourceConfig

pytestmark = pytest.mark.unit

MAC_A = "02:00:00:00:00:01"
MAC_B = "02:00:00:00:00:02"


def _client(mac: str, restart: bool, reserved: bool = True) -> dict[str, Any]:
    return {
        "mac": mac,
        "address": "192.0.2.50",
        "hostname": "host-a",
        "subnet": "192.0.2.0/24",
        "new_subnet": "198.51.100.0/24",
        "interface": "opt1",
        "restart": restart,
        "reserved": reserved,
    }


def _results(*clients: dict[str, Any], check: bool = True) -> dict[str, Any]:
    tool: dict[str, Any] = {"success": True, "dhcp_lease_check": check}
    if clients:
        tool["moved_dhcp_clients"] = list(clients)
    return {"opnsense": {"opnsense_direct": tool}}


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _providers(
    mismatches: list[dict[str, str]], restart: DhcpGuestRestart | None = None
) -> tuple[dict[str, ProviderBase], MagicMock, MagicMock]:
    opnsense = MagicMock()
    opnsense.dhcp_lease_mismatches = MagicMock(side_effect=[*mismatches, *([{}] * 50)])
    proxmox = MagicMock()
    proxmox.restart_dhcp_guests = MagicMock(return_value=restart or DhcpGuestRestart())
    providers = cast("dict[str, ProviderBase]", {"opnsense": opnsense, "proxmox": proxmox})
    return providers, opnsense.dhcp_lease_mismatches, proxmox.restart_dhcp_guests


def _settle(
    providers: dict[str, ProviderBase], results: dict[str, Any], clock: _Clock | None = None
) -> Console:
    clock = clock or _Clock()
    console = Console(record=True, width=200)
    settle_dhcp_clients(
        console,
        "dev",
        None,
        providers,
        results,
        timeout=300.0,
        interval=10.0,
        sleep=clock.sleep,
        clock=clock,
    )
    return console


def test_nothing_to_do_without_the_result_keys() -> None:
    providers, check, restart = _providers([])
    _settle(providers, {"opnsense": {"opnsense_direct": {"success": True}}, "x": {"skipped": 1}})
    check.assert_not_called()
    restart.assert_not_called()


def test_restarts_only_macs_with_restart_set_and_polls_until_clear() -> None:
    providers, check, restart = _providers(
        [{MAC_A: "still old"}, {MAC_A: "still old"}, {}, {}],
        DhcpGuestRestart(restarted={MAC_A}, lines=["Rebooted qemu 100"]),
    )
    console = _settle(providers, _results(_client(MAC_A, True), _client(MAC_B, False)))
    assert set(restart.call_args.args[0]) == {MAC_A}
    assert check.call_args_list[0].args == ("dev", {MAC_A})
    assert check.call_count == 4  # three polls, one final check
    text = console.export_text()
    assert "Rebooted qemu 100" in text
    assert MAC_B in text  # not restarted: warned that it keeps the old address


def test_poll_stops_at_the_timeout_and_warns() -> None:
    providers, _, _ = _providers(
        [{MAC_A: "has no lease yet"}] * 100, DhcpGuestRestart(restarted={MAC_A})
    )
    clock = _Clock()
    console = _settle(providers, _results(_client(MAC_A, True)), clock)
    assert 300.0 <= clock.now < 400.0
    assert "has no lease yet" in console.export_text()


def test_lease_check_without_moved_clients_runs_once() -> None:
    providers, check, restart = _providers([{MAC_B: "holds a pool address"}])
    console = _settle(providers, _results())
    assert check.call_count == 1
    restart.assert_not_called()
    assert "holds a pool address" in console.export_text()


def test_a_raising_hook_becomes_a_warning() -> None:
    providers, check, _ = _providers([])
    check.side_effect = RuntimeError("box down")
    console = _settle(providers, _results())
    assert "box down" in console.export_text()


def test_a_raising_restart_hook_becomes_a_warning() -> None:
    providers, _, restart = _providers([])
    restart.side_effect = RuntimeError("no token")
    console = _settle(providers, _results(_client(MAC_A, True)))
    assert "no token" in console.export_text()


def _apply(get_providers: Any, settle: MagicMock) -> list[str]:
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 7
    resources = [ResourceConfig(name="s", type="kea.dhcp4.subnets", provider="opnsense", config={})]
    order: list[str] = []

    def apply_serial(*_: Any, **__: Any) -> dict[str, Any]:
        order.append("apply")
        return {"opnsense": {"x": 1}}

    settle.side_effect = lambda *_, **__: order.append("settle")
    orchestrator = ApplyOrchestrator(
        Console(record=True),
        state_manager,
        MagicMock(),
        lambda env: (resources, {"opnsense": resources}),
        apply_serial=apply_serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
        get_providers=get_providers,
    )
    with patch.object(
        orchestrator, "_execute_resource_hooks", side_effect=lambda *a, **_: order.append(a[1])
    ):
        orchestrator.apply(
            env_name="dev", resource_filter=None, auto_approve=True, parallel=False, max_workers=1
        )
    return order


def test_apply_settles_after_providers_and_before_after_apply_hooks() -> None:
    with patch("infrafoundry.core.orchestrator_workflows.settle_dhcp_clients") as settle:
        order = _apply(dict, settle)
    settle.assert_called_once()
    assert settle.call_args.args[1] == "dev"
    assert order.index("apply") < order.index("settle") < order.index("after_apply")


def test_apply_skips_settle_without_get_providers() -> None:
    with patch("infrafoundry.core.orchestrator_workflows.settle_dhcp_clients") as settle:
        _apply(None, settle)
    settle.assert_not_called()


def test_unreserved_lease_mac_is_never_restarted() -> None:
    providers, _, restart = _providers([{}], DhcpGuestRestart(restarted={MAC_A}))
    console = _settle(providers, _results(_client(MAC_A, True, reserved=False)))
    restart.assert_not_called()
    assert MAC_A in console.export_text()  # warned: keeps the old address until it rebinds


def test_reserved_lease_mac_is_restarted_and_unreserved_one_is_not() -> None:
    providers, _, restart = _providers([{}, {}], DhcpGuestRestart(restarted={MAC_A}))
    _settle(
        providers,
        _results(_client(MAC_A, True, reserved=True), _client(MAC_B, True, reserved=False)),
    )
    assert set(restart.call_args.args[0]) == {MAC_A}


def test_exception_text_is_escaped_not_interpreted() -> None:
    providers, _, restart = _providers([])
    restart.side_effect = RuntimeError("[bold red]boom[/]")
    console = _settle(providers, _results(_client(MAC_A, True)))
    assert "[bold red]boom[/]" in console.export_text()
