"""Tests for the pure DHCPv4 lease helpers of a renumbered Kea subnet (#2000)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from infrafoundry.providers.opnsense.components._kea_leases import (
    Lease,
    active_leases,
    describe_fix,
    lease_mismatches,
    normalize_mac,
    on_network,
    renumber_warning,
    sanitize,
    subnet_id_fixes,
)

NOW = 1_000_000.0
MAC_A = "02:00:00:00:00:01"
MAC_B = "02:00:00:00:00:02"


def _row(mac: str, address: str, expire: object, hostname: str = "") -> dict[str, Any]:
    return {"hwaddr": mac, "address": address, "expire": expire, "hostname": hostname}


def _reservation(mac: str, address: str) -> dict[str, Any]:
    return {"hw_address": mac, "ip_address": address}


def test_normalize_mac_handles_case_and_dashes() -> None:
    assert normalize_mac("02-00-00-AA-BB-CC") == "02:00:00:aa:bb:cc"
    assert normalize_mac(None) == ""


def test_active_leases_drops_expired_and_keeps_unparsable() -> None:
    rows = [
        _row(MAC_A, "192.0.2.50", str(int(NOW) + 100), "host-a"),
        _row(MAC_B, "192.0.2.51", str(int(NOW) - 1)),
        _row("02:00:00:00:00:03", "192.0.2.52", "n/a"),
    ]
    leases = active_leases(rows, NOW)
    assert [lease.address for lease in leases] == ["192.0.2.50", "192.0.2.52"]
    assert leases[0].hostname == "host-a"


def test_on_network_filters_leases_and_reservations() -> None:
    leases = [Lease(MAC_A, "192.0.2.50", "", ""), Lease(MAC_B, "198.51.100.7", "", "")]
    reservations = [_reservation(MAC_A, "192.0.2.9"), _reservation(MAC_B, "198.51.100.9")]
    assert [x.mac for x in on_network(leases, "192.0.2.0/24", "address")] == [MAC_A]
    assert on_network(reservations, "198.51.100.0/24", "ip_address") == [reservations[1]]
    assert on_network(leases, "not-a-cidr", "address") == []


def test_renumber_warning_names_clients_and_lifetime() -> None:
    text = renumber_warning(
        "opt1",
        "192.0.2.0/24",
        "198.51.100.0/24",
        [Lease(MAC_A, "192.0.2.50", "host-a", "1")],
        [_reservation(MAC_A, "192.0.2.9")],
        None,
        False,
    )
    assert f"{MAC_A} 192.0.2.50 host-a" in text
    assert "192.0.2.9" in text
    assert "4000 s" in text
    assert "restart_guests_on_renumber" in text
    assert "will be rebooted" not in text


def test_renumber_warning_with_restart_and_lifetime_and_cap() -> None:
    leases = [Lease(f"02:00:00:00:01:{i:02x}", f"192.0.2.{i}", "", "") for i in range(1, 9)]
    text = renumber_warning("opt1", "192.0.2.0/24", "198.51.100.0/24", leases, [], 300, True)
    assert "300 s" in text
    assert "will be rebooted" in text
    assert "+3 more" in text


def test_lease_mismatch_flags_pool_address() -> None:
    leases = [Lease(MAC_A, "198.51.100.200", "", "")]
    found = lease_mismatches(leases, [_reservation(MAC_A, "198.51.100.10")], [])
    assert set(found) == {MAC_A}
    assert "198.51.100.200" in found[MAC_A]


def test_lease_mismatch_ignores_stale_row_beside_reserved_address() -> None:
    leases = [Lease(MAC_A, "192.0.2.50", "", ""), Lease(MAC_A, "198.51.100.10", "", "")]
    assert lease_mismatches(leases, [_reservation(MAC_A, "198.51.100.10")], [MAC_A]) == {}


def test_lease_mismatch_requested_mac_without_lease_is_flagged() -> None:
    reservations = [_reservation(MAC_A, "198.51.100.10"), _reservation(MAC_B, "198.51.100.11")]
    found = lease_mismatches([], reservations, [MAC_A.upper()])
    assert set(found) == {MAC_A}
    assert "no lease" in found[MAC_A]


def test_lease_mismatch_ignores_mac_without_reservation() -> None:
    assert lease_mismatches([Lease(MAC_B, "198.51.100.77", "", "")], [], [MAC_B]) == {}


def test_provider_dhcp_lease_mismatches_reads_leases_and_reservations(tmp_path: Path) -> None:
    from infrafoundry.providers.opnsense import OPNsenseProvider

    service = MagicMock()
    service.search_dhcpv4_leases.return_value = [
        _row(MAC_A, "198.51.100.200", "4102444800"),
    ]
    service.search_dhcpv4_reservations.return_value = [_reservation(MAC_A, "198.51.100.10")]
    provider = OPNsenseProvider(config_dir=tmp_path, output_dir=tmp_path)
    with patch("infrafoundry.providers.opnsense.services.kea_dhcp.KeaDHCPService") as cls:
        cls.from_environment.return_value = service
        found = provider.dhcp_lease_mismatches("dev", [MAC_A])
    assert set(found) == {MAC_A}


def test_sanitize_strips_controls_escapes_markup_and_caps_length() -> None:
    out = sanitize("[bold red]x[/]\x1b[2Jevil\x00")
    assert "\x1b" not in out
    assert "\x00" not in out
    assert out.startswith("\\[bold red]x")
    assert len(sanitize("a" * 200)) == 63


def test_warning_renders_hostname_literally() -> None:
    from rich.console import Console

    lease = Lease(MAC_A, "192.0.2.50", "[bold red]x[/]\x1b[31m" + "h" * 100, "")
    text = renumber_warning("opt1", "192.0.2.0/24", "198.51.100.0/24", [lease], [], None, False)
    assert "\x1b" not in text
    console = Console(record=True, width=400)
    console.print(text)
    out = console.export_text()
    assert "[bold red]x[/]" in out
    assert "h" * 64 not in out


def test_active_leases_drops_non_mac_hwaddr() -> None:
    assert active_leases([_row("[red]x", "192.0.2.5", "4102444800")], NOW) == []


def test_warning_names_only_reserved_macs_when_restart_is_on() -> None:
    leases = [Lease(MAC_A, "192.0.2.50", "", ""), Lease(MAC_B, "192.0.2.51", "", "")]
    reservations = [_reservation(MAC_A, "192.0.2.50")]
    text = renumber_warning(
        "opt1", "192.0.2.0/24", "198.51.100.0/24", leases, reservations, None, True
    )
    assert "be rebooted: " + MAC_A in text
    assert "be rebooted: " + MAC_A + ", " + MAC_B not in text
    assert "1 pool-only" in text
    assert "rebind by lease expiry" in text


# ---------------------------------------------------------------------------
# Lease subnet ID reconcile (#2105)
# ---------------------------------------------------------------------------

_SUBNETS = [
    {"id": 1, "subnet": "192.0.2.0/24"},
    {"id": 2, "subnet": "198.51.100.0/24"},
]


def _kea_lease(address: str, subnet_id: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "ip-address": address,
        "hw-address": MAC_A,
        "valid-lft": 4000,
        "cltt": int(NOW),
        "subnet-id": subnet_id,
        "state": 0,
        "hostname": "host-a",
        "fqdn-fwd": False,
        "fqdn-rev": False,
    }
    row.update(extra)
    return row


def test_matching_subnet_id_gives_no_fix() -> None:
    assert subnet_id_fixes(_SUBNETS, [_kea_lease("192.0.2.10", 1)], NOW) == []


def test_mismatch_gives_update_with_fields_copied() -> None:
    lease = _kea_lease("192.0.2.10", 2, **{"client-id": "01:02", "user-context": {"a": 1}})
    (fix,) = subnet_id_fixes(_SUBNETS, [lease], NOW)
    assert (fix.old_id, fix.new_id, fix.cidr) == (2, 1, "192.0.2.0/24")
    assert fix.command == {
        "command": "lease4-update",
        "arguments": {
            "ip-address": "192.0.2.10",
            "subnet-id": 1,
            "valid-lft": 4000,
            "expire": int(NOW) + 4000,
            "hw-address": MAC_A,
            "client-id": "01:02",
            "fqdn-fwd": False,
            "fqdn-rev": False,
            "hostname": "host-a",
            "user-context": {"a": 1},
            "state": 0,
        },
    }


def test_missing_optional_fields_are_left_out() -> None:
    lease = _kea_lease("192.0.2.10", 2)
    del lease["hostname"]
    (fix,) = subnet_id_fixes(_SUBNETS, [lease], NOW)
    args = fix.command["arguments"]
    assert "hostname" not in args
    assert "client-id" not in args
    assert "user-context" not in args


def test_lease_in_no_subnet_is_deleted() -> None:
    (fix,) = subnet_id_fixes(_SUBNETS, [_kea_lease("203.0.113.9", 1)], NOW)
    assert fix.new_id is None
    assert fix.command == {"command": "lease4-del", "arguments": {"ip-address": "203.0.113.9"}}


def test_longest_prefix_wins_for_overlapping_subnets() -> None:
    subnets = [*_SUBNETS, {"id": 3, "subnet": "192.0.2.0/25"}]
    (fix,) = subnet_id_fixes(subnets, [_kea_lease("192.0.2.10", 1)], NOW)
    assert fix.new_id == 3


def test_expired_inactive_and_malformed_leases_are_skipped() -> None:
    rows: list[Any] = [
        _kea_lease("192.0.2.10", 2, cltt=int(NOW) - 5000),
        _kea_lease("192.0.2.11", 2, state=1),
        _kea_lease("not-an-ip", 2),
        _kea_lease("192.0.2.12", 2, **{"subnet-id": "2"}),
        {"ip-address": "192.0.2.13"},
        "junk",
    ]
    assert subnet_id_fixes(_SUBNETS, rows, NOW) == []


def test_describe_fix_wording_and_sanitizing() -> None:
    lease = _kea_lease("192.0.2.10", 2, hostname="[red]h\x1b\n")
    (fix,) = subnet_id_fixes(_SUBNETS, [lease], NOW)
    plan = describe_fix(fix, done=False)
    assert "will move" in plan
    assert "[red]h" in plan
    assert "\x1b" not in plan
    assert "\n" not in plan
    assert "moved it" in describe_fix(fix, done=True)
    (gone,) = subnet_id_fixes(_SUBNETS, [_kea_lease("203.0.113.9", 1)], NOW)
    assert "will remove" in describe_fix(gone, done=False)
    assert "removed" in describe_fix(gone, done=True)


def test_sanitize_escape_markup_flag() -> None:
    assert sanitize("[red]x\x07", escape_markup=False) == "[red]x"
    assert sanitize("[red]x") == "\\[red]x"
    assert len(sanitize("a" * 200, escape_markup=False)) == 63


def test_renumber_warning_without_an_interface_has_no_on() -> None:
    text = renumber_warning("", "192.0.2.0/24", "198.51.100.0/24", [], [], None, False)
    assert text.startswith("kea subnet moves 192.0.2.0/24")
    assert " on " not in text.split(":")[0]


def test_renumber_warning_names_only_reserved_macs_when_given() -> None:
    lease = Lease(MAC_A, "192.0.2.50", "host-a", "4102444800")
    reservations = [_reservation(MAC_A, "192.0.2.9")]
    text = renumber_warning(
        "opt1", "192.0.2.0/24", "198.51.100.0/24", [lease], reservations, None, True, {MAC_B}
    )
    assert "will be rebooted: none" in text
    assert "1 pool-only" in text
    default = renumber_warning(
        "opt1", "192.0.2.0/24", "198.51.100.0/24", [lease], reservations, None, True
    )
    assert f"will be rebooted: {MAC_A}" in default
