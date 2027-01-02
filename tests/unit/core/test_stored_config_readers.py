"""Guard test: a stored marker must never change the key a later run derives (#2088).

Every reader of a stored row (the managed-set parsers of each direct-API provider and the
helpers that read single fields) gets a full sample row. For each scalar leaf in turn that
leaf's value is declared a package secret, the row is passed through ``stored_config`` and
the derived key must equal the key of the original row. A leaf that breaks it belongs in
``KEPT_FIELDS``. If that leaf's name is secret-named, stop and report it instead.

A new ``managed_set`` manager needs a sample here, or
``test_every_managed_set_manager_has_a_sample`` fails.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from collections.abc import Callable
from functools import partial
from typing import Any

import pytest

import infrafoundry.providers.opnsense.components as opnsense_components
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.stored_config import PACKAGE_SECRET_MARKER, stored_config
from infrafoundry.providers.aiqum import schema as aiqum_schema
from infrafoundry.providers.mikrotik import schema as mikrotik_schema
from infrafoundry.providers.omv import schema as omv_schema
from infrafoundry.providers.ontap import schema as ontap_schema
from infrafoundry.providers.openwrt import schema as openwrt_schema
from infrafoundry.providers.opnsense.components import kea_dhcp4_reservation as kea4_res
from infrafoundry.providers.opnsense.components import kea_dhcp6_reservation as kea6_res
from infrafoundry.providers.opnsense.components._managed import subnet_cidr_keys
from infrafoundry.providers.opnsense.services import (
    acmeclient,
    alias,
    firewall_categories,
    gateway,
    interface_assignment,
    kea_dhcp4_ha,
    monit,
    openvpn_instances,
    openvpn_static_keys,
    static_route,
    system_groups,
    system_users,
    tailscale_subnets,
    trust,
    unbound_forward,
    unbound_host_alias,
    unbound_host_override,
    virtual_ip,
    vlan,
)
from infrafoundry.providers.proxmox.node_network import spec as node_network_spec
from infrafoundry.providers.qnap import schema as qnap_schema

KeyFn = Callable[[ResourceConfig], Any]


def _diff_keys(parse: Callable[[list[ResourceConfig]], list[Any]]) -> KeyFn:
    return lambda row: [c.diff_key for c in parse([row])]


def _object_keys(parse: Callable[[list[ResourceConfig]], list[Any]]) -> KeyFn:
    return lambda row: [o.key for o in parse([row])]


def _spec_keys(module: Any, spec: Any) -> KeyFn:
    return lambda row: [c.diff_key for c in module.configs_from_resources(spec, [row])]


def _host_alias_keys(row: ResourceConfig) -> Any:
    return [
        (c.host_name, c.hostname)
        for c in unbound_host_alias.unbound_host_alias_configs_from_resources([row])
    ]


def _kea_reservation_keys(module: Any, field: str) -> KeyFn:
    def keys(row: ResourceConfig) -> Any:
        found, orphans, unresolved = module._managed_reservation_keys(
            [row],
            {"lan-subnet": "192.0.2.0/24"},
            {"192.0.2.0/24": "uuid-1"},
        )
        assert field in row.config or unresolved
        return found, orphans, unresolved

    return keys


def _subnet_keys(row: ResourceConfig) -> Any:
    return subnet_cidr_keys([row], set())


def _blocked_names(row: ResourceConfig) -> Any:
    return (
        firewall_categories.category_name_of(row.name, row.config),
        trust.description_of(row.name, row.config),
        openvpn_instances.description_of(row.name, row.config),
        monit.wire_name_of(monit.ALERTS, row.name, row.config),
        acmeclient.wire_name_of(acmeclient.CERTS, row.name, row.config),
    )


# (case id, resource type, full sample config, key function)
Case = tuple[str, str, dict[str, Any], KeyFn]

_LONG = "sample text value"

OPNSENSE: dict[str, list[Case]] = {
    "AliasManager": [
        (
            "alias",
            "firewall.aliases",
            {"name": "web_hosts", "type": "host", "content": ["192.0.2.10"], "description": _LONG},
            _diff_keys(alias.alias_configs_from_resources),
        )
    ],
    "FirewallCategoryManager": [
        (
            "category",
            "firewall.categories",
            {"name": "sample_category", "color": "ff0000"},
            _diff_keys(firewall_categories.category_configs_from_resources),
        )
    ],
    "GatewayManager": [
        (
            "gateway",
            "routing.gateways",
            {
                "name": "gw1",
                "interface": "wan",
                "ipaddr": "192.0.2.1",
                "gateway": "192.0.2.1",
                "protocol": "inet",
                "description": _LONG,
            },
            _diff_keys(gateway.gateway_configs_from_resources),
        )
    ],
    "InterfaceAssignmentManager": [
        (
            "assignment",
            "interfaces.assignments",
            {"device": "vtnet1", "identifier": "opt1", "description": _LONG},
            _diff_keys(interface_assignment.interface_assignment_configs_from_resources),
        )
    ],
    "KeaDHCPv4HAPeerManager": [
        (
            "ha_peer",
            "kea.dhcp4.ha_peers",
            {"name": "peer1", "role": "primary", "url": "http://192.0.2.2:8001"},
            _diff_keys(kea_dhcp4_ha.peer_configs_from_resources),
        )
    ],
    "KeaDHCPv6HAPeerManager": [
        (
            "ha6_peer",
            "kea.dhcp6.ha_peers",
            {"name": "peer1", "role": "primary", "url": "http://192.0.2.2:8002"},
            _diff_keys(
                partial(kea_dhcp4_ha.peer_configs_from_resources, family=kea_dhcp4_ha.DHCPV6)
            ),
        )
    ],
    "KeaDHCPv4ReservationManager": [
        (
            "kea4_reservation",
            "kea.dhcp4.reservations",
            {
                "hw_address": "02:00:00:00:00:01",
                "subnet_ref": "lan-subnet",
                "ip_address": "192.0.2.5",
            },
            _kea_reservation_keys(kea4_res, "hw_address"),
        )
    ],
    "KeaDHCPv6ReservationManager": [
        (
            "kea6_reservation",
            "kea.dhcp6.reservations",
            {
                "duid": "00:01:00:01:aa:bb:cc:dd",
                "subnet_ref": "lan-subnet",
                "ip_address": "2001:db8::5",
            },
            _kea_reservation_keys(kea6_res, "duid"),
        )
    ],
    "KeaDHCPv4SubnetManager": [
        (
            "kea4_subnet",
            "kea.dhcp4.subnets",
            {"subnet": "192.0.2.0/24", "interface": "lan", "description": _LONG},
            _subnet_keys,
        )
    ],
    "KeaDHCPv6SubnetManager": [
        (
            "kea6_subnet",
            "kea.dhcp6.subnets",
            {"subnet": "2001:db8::/64", "interface": "lan", "description": _LONG},
            _subnet_keys,
        )
    ],
    "MonitAlertsManager": [
        (
            "monit_alert",
            "monit.alerts",
            {"recipient": "ops@example.com", "events": ["timeout"], "format": "mail"},
            _spec_keys(monit, monit.ALERTS),
        )
    ],
    "MonitServicesManager": [
        (
            "monit_service",
            "monit.services",
            {
                "name": "service-one",
                "type": "process",
                "pidfile": "/var/run/sample.pid",
                "tests": [],
            },
            _spec_keys(monit, monit.SERVICES),
        )
    ],
    "MonitTestsManager": [
        (
            "monit_test",
            "monit.tests",
            {"test_name": "test-one", "type": "Custom", "condition": "failed", "action": "alert"},
            _spec_keys(monit, monit.TESTS),
        )
    ],
    "AcmeClientAccountsManager": [
        (
            "acme_account",
            "acmeclient.accounts",
            {"name": "acct-one", "email": "ops@example.com", "ca": "letsencrypt"},
            _spec_keys(acmeclient, acmeclient.ACCOUNTS),
        )
    ],
    "AcmeClientValidationsManager": [
        (
            "acme_validation",
            "acmeclient.validations",
            {"name": "validation-one", "method": "dns01", "dns_service": "dns_sample"},
            _spec_keys(acmeclient, acmeclient.VALIDATIONS),
        )
    ],
    "AcmeClientActionsManager": [
        (
            "acme_action",
            "acmeclient.actions",
            {"name": "action-one", "type": "configd_restart_gui"},
            _spec_keys(acmeclient, acmeclient.ACTIONS),
        )
    ],
    "AcmeClientCertsManager": [
        (
            "acme_cert",
            "acmeclient.certs",
            {
                "name": "cert-one",
                "common_name": "host.example.com",
                "alt_names": ["alt.example.com"],
                "account": "acct-one",
                "validation": "validation-one",
                "key_length": "key_4096",
            },
            _spec_keys(acmeclient, acmeclient.CERTS),
        )
    ],
    "OpenVpnInstanceManager": [
        (
            "ovpn_instance",
            "openvpn.instances",
            {
                "description": "sample instance",
                "remote": ["192.0.2.7:1194"],
                "ca_ref": "ca-one",
                "cert_ref": "cert-one",
                "dev_type": "tun",
                "proto": "udp",
                "port": 1194,
            },
            _diff_keys(openvpn_instances.openvpn_instance_configs_from_resources),
        )
    ],
    "OpenVpnStaticKeyManager": [
        (
            "ovpn_static_key",
            "openvpn.static_keys",
            {"description": "sample key", "mode": "crypt", "key": "AAAA"},
            _diff_keys(
                lambda rows: openvpn_static_keys.static_key_configs_from_resources(
                    rows, require_key=False
                )
            ),
        )
    ],
    "StaticRouteManager": [
        (
            "static_route",
            "routing.static",
            {"network": "198.51.100.0/24", "gateway": "gw1", "description": _LONG},
            _diff_keys(static_route.static_route_configs_from_resources),
        )
    ],
    "GroupManager": [
        (
            "group",
            "system.groups",
            {"name": "sample_group", "description": _LONG},
            _diff_keys(system_groups.group_configs_from_resources),
        )
    ],
    "UserManager": [
        (
            "user",
            "system.users",
            {"name": "sample_user", "description": _LONG},
            _diff_keys(system_users.user_configs_from_resources),
        )
    ],
    # A singleton removed with its YAML: only the row's existence is read, never its config.
    "SystemWatchdogManager": [
        (
            "watchdog",
            "system.watchdog",
            {"enabled": True, "timeout": 120, "interval": 10},
            lambda row: row.type,
        )
    ],
    "TailscaleSubnetManager": [
        (
            "ts_subnet",
            "tailscale.subnets",
            {"subnet": "198.51.100.0/24", "description": _LONG},
            _diff_keys(tailscale_subnets.subnet_configs_from_resources),
        )
    ],
    "TrustCaManager": [
        (
            "trust_ca",
            "trust.cas",
            {"description": "sample authority", "crt": "CRTDATA-SAMPLE"},
            _diff_keys(trust.trust_ca_configs_from_resources),
        )
    ],
    "TrustCertManager": [
        (
            "trust_cert",
            "trust.certs",
            {"description": "sample certificate", "crt": "CRTDATA-SAMPLE"},
            _diff_keys(trust.trust_cert_configs_from_resources),
        )
    ],
    "UnboundForwardManager": [
        (
            "forward",
            "unbound.forwards",
            {"type": "dot", "domain": "zone.example.com", "server": "192.0.2.53", "port": 853},
            _diff_keys(unbound_forward.unbound_forward_configs_from_resources),
        )
    ],
    "UnboundHostAliasManager": [
        (
            "host_alias",
            "unbound.host_aliases",
            {"host": "host-one", "hostname": "alias-one", "domain": "example.com"},
            _host_alias_keys,
        )
    ],
    "UnboundHostOverrideManager": [
        (
            "host_override",
            "unbound.host_overrides",
            {"hostname": "host-one", "domain": "example.com", "server": "192.0.2.9", "rr": "A"},
            _diff_keys(unbound_host_override.unbound_host_override_configs_from_resources),
        )
    ],
    "VirtualIPManager": [
        (
            "virtual_ip",
            "interfaces.virtual_ips",
            {"interface": "lan", "mode": "ipalias", "address": "192.0.2.5", "network": "24"},
            _diff_keys(virtual_ip.virtual_ip_configs_from_resources),
        )
    ],
    "VlanManager": [
        (
            "vlan",
            "interfaces.vlans",
            {
                "device": "vlan0.10",
                "parent": "vtnet0",
                "tag": 10,
                "priority": 0,
                "description": _LONG,
            },
            _diff_keys(vlan.vlan_configs_from_resources),
        )
    ],
}

# Helpers that read single fields of a stored row (blocked-delete lookups).
OTHER_READERS: list[Case] = [
    (
        "blocked_names",
        "monit.alerts",
        {
            "name": "sample_name",
            "description": "sample description",
            "display_name": "sample display",
            "common_name": "host.example.com",
            "recipient": "ops@example.com",
        },
        _blocked_names,
    )
]

PROVIDERS: list[Case] = [
    (
        "mikrotik_bridge_vlan",
        "interface.bridge.vlan",
        {"bridge": "bridge-one", "vlan-ids": "10", "tagged": ["trunk-one"], "comment": _LONG},
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "mikrotik_route",
        "ip.route",
        {
            "dst-address": "198.51.100.0/24",
            "gateway": "192.0.2.1",
            "routing-table": "main",
            "distance": 5,
        },
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "mikrotik_address",
        "ip.address",
        {"address": "192.0.2.2/24", "interface": "bridge-one", "comment": _LONG},
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "mikrotik_bridge",
        "interface.bridge",
        {"name": "bridge-one", "vlan-filtering": True, "protocol-mode": "rstp", "comment": _LONG},
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "mikrotik_port",
        "interface.bridge.port",
        {
            "interface": "ether2",
            "bridge": "bridge-one",
            "frame-types": "admit-all",
            "comment": _LONG,
        },
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "mikrotik_vlan",
        "interface.vlan",
        {"name": "vlan-one", "interface": "bridge-one", "vlan-id": 10, "comment": _LONG},
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "mikrotik_dhcp_client",
        "ip.dhcp-client",
        {"interface": "ether1", "add-default-route": True, "comment": _LONG},
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "mikrotik_certificate",
        "certificate",
        {"name": "cert-one", "common-name": "host.example.com", "key-size": "prime256v1"},
        _object_keys(mikrotik_schema.desired_from_resources),
    ),
    (
        "ontap_lif",
        "network.ip.interface",
        {
            "svm": "svm-one",
            "name": "lif-one",
            "address": "192.0.2.20",
            "netmask": "255.255.255.0",
            "home_node": "node-one",
            "home_port": "e0c",
        },
        _object_keys(ontap_schema.desired_from_resources),
    ),
    (
        "aiqum_source",
        "admin.datasources.cluster",
        {
            "address": "192.0.2.30",
            "name": "cluster-one",
            "username": "admin",
            "password": "secret://vault/aiqum",
        },
        _object_keys(aiqum_schema.desired_from_resources),
    ),
    (
        "qnap_vlan",
        "vlan",
        {"id": 10, "tagged": [1], "untagged": [2]},
        _object_keys(qnap_schema.desired_from_resources),
    ),
    (
        "qnap_lag",
        "lacp.group",
        {"group": 1, "mode": "active", "members": [3, 4]},
        _object_keys(qnap_schema.desired_from_resources),
    ),
    (
        "qnap_port",
        "port",
        {"port": 5, "alias": "uplink port", "speed": "auto"},
        _object_keys(qnap_schema.desired_from_resources),
    ),
    (
        "qnap_management",
        "management.address",
        {"address": "192.0.2.10", "prefix": 24, "gateway": "192.0.2.1"},
        _object_keys(qnap_schema.desired_from_resources),
    ),
    (
        "openwrt_interface",
        "network.interface",
        {
            "interface": "lan-one",
            "proto": "static",
            "ipaddr": "192.0.2.40",
            "netmask": "255.255.255.0",
        },
        _object_keys(openwrt_schema.desired_from_resources),
    ),
    (
        "openwrt_pool",
        "dhcp.pool",
        {"interface": "lan-one", "start": 100, "limit": 50, "leasetime": "12h"},
        _object_keys(openwrt_schema.desired_from_resources),
    ),
    (
        "openwrt_host",
        "dhcp.host",
        {
            "mac": "02:00:00:00:00:02",
            "ip": "192.0.2.41",
            "hostname": "host-one",
            "leasetime": "12h",
        },
        _object_keys(openwrt_schema.desired_from_resources),
    ),
    (
        "openwrt_redirect",
        "firewall.redirect",
        {
            "name": "redirect-one",
            "src": "wan",
            "src_dport": 8080,
            "dest": "lan",
            "dest_ip": "192.0.2.42",
            "dest_port": 80,
            "proto": "tcp",
            "target": "DNAT",
        },
        _object_keys(openwrt_schema.desired_from_resources),
    ),
    (
        "openwrt_allowlist",
        "glinet.host_allowlist",
        {"hosts": ["host-one.example.com"]},
        _object_keys(openwrt_schema.desired_from_resources),
    ),
    (
        "omv_nfs_share",
        "nfs_share",
        {
            "shared_folder": "data",
            "client": "192.0.2.0/24",
            "options": "rw",
            "extra_options": "sync,no_subtree_check",
            "comment": _LONG,
        },
        _object_keys(omv_schema.desired_from_resources),
    ),
    (
        "proxmox_node_vlan",
        "node_vlan",
        {
            "node": "pve1",
            "interface": "vmbr0.60",
            "address": "192.0.2.11/24",
            "comment": _LONG,
        },
        lambda row: node_network_spec.managed_keys([row])[0],
    ),
]


def _all_cases() -> list[Case]:
    return [case for cases in OPNSENSE.values() for case in cases] + OTHER_READERS + PROVIDERS


def _leaf_paths(node: Any, path: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    if isinstance(node, dict):
        return [p for k, v in node.items() for p in _leaf_paths(v, (*path, k))]
    if isinstance(node, list):
        return [p for i, v in enumerate(node) for p in _leaf_paths(v, (*path, i))]
    if isinstance(node, bool) or node is None:
        return []
    return [path]


def _at(node: Any, path: tuple[Any, ...]) -> Any:
    for step in path:
        node = node[step]
    return node


def _row(
    type_name: str, config: dict[str, Any], secrets: dict[str, Any] | None = None
) -> ResourceConfig:
    return ResourceConfig(
        name="row-one",
        type=type_name,
        provider="sample",
        config=config,
        package_secrets=secrets,
    )


def _leaf_params() -> list[Any]:
    params = []
    for case_id, type_name, config, key_fn in _all_cases():
        for path in _leaf_paths(config):
            label = f"{case_id}:{'.'.join(str(p) for p in path)}"
            params.append(pytest.param(type_name, config, key_fn, path, id=label))
    return params


@pytest.mark.parametrize(("type_name", "config", "key_fn", "path"), _leaf_params())
def test_a_stored_leaf_keeps_the_derived_key(
    monkeypatch: pytest.MonkeyPatch,
    type_name: str,
    config: dict[str, Any],
    key_fn: KeyFn,
    path: tuple[Any, ...],
) -> None:
    # Without the length floor every short string counts, so a field that only survives
    # because its sample value is short is found too.
    monkeypatch.setattr("infrafoundry.core.stored_config.MIN_VALUE_LENGTH", 1)
    expected = key_fn(_row(type_name, config))
    value = _at(config, path)
    stored = stored_config(_row(type_name, config, {"declared": value}))
    assert key_fn(_row(type_name, stored)) == expected


@pytest.mark.parametrize(
    ("case_id", "type_name", "config", "key_fn"),
    [pytest.param(*case, id=case[0]) for case in _all_cases()],
)
def test_every_leaf_stored_at_once_keeps_the_derived_key(
    monkeypatch: pytest.MonkeyPatch,
    case_id: str,
    type_name: str,
    config: dict[str, Any],
    key_fn: KeyFn,
) -> None:
    monkeypatch.setattr("infrafoundry.core.stored_config.MIN_VALUE_LENGTH", 1)
    secrets = {f"k{i}": _at(config, p) for i, p in enumerate(_leaf_paths(config))}
    stored = stored_config(_row(type_name, config, secrets))
    assert key_fn(_row(type_name, stored)) == key_fn(_row(type_name, config))


def test_samples_parse_before_any_marker() -> None:
    for case_id, type_name, config, key_fn in _all_cases():
        assert key_fn(_row(type_name, config)) is not None, case_id


def _managed_set_managers() -> set[str]:
    names: set[str] = set()
    for info in pkgutil.iter_modules(opnsense_components.__path__):
        module = importlib.import_module(f"{opnsense_components.__name__}.{info.name}")
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if (
                cls.__module__ == module.__name__
                and not name.startswith("_")
                and getattr(cls, "DELETE_SCOPE", None) == "managed_set"
            ):
                names.add(name)
    return names


def test_every_managed_set_manager_has_a_sample() -> None:
    assert _managed_set_managers() == set(OPNSENSE)


def test_marker_is_not_a_secret_value_itself() -> None:
    assert PACKAGE_SECRET_MARKER not in str(_all_cases())
