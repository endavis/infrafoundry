"""Unit tests for ``KeaHAValidator`` (#1392)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense.validators import KeaHAValidator
from infrafoundry.providers.opnsense.validators.context import OPNsenseValidationContext


def _run(*resources: ResourceConfig) -> ValidationReport:
    report = ValidationReport()
    KeaHAValidator(report).validate(OPNsenseValidationContext(resources=list(resources)))
    return report


def _errors(*resources: ResourceConfig) -> list[str]:
    return [r.message for r in _run(*resources).results if r.level == ValidationLevel.ERROR]


def _ha(**config: Any) -> ResourceConfig:
    return ResourceConfig(
        name="kea.dhcp4.ha", type="kea.dhcp4.ha", provider="opnsense", config=config
    )


def _peer(name: str, role: str = "primary", url: str = "http://192.0.2.1:8001/", **kw: Any) -> Any:
    return ResourceConfig(
        name=name,
        type="kea.dhcp4.ha_peers",
        provider="opnsense",
        config={"name": name, "role": role, "url": url, **kw},
    )


A = _peer("fw-a")
B = _peer("fw-b", "standby", "http://192.0.2.2:8001/")


def test_enabled_with_primary_and_standby_passes() -> None:
    assert _errors(_ha(enabled=True, this_server_name="fw-a", max_unacked_clients=0), A, B) == []


def test_enabled_requires_one_primary_and_one_standby() -> None:
    assert len(_errors(_ha(enabled=True))) == 1
    assert len(_errors(_ha(enabled=True), A)) == 1
    assert len(_errors(_ha(enabled=True), A, _peer("fw-c"))) == 1
    assert len(_errors(_ha(enabled=True), A, B, _peer("fw-c", "standby"))) == 1


def test_this_server_name_must_match_a_peer() -> None:
    assert len(_errors(_ha(enabled=True, this_server_name="other"), A, B)) == 1
    assert _errors(_ha(enabled=True, this_server_name="fw-b"), A, B) == []


def test_empty_this_server_name_is_info() -> None:
    report = _run(_ha(enabled=True, this_server_name=""), A, B)
    assert [r for r in report.results if r.level == ValidationLevel.ERROR] == []
    infos = [r for r in report.results if r.level == ValidationLevel.INFO]
    assert len(infos) == 1
    assert infos[0].passed is True
    assert "hostname" in infos[0].message
    assert not [r for r in report.results if r.level == ValidationLevel.WARNING]


def test_disabled_does_not_enforce_peer_count() -> None:
    assert _errors(_ha(enabled=False), A) == []
    assert _errors(A) == []
    assert len(_errors(_ha(enabled=False), _peer("x", "master"))) == 1


def test_peer_row_errors() -> None:
    assert len(_errors(_peer("a", "master"))) == 1
    assert len(_errors(_peer("a", url="ftp://192.0.2.1"))) == 1
    assert len(_errors(_peer("a", url="http://"))) == 1
    assert len(_errors(_peer("a", lock="yes"))) == 1
    assert len(_errors(_peer("a", bogus=1))) == 1
    missing = ResourceConfig(name="a", type="kea.dhcp4.ha_peers", provider="opnsense", config={})
    assert len(_errors(missing)) == 2  # role and url


def test_peer_uuid_carries_a_hint() -> None:
    errors = _errors(_peer("a", uuid="u"))
    assert len(errors) == 1
    assert "box assigns" in errors[0]


def test_duplicate_peer_names() -> None:
    assert len(_errors(_peer("a"), _peer("a", "standby"))) == 1


def test_peer_messages_hide_urls() -> None:
    errors = _errors(_peer("a", url="ftp://192.0.2.77"))
    assert all("192.0.2.77" not in e for e in errors)


def test_settings_errors() -> None:
    assert len(_errors(_ha(bogus=1))) == 1
    assert len(_errors(_ha(enabled="yes"))) == 1
    assert len(_errors(_ha(this_server_name=3))) == 1
    assert len(_errors(_ha(max_unacked_clients=-1))) == 1
    assert len(_errors(_ha(max_unacked_clients="2"))) == 1


# -- DHCPv6 and firewall-wide checks (#2176) --------------------------------------


def _ha6(**config: Any) -> ResourceConfig:
    return ResourceConfig(
        name="kea.dhcp6.ha", type="kea.dhcp6.ha", provider="opnsense", config=config
    )


def _peer6(name: str, role: str = "primary", url: str = "http://192.0.2.1:8002/") -> Any:
    return ResourceConfig(
        name=f"{name}-v6",
        type="kea.dhcp6.ha_peers",
        provider="opnsense",
        config={"name": name, "role": role, "url": url},
    )


A6 = _peer6("fw-a")
B6 = _peer6("fw-b", "standby", "http://192.0.2.2:8002/")


def test_dhcp6_rules_match_dhcp4() -> None:
    assert _errors(_ha6(enabled=True, this_server_name="fw-a"), A6, B6) == []
    assert len(_errors(_ha6(enabled=True), A6)) == 1
    assert len(_errors(_ha6(enabled=True, this_server_name="other"), A6, B6)) == 1
    assert len(_errors(_ha6(bogus=1))) == 1
    assert len(_errors(_peer6("a", "master"))) == 1
    assert len(_errors(_peer6("a"), _peer6("a", "standby"))) == 1


def test_families_do_not_satisfy_each_other() -> None:
    assert len(_errors(_ha6(enabled=True), A, B)) == 1
    assert len(_errors(_ha(enabled=True), A6, B6)) == 1


def test_same_peer_names_in_both_families_are_allowed() -> None:
    assert _errors(_ha(enabled=True), _ha6(enabled=True), A, B, A6, B6) == []


@pytest.mark.parametrize(
    "url",
    ["http://192.0.2.1:8001/", "http://192.0.2.1:8001", "http://192.0.2.1:8001/other"],
)
def test_shared_url_is_an_error_that_hides_the_url(url: str) -> None:
    errors = _errors(_peer("fw-a"), _peer6("fw-b", url=url))
    assert len(errors) == 1
    assert "same host and port" in errors[0]
    assert "192.0.2.1" not in errors[0]


def test_shared_url_ignores_letter_case_and_default_port() -> None:
    assert (
        len(
            _errors(
                _peer("fw-a", url="http://FW-A.example.com/"),
                _peer6("fw-a", url="http://fw-a.example.com:80/"),
            )
        )
        == 1
    )


def test_different_ports_and_bad_ports_are_not_shared() -> None:
    assert _errors(_peer("fw-a"), _peer6("fw-a")) == []
    bad = "http://192.0.2.1:99999/"
    assert _errors(_peer("fw-a", url=bad), _peer6("fw-a", url=bad)) == []


def _subnet(family: int) -> ResourceConfig:
    return ResourceConfig(
        name=f"lan{family}",
        type=f"kea.dhcp{family}.subnets",
        provider="opnsense",
        config={},
    )


def _sync(**config: Any) -> ResourceConfig:
    merged = {"sync_items": ["kea"], "synchronize_to_ip": "192.0.2.2", **config}
    return ResourceConfig(name="h", type="hasync.settings", provider="opnsense", config=merged)


def _warnings(managed: list[ResourceConfig], hasync: list[ResourceConfig]) -> list[str]:
    report = ValidationReport()
    KeaHAValidator(report).validate(
        OPNsenseValidationContext(resources=[], managed_kea=managed, managed_hasync=hasync)
    )
    return [r.message for r in report.results if r.level == ValidationLevel.WARNING]


def test_synced_without_ha_warns_once_per_family() -> None:
    warnings = _warnings([_subnet(4), _subnet(6)], [_sync()])
    assert len(warnings) == 2
    assert "kea.dhcp4.ha " in warnings[0]
    assert "kea.dhcp6.ha " in warnings[1]
    assert len(_warnings([_subnet(4), _subnet(6), _ha(enabled=True)], [_sync()])) == 1
    assert len(_warnings([_subnet(6), _ha6(enabled=False)], [_sync()])) == 1


@pytest.mark.parametrize(
    "config",
    [{"sync_items": ["rules"]}, {"synchronize_to_ip": ""}, {"reset": True}],
)
def test_synced_without_ha_needs_a_real_kea_sync(config: dict[str, Any]) -> None:
    assert _warnings([_subnet(4)], [_sync(**config)]) == []


def test_synced_without_ha_needs_subnets_and_a_declared_target() -> None:
    assert _warnings([], [_sync()]) == []
    undeclared = ResourceConfig(
        name="h", type="hasync.settings", provider="opnsense", config={"sync_items": ["kea"]}
    )
    assert _warnings([_subnet(4)], [undeclared]) == []
