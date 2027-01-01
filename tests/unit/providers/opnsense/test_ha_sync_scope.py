"""The types an HA primary's config sync owns on its backup (#2152)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense import OPNsenseProvider
from infrafoundry.providers.opnsense.ha_sync_scope import (
    NEVER_SYNCED_TYPES,
    SYNC_ITEM_TYPES,
    SYNCABLE_TYPES,
    ha_sync_scope,
    syncs_item,
)
from infrafoundry.providers.opnsense.validator import OPNsenseValidator

_CREDS: dict[str, Any] = {"api_url": "https://fw.example.com", "api_key": "k", "api_secret": "s"}


def _env(*, backup: bool = True, extra: dict[str, Any] | None = None) -> EnvironmentConfig:
    firewalls: dict[str, Any] = {
        "fw-a": {**_CREDS, **({"ha_backup": "fw-b"} if backup else {})},
        "fw-b": dict(_CREDS),
    }
    settings: dict[str, Any] = {"primary": "fw-a", "firewalls": firewalls, **(extra or {})}
    return EnvironmentConfig(name="dev", provider_settings={"opnsense": settings})


def _hasync(provider: str = "opnsense", **config: Any) -> ResourceConfig:
    return ResourceConfig(name="hasync", type="hasync.settings", provider=provider, config=config)


def _scope(*resources: ResourceConfig, provider: str = "opnsense@fw-b") -> Any:
    return ha_sync_scope(_env(), list(resources), provider)


def test_every_dispatch_type_is_in_exactly_one_of_table_and_never_synced(tmp_path: Path) -> None:
    dispatch = set(OPNsenseProvider(tmp_path, tmp_path).get_direct_api_resource_types())
    assert set() == SYNCABLE_TYPES & NEVER_SYNCED_TYPES
    assert dispatch == SYNCABLE_TYPES | NEVER_SYNCED_TYPES


def test_table_has_each_type_under_one_item_only() -> None:
    flat = [t for types in SYNC_ITEM_TYPES.values() for t in types]
    assert len(flat) == len(set(flat))


def test_syslog_is_netflow_and_syslog_ng_covers_syslog_settings() -> None:
    assert SYNC_ITEM_TYPES["syslog"] == ()
    assert SYNC_ITEM_TYPES["syslog-ng"] == ("syslog.settings",)
    assert "routing.gateways" in SYNC_ITEM_TYPES["staticroutes"]
    assert "interfaces.settings" in NEVER_SYNCED_TYPES


def test_listed_items_are_synced() -> None:
    scope = _scope(_hasync(sync_items=["rules", "aliases"], synchronize_to_ip="192.0.2.2"))
    assert scope is not None
    assert scope["primary"] == "fw-a"
    assert scope["synced"] == {"firewall.rules": "rules", "firewall.aliases": "aliases"}
    assert scope["unknown"] == []


def test_undeclared_target_counts_as_synced() -> None:
    scope = _scope(_hasync(sync_items=["rules"]))
    assert scope is not None
    assert scope["synced"] == {"firewall.rules": "rules"}


@pytest.mark.parametrize(
    "config",
    [
        {"reset": True},
        {"sync_items": ["rules"], "synchronize_to_ip": ""},
        {"sync_items": []},
        {"reset": True, "sync_items": []},
    ],
)
def test_sync_off_owns_nothing(config: dict[str, Any]) -> None:
    scope = _scope(_hasync(**config))
    assert scope is not None
    assert scope["synced"] == {}
    assert scope["unknown"] == []


@pytest.mark.parametrize(
    "resources",
    [
        [],
        [_hasync(pfsync_peer_ip="192.0.2.9")],
        [_hasync(sync_items="rules")],
        [_hasync(sync_items=["rules", 3])],
    ],
)
def test_unreadable_scope_is_unknown_for_every_syncable_type(
    resources: list[ResourceConfig],
) -> None:
    scope = _scope(*resources)
    assert scope is not None
    assert scope["synced"] == {}
    assert scope["unknown"] == sorted(SYNCABLE_TYPES)


def test_unknown_item_keeps_known_synced_and_the_rest_unknown() -> None:
    scope = _scope(_hasync(sync_items=["rules", "something-new"]))
    assert scope is not None
    assert scope["synced"] == {"firewall.rules": "rules"}
    assert scope["unknown"] == sorted(SYNCABLE_TYPES - {"firewall.rules"})


def test_item_without_a_type_covers_nothing() -> None:
    scope = _scope(_hasync(sync_items=["ntpd"]))
    assert scope is not None
    assert scope["synced"] == {}
    assert scope["unknown"] == []


def test_none_for_primary_flat_and_unpaired() -> None:
    resources = [_hasync(sync_items=["rules"])]
    assert ha_sync_scope(_env(), resources, "opnsense") is None
    assert ha_sync_scope(_env(backup=False), resources, "opnsense@fw-b") is None
    flat = EnvironmentConfig(name="dev", provider_settings={"opnsense": dict(_CREDS)})
    assert ha_sync_scope(flat, resources, "opnsense") is None


def test_scope_found_when_backup_is_the_declared_primary() -> None:
    env = EnvironmentConfig(
        name="dev",
        provider_settings={
            "opnsense": {
                "primary": "fw-b",
                "firewalls": {
                    "fw-a": {**_CREDS, "ha_backup": "fw-b"},
                    "fw-b": dict(_CREDS),
                },
            }
        },
    )
    # fw-a is not the primary id here, so its hasync resource is stamped opnsense@fw-a.
    resource = _hasync("opnsense@fw-a", sync_items=["nat"])
    scope = ha_sync_scope(env, [resource], "opnsense")
    assert scope is not None
    assert scope["primary"] == "fw-a"
    assert scope["synced"] == {"firewall.nat": "nat", "firewall.source_nat": "nat"}


def _report(
    env: EnvironmentConfig, resources: list[ResourceConfig], scope: Any, name: str = "opnsense@fw-b"
) -> ValidationReport:
    report = ValidationReport()
    OPNsenseValidator(env, report, provider_name=name).validate_ha_sync_scope(resources, scope)
    return report


def _failed(report: ValidationReport, level: ValidationLevel) -> list[str]:
    return [r.message for r in report.results if not r.passed and r.level == level]


def _rule() -> ResourceConfig:
    return ResourceConfig(
        name="allow-dns", type="firewall.rules", provider="opnsense@fw-b", config={}
    )


def _gateway() -> ResourceConfig:
    return ResourceConfig(name="gw", type="routing.gateways", provider="opnsense@fw-b", config={})


def test_synced_type_on_backup_is_an_error_naming_type_primary_and_item() -> None:
    scope = _scope(_hasync(sync_items=["rules"]))
    errors = _failed(_report(_env(), [_rule()], scope), ValidationLevel.ERROR)
    assert len(errors) == 1
    assert "firewall.rules" in errors[0]
    assert "fw-a" in errors[0]
    assert "'rules'" in errors[0]


def test_backup_with_only_its_own_types_passes_unless_staticroutes_synced() -> None:
    without = _scope(_hasync(sync_items=["rules"]))
    assert _failed(_report(_env(), [_gateway()], without), ValidationLevel.ERROR) == []
    with_routes = _scope(_hasync(sync_items=["staticroutes"]))
    assert len(_failed(_report(_env(), [_gateway()], with_routes), ValidationLevel.ERROR)) == 1


def test_item_added_and_block_removed_in_one_change_passes() -> None:
    scope = _scope(_hasync(sync_items=["rules"]))
    assert _failed(_report(_env(), [], scope), ValidationLevel.ERROR) == []


def test_unknown_scope_is_not_an_error() -> None:
    scope = _scope()
    assert _failed(_report(_env(), [_rule()], scope), ValidationLevel.ERROR) == []


def _target_resource(**extra: Any) -> ResourceConfig:
    return _hasync("opnsense@fw-b", synchronize_to_ip="192.0.2.1", **extra)


def test_target_without_ha_backup_warns_with_two_firewalls() -> None:
    env = _env(backup=False)
    warnings = _failed(_report(env, [_target_resource()], None), ValidationLevel.WARNING)
    assert len(warnings) == 1
    assert "synchronize_to_ip" in warnings[0]


def test_target_warning_is_absent_in_the_quiet_cases() -> None:
    paired = _env()
    assert (
        _failed(_report(paired, [_target_resource()], None, "opnsense"), ValidationLevel.WARNING)
        == []
    )
    unpaired = _env(backup=False)
    assert (
        _failed(_report(unpaired, [_target_resource(reset=True)], None), ValidationLevel.WARNING)
        == []
    )
    flat = EnvironmentConfig(name="dev", provider_settings={"opnsense": dict(_CREDS)})
    assert (
        _failed(_report(flat, [_target_resource()], None, "opnsense"), ValidationLevel.WARNING)
        == []
    )
    one = EnvironmentConfig(
        name="dev",
        provider_settings={"opnsense": {"firewalls": {"fw-a": dict(_CREDS)}}},
    )
    assert (
        _failed(_report(one, [_target_resource()], None, "opnsense@fw-a"), ValidationLevel.WARNING)
        == []
    )


@pytest.mark.parametrize("method", ["validate_offline", "validate_references", "doctor"])
def test_provider_runs_the_check_without_credentials(tmp_path: Path, method: str) -> None:
    """The error appears offline and in doctor, also when ``secret://`` cannot resolve."""
    env = _env()
    hasync = _hasync(sync_items=["rules"])
    provider = OPNsenseProvider(tmp_path, tmp_path, firewall="fw-b")
    report = ValidationReport()
    with (
        patch(
            "infrafoundry.core.config.ConfigManager.get_all_resources_all_providers",
            return_value=[hasync, _rule()],
        ),
        patch(
            "infrafoundry.providers.opnsense.resolved_env_or_report",
            return_value=None,
        ),
    ):
        if method == "validate_offline":
            provider.validate_offline([_rule()], [_rule()], env, report)
        elif method == "validate_references":
            provider.validate_references([_rule()], env, report)
        else:
            provider.validate_references_in_context([_rule()], [_rule()], env, report)
    errors = _failed(report, ValidationLevel.ERROR)
    assert any("firewall.rules" in message and message.startswith("[fw-b]") for message in errors)


def test_hook_returns_none_for_unpaired_without_loading_resources(tmp_path: Path) -> None:
    provider = OPNsenseProvider(tmp_path, tmp_path)
    with patch("infrafoundry.core.config.ConfigManager.get_all_resources_all_providers") as loader:
        assert provider._ha_scope(_env(backup=False)) is None
    loader.assert_not_called()


def test_hook_is_none_without_an_environment_on_disk(tmp_path: Path) -> None:
    assert OPNsenseProvider(tmp_path, tmp_path).ha_sync_scope("missing") is None


def test_hook_raises_when_an_existing_environment_does_not_load(tmp_path: Path) -> None:
    """A missing file inside the environment must not read as "not a backup"."""
    (tmp_path / "dev").mkdir()
    (tmp_path / "dev" / "settings.yaml").write_text("name: dev\n")
    with (
        patch(
            "infrafoundry.core.config.ConfigManager.load_environment",
            side_effect=FileNotFoundError("missing include"),
        ),
        pytest.raises(FileNotFoundError, match="missing include"),
    ):
        OPNsenseProvider(tmp_path, tmp_path).ha_sync_scope("dev")


def test_kea_item_covers_dhcp6_ha() -> None:
    assert {"kea.dhcp6.ha", "kea.dhcp6.ha_peers"} <= set(SYNC_ITEM_TYPES["kea"])


@pytest.mark.parametrize("type_name", ["kea.dhcp6.ha", "kea.dhcp6.ha_peers"])
def test_dhcp6_ha_on_the_backup_is_an_error(type_name: str) -> None:
    scope = _scope(_hasync(sync_items=["kea"]))
    resource = ResourceConfig(name="x", type=type_name, provider="opnsense@fw-b", config={})
    errors = _failed(_report(_env(), [resource], scope), ValidationLevel.ERROR)
    assert len(errors) == 1
    assert type_name in errors[0]


def test_syncs_item_needs_a_listed_item_and_a_declared_target() -> None:
    good = {"sync_items": ["kea"], "synchronize_to_ip": "192.0.2.2"}
    assert syncs_item(good, "kea")
    assert not syncs_item(good, "rules")
    assert not syncs_item({"sync_items": ["kea"]}, "kea")
    assert not syncs_item({**good, "synchronize_to_ip": " "}, "kea")
    assert not syncs_item({**good, "reset": True}, "kea")


def _instance(**depend: Any) -> ResourceConfig:
    config: dict[str, Any] = {"remote": ["vpn.example.com"], "ca_ref": "ca"}
    if depend:
        config["carp_depend_on"] = depend
    return ResourceConfig(
        name="vpn", type="openvpn.instances", provider="opnsense@fw-b", config=config
    )


def _primary_vip(interface: str = "opt1") -> ResourceConfig:
    return ResourceConfig(
        name="vip",
        type="interfaces.virtual_ips",
        provider="opnsense",
        config={"mode": "carp", "interface": interface, "vhid": 30},
    )


def _backup_carp_errors(
    tmp_path: Path, method: str, primary: list[ResourceConfig], vhid: int
) -> list[str]:
    instance = _instance(interface="opt1", vhid=vhid)
    provider = OPNsenseProvider(tmp_path, tmp_path, firewall="fw-b")
    report = ValidationReport()
    with (
        patch(
            "infrafoundry.core.config.ConfigManager.get_all_resources_all_providers",
            return_value=[*primary, instance],
        ),
        patch(
            "infrafoundry.providers.opnsense.resolved_env_or_report",
            side_effect=lambda env, _name, _report: env,
        ),
        patch.object(OPNsenseValidator, "validate_ha_health"),
        patch.object(OPNsenseValidator, "validate_endpoint_support"),
        patch.object(OPNsenseValidator, "_get_existing_aliases", return_value={}),
        patch.object(OPNsenseValidator, "_get_existing_interfaces", return_value={}),
        patch.object(OPNsenseValidator, "_get_existing_gateways", return_value=set()),
        patch.object(OPNsenseValidator, "_get_existing_unbound_host_overrides", return_value=set()),
    ):
        if method == "validate_offline":
            provider.validate_offline([instance], [instance], _env(), report)
        elif method == "validate_references":
            provider.validate_references([instance], _env(), report)
        else:
            provider.validate_references_in_context([instance], [instance], _env(), report)
    return [m for m in _failed(report, ValidationLevel.ERROR) if "carp_depend_on" in m]


_SYNCED = [_hasync(sync_items=["virtualip"]), _primary_vip()]


@pytest.mark.parametrize(
    "method", ["validate_offline", "validate_references", "validate_references_in_context"]
)
def test_backup_checks_the_primary_synced_carp_addresses(tmp_path: Path, method: str) -> None:
    assert _backup_carp_errors(tmp_path, method, _SYNCED, 30) == []
    assert len(_backup_carp_errors(tmp_path, method, _SYNCED, 31)) == 1


@pytest.mark.parametrize(
    ("primary", "errors"),
    [
        ([_hasync(sync_items=["rules"]), _primary_vip()], 0),
        ([_primary_vip()], 1),
        (
            [
                _hasync(sync_items=["virtualip"]),
                _primary_vip("interfaces.assignments.opt1"),
                ResourceConfig(
                    name="opt1", type="interfaces.assignments", provider="opnsense", config={}
                ),
            ],
            1,
        ),
    ],
    ids=["virtualip-not-synced", "unknown-scope", "dotted-interface"],
)
def test_backup_primary_address_scope(
    tmp_path: Path, primary: list[ResourceConfig], errors: int
) -> None:
    assert len(_backup_carp_errors(tmp_path, "validate_offline", primary, 31)) == errors
    assert _backup_carp_errors(tmp_path, "validate_offline", primary, 30) == []


def test_primary_carp_addresses_are_not_loaded_without_the_key(tmp_path: Path) -> None:
    provider = OPNsenseProvider(tmp_path, tmp_path, firewall="fw-b")
    unpaired = OPNsenseProvider(tmp_path, tmp_path)
    with patch("infrafoundry.core.config.ConfigManager.get_all_resources_all_providers") as loader:
        assert provider._ha_primary_carp_vips(_env(), [_instance()]) == {}
        keyed = [_instance(interface="opt1", vhid=30)]
        assert unpaired._ha_primary_carp_vips(_env(backup=False), keyed) == {}
    loader.assert_not_called()
