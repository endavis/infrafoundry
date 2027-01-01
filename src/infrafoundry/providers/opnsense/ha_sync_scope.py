"""Which resource types an OPNsense HA primary's config sync owns on its backup (#2152).

With ``ha_backup`` set, the primary pushes the items in its ``hasync.settings``
``sync_items`` to the backup. The types those items cover belong to the primary: the
sync overwrites the backup's copy, so the backup must not manage, validate or delete
them. :func:`ha_sync_scope` computes that scope offline from the primary's YAML, so the
direct runner and the validator cannot disagree.

``SYNC_ITEM_TYPES`` maps each sync item the box offers to the resource types it covers
(an empty tuple: an item InfraFoundry has no type for). ``NEVER_SYNCED_TYPES`` lists the
types no item covers. A test requires every dispatch type to be in exactly one of them.
"""

from __future__ import annotations

from typing import Any, TypedDict

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_instances import instance_provider_id
from infrafoundry.providers.opnsense.firewalls import BASE_PROVIDER, ha_primary_name

HASYNC_TYPE = "hasync.settings"

_KEA = (
    "kea.dhcp4.ha_peers",
    "kea.dhcp4.ha",
    "kea.dhcp4.subnets",
    "kea.dhcp4.reservations",
    "kea.dhcp6.ha_peers",
    "kea.dhcp6.ha",
    "kea.dhcp6.subnets",
    "kea.dhcp6.reservations",
)
_MONIT = ("monit.settings", "monit.alerts", "monit.tests", "monit.services")
_UNBOUND = (
    "unbound.host_overrides",
    "unbound.host_aliases",
    "unbound.forwards",
    "unbound.advanced",
    "unbound.settings",
)

#: Sync item -> the resource types it covers.
SYNC_ITEM_TYPES: dict[str, tuple[str, ...]] = {
    "users": ("system.users", "system.groups"),
    "certs": ("trust.cas", "trust.certs"),
    "virtualip": ("interfaces.virtual_ips",),
    "staticroutes": ("routing.gateways", "routing.static"),
    "syslog-ng": ("syslog.settings",),
    "cron": ("cron.jobs",),
    "sysctl": ("system.tuning",),
    "hostwatch": ("hostdiscovery",),
    "kea": _KEA,
    "monit": _MONIT,
    "openvpn": ("openvpn.static_keys", "openvpn.instances"),
    "rules": ("firewall.rules",),
    "categories": ("firewall.categories",),
    "aliases": ("firewall.aliases",),
    "nat": ("firewall.nat", "firewall.source_nat"),
    "radvd": ("radvd",),
    "dnsresolver": _UNBOUND,
    # Items the box offers that no InfraFoundry type covers. ``syslog`` is NetFlow upstream.
    "authservers": (),
    "webgui": (),
    "dhcrelay": (),
    "dnsforwarder": (),
    "shaper": (),
    "captiveportal": (),
    "ipsec": (),
    "syslog": (),
    "ntpd": (),
    "opendns": (),
    "ssh": (),
    "ifgroups": (),
    "schedules": (),
    "lvtemplate": (),
    "suricata": (),
    "wireguard": (),
}

#: Types no sync item covers: each firewall owns its own.
NEVER_SYNCED_TYPES: frozenset[str] = frozenset(
    {
        "system.firmware",
        "system.watchdog",
        "interfaces.settings",
        "interfaces.vlans",
        "interfaces.assignments",
        HASYNC_TYPE,
        "acmeclient.settings",
        "acmeclient.accounts",
        "acmeclient.validations",
        "acmeclient.actions",
        "acmeclient.certs",
        "tailscale.settings",
        "tailscale.auth",
        "tailscale.subnets",
    }
)

#: Every type some sync item covers.
SYNCABLE_TYPES: frozenset[str] = frozenset(t for types in SYNC_ITEM_TYPES.values() for t in types)


class HaSyncScope(TypedDict):
    """The types an HA primary's sync owns on its backup."""

    primary: str
    synced: dict[str, str]  # resource type -> sync item that covers it
    unknown: list[str]  # syncable types whose ownership cannot be told offline


def syncs_item(config: dict[str, Any], item: str) -> bool:
    """Return True when this ``hasync.settings`` config pushes ``item`` to a real target.

    An undeclared ``synchronize_to_ip`` does not count, unlike in :func:`ha_sync_scope`.

    Args:
        config: Config of a ``hasync.settings`` resource.
        item: Sync item, for example ``kea``.
    """
    target = config.get("synchronize_to_ip")
    items = config.get("sync_items")
    return (
        config.get("reset") is not True
        and isinstance(target, str)
        and bool(target.strip())
        and isinstance(items, list)
        and item in items
    )


def _scope_from_settings(config: dict[str, Any] | None) -> tuple[dict[str, str], list[str]]:
    """Return ``(synced, unknown)`` for the primary's ``hasync.settings`` config."""
    all_unknown = sorted(SYNCABLE_TYPES)
    if config is None:
        return {}, all_unknown
    target = config.get("synchronize_to_ip")
    items = config.get("sync_items")
    if (
        config.get("reset") is True
        or (isinstance(target, str) and not target.strip())
        or (isinstance(items, list) and not items)
    ):
        return {}, []
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
        return {}, all_unknown
    synced: dict[str, str] = {}
    unknown_item = False
    for item in items:
        types = SYNC_ITEM_TYPES.get(item)
        if types is None:
            unknown_item = True
            continue
        for type_name in types:
            synced.setdefault(type_name, item)
    unknown = sorted(SYNCABLE_TYPES - synced.keys()) if unknown_item else []
    return synced, unknown


def ha_primary_provider_ids(env_config: Any, primary: str) -> set[str]:
    """Return the provider ids the resources of the firewall ``primary`` may carry.

    Args:
        env_config: Environment configuration declaring the firewalls.
        primary: Firewall name.
    """
    settings = getattr(env_config, "provider_settings", None)
    primary_id = instance_provider_id(BASE_PROVIDER, primary, dict(settings) if settings else None)
    return {primary_id, f"{BASE_PROVIDER}@{primary}"}


def ha_sync_scope(
    env_config: Any, resources: list[ResourceConfig], provider_name: str
) -> HaSyncScope | None:
    """Return the types the primary's config sync owns on this firewall.

    Args:
        env_config: Environment configuration declaring the firewalls.
        resources: Resources of the whole environment (the primary's ``hasync.settings``
            is read from them).
        provider_name: Provider id of the firewall asked about.

    Returns:
        ``None`` when no firewall names this one as its ``ha_backup``. Otherwise the
        primary's name, the synced types with their sync item, and the syncable types
        whose ownership is unknown (no readable ``sync_items`` on the primary).
    """
    primary = ha_primary_name(env_config, provider_name)
    if primary is None:
        return None
    ids = ha_primary_provider_ids(env_config, primary)
    config: dict[str, Any] | None = None
    for resource in resources:
        if resource.type == HASYNC_TYPE and resource.provider in ids:
            config = resource.config if isinstance(resource.config, dict) else None
            break
    synced, unknown = _scope_from_settings(config)
    return HaSyncScope(primary=primary, synced=synced, unknown=unknown)
