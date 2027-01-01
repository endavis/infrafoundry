"""Structure tests for the OPNsense endpoint registry (#1239)."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrafoundry.providers.opnsense import OPNsenseProvider, endpoints
from infrafoundry.providers.opnsense.endpoints import Endpoint, EndpointKind


def test_methods_are_get_or_post() -> None:
    assert {e.method for e in endpoints.registered_endpoints()} <= {"GET", "POST"}


def test_templates_are_relative_with_a_controller_and_action() -> None:
    for e in endpoints.registered_endpoints():
        assert not e.template.startswith(("/", "api/")), e
        assert len(e.template.split("/")) >= 3, e


def test_no_duplicate_method_template_pairs() -> None:
    pairs = [(e.method, e.template) for e in endpoints.registered_endpoints()]
    assert len(pairs) == len(set(pairs))


def test_path_fills_params() -> None:
    assert Endpoint("POST", "a/b/set/{uuid}").path(uuid="x y") == "a/b/set/x y"


def test_path_rejects_missing_and_extra_params() -> None:
    ep = Endpoint("POST", "a/b/set/{uuid}")
    with pytest.raises(KeyError):
        ep.path()
    with pytest.raises(ValueError, match="unexpected"):
        ep.path(uuid="x", other="y")
    with pytest.raises(ValueError, match="unexpected"):
        Endpoint("GET", "a/b/get").path(uuid="x")


def test_sample_path_has_no_placeholders() -> None:
    assert all("{" not in e.sample_path() for e in endpoints.registered_endpoints())


def test_resource_types_match_the_provider(tmp_path: Path) -> None:
    provider = OPNsenseProvider(config_dir=tmp_path, output_dir=tmp_path)
    direct = set(provider.get_direct_api_resource_types())
    unsupported = set(provider.get_unsupported_resource_types())
    assert set(endpoints.RESOURCE_TYPE_ENDPOINTS) == direct | unsupported
    assert not direct & unsupported


def test_extension_entries_are_exactly_assign_settings() -> None:
    extension = {
        e.template for e in endpoints.registered_endpoints() if e.kind is EndpointKind.EXTENSION
    }
    assert extension
    assert all(t.startswith("interfaces/assign_settings/") for t in extension)
    stock = [e for e in endpoints.registered_endpoints() if e.kind is EndpointKind.STOCK]
    assert not any(e.template.startswith("interfaces/assign_settings/") for e in stock)


def test_uncalled_endpoints_do_not_gate_types() -> None:
    types = endpoints.RESOURCE_TYPE_ENDPOINTS
    assert endpoints.FILTER_SAVEPOINT not in types["firewall.rules"]
    assert endpoints.FIRMWARE_REMOVE not in types["system.firmware"]
    assert endpoints.FIRMWARE_LOCK not in types["system.firmware"]
    assert endpoints.TUNABLES_DEL not in types["system.tuning"]


def test_registered_endpoints_include_uncalled_ones() -> None:
    registered = endpoints.registered_endpoints()
    assert endpoints.FILTER_SAVEPOINT in registered
    assert endpoints.FIRMWARE_REMOVE in registered
    assert endpoints.KEA_CRUD[("dhcpv6", "Reservation")].search in registered


def test_unbound_advanced_registers_the_settings_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["unbound.advanced"]
    assert endpoints.UNBOUND_SETTINGS_GET in registered
    assert endpoints.UNBOUND_SETTINGS_SET in registered
    assert endpoints.UNBOUND_RECONFIGURE in registered


def test_unbound_settings_registers_the_settings_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["unbound.settings"]
    assert endpoints.UNBOUND_SETTINGS_GET in registered
    assert endpoints.UNBOUND_SETTINGS_SET in registered
    assert endpoints.UNBOUND_RECONFIGURE in registered


def test_interfaces_settings_registers_the_settings_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["interfaces.settings"]
    assert endpoints.INTERFACES_SETTINGS_GET in registered
    assert endpoints.INTERFACES_SETTINGS_SET in registered
    assert endpoints.INTERFACES_SETTINGS_RECONFIGURE in registered


def test_hostdiscovery_registers_its_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["hostdiscovery"]
    assert endpoints.HOSTDISCOVERY_SETTINGS_GET in registered
    assert endpoints.HOSTDISCOVERY_SETTINGS_SET in registered
    assert endpoints.HOSTDISCOVERY_RECONFIGURE in registered
    assert endpoints.HOSTDISCOVERY_RECONFIGURE.template == "hostdiscovery/service/reconfigure"


def test_trust_types_register_their_endpoints() -> None:
    cas = endpoints.RESOURCE_TYPE_ENDPOINTS["trust.cas"]
    certs = endpoints.RESOURCE_TYPE_ENDPOINTS["trust.certs"]
    assert {e.template for e in cas} == {
        "trust/ca/search",
        "trust/ca/get/{uuid}",
        "trust/ca/add",
        "trust/ca/set/{uuid}",
        "trust/ca/del/{uuid}",
    }
    assert endpoints.TRUST_CA.search in certs
    assert {e.template for e in certs if e.template.startswith("trust/cert/")} == {
        "trust/cert/search",
        "trust/cert/get/{uuid}",
        "trust/cert/add",
        "trust/cert/set/{uuid}",
        "trust/cert/del/{uuid}",
    }


def test_openvpn_instances_register_their_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["openvpn.instances"]
    assert {e.template for e in registered} == {
        "openvpn/instances/search",
        "openvpn/instances/get/{uuid}",
        "openvpn/instances/add",
        "openvpn/instances/set/{uuid}",
        "openvpn/instances/del/{uuid}",
        "openvpn/service/reconfigure",
        "trust/ca/search",
        "trust/cert/search",
        "openvpn/instances/searchStaticKey",
        "interfaces/vip_settings/searchItem",
    }
    assert endpoints.OPENVPN_INSTANCE.search.method == "GET"


def test_openvpn_static_keys_register_their_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["openvpn.static_keys"]
    assert {e.template for e in registered} == {
        "openvpn/instances/searchStaticKey",
        "openvpn/instances/getStaticKey/{uuid}",
        "openvpn/instances/addStaticKey",
        "openvpn/instances/setStaticKey/{uuid}",
        "openvpn/instances/delStaticKey/{uuid}",
        "openvpn/service/reconfigure",
        "openvpn/instances/search",
        "openvpn/instances/get/{uuid}",
    }
    assert endpoints.OPENVPN_STATIC_KEY.search.method == "POST"


def test_syslog_settings_registers_the_settings_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["syslog.settings"]
    assert endpoints.SYSLOG_SETTINGS_GET in registered
    assert endpoints.SYSLOG_SETTINGS_SET in registered
    assert endpoints.SYSLOG_RECONFIGURE in registered


def test_hasync_settings_registers_its_endpoints() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["hasync.settings"]
    assert endpoints.HASYNC_GET in registered
    assert endpoints.HASYNC_SET in registered
    assert endpoints.HASYNC_RECONFIGURE in registered
    assert endpoints.HASYNC_GET in endpoints.DOCTOR_ENDPOINTS


def test_post_apply_ha_sync_endpoints_are_registered() -> None:
    for ep in (endpoints.HASYNC_STATUS_VERSION, endpoints.HASYNC_STATUS_RESTART_ALL):
        assert ep in endpoints.POST_APPLY_ENDPOINTS
        assert ep in endpoints.registered_endpoints()
        assert ep.method == "POST"
    assert endpoints.HASYNC_GET in endpoints.POST_APPLY_ENDPOINTS


def test_post_apply_ha_service_endpoints_are_registered() -> None:
    for ep in (
        endpoints.HASYNC_STATUS_SERVICES,
        endpoints.HASYNC_STATUS_RESTART,
        endpoints.HASYNC_STATUS_RESTART_INSTANCE,
    ):
        assert ep in endpoints.POST_APPLY_ENDPOINTS
        assert ep.method == "POST"


def test_source_nat_registers_get_set_apply() -> None:
    registered = endpoints.RESOURCE_TYPE_ENDPOINTS["firewall.source_nat"]
    assert endpoints.SOURCE_NAT_GET in registered
    assert endpoints.SOURCE_NAT_SET in registered
    assert endpoints.SOURCE_NAT.apply in registered
    assert endpoints.SOURCE_NAT_GET in endpoints.RESOURCE_TYPE_ENDPOINTS["firewall.nat"]


_ACME_FORBIDDEN = (
    "register",
    "sign",
    "revoke",
    "removekey",
    "automation",
    "import",
    "signallcerts",
    "toggle",
)


def test_plugin_entries_are_exactly_the_contrib_plugin_endpoints() -> None:
    registered = endpoints.registered_endpoints()
    plugin = {e.template for e in registered if e.kind is EndpointKind.PLUGIN}
    assert plugin
    assert all(t.startswith(("acmeclient/", "tailscale/")) for t in plugin)
    stock = [e for e in registered if e.kind is EndpointKind.STOCK]
    assert not any(e.template.startswith("acmeclient/") for e in stock)
    assert not any(e.template.startswith("tailscale/") for e in stock)


def test_acmeclient_lists_register_update_not_set() -> None:
    for crud in (
        endpoints.ACMECLIENT_ACCOUNT,
        endpoints.ACMECLIENT_VALIDATION,
        endpoints.ACMECLIENT_CERTIFICATE,
        endpoints.ACMECLIENT_ACTION,
    ):
        assert crud.update.template.rsplit("/", 2)[1] == "update"
        assert crud.update.template.endswith("/update/{uuid}")
        assert crud.search.method == "GET"
    assert (
        endpoints.ACMECLIENT_CERTIFICATE.update.template == "acmeclient/certificates/update/{uuid}"
    )


def test_acmeclient_types_register_their_endpoints() -> None:
    types = endpoints.RESOURCE_TYPE_ENDPOINTS
    assert endpoints.ACMECLIENT_SETTINGS_SET in types["acmeclient.settings"]
    assert endpoints.ACMECLIENT_FETCH_CRON in types["acmeclient.settings"]
    for name in ("accounts", "validations", "actions", "certs"):
        assert endpoints.ACMECLIENT_RECONFIGURE in types[f"acmeclient.{name}"]
    certs = types["acmeclient.certs"]
    for crud in (
        endpoints.ACMECLIENT_ACCOUNT,
        endpoints.ACMECLIENT_VALIDATION,
        endpoints.ACMECLIENT_ACTION,
    ):
        assert crud.search in certs


def test_no_registered_template_can_contact_a_ca_or_remote_host() -> None:
    for e in endpoints.registered_endpoints():
        if e.template.startswith("acmeclient/"):
            actions = e.template.split("/")[1:]
            assert not any(word in part.lower() for part in actions for word in _ACME_FORBIDDEN), e


def test_firewall_categories_register_their_endpoints() -> None:
    category = endpoints.CATEGORY
    assert endpoints.RESOURCE_TYPE_ENDPOINTS["firewall.categories"] == category.all()
    assert category.reconfigure is None
    assert category.search.template == "firewall/category/searchItem"
    assert category.update.template == "firewall/category/setItem/{uuid}"
    assert category.delete.template == "firewall/category/delItem/{uuid}"
    # The marker helper's endpoints are the same values, so rules and NAT keep working.
    assert category.search == endpoints.CATEGORY_SEARCH
    assert category.add == endpoints.CATEGORY_ADD


def test_tailscale_registers_exactly_the_expected_endpoints() -> None:
    registered = {
        (e.method, e.template)
        for e in endpoints.registered_endpoints()
        if e.template.startswith("tailscale/")
    }
    assert registered == {
        ("GET", "tailscale/settings/get"),
        ("POST", "tailscale/settings/set"),
        ("GET", "tailscale/authentication/get"),
        ("POST", "tailscale/authentication/set"),
        ("POST", "tailscale/settings/searchSubnet"),
        ("POST", "tailscale/settings/addSubnet"),
        ("POST", "tailscale/settings/setSubnet/{uuid}"),
        ("POST", "tailscale/settings/delSubnet/{uuid}"),
        ("POST", "tailscale/service/reconfigure"),
        ("GET", "tailscale/status/status"),
    }
    assert all(
        e.kind is EndpointKind.PLUGIN
        for e in endpoints.registered_endpoints()
        if e.template.startswith("tailscale/")
    )


def test_tailscale_types_register_their_endpoints() -> None:
    types = endpoints.RESOURCE_TYPE_ENDPOINTS
    assert types["tailscale.settings"] == (
        endpoints.TAILSCALE_SETTINGS_GET,
        endpoints.TAILSCALE_SETTINGS_SET,
        endpoints.TAILSCALE_RECONFIGURE,
    )
    assert types["tailscale.auth"] == (
        endpoints.TAILSCALE_AUTH_GET,
        endpoints.TAILSCALE_AUTH_SET,
        endpoints.TAILSCALE_STATUS,
        endpoints.TAILSCALE_SETTINGS_GET,
        endpoints.TAILSCALE_RECONFIGURE,
    )
    assert endpoints.TAILSCALE_RECONFIGURE in types["tailscale.subnets"]
    assert endpoints.TAILSCALE_SUBNET.add in types["tailscale.subnets"]


def test_kea_ha_types_register_their_endpoints() -> None:
    types = endpoints.RESOURCE_TYPE_ENDPOINTS
    peer = endpoints.KEA_CRUD[("dhcpv4", "Peer")]
    assert types["kea.dhcp4.ha"] == (
        endpoints.KEA_DHCPV4_GET,
        endpoints.KEA_DHCPV4_SET,
        endpoints.KEA_RECONFIGURE,
    )
    assert types["kea.dhcp4.ha_peers"] == (*peer.all(), endpoints.KEA_RECONFIGURE)
    assert {e.template for e in peer.all()} == {
        "kea/dhcpv4/searchPeer",
        "kea/dhcpv4/getPeer/{uuid}",
        "kea/dhcpv4/addPeer",
        "kea/dhcpv4/setPeer/{uuid}",
        "kea/dhcpv4/delPeer/{uuid}",
    }


def test_kea_dhcp6_ha_types_register_their_endpoints() -> None:
    types = endpoints.RESOURCE_TYPE_ENDPOINTS
    peer = endpoints.KEA_CRUD[("dhcpv6", "Peer")]
    assert types["kea.dhcp6.ha"] == (
        endpoints.KEA_DHCPV6_GET,
        endpoints.KEA_DHCPV6_SET,
        endpoints.KEA_RECONFIGURE,
    )
    assert types["kea.dhcp6.ha_peers"] == (*peer.all(), endpoints.KEA_RECONFIGURE)
    assert {e.template for e in peer.all()} == {
        "kea/dhcpv6/searchPeer",
        "kea/dhcpv6/getPeer/{uuid}",
        "kea/dhcpv6/addPeer",
        "kea/dhcpv6/setPeer/{uuid}",
        "kea/dhcpv6/delPeer/{uuid}",
    }


def test_monit_types_register_their_endpoints() -> None:
    types = endpoints.RESOURCE_TYPE_ENDPOINTS
    assert types["monit.settings"] == (
        endpoints.MONIT_SETTINGS_GET,
        endpoints.MONIT_SETTINGS_SET,
        endpoints.MONIT_RECONFIGURE,
    )
    for name, crud in (
        ("alerts", endpoints.MONIT_ALERT),
        ("tests", endpoints.MONIT_TEST),
        ("services", endpoints.MONIT_SERVICE),
    ):
        assert types[f"monit.{name}"] == (
            endpoints.MONIT_SETTINGS_GET,
            crud.add,
            crud.update,
            crud.delete,
            endpoints.MONIT_RECONFIGURE,
        )
    assert endpoints.MONIT_SERVICE.update.template == "monit/settings/setService/{uuid}"
    assert endpoints.MONIT_TEST.delete.template == "monit/settings/delTest/{uuid}"
    assert endpoints.MONIT_ALERT.add.template == "monit/settings/addAlert"
    assert endpoints.MONIT_SERVICE.search.template == "monit/settings/searchService"
    assert endpoints.MONIT_SERVICE.search.method == "GET"


def test_monit_endpoints_are_stock_and_never_toggle_or_start() -> None:
    monit = [e for e in endpoints.registered_endpoints() if e.template.startswith("monit/")]
    assert monit
    assert all(e.kind is EndpointKind.STOCK for e in monit)
    forbidden = ("toggle", "start", "stop", "restart", "check", "status", "configtest")
    for e in monit:
        action = e.template.split("/")[2].lower()
        assert not any(word in action for word in forbidden), e
    assert {(e.method, e.template) for e in monit} >= {
        ("GET", "monit/settings/get"),
        ("POST", "monit/settings/set"),
        ("POST", "monit/service/reconfigure"),
    }


def test_carp_pair_health_endpoints_are_doctor_endpoints() -> None:
    assert endpoints.DIAGNOSTICS_VIP_STATUS.method == "GET"
    for ep in (endpoints.DIAGNOSTICS_VIP_STATUS, endpoints.HASYNC_STATUS_VERSION):
        assert ep in endpoints.DOCTOR_ENDPOINTS
        assert ep in endpoints.registered_endpoints()


def test_firmware_update_endpoints_are_registered_and_major_ones_are_not() -> None:
    types = endpoints.RESOURCE_TYPE_ENDPOINTS["system.firmware"]
    for endpoint in (
        endpoints.FIRMWARE_CHECK,
        endpoints.FIRMWARE_STATUS,
        endpoints.FIRMWARE_UPDATE,
        endpoints.FIRMWARE_UPGRADESTATUS,
    ):
        assert endpoint in types
        assert endpoint in endpoints.registered_endpoints()
    paths = {e.template for e in endpoints.registered_endpoints()}
    assert "core/firmware/reboot" not in paths
    assert "core/firmware/poweroff" not in paths


def test_backup_download_is_a_read_only_migrate_endpoint_that_gates_no_type() -> None:
    """#1497: the config backup is registered for conformance but never gates a type."""
    ep = endpoints.CORE_BACKUP_DOWNLOAD
    assert (ep.method, ep.template) == ("GET", "core/backup/download/{host}")
    assert ep.params == ("host",)
    assert ep in endpoints.MIGRATE_ENDPOINTS
    assert ep in endpoints.registered_endpoints()
    assert all(ep not in eps for eps in endpoints.RESOURCE_TYPE_ENDPOINTS.values())
    assert all(e.method == "GET" for e in endpoints.MIGRATE_ENDPOINTS)


def test_filter_network_select_options_is_a_doctor_read() -> None:
    ep = endpoints.FILTER_NETWORK_SELECT_OPTIONS
    assert ep.method == "GET"
    assert ep in endpoints.DOCTOR_ENDPOINTS
    assert ep in endpoints.registered_endpoints()


def test_assign_set_address_is_an_extension_under_assign_settings() -> None:
    ep = endpoints.ASSIGN_SET_ADDRESS
    assert ep.kind is EndpointKind.EXTENSION
    assert ep.template.startswith("interfaces/assign_settings/")
    assert ep.path(uuid="lan") == "interfaces/assign_settings/setAddress/lan"
    assert ep in endpoints.RESOURCE_TYPE_ENDPOINTS["interfaces.assignments"]


def test_major_upgrade_endpoints_are_registered_but_gate_no_resource_type() -> None:
    """#2107: registered for conformance; no resource type depends on them."""
    assert {e.template for e in endpoints.MAJOR_UPGRADE_ENDPOINTS} == {
        "core/firmware/upgrade",
        "core/snapshots/isSupported",
        "core/snapshots/add",
        "core/snapshots/search",
    }
    for endpoint in endpoints.MAJOR_UPGRADE_ENDPOINTS:
        assert endpoint.method == "POST" and endpoint.kind is EndpointKind.STOCK
        assert endpoint in endpoints.registered_endpoints()
        assert all(endpoint not in eps for eps in endpoints.RESOURCE_TYPE_ENDPOINTS.values())
    assert "core/firmware/reboot" not in {e.template for e in endpoints.registered_endpoints()}


@pytest.mark.parametrize("version", ["26.1.11", "26.7.2"])
def test_major_upgrade_endpoints_exist_in_both_series_specs(version: str) -> None:
    from opnsense_openapi import endpoint_exists

    for endpoint in endpoints.MAJOR_UPGRADE_ENDPOINTS:
        assert endpoint_exists(endpoint.sample_path(), endpoint.method, version=version)


def test_system_watchdog_registers_no_endpoints() -> None:
    """The watchdog is files over SSH, so it calls no API endpoint (#2123)."""
    assert endpoints.RESOURCE_TYPE_ENDPOINTS["system.watchdog"] == ()
