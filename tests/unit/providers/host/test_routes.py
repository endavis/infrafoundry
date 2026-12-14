"""Tests for the host provider's static routes (#1924)."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from infrafoundry.core.exceptions import SchemaValidationError
from infrafoundry.core.validation import ValidationLevel
from infrafoundry.providers.host import HostProvider
from infrafoundry.providers.host.schema import check_host, host_routes

from .conftest import host, tailscale_block

ROUTE: dict[str, Any] = {"destination": "192.0.2.0/24", "gateway": "198.51.100.1"}


def _route(**changes: Any) -> dict[str, Any]:
    route = dict(ROUTE)
    route.update(changes)
    return {k: v for k, v in route.items() if v is not None}


def _inventory(provider: HostProvider) -> dict[str, Any]:
    loaded = yaml.safe_load((provider.ansible_dir / "inventory.yml").read_text())
    assert isinstance(loaded, dict)
    return loaded


def _playbook(provider: HostProvider) -> list[dict[str, Any]]:
    loaded = yaml.safe_load((provider.ansible_dir / "routes.yml").read_text())
    assert isinstance(loaded, list)
    return loaded


def test_valid_routes_are_accepted(provider: HostProvider) -> None:
    routes = [
        _route(),
        {"destination": "2001:db8:1::/48", "gateway": "2001:db8::1"},
        {"destination": "203.0.113.0/24", "gateway": "198.51.100.1", "interface": "eth0"},
    ]
    provider.generate_host([host(routes=routes)])
    entry = _inventory(provider)["all"]["hosts"]["vps-01"]
    assert entry["infrafoundry_routes"] == [
        {"destination": "192.0.2.0/24", "gateway": "198.51.100.1", "interface": None},
        {"destination": "2001:db8:1::/48", "gateway": "2001:db8::1", "interface": None},
        {"destination": "203.0.113.0/24", "gateway": "198.51.100.1", "interface": "eth0"},
    ]


def test_host_routes_normalizes_values() -> None:
    resource = host(routes=[{"destination": "2001:DB8::/32", "gateway": "2001:0db8:0:0:0:0:0:1"}])
    assert host_routes(resource) == [
        {"destination": "2001:db8::/32", "gateway": "2001:db8::1", "interface": None}
    ]


@pytest.mark.parametrize(
    ("routes", "fragment"),
    [
        ("192.0.2.0/24", "routes must be a list"),
        (["192.0.2.0/24"], "must be a mapping"),
        ([_route(destination=None)], "requires 'destination'"),
        ([_route(gateway=None)], "requires 'gateway'"),
        ([_route(destination="not-a-cidr")], "not a CIDR network"),
        ([_route(destination="192.0.2.1/24")], "host bits"),
        ([_route(gateway="not-an-ip")], "not an IP address"),
        ([_route(gateway="2001:db8::1")], "different IP families"),
        ([_route(interface="-eth0")], "interface name"),
        ([_route(interface="a" * 16)], "interface name"),
        ([_route(interface="")], "interface name"),
        (
            [{"destination": "2001:db8::/32", "gateway": "fe80::1"}],
            "link-local gateway requires 'interface'",
        ),
        ([_route(), _route(gateway="198.51.100.2")], "repeats destination 192.0.2.0/24"),
    ],
)
def test_invalid_routes_are_rejected(provider: HostProvider, routes: Any, fragment: str) -> None:
    with pytest.raises(SchemaValidationError, match=fragment):
        provider.generate_host([host(routes=routes)])


def test_link_local_gateway_with_interface_is_valid() -> None:
    resource = host(
        routes=[{"destination": "2001:db8::/32", "gateway": "fe80::1", "interface": "eth0"}]
    )
    assert check_host(resource, None) == []


def test_unknown_route_key_is_only_a_warning() -> None:
    findings = check_host(host(routes=[_route(metric=10)]), None)
    assert [(f.level, "unknown key 'metric'" in f.message) for f in findings] == [
        (ValidationLevel.WARNING, True)
    ]


def test_routes_is_not_an_unknown_host_key() -> None:
    assert check_host(host(routes=[]), None) == []


def test_empty_routes_writes_playbook_and_run(provider: HostProvider) -> None:
    provider.generate_host([host(routes=[])])
    assert (provider.ansible_dir / "routes.yml").is_file()
    assert _inventory(provider)["all"]["hosts"]["vps-01"]["infrafoundry_routes"] == []
    assert provider.get_host_runs()[0].routes_playbook is not None


def test_playbook_only_with_a_routes_key(provider: HostProvider) -> None:
    provider.generate_host([host()])
    assert not (provider.ansible_dir / "routes.yml").exists()
    assert "infrafoundry_routes" not in _inventory(provider)["all"]["hosts"]["vps-01"]
    assert provider.get_host_runs()[0].routes_playbook is None

    provider.generate_host([host(routes=[_route()])])
    assert (provider.ansible_dir / "routes.yml").is_file()

    provider.generate_host([host()])
    assert not (provider.ansible_dir / "routes.yml").exists()


def test_run_order_routes_then_enrollment_then_own(provider: HostProvider, repo: Path) -> None:
    provider.generate_host(
        [
            host(
                "a",
                routes=[_route()],
                tailscale=tailscale_block(),
                ansible={"playbooks": ["playbooks/base.yml"]},
            )
        ]
    )
    run = provider.get_host_runs()[0]
    routes = str((provider.ansible_dir / "routes.yml").resolve())
    enrollment = str((provider.ansible_dir / "tailscale.yml").resolve())
    assert run.playbooks == (routes, enrollment, str((repo / "playbooks" / "base.yml").resolve()))
    assert run.routes_playbook == routes


def _tasks(provider: HostProvider) -> list[dict[str, Any]]:
    provider.generate_host([host(routes=[_route()])])
    plays = _playbook(provider)
    assert plays[0]["hosts"] == "all"
    tasks = plays[0]["tasks"]
    assert isinstance(tasks, list)
    return tasks


def test_playbook_finds_only_marked_files_with_the_fixed_name(provider: HostProvider) -> None:
    finds = [t for t in _tasks(provider) if "ansible.builtin.find" in t]
    assert len(finds) == 1
    args = finds[0]["ansible.builtin.find"]
    assert args["patterns"] == "90-infrafoundry-routes.conf"
    assert args["contains"] == "^# Managed by InfraFoundry"
    assert args["depth"] == 2


def test_playbook_reloads_only_on_change(provider: HostProvider) -> None:
    reloads = [
        t
        for t in _tasks(provider)
        if t.get("ansible.builtin.command", {}).get("argv") == ["networkctl", "reload"]
    ]
    assert len(reloads) == 1
    condition = reloads[0]["when"]
    assert "infrafoundry_written is changed" in condition
    assert "infrafoundry_removed is changed" in condition


def test_playbook_uses_no_shell_and_command_with_argv(provider: HostProvider) -> None:
    for task in _tasks(provider):
        assert "ansible.builtin.shell" not in task
        assert "shell" not in task
        if "ansible.builtin.command" in task:
            assert "argv" in task["ansible.builtin.command"]
