"""What an OPNsense plan changes, and which of it is safe to print (#2080).

Every direct-API ``Diff`` can say which resources it adds, updates and deletes and, for an
update, which fields change. The runner prints that under the count line. This module holds the
shared parts:

* :class:`Delta` is one changed field with its old and new value. The values are kept out of
  ``repr`` so a logged delta cannot leak them.
* :func:`payload_deltas` and :func:`mapping_deltas` build deltas from the two comparison shapes
  the services use (a write payload against a live row, and a flat field map).
* :func:`safe_change` turns a delta into a printable :class:`FieldChange`. A value shows only
  when its field is on the literal :data:`SAFE_FIELDS` allow-list for the resource type, the
  field name does not look secret, and the value passes the text guard. Anything else prints as
  ``field: (changed)``. The allow-list is written out per type, never derived from a service's
  field map, so a new field is hidden until someone reviews it and adds it here.
* :class:`DescribesChanges` is the mixin the ``Diff`` classes use to build the
  :class:`~infrafoundry.core.plan_details.ResourceChange` list.

Field names are the names the service compares: OPNsense wire names for most list types and
YAML names for the Kea and singleton types.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any, ClassVar

from infrafoundry.core.plan_details import (
    SECRET_NAME,
    FieldChange,
    ResourceChange,
    clean_text,
    looks_secret_text,
    safe_name,
)

MAX_INLINE_ITEMS = 5

_NO_VALUE: Any = object()


@dataclass(frozen=True)
class Delta:
    """One field whose live value differs from the desired one.

    The values stay out of ``repr`` so logging a delta cannot leak them. A secret field is
    built without values (``Delta(name)``).

    Attributes:
        field: Field name.
        old: Live value, or ``None`` for a secret field.
        new: Desired value, or ``None`` for a secret field.
    """

    field: str
    old: Any = dataclass_field(default=None, repr=False)
    new: Any = dataclass_field(default=None, repr=False)


def make_delta(name: str, old: Any, new: Any) -> Delta:
    """Build a delta, dropping the values of a field whose name looks secret."""
    if SECRET_NAME.search(name):
        return Delta(name)
    return Delta(name, old, new)


def compare(deltas: list[Delta], name: str, old: Any, new: Any) -> None:
    """Append a delta for ``name`` when ``old != new``.

    Args:
        deltas: List to append to.
        name: Field name.
        old: Live value, normalized as the comparison needs.
        new: Desired value, normalized the same way.
    """
    if old != new:
        deltas.append(make_delta(name, old, new))


def payload_deltas(
    payload: Mapping[str, Any],
    live_value: Callable[[str], str],
    *,
    skip: Iterable[str] = (),
) -> list[Delta]:
    """Compare a write payload with the live row, field by field.

    The comparison is the one the services always made: ``str(desired) != live``, where
    ``live_value`` returns the live value already normalized to a string.

    Args:
        payload: The inner payload ``to_payload()`` builds, wire key to desired value.
        live_value: Returns the normalized live value of a wire key.
        skip: Wire keys that are not compared.

    Returns:
        One delta per differing field.
    """
    skipped = frozenset(skip)
    deltas: list[Delta] = []
    for key, want_value in payload.items():
        if key in skipped:
            continue
        have_value = live_value(key)
        if str(want_value) != have_value:
            deltas.append(make_delta(key, have_value, str(want_value)))
    return deltas


def field_differences(current: Mapping[str, Any], desired: Mapping[str, Any]) -> list[Delta]:
    """Compare two normalized field maps key by key, in key order.

    Both maps are complete (the Kea comparisons), so a key present on one side only differs
    from an empty value on the other.

    Args:
        current: Fields extracted from the live object.
        desired: Fields built from the desired object.

    Returns:
        One delta per differing key.
    """
    deltas: list[Delta] = []
    for key in sorted(set(current) | set(desired)):
        have_value = current.get(key)
        want_value = desired.get(key)
        if have_value != want_value:
            deltas.append(make_delta(key, have_value, want_value))
    return deltas


def mapping_deltas(
    live: Mapping[str, Any],
    desired: Mapping[str, Any],
    *,
    set_fields: Iterable[str] = (),
) -> list[Delta]:
    """Compare declared keys of a flat field map with the live map.

    Only keys in ``desired`` are compared (an omitted key is left alone). A key in
    ``set_fields`` is compared as a set.

    Args:
        live: Live field map.
        desired: Desired field map.
        set_fields: Keys whose value is a list compared without order.

    Returns:
        One delta per differing key.
    """
    sets = frozenset(set_fields)
    deltas: list[Delta] = []
    for key, want_value in desired.items():
        have_value = live.get(key)
        if key in sets:
            have_set = frozenset(have_value) if have_value is not None else frozenset()
            if frozenset(want_value) == have_set:
                continue
        elif have_value == want_value:
            continue
        deltas.append(make_delta(key, have_value, want_value))
    return deltas


def _scalar(value: Any) -> str | None:
    """Text of a scalar value; ``None`` when the value is not a plain scalar."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str | int | float):
        return str(value)
    return None


def _items(value: Any) -> list[str] | None:
    """Items of a list-like value as text; ``None`` when one is not a plain scalar."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    if not isinstance(value, list | tuple | set | frozenset):
        return None
    ordered = sorted(value, key=str) if isinstance(value, set | frozenset) else list(value)
    out: list[str] = []
    for item in ordered:
        text = _scalar(item)
        if text is None:
            return None
        out.append(text)
    return out


def _list_change(name: str, old: list[str], new: list[str]) -> FieldChange:
    """Describe a list field change: inline when short, as additions and removals when long."""
    if sorted(old) == sorted(new):
        return FieldChange(name=name, text="order changed")
    if len(old) <= MAX_INLINE_ITEMS and len(new) <= MAX_INLINE_ITEMS:
        return FieldChange(
            name=name,
            old=", ".join(clean_text(i) for i in old),
            new=", ".join(clean_text(i) for i in new),
        )
    added = [i for i in new if i not in old]
    removed = [i for i in old if i not in new]
    parts: list[str] = []
    for sign, group in (("+", added), ("-", removed)):
        shown = group[:MAX_INLINE_ITEMS]
        parts.extend(f"{sign}{clean_text(i)}" for i in shown)
        if len(group) > len(shown):
            parts.append(f"and {len(group) - len(shown)} more {sign}")
    return FieldChange(name=name, text=", ".join(parts))


def safe_change(type_name: str, delta: Delta) -> FieldChange:
    """Turn a delta into a field change that is safe to print.

    The value shows only when ``delta.field`` is in ``SAFE_FIELDS[type_name]``, the name does
    not look secret and every value passes :func:`looks_secret_text`; otherwise only the fact
    that the field changes shows.

    Args:
        type_name: Resource type of the entry.
        delta: The changed field.

    Returns:
        The field change to print.
    """
    name = clean_text(delta.field)
    hidden = FieldChange(name=name, hidden=True)
    if delta.field not in SAFE_FIELDS.get(type_name, frozenset()):
        return hidden
    if SECRET_NAME.search(delta.field):
        return hidden
    old: Any = delta.old
    new: Any = delta.new
    if isinstance(old, list | tuple | set | frozenset) or isinstance(
        new, list | tuple | set | frozenset
    ):
        old_items, new_items = _items(old), _items(new)
        if old_items is None or new_items is None:
            return hidden
        if any(looks_secret_text(i) for i in old_items + new_items):
            return hidden
        return _list_change(name, old_items, new_items)
    old_text, new_text = _scalar(old), _scalar(new)
    if old_text is None or new_text is None:
        return hidden
    if looks_secret_text(old_text) or looks_secret_text(new_text):
        return hidden
    return FieldChange(name=name, old=clean_text(old_text), new=clean_text(new_text))


def safe_changes(type_name: str, deltas: Iterable[Delta]) -> tuple[FieldChange, ...]:
    """:func:`safe_change` for each delta."""
    return tuple(safe_change(type_name, d) for d in deltas)


class DescribesChanges:
    """Mixin for a list-shape ``Diff`` that can say what it changes.

    A ``Diff`` has ``adds``, ``updates`` (``(live, desired)`` pairs) and ``deletes``. The
    defaults name each entry by its ``name`` (desired) or ``managed_name``/``name`` (live) and
    list no fields; a subclass overrides :meth:`_update_deltas` to list them, and the name
    hooks when its entries carry the name elsewhere.

    Attributes:
        SECRET_IDENTITY: True for a type whose name is secret material (the entry prints as
            ``<type> #<n>`` instead).
    """

    SECRET_IDENTITY: ClassVar[bool] = False

    def _want_name(self, want: Any) -> Any:
        """The name of a desired entry."""
        return getattr(want, "name", None)

    def _have_name(self, have: Any) -> Any:
        """The name of a live entry."""
        return getattr(have, "managed_name", None) or getattr(have, "name", None)

    def _update_deltas(self, have: Any, want: Any) -> list[Delta]:
        """The changed fields of an update; none when the type cannot say."""
        del have, want
        return []

    def _label(self, type_name: str, index: int, raw: Any) -> str:
        """The printable name of entry ``index`` (1-based)."""
        neutral = f"{type_name} #{index}"
        if self.SECRET_IDENTITY:
            return neutral
        return safe_name(raw, neutral)

    def describe_changes(self, type_name: str) -> list[ResourceChange]:
        """List what the diff adds, updates and deletes.

        Args:
            type_name: Resource type, for the allow-list and neutral labels.

        Returns:
            One entry per add, update and delete; an update carries its changed fields.
        """
        adds: list[Any] = getattr(self, "adds", [])
        updates: list[Any] = getattr(self, "updates", [])
        deletes: list[Any] = getattr(self, "deletes", [])
        changes: list[ResourceChange] = []
        for index, want in enumerate(adds, start=1):
            changes.append(
                ResourceChange("add", self._label(type_name, index, self._want_name(want)))
            )
        for index, pair in enumerate(updates, start=1):
            have, want = pair
            changes.append(
                ResourceChange(
                    "update",
                    self._label(type_name, index, self._want_name(want)),
                    safe_changes(type_name, self._update_deltas(have, want)),
                )
            )
        for index, have in enumerate(deletes, start=1):
            changes.append(
                ResourceChange("delete", self._label(type_name, index, self._have_name(have)))
            )
        return changes


class KeaDescribes:
    """Mixin for the Kea ``_Diff`` containers, whose entries are ``(uuid, data)`` tuples.

    ``adds`` hold the wire dict, ``updates`` ``(uuid, wire dict)`` (both carry the operator
    name under ``__name__``) and ``deletes`` ``(uuid, identity)``. ``update_deltas`` maps an
    update's uuid to its changed fields.
    """

    adds: list[dict[str, Any]]
    updates: list[tuple[str, dict[str, Any]]]
    deletes: list[tuple[str, str]]
    update_deltas: dict[str, list[Delta]]

    def describe_changes(self, type_name: str) -> list[ResourceChange]:
        """List what the diff adds, updates and deletes.

        Args:
            type_name: Resource type, for the allow-list and neutral labels.

        Returns:
            One entry per add, update and delete; an update carries its changed fields.
        """
        changes: list[ResourceChange] = []
        for index, data in enumerate(self.adds, start=1):
            neutral = f"{type_name} #{index}"
            changes.append(ResourceChange("add", safe_name(data.get("__name__"), neutral)))
        for index, (uuid, data) in enumerate(self.updates, start=1):
            neutral = f"{type_name} #{index}"
            changes.append(
                ResourceChange(
                    "update",
                    safe_name(data.get("__name__"), neutral),
                    safe_changes(type_name, self.update_deltas.get(uuid, ())),
                )
            )
        for index, (_uuid, ident) in enumerate(self.deletes, start=1):
            changes.append(ResourceChange("delete", safe_name(ident, f"{type_name} #{index}")))
        return changes


def singleton_changes(
    type_name: str, name: str, deltas: Iterable[Delta] | None, *, adds: Iterable[str] = ()
) -> list[ResourceChange]:
    """The changes of a singleton: one update carrying its fields, plus named adds.

    Args:
        type_name: Resource type.
        name: Name printed for the singleton update.
        deltas: Changed fields; ``None`` means the singleton cannot say which.
        adds: Names of entries the singleton adds (firmware plugins).

    Returns:
        The changes; empty when nothing changes.
    """
    changes = [ResourceChange("add", safe_name(a, f"{type_name} add")) for a in adds]
    if deltas is not None:
        changes.append(ResourceChange("update", name, safe_changes(type_name, deltas)))
    return changes


# Fields whose values may be printed, per dispatch type. Written out literally on purpose:
# a field that is not listed prints as ``(changed)``. Never add a field that can carry a
# secret, a key, a certificate, a token or a password. A new component needs an entry here
# (``tests/unit/providers/opnsense/test_plan_details_secrets.py`` fails without it).
SAFE_FIELDS: dict[str, frozenset[str]] = {
    "system.firmware": frozenset({"version", "flavour", "type", "reboot"}),
    "system.tuning": frozenset({"descr"}),
    # Words only for the files and the service, never file content (#2123).
    "system.watchdog": frozenset(
        {"enabled", "timeout", "interval", "check_script", "rc_config", "service"}
    ),
    "system.users": frozenset(
        {"priv", "scope", "disabled", "expires", "shell", "language", "email"}
    ),
    "system.groups": frozenset({"description", "scope", "priv", "member"}),
    "interfaces.settings": frozenset(
        {
            "disable_checksum_offloading",
            "disable_segmentation_offloading",
            "disable_large_receive_offloading",
            "vlan_hardware_filtering",
            "disable_ipv6",
            "dhcp6_no_release",
            "dhcp6_debug",
            "dhcp6_ra_timeout",
        }
    ),
    "syslog.settings": frozenset({"enabled", "log_local", "max_preserve", "max_file_size"}),
    "interfaces.vlans": frozenset({"description", "priority", "device_name"}),
    "interfaces.assignments": frozenset(
        {
            "device",
            "description",
            "enabled",
            "spoof_mac",
            "ipv4_type",
            "ipv4_address",
            "ipv4_subnet",
            "ipv6_type",
            "ipv6_address",
            "ipv6_subnet",
            "ipv6_track",
        }
    ),
    "firewall.aliases": frozenset(
        {
            "type",
            "description",
            "content",
            "enabled",
            "proto",
            "updatefreq",
            "categories",
            "counters",
            "interface",
        }
    ),
    "firewall.source_nat": frozenset({"snat_mode"}),
    "firewall.nat": frozenset(
        {
            "enabled",
            "nonat",
            "sequence",
            "interface",
            "ipprotocol",
            "protocol",
            "source_net",
            "source_not",
            "source_port",
            "destination_net",
            "destination_not",
            "destination_port",
            "target",
            "target_port",
            "staticnatport",
            "log",
            "type",
            "external",
            "natreflection",
            "disabled",
            "pass",
            "nordr",
            "poolopts",
            "tag",
            "tagged",
            "nosync",
        }
    ),
    "routing.gateways": frozenset(
        {
            "name",
            "disabled",
            "interface",
            "ipprotocol",
            "gateway",
            "defaultgw",
            "fargw",
            "monitor_disable",
            "monitor_noroute",
            "monitor",
            "force_down",
            "priority",
            "weight",
            "descr",
        }
    ),
    "routing.static": frozenset({"network", "gateway", "enabled", "descr"}),
    "firewall.rules": frozenset(
        {
            "enabled",
            "sequence",
            "action",
            "quick",
            "interface",
            "interfacenot",
            "direction",
            "ipprotocol",
            "protocol",
            "source_net",
            "source_not",
            "source_port",
            "destination_net",
            "destination_not",
            "destination_port",
            "log",
            "statetype",
            "state-policy",
            "statetimeout",
            "adaptivestart",
            "adaptiveend",
            "gateway",
            "divert-to",
            "replyto",
            "disablereplyto",
            "tag",
            "tagged",
            "icmptype",
            "icmp6type",
            "tcpflags1",
            "tcpflags2",
            "tcpflags_any",
            "max",
            "max-src-conn",
            "max-src-conn-rate",
            "max-src-conn-rates",
            "max-src-nodes",
            "max-src-states",
            "overload",
            "prio",
            "set-prio",
            "set-prio-low",
            "tos",
            "udp-first",
            "udp-multiple",
            "udp-single",
            "nopfsync",
            "nosync",
            "allowopts",
            "categories",
        }
    ),
    "firewall.categories": frozenset({"auto", "color"}),
    "interfaces.virtual_ips": frozenset(
        {
            "interface",
            "mode",
            "network",
            "descr",
            "vhid",
            "advbase",
            "advskew",
            "peer",
            "peer6",
            "nosync",
            "gateway",
            "noexpand",
            "nobind",
        }
    ),
    "hasync.settings": frozenset(
        {
            "disable_preempt",
            "disconnect_ppps",
            "pfsync_interface",
            "pfsync_peer_ip",
            "pfsync_version",
            "pfsync_defer",
            "synchronize_to_ip",
            "verify_peer",
            "sync_items",
        }
    ),
    "unbound.host_overrides": frozenset(
        {"hostname", "domain", "rr", "server", "description", "enabled", "mxprio", "mx"}
    ),
    "unbound.host_aliases": frozenset({"host", "hostname", "domain", "enabled", "description"}),
    "unbound.forwards": frozenset(
        {
            "type",
            "domain",
            "server",
            "port",
            "verify",
            "forward_tcp_upstream",
            "forward_first",
            "enabled",
            "description",
        }
    ),
    "unbound.advanced": frozenset({"private_domains", "insecure_domains", "private_addresses"}),
    "unbound.settings": frozenset(
        {
            f"{section}.{wire}"
            for section, wires in (
                (
                    "general",
                    (
                        "enabled",
                        "stats",
                        "dnssec",
                        "dns64",
                        "noarecords",
                        "regdhcp",
                        "regdhcpstatic",
                        "noreglladdr6",
                        "noregrecords",
                        "txtsupport",
                        "cacheflush",
                        "safesearch",
                        "enable_wpad",
                        "port",
                        "local_zone_type",
                        "active_interface",
                        "safesearch_providers",
                        "outgoing_interface",
                        "dns64prefix",
                        "regdhcpdomain",
                    ),
                ),
                (
                    "advanced",
                    (
                        "hideidentity",
                        "hideversion",
                        "prefetch",
                        "prefetchkey",
                        "dnssecstripped",
                        "belownxdomain",
                        "aggressivensec",
                        "serveexpired",
                        "serveexpiredttlreset",
                        "qnameminstrict",
                        "extendedstatistics",
                        "logqueries",
                        "logreplies",
                        "logtagqueryreply",
                        "logservfail",
                        "loglocalactions",
                        "infrakeepprobing",
                        "logverbosity",
                        "valloglevel",
                        "serveexpiredreplyttl",
                        "serveexpiredttl",
                        "serveexpiredclienttimeout",
                        "msgcachesize",
                        "rrsetcachesize",
                        "outgoingnumtcp",
                        "incomingnumtcp",
                        "numqueriesperthread",
                        "outgoingrange",
                        "jostletimeout",
                        "discardtimeout",
                        "cachemaxttl",
                        "cachemaxnegativettl",
                        "cacheminttl",
                        "infrahostttl",
                        "infracachenumhosts",
                        "unwantedreplythreshold",
                    ),
                ),
            )
            for wire in wires
        }
    ),
    "kea.dhcp4.ha_peers": frozenset({"role"}),
    "kea.dhcp4.ha": frozenset({"enabled", "this_server_name", "max_unacked_clients"}),
    "kea.dhcp6.ha_peers": frozenset({"role"}),
    "kea.dhcp6.ha": frozenset({"enabled", "this_server_name", "max_unacked_clients"}),
    "kea.dhcp4.subnets": frozenset(
        {
            "subnet",
            "pools",
            "valid_lifetime",
            "description",
            "interface",
            "match_client_id",
            "option_data_autocollect",
            "option_data.domain_name_servers",
            "option_data.routers",
            "option_data.ntp_servers",
            "option_data.domain_search",
            "option_data.domain_name",
        }
    ),
    "kea.dhcp4.reservations": frozenset(
        {"subnet", "ip_address", "hw_address", "hostname", "description"}
    ),
    "kea.dhcp6.subnets": frozenset(
        {
            "subnet",
            "pools",
            "valid_lifetime",
            "description",
            "interface",
            "option_data.dns_servers",
            "option_data.domain_search",
        }
    ),
    "kea.dhcp6.reservations": frozenset(
        {"subnet", "ip_address", "duid", "hostname", "description"}
    ),
    "radvd": frozenset(
        {
            "enabled",
            "interface",
            "base6_interface",
            "mode",
            "priority",
            "min_interval",
            "max_interval",
            "routes",
            "dns_servers",
            "domain_search",
            "deprecate_prefix",
            "remove_adv_on_exit",
            "remove_route",
            "dns",
            "adv_dnssl_lifetime",
            "adv_default_lifetime",
            "adv_link_mtu",
            "adv_preferred_lifetime",
            "adv_ra_src_address",
            "adv_rdnss_lifetime",
            "adv_route_lifetime",
            "adv_valid_lifetime",
            "nat64_prefix",
        }
    ),
    "cron.jobs": frozenset({"enabled", "minutes", "hours", "days", "months", "weekdays", "who"}),
    "trust.cas": frozenset(),
    "trust.certs": frozenset(),
    "openvpn.static_keys": frozenset({"mode"}),
    "openvpn.instances": frozenset(
        {
            "enabled",
            "dev_type",
            "proto",
            "vpnid",
            "port",
            "topology",
            "auth",
            "data-ciphers",
            "data-ciphers-fallback",
            "remote_cert_tls",
            "verify-x509-name",
            "redirect_gateway",
            "keepalive_interval",
            "keepalive_timeout",
            "reneg-sec",
            "tun_mtu",
            "fragment",
            "mssfix",
            "verb",
            "carp_depend_on",
        }
    ),
    "hostdiscovery": frozenset(
        {
            "enabled",
            "promisc",
            "verbose",
            "skip_nets",
            "interface",
            "expire4_interval",
            "expire6_interval",
        }
    ),
    "acmeclient.settings": frozenset(
        {
            "enabled",
            "auto_renewal",
            "environment",
            "challenge_port",
            "tls_challenge_port",
            "restart_timeout",
            "haproxy_integration",
            "log_level",
            "show_intro",
        }
    ),
    "acmeclient.accounts": frozenset({"enabled", "description", "ca"}),
    "acmeclient.validations": frozenset(
        {
            "enabled",
            "description",
            "method",
            "http_service",
            "http_opn_autodiscovery",
            "http_opn_interface",
            "http_opn_ipaddresses",
            "http_haproxyInject",
            "http_haproxyFrontends",
            "tlsalpn_service",
            "tlsalpn_acme_autodiscovery",
            "tlsalpn_acme_interface",
            "tlsalpn_acme_ipaddresses",
            "dns_service",
            "dns_sleep",
        }
    ),
    "acmeclient.actions": frozenset({"enabled", "description", "type"}),
    "acmeclient.certs": frozenset(
        {
            "enabled",
            "description",
            "altNames",
            "keyLength",
            "ocsp",
            "autoRenewal",
            "renewInterval",
            "aliasmode",
        }
    ),
    "tailscale.settings": frozenset(
        {
            "enabled",
            "login_timeout",
            "listen_port",
            "accept_dns",
            "advertise_exit_node",
            "use_exit_node",
            "accept_subnet_routes",
            "enable_ssh",
            "enable_snat",
        }
    ),
    "tailscale.auth": frozenset({"login_server"}),
    "tailscale.subnets": frozenset({"description"}),
    "monit.settings": frozenset(
        {
            "enabled",
            "interval",
            "start_delay",
            "port",
            "ssl",
            "ssl_version",
            "ssl_verify",
            "logfile",
            "statefile",
            "eventqueue_path",
            "eventqueue_slots",
            "httpd_enabled",
            "httpd_port",
            "mmonit_timeout",
        }
    ),
    "monit.alerts": frozenset({"enabled", "noton", "events", "reminder", "description"}),
    "monit.tests": frozenset({"type", "action"}),
    "monit.services": frozenset(
        {
            "enabled",
            "description",
            "type",
            "pidfile",
            "timeout",
            "starttimeout",
            "interface",
            "polltime",
        }
    ),
}
