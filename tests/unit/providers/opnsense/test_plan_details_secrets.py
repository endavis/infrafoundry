"""No secret reaches the plan output of any OPNsense type (#2080).

Every dispatch type has a case that builds the type's real ``Diff`` with a sentinel in every
field the allow-list (``SAFE_FIELDS``) does not name, and runs it through
``OPNsenseDirectRunner.plan``, normally and with ``verbose``. The sentinel must appear in
none of the console output, ``changes_summary``, ``output`` or the log. A second run puts a
secret-looking sentinel in the resource names too.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Callable
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner
from infrafoundry.providers.opnsense import OPNsenseProvider
from infrafoundry.providers.opnsense.components._singleton import SingletonDiff
from infrafoundry.providers.opnsense.components.kea_dhcp4_reservation import (
    _Diff as Kea4ReservationDiff,
)
from infrafoundry.providers.opnsense.components.kea_dhcp4_subnet import _Diff as Kea4SubnetDiff
from infrafoundry.providers.opnsense.components.kea_dhcp6_reservation import (
    _Diff as Kea6ReservationDiff,
)
from infrafoundry.providers.opnsense.components.kea_dhcp6_subnet import _Diff as Kea6SubnetDiff
from infrafoundry.providers.opnsense.components.radvd import _RadvdDiff
from infrafoundry.providers.opnsense.components.system_tuning import _TuningDiff
from infrafoundry.providers.opnsense.plan_details import (
    SAFE_FIELDS,
    SECRET_NAME,
    Delta,
    field_differences,
    make_delta,
    mapping_deltas,
    safe_change,
)
from infrafoundry.providers.opnsense.services import (
    acmeclient,
    acmeclient_settings,
    alias,
    cron_jobs,
    firewall_categories,
    firewall_rule,
    gateway,
    hostdiscovery,
    interface_assignment,
    interfaces_settings,
    kea_dhcp4_ha,
    kea_dhcp6_ha,
    monit,
    monit_settings,
    nat_rule,
    openvpn_instances,
    openvpn_static_keys,
    source_nat,
    static_route,
    syslog_settings,
    system_groups,
    system_users,
    tailscale_settings,
    tailscale_subnets,
    trust,
    unbound_advanced,
    unbound_forward,
    unbound_host_alias,
    unbound_host_override,
    unbound_settings,
    virtual_ip,
    vlan,
)
from tests.helpers.mocks import opnsense_client_mock

SENT = "SeNtInEl-2080-do-not-print"
NEW = "SeNtInEl-2080-new-value"
SECRET_NAME_SENT = "tskey-auth-sentinel-2080-name"  # lower case: identity names are [a-z0-9-]+

Builder = Callable[[str, str, str], Any]
"""``(name, hidden, hidden_new) -> Diff`` for one dispatch type."""


def _dispatch_types() -> set[str]:
    provider = OPNsenseProvider.__new__(OPNsenseProvider)
    return set(provider.get_direct_api_resource_types())


def _raw_from_payload(payload: dict[str, Any], safe: frozenset[str], hidden: str) -> dict[str, str]:
    """A live row equal to the payload, except the hidden fields hold the sentinel."""
    return {key: (str(value) if key in safe else hidden) for key, value in payload.items()}


def _payload_diff(
    type_name: str, diff_cls: Any, want: Any, have: Any, container: str, hidden: str
) -> Any:
    """A ``Diff`` with an add, an update (hidden fields differ) and a delete."""
    safe = SAFE_FIELDS[type_name]
    have.raw.update(_raw_from_payload(want.to_payload()[container], safe, hidden))
    return diff_cls(adds=[want], updates=[(have, want)], deletes=[have])


# ---------------------------------------------------------------------------
# Payload-comparing list types
# ---------------------------------------------------------------------------


def _cron(name: str, hidden: str, new: str) -> Any:
    want = cron_jobs.CronJobConfig(name=name, command="/usr/bin/job", parameters=new)
    have = cron_jobs.LiveCronJob(uuid="u", managed_name=name, description=hidden, origin="cron")
    return _payload_diff("cron.jobs", cron_jobs.Diff, want, have, "job", hidden)


def _forward(name: str, hidden: str, new: str) -> Any:
    want = unbound_forward.UnboundForwardConfig(name=name, server="192.0.2.53", description=new)
    have = unbound_forward.LiveUnboundForward(
        uuid="u", type="dot", domain="", server="192.0.2.53", port="53"
    )
    return _payload_diff("unbound.forwards", unbound_forward.Diff, want, have, "dot", hidden)


def _host_alias(name: str, hidden: str, new: str) -> Any:
    want = unbound_host_alias.UnboundHostAliasConfig(
        name=name, host_name="h", hostname="a", domain="example.com", host_uuid="hu"
    )
    have = unbound_host_alias.LiveUnboundHostAlias(uuid="u", host_uuid="hu", hostname="a")
    return _payload_diff(
        "unbound.host_aliases", unbound_host_alias.Diff, want, have, "alias", hidden
    )


def _host_override(name: str, hidden: str, new: str) -> Any:
    want = unbound_host_override.UnboundHostOverrideConfig(
        name=name, hostname="h", domain="example.com", server="192.0.2.1"
    )
    have = unbound_host_override.LiveUnboundHostOverride(
        uuid="u", hostname="h", domain="example.com", rr="A"
    )
    return _payload_diff(
        "unbound.host_overrides", unbound_host_override.Diff, want, have, "host", hidden
    )


def _nat(name: str, hidden: str, new: str) -> Any:
    want = nat_rule.NATRuleConfig(name=name, kind="outbound", description=new)
    have = nat_rule.LiveNATRule(uuid="u", kind="outbound", managed_name=name, description=hidden)
    return _payload_diff("firewall.nat", nat_rule.Diff, want, have, "rule", hidden)


def _gateway(name: str, hidden: str, new: str) -> Any:
    want = gateway.GatewayConfig(
        name=name, interface="wan", protocol="inet", gateway="192.0.2.1", description=new
    )
    have = gateway.LiveGateway(uuid="u", name=name, is_managed=True)
    return _payload_diff("routing.gateways", gateway.Diff, want, have, "gateway_item", hidden)


def _route(name: str, hidden: str, new: str) -> Any:
    want = static_route.StaticRouteConfig(
        name=name, network="192.0.2.0/24", gateway="gw", description=new
    )
    have = static_route.LiveStaticRoute(uuid="u", network="192.0.2.0/24", gateway="gw")
    return _payload_diff("routing.static", static_route.Diff, want, have, "route", hidden)


def _vip(name: str, hidden: str, new: str) -> Any:
    want = virtual_ip.VirtualIPConfig(
        name=name, interface="lan", mode="carp", address="192.0.2.5", network="24", password=new
    )
    have = virtual_ip.LiveVirtualIP(
        uuid="u", interface="lan", mode="carp", address="192.0.2.5", vhid="1"
    )
    return _payload_diff("interfaces.virtual_ips", virtual_ip.Diff, want, have, "vip", hidden)


def _rule(name: str, hidden: str, new: str) -> Any:
    want = firewall_rule.FirewallRuleConfig(name=name, description=new)
    have = firewall_rule.LiveFirewallRule(uuid="u", managed_name=name, description=hidden)
    return _payload_diff("firewall.rules", firewall_rule.Diff, want, have, "rule", hidden)


# ---------------------------------------------------------------------------
# Other list types
# ---------------------------------------------------------------------------


def _alias(name: str, hidden: str, new: str) -> Any:
    want = alias.AliasConfig(name=name, type="host", content=("192.0.2.1",), description="new")
    have = alias.LiveAlias(uuid="u", name=name, type="host", raw={"type": "network"})
    return alias.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _category(name: str, hidden: str, new: str) -> Any:
    want = firewall_categories.FirewallCategoryConfig(
        name=name, category_name=name, auto=True, color="ff0000"
    )
    have = firewall_categories.LiveFirewallCategory(uuid="u", name=name, auto=False, color="")
    return firewall_categories.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _vlan(name: str, hidden: str, new: str) -> Any:
    want = vlan.VlanConfig(
        name=name,
        device="igb0",
        tag=10,
        description="new",
        priority=1,
        device_name="vlan01.10",
    )
    have = vlan.LiveVlan(
        uuid="u", device="igb0", tag=10, description="old", priority=0, device_name="vlan01.20"
    )
    return vlan.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _assignment(name: str, hidden: str, new: str) -> Any:
    want = interface_assignment.InterfaceAssignmentConfig(
        name=name, device="igb1", description="new", ipv4_type=None, ipv6_type=None
    )
    have = interface_assignment.LiveInterfaceAssignment(
        identifier="opt1",
        device="igb0",
        description="old",
        is_physical=True,
        ipv4={},
        ipv6={},
        macaddr="02:00:00:00:00:01",
        mtu=1500,
    )
    return interface_assignment.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _users(name: str, hidden: str, new: str) -> Any:
    want = system_users.UserConfig(
        name=name,
        fields=(
            ("apikeys", new),
            ("authorizedkeys", new),
            ("otp_seed", new),
            ("description", new),
            ("priv", "page-all"),
            ("shell", "/bin/sh"),
        ),
        password=new,
        update_password=True,
    )
    have = system_users.LiveUser(
        uuid="u",
        name=name,
        uid="1001",
        raw={"apikeys": hidden, "otp_seed": hidden, "description": hidden, "shell": "/bin/csh"},
    )
    return system_users.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _groups(name: str, hidden: str, new: str) -> Any:
    want = system_groups.GroupConfig(
        name=name, fields=(("description", "new"), ("priv", "page-all")), member_refs=("u1",)
    )
    have = system_groups.LiveGroup(
        uuid="u", name=name, gid="2001", raw={"description": "old", "priv": "", "member": "0"}
    )
    diff = system_groups.Diff(adds=[want], updates=[(have, want)], deletes=[have])
    diff.members[want.diff_key] = ("1001",)
    return diff


def _ha_peers(name: str, hidden: str, new: str) -> Any:
    want = kea_dhcp4_ha.KeaHAPeerConfig(name=name, role="primary", url="http://192.0.2.1:8000/")
    have = kea_dhcp4_ha.LiveKeaHAPeer(uuid="u", name=name, role="standby", url="")
    return kea_dhcp4_ha.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _subnets(name: str, hidden: str, new: str) -> Any:
    want = tailscale_subnets.TailscaleSubnetConfig(
        name=name, subnet="192.0.2.0/24", description="new"
    )
    have = tailscale_subnets.LiveTailscaleSubnet(uuid="u", subnet="192.0.2.0/24", description="old")
    return tailscale_subnets.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _trust(config_cls: Any, type_name: str) -> Builder:
    def build(name: str, hidden: str, new: str) -> Any:
        extra: dict[str, Any] = {"csr": new, "ca_ref": "ca1"} if type_name == "trust.certs" else {}
        want = config_cls(name=name, description=name, crt=new, prv=new, **extra)
        have = trust.LiveTrustObject(
            uuid="u", refid="r", description=name, caref="old", crt=hidden, prv=hidden, csr=hidden
        )
        diff: trust.Diff[Any] = trust.Diff(ca_refids={"ca1": "new-ref"})
        diff.adds, diff.updates, diff.deletes = [want], [(have, want)], [have]
        return diff

    return build


def _pem(body: str) -> str:
    return f"{openvpn_static_keys._BEGIN}KEY-----\n{body}\n{openvpn_static_keys._END}KEY-----\n"


def _static_keys(name: str, hidden: str, new: str) -> Any:
    want = openvpn_static_keys.OpenVpnStaticKeyConfig(
        name=name, description=name, mode="crypt", key=_pem(new), update_key=True
    )
    have = openvpn_static_keys.LiveStaticKey(
        uuid="u", description=name, mode="auth", key=_pem(hidden)
    )
    return openvpn_static_keys.Diff(adds=[want], updates=[(have, want)], deletes=[have])


def _instances(name: str, hidden: str, new: str) -> Any:
    want = openvpn_instances.OpenVpnInstanceConfig(
        name=name,
        description=name,
        fields=(("verb", "5"), ("remote", "192.0.2.1")),
        ca_ref="ca1",
        cert_ref="cert1",
        tls_key_ref="key1",
        username=new,
        password=new,
        update_password=True,
    )
    have = openvpn_instances.LiveOpenVpnInstance(
        uuid="u",
        description=name,
        role="client",
        raw={"verb": "3", "ca": hidden, "cert": hidden, "tls_key": hidden, "username": hidden},
    )
    return openvpn_instances.Diff(
        adds=[want],
        updates=[(have, want)],
        deletes=[have],
        ca_refids={"ca1": "r1"},
        cert_refids={"cert1": "r2"},
        static_key_uuids={"key1": "r3"},
    )


def _acme(type_name: str) -> Builder:
    def build(name: str, hidden: str, new: str) -> Any:
        refs = (("account", "accounts", ("h1",)),) if type_name == "acmeclient.certs" else ()
        want = acmeclient.AcmeItemConfig(
            name=name,
            wire_name=name,
            fields=(
                ("enabled", "1", acmeclient.BOOL),
                ("eab_hmac", new, acmeclient.STR),
                ("custom_ca", new, acmeclient.STR),
                ("dns_credentials", new, acmeclient.STR),
                ("unlisted_set", new, acmeclient.SET),
            ),
            refs=refs,
        )
        have = acmeclient.LiveAcmeItem(
            uuid="u",
            name=name,
            raw={
                "enabled": "1",
                "eab_hmac": hidden,
                "custom_ca": hidden,
                "dns_credentials": hidden,
            },
        )
        return acmeclient.Diff(
            adds=[want],
            updates=[(have, want)],
            deletes=[have],
            ref_uuids={("accounts", "h1"): "u1"},
        )

    return build


def _monit(type_name: str) -> Builder:
    def build(name: str, hidden: str, new: str) -> Any:
        refs = (("tests", "tests", ("h1",)),) if type_name == "monit.services" else ()
        want = monit.MonitItemConfig(
            name=name,
            wire_name=name,
            fields=(
                ("enabled", "1", monit.BOOL),
                ("secret_option", new, monit.STR),
                ("unlisted_list", new, monit.LIST),
            ),
            refs=refs,
        )
        have = monit.LiveMonitItem(
            uuid="u", name=name, raw={"enabled": "1", "secret_option": hidden}
        )
        return monit.Diff(
            adds=[want],
            updates=[(have, want)],
            deletes=[have],
            ref_uuids={("tests", "h1"): "u1"},
        )

    return build


# ---------------------------------------------------------------------------
# Component-private diffs and singletons
# ---------------------------------------------------------------------------


def _kea(diff_cls: Any, type_name: str) -> Builder:
    def build(name: str, hidden: str, new: str) -> Any:
        current = {"enabled": "1", "secret_field": hidden}
        desired = {"enabled": "0", "secret_field": new}
        return diff_cls(
            adds=[{"__name__": name}],
            updates=[("u1", {"__name__": name})],
            deletes=[("u2", "192.0.2.0/24")],
            update_deltas={"u1": field_differences(current, desired)},
        )

    return build


def _radvd(name: str, hidden: str, new: str) -> Any:
    return _RadvdDiff(
        adds=[(name, {"enabled": "1"})],
        updates=[(name, {"secret_field": new, "mode": "1"}, {"secret_field": hidden, "mode": "0"})],
        deletes=[(name, {"enabled": "1"})],
    )


def _tuning(name: str, hidden: str, new: str) -> Any:
    entry = {"tunable": name, "value": "1", "descr": "d"}
    return _TuningDiff(
        [entry],
        [{**entry, "uuid": "u", "value": "2"}],
        {name: {"value": "1", "descr": "d"}},
    )


def _singleton(
    service_cls: Any,
    keys: list[str],
    *,
    set_fields: frozenset[str] = frozenset(),
    nested: bool = False,
    unlisted: bool = True,
) -> Builder:
    """A singleton diff from the real service ``deltas``, hidden keys holding the sentinel."""

    def build(name: str, hidden: str, new: str) -> Any:
        type_name = _TYPE_OF[service_cls]
        safe = SAFE_FIELDS[type_name]
        service = service_cls(opnsense_client_mock())

        def value(old: bool, key: str, is_safe: bool) -> Any:
            text = "1" if is_safe else (hidden if old else new)
            if key in set_fields:
                return frozenset({text}) if old else [text]
            return text

        if nested:
            live: dict[str, Any] = {}
            desired: dict[str, Any] = {}
            for dotted in keys:
                section, wire = dotted.split(".")
                is_safe = dotted in safe
                live.setdefault(section, {})[wire] = value(True, dotted, is_safe)
                desired.setdefault(section, {})[wire] = value(False, dotted, is_safe)
            # The sentinel goes into a field no allow-list names, too.
            live["general"]["unlisted"] = hidden
            desired["general"]["unlisted"] = new
        else:
            live = {k: value(True, k, k in safe) for k in keys}
            desired = {k: value(False, k, k in safe) for k in keys}
            if unlisted:
                live["unlisted"] = hidden
                desired["unlisted"] = new
        deltas = service.deltas(live, desired)
        return SingletonDiff(desired, deltas=deltas)

    return build


def _firmware(name: str, hidden: str, new: str) -> Any:
    keys = ["mirror", "flavour", "type", "subscription", "reboot"]
    safe = SAFE_FIELDS["system.firmware"]
    live = {k: ("1" if k in safe else hidden) for k in keys}
    desired = {k: ("1" if k in safe else new) for k in keys}
    deltas = mapping_deltas(live, desired)
    deltas.insert(0, make_delta("version", "25.1", "25.7"))
    return SingletonDiff({"settings": desired}, adds=[{"plugin": name}], deltas=deltas)


def _value_less(fields: list[str]) -> Builder:
    def build(name: str, hidden: str, new: str) -> Any:
        return SingletonDiff(
            dict.fromkeys(fields, new), deltas=[make_delta(f, hidden, new) for f in fields]
        )

    return build


_TYPE_OF: dict[Any, str] = {
    interfaces_settings.InterfacesSettingsService: "interfaces.settings",
    syslog_settings.SyslogSettingsService: "syslog.settings",
    source_nat.SourceNatService: "firewall.source_nat",
    hostdiscovery.HostDiscoveryService: "hostdiscovery",
    acmeclient_settings.AcmeClientSettingsService: "acmeclient.settings",
    kea_dhcp4_ha.KeaHASettingsService: "kea.dhcp4.ha",
    kea_dhcp6_ha.KeaHASettingsV6Service: "kea.dhcp6.ha",
    tailscale_settings.TailscaleSettingsService: "tailscale.settings",
    unbound_advanced.UnboundAdvancedService: "unbound.advanced",
    unbound_settings.UnboundSettingsService: "unbound.settings",
    monit_settings.MonitSettingsService: "monit.settings",
}


def _unbound_settings_keys() -> list[str]:
    return [*sorted(SAFE_FIELDS["unbound.settings"]), "general.not_listed", "advanced.not_listed"]


_CASES: dict[str, Builder] = {
    "system.firmware": _firmware,
    "system.tuning": _tuning,
    "system.watchdog": _value_less(["not_listed"]),
    "system.users": _users,
    "system.groups": _groups,
    "interfaces.settings": _singleton(
        interfaces_settings.InterfacesSettingsService,
        list(interfaces_settings.FIELD_MAP),
    ),
    "syslog.settings": _singleton(
        syslog_settings.SyslogSettingsService, list(syslog_settings.FIELD_MAP)
    ),
    "interfaces.vlans": _vlan,
    "interfaces.assignments": _assignment,
    "firewall.aliases": _alias,
    "firewall.source_nat": _singleton(source_nat.SourceNatService, list(source_nat.FIELD_MAP)),
    "firewall.nat": _nat,
    "routing.gateways": _gateway,
    "routing.static": _route,
    "firewall.rules": _rule,
    "firewall.categories": _category,
    "interfaces.virtual_ips": _vip,
    "hasync.settings": _value_less(["password", "username"]),
    "unbound.host_overrides": _host_override,
    "unbound.host_aliases": _host_alias,
    "unbound.forwards": _forward,
    "unbound.advanced": _singleton(
        unbound_advanced.UnboundAdvancedService,
        list(unbound_advanced.FIELD_MAP),
        set_fields=frozenset(unbound_advanced.FIELD_MAP),
    ),
    "unbound.settings": _singleton(
        unbound_settings.UnboundSettingsService, _unbound_settings_keys(), nested=True
    ),
    "kea.dhcp4.ha_peers": _ha_peers,
    "kea.dhcp4.ha": _singleton(kea_dhcp4_ha.KeaHASettingsService, list(kea_dhcp4_ha.HA_FIELD_MAP)),
    "kea.dhcp6.ha_peers": _ha_peers,
    "kea.dhcp6.ha": _singleton(
        kea_dhcp6_ha.KeaHASettingsV6Service, list(kea_dhcp4_ha.HA_FIELD_MAP)
    ),
    "kea.dhcp4.subnets": _kea(Kea4SubnetDiff, "kea.dhcp4.subnets"),
    "kea.dhcp4.reservations": _kea(Kea4ReservationDiff, "kea.dhcp4.reservations"),
    "kea.dhcp6.subnets": _kea(Kea6SubnetDiff, "kea.dhcp6.subnets"),
    "kea.dhcp6.reservations": _kea(Kea6ReservationDiff, "kea.dhcp6.reservations"),
    "radvd": _radvd,
    "cron.jobs": _cron,
    "trust.cas": _trust(trust.TrustCaConfig, "trust.cas"),
    "trust.certs": _trust(trust.TrustCertConfig, "trust.certs"),
    "openvpn.static_keys": _static_keys,
    "openvpn.instances": _instances,
    "hostdiscovery": _singleton(
        hostdiscovery.HostDiscoveryService,
        list(hostdiscovery.FIELD_MAP),
        set_fields=frozenset(hostdiscovery.LIST_FIELDS),
    ),
    "acmeclient.settings": _singleton(
        acmeclient_settings.AcmeClientSettingsService, list(acmeclient_settings.FIELD_MAP)
    ),
    "acmeclient.accounts": _acme("acmeclient.accounts"),
    "acmeclient.validations": _acme("acmeclient.validations"),
    "acmeclient.actions": _acme("acmeclient.actions"),
    "acmeclient.certs": _acme("acmeclient.certs"),
    "tailscale.settings": _singleton(
        tailscale_settings.TailscaleSettingsService, list(tailscale_settings.FIELD_MAP)
    ),
    "tailscale.auth": _value_less(["pre_auth_key"]),
    "tailscale.subnets": _subnets,
    "monit.settings": _singleton(
        monit_settings.MonitSettingsService, list(monit_settings.FIELDS), unlisted=False
    ),
    "monit.alerts": _monit("monit.alerts"),
    "monit.tests": _monit("monit.tests"),
    "monit.services": _monit("monit.services"),
}


# Types whose compared fields are all on the allow-list: the case has no hidden field.
_ALL_FIELDS_SAFE = frozenset(
    {
        "system.tuning",
        "system.groups",
        "firewall.aliases",
        "firewall.categories",
        "interfaces.vlans",
        "interfaces.assignments",
        "kea.dhcp4.ha_peers",
        "kea.dhcp6.ha_peers",
        "tailscale.subnets",
        "system.firmware",
        "interfaces.virtual_ips",
        "routing.gateways",
        "routing.static",
        "unbound.forwards",
        "unbound.host_aliases",
        "unbound.host_overrides",
    }
)


def _plan(type_name: str, diff: Any, *, verbose: bool) -> tuple[Any, str]:
    """Run ``OPNsenseDirectRunner.plan`` over one diff; return the result and the console text."""
    buffer = io.StringIO()
    runner = OPNsenseDirectRunner(Console(file=buffer, width=240, force_terminal=False))
    provider = MagicMock()
    provider._current_environment = "test-env"
    provider.name = "opnsense"
    manager = MagicMock()
    manager.plan.return_value = diff
    provider.get_direct_api_resource_types.return_value = {
        type_name: MagicMock(return_value=manager)
    }
    resources = [ResourceConfig(name="r", type=type_name, provider="opnsense", config={})]
    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
        result = runner.plan(provider, **({"verbose": True} if verbose else {}))
    return result, buffer.getvalue()


def test_every_dispatch_type_has_an_allow_list_and_a_case() -> None:
    types = _dispatch_types()
    assert set(SAFE_FIELDS) == types
    assert set(_CASES) == types


def test_no_secret_named_field_is_on_an_allow_list() -> None:
    offenders = {
        (type_name, name)
        for type_name, names in SAFE_FIELDS.items()
        for name in names
        if SECRET_NAME.search(name)
    }
    assert offenders == set()


# Fields whose valid values can embed a credential (user:password pairs, headers, command
# arguments, free-form expressions or option strings) stay off the allow-list.
_CREDENTIAL_CAPABLE = {
    "monit.settings": {"httpd_allow", "mailserver"},
    "monit.tests": {"condition", "path"},
    "monit.services": {"match", "path", "address"},
    "monit.alerts": {"format"},
    "cron.jobs": {"command", "parameters"},
    "system.tuning": {"value"},
    "system.firmware": {"mirror"},
    "system.users": {"comment"},
    "openvpn.instances": {"remote", "various_flags", "route"},
    "kea.dhcp4.ha_peers": {"url"},
    "kea.dhcp6.ha_peers": {"url"},
}


def test_credential_capable_fields_are_not_allow_listed() -> None:
    offenders = {
        (type_name, name)
        for type_name, names in _CREDENTIAL_CAPABLE.items()
        for name in names
        if name in SAFE_FIELDS[type_name]
    }
    assert offenders == set()


@pytest.mark.parametrize(
    ("type_name", "field", "value"),
    [
        ("monit.settings", "httpd_allow", "admin:hunter2pw"),
        ("monit.tests", "condition", 'failed port 80 protocol http username "x" password "y"'),
        ("monit.services", "description", 'check password "y" and username "x"'),
        ("system.tuning", "descr", "Authorization: Bearer abcdefghijkl"),
    ],
)
def test_a_credential_in_a_value_is_never_printed(type_name: str, field: str, value: str) -> None:
    change = safe_change(type_name, Delta(field, value, "other"))
    assert change.hidden
    assert not change.old
    assert not change.new
    assert not change.text


@pytest.mark.parametrize("verbose", [False, True], ids=["normal", "verbose"])
@pytest.mark.parametrize("secret_names", [False, True], ids=["plain-names", "secret-names"])
@pytest.mark.parametrize("type_name", sorted(_CASES))
def test_sentinel_never_reaches_any_output(
    type_name: str,
    secret_names: bool,
    verbose: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    name = SECRET_NAME_SENT if secret_names else f"res-{type_name.replace('.', '-')}"
    diff = _CASES[type_name](name, SENT, NEW)
    with caplog.at_level(logging.DEBUG):
        result, console_text = _plan(type_name, diff, verbose=verbose)
    assert result["success"] is True
    assert result["has_changes"] is True
    everything = "\n".join(
        [console_text, str(result.get("changes_summary")), str(result.get("output")), caplog.text]
    )
    assert "sentinel-2080" not in everything.lower()
    assert "tskey" not in everything
    assert NEW not in everything
    if type_name not in _ALL_FIELDS_SAFE:
        assert "(changed)" in console_text  # the field changed; its value stayed out
    if not secret_names:
        # The plan names the resource it changes (a singleton is named after its type).
        assert "~ " in console_text or "+ " in console_text or "- " in console_text


def test_unknown_component_prints_changed() -> None:
    diff = SingletonDiff({"x": "1"}, deltas=[Delta("whatever", SENT, NEW)])
    _, text = _plan("no.such.type", diff, verbose=False)
    assert "whatever: (changed)" in text
    assert "SeNtInEl" not in text


def test_a_diff_without_describe_changes_lists_names_only() -> None:
    class Entry:
        name = "plain-entry"
        password = SENT

    class Bare:
        adds: ClassVar[list[Any]] = [Entry()]
        updates: ClassVar[list[Any]] = []
        deletes: ClassVar[list[Any]] = []
        locked: ClassVar[list[Any]] = []
        is_empty = False

    _, text = _plan("interfaces.vlans", Bare(), verbose=False)
    assert "+ plain-entry" in text
    assert "SeNtInEl" not in text


def test_a_describe_changes_that_raises_leaks_nothing(caplog: pytest.LogCaptureFixture) -> None:
    class Boom:
        adds: ClassVar[list[Any]] = [MagicMock(name="x")]
        updates: ClassVar[list[Any]] = []
        deletes: ClassVar[list[Any]] = []
        locked: ClassVar[list[Any]] = []
        is_empty = False

        def describe_changes(self, type_name: str) -> list[Any]:
            raise RuntimeError(f"failed with {SENT}")

    with caplog.at_level(logging.DEBUG):
        result, text = _plan("interfaces.vlans", Boom(), verbose=False)
    assert result["success"] is True
    assert "SeNtInEl" not in text + caplog.text
    assert "RuntimeError" in caplog.text


def test_openvpn_carp_dependency_values_are_shown() -> None:
    change = safe_change(
        "openvpn.instances", Delta("carp_depend_on", "opt1 vhid 20", "opt1 vhid 30")
    )
    assert not change.hidden
    assert (change.old, change.new) == ("opt1 vhid 20", "opt1 vhid 30")
