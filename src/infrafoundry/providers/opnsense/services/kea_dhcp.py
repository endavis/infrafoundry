"""Kea DHCP service for OPNsense operations.

Module-private helpers prefixed with an underscore (``_normalize_field_value``,
``_select_option_dict_value``, ``_extract_*``, ``_build_desired_*``,
``_drop_non_round_trip_subnet_fields``, ``_log_field_diff``,
``_ASYMMETRIC_SUBNET_FIELDS``) implement the DHCPv6 change-detection
contract shared between :class:`KeaDHCPv6SubnetManager` and
:class:`KeaDHCPv6ReservationManager`. They were relocated from
``providers/opnsense/__init__.py`` in #758 (byte-identical move; see the
ADR-0014 per-component decision for ``kea_dhcp6``) so both managers can
reuse them without provider coupling.

DHCPv4 parallels (``_extract_subnet4_fields``, ``_build_desired_subnet4_fields``,
``_extract_reservation4_fields``, ``_build_desired_reservation4_fields``,
``_drop_non_round_trip_subnet4_fields``) follow the same pattern but
target the DHCPv4 wire schema (#777, #778). On OPNsense 26.1 the DHCPv4
DHCP options live in a nested ``option_data`` dict, as in DHCPv6 (#1165);
the helpers below normalize the live shape so change-detection matches what
``KeaClient.add_dhcp4_subnet`` / ``update_dhcp4_subnet`` accept.
"""

import logging
from collections.abc import Collection, Mapping
from typing import Any, Final

from .. import endpoints
from ..api_client import KeaClient, OPNsenseClient
from ..plan_details import field_differences
from ._nested_emit import emit_nested_multi_yaml
from .acmeclient import next_free_handle, slug_handle
from .base import BaseService, raise_on_failed_write

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# DHCPv6 change-detection helpers (relocated from providers/opnsense/__init__.py
# in #758 — byte-identical move so PR #757's regression fixes survive intact).
# ---------------------------------------------------------------------------


def _normalize_field_value(value: str) -> str:
    """Normalize a field value for comparison.

    Strips leading/trailing whitespace and sorts newline-separated lines
    (e.g., pool ranges) so ordering differences don't cause false positives.

    Args:
        value: Raw string field value

    Returns:
        Normalized string value
    """
    stripped = value.strip()
    if "\n" in stripped:
        lines = [line.strip() for line in stripped.split("\n") if line.strip()]
        return "\n".join(sorted(lines))
    return stripped


def _select_option_dict_value(raw: Any) -> str:
    """Normalize an OPNsense ``selected``-style field for comparison.

    Several OPNsense API GET responses return select-style fields as nested
    option-dicts of the form ``{"<key>": {"value": "...", "selected": 0|1}}``
    rather than as plain strings.  This helper normalizes either shape into a
    single comparable string:

    - ``dict``: returns the comma-joined sorted list of keys whose entry has
      ``selected`` truthy.  Returns an empty string when no entry is selected
      (including the live shape ``{"": {"value": "", "selected": 1}}`` that
      OPNsense uses to represent an unset value).
    - ``str`` / ``None`` / missing: normalized via :func:`_normalize_field_value`
      (whitespace-stripped, multi-line sorted) — preserves the original
      plain-string path for OPNsense versions that return strings here.

    Args:
        raw: Raw field value from an OPNsense API GET response.

    Returns:
        Normalized string suitable for equality comparison against the
        plain-string form built by ``_build_desired_*_fields``.
    """
    if isinstance(raw, dict):
        selected = [
            key for key, info in raw.items() if isinstance(info, dict) and info.get("selected", 0)
        ]
        # Filter empty-string keys (OPNsense's "no selection" sentinel) so the
        # live shape ``{"": {..., "selected": 1}}`` extracts to "" — matching
        # the desired side which omits the field entirely.
        return ",".join(sorted(name for name in selected if name))
    return _normalize_field_value(str(raw or ""))


def _extract_subnet_fields(api_response: dict[str, Any]) -> dict[str, str]:
    """Extract and normalize subnet fields from an OPNsense GET response.

    The OPNsense API returns GET responses wrapped under a resource key
    (e.g., ``{"subnet6": {"subnet": "...", "interface": {...}, ...}}``).
    Select fields like ``interface`` and the ``option_data`` sub-fields
    ``dns_servers`` / ``domain_search`` may be returned as dicts with
    ``selected`` indicators (e.g. ``{"": {"value": "", "selected": 1}}``)
    rather than plain strings.  This helper normalizes those values via
    :func:`_select_option_dict_value` so they can be compared with the
    flat strings we send in update requests.

    Args:
        api_response: Raw response from ``get_dhcp6_subnet(uuid)``

    Returns:
        Flat dictionary of normalized field values (all strings)
    """
    data = api_response.get("subnet6", {})
    result: dict[str, str] = {}

    # Simple string fields — normalize whitespace and sort multi-line values
    for field in ("subnet", "pools", "valid_lifetime", "description"):
        result[field] = _normalize_field_value(str(data.get(field, "") or ""))

    # Interface may be a dict with selected keys or a plain string
    result["interface"] = _select_option_dict_value(data.get("interface", ""))

    # option_data sub-fields — OPNsense 25.7+ returns these as nested
    # option-dicts (e.g. ``{"": {"value": "", "selected": 1}}``) rather
    # than plain strings.  ``_select_option_dict_value`` normalizes either
    # shape so change-detection isn't fooled by a Python-repr mismatch.
    option_data = data.get("option_data", {})
    if isinstance(option_data, dict):
        result["option_data.dns_servers"] = _select_option_dict_value(
            option_data.get("dns_servers", "")
        )
        result["option_data.domain_search"] = _select_option_dict_value(
            option_data.get("domain_search", "")
        )
    else:
        result["option_data.dns_servers"] = ""
        result["option_data.domain_search"] = ""

    return result


def _extract_reservation_fields(api_response: dict[str, Any]) -> dict[str, str]:
    """Extract and normalize reservation fields from an OPNsense GET response.

    The OPNsense API returns GET responses wrapped under a resource key
    (e.g., ``{"reservation": {"ip_address": "...", ...}}``).
    The ``subnet`` field may be returned as a dict with ``selected``
    indicators.  This method normalizes values for comparison.

    Args:
        api_response: Raw response from ``get_dhcp6_reservation(uuid)``

    Returns:
        Flat dictionary of normalized field values (all strings)
    """
    data = api_response.get("reservation", {})
    result: dict[str, str] = {}

    # Simple string fields
    for field in ("ip_address", "duid", "hostname", "description"):
        result[field] = str(data.get(field, "") or "")

    # Subnet may be a dict with selected UUID or a plain string
    subnet_raw = data.get("subnet", "")
    if isinstance(subnet_raw, dict):
        selected = [
            uuid
            for uuid, info in subnet_raw.items()
            if isinstance(info, dict) and info.get("selected", 0)
        ]
        result["subnet"] = selected[0] if selected else ""
    else:
        result["subnet"] = str(subnet_raw or "")

    return result


def _build_desired_subnet_fields(subnet_data: dict[str, Any]) -> dict[str, str]:
    """Build a normalized field dict from the desired subnet data we send to the API.

    Args:
        subnet_data: Subnet configuration dict prepared for the update call

    Returns:
        Flat dictionary of normalized field values matching the format
        returned by ``_extract_subnet_fields``
    """
    result: dict[str, str] = {}
    for field in ("subnet", "pools", "valid_lifetime", "description"):
        result[field] = _normalize_field_value(str(subnet_data.get(field, "") or ""))
    result["interface"] = _normalize_field_value(str(subnet_data.get("interface", "") or ""))

    option_data = subnet_data.get("option_data", {})
    if isinstance(option_data, dict):
        result["option_data.dns_servers"] = _normalize_field_value(
            str(option_data.get("dns_servers", "") or "")
        )
        result["option_data.domain_search"] = _normalize_field_value(
            str(option_data.get("domain_search", "") or "")
        )
    else:
        result["option_data.dns_servers"] = ""
        result["option_data.domain_search"] = ""

    return result


def _build_desired_reservation_fields(
    reservation_data: dict[str, Any],
) -> dict[str, str]:
    """Build a normalized field dict from the desired reservation data.

    Args:
        reservation_data: Reservation configuration dict prepared for the update call

    Returns:
        Flat dictionary of normalized field values matching the format
        returned by ``_extract_reservation_fields``
    """
    result: dict[str, str] = {}
    for field in ("subnet", "ip_address", "duid", "hostname", "description"):
        result[field] = str(reservation_data.get(field, "") or "")
    return result


# Fields the OPNsense Kea DHCPv6 subnet API may accept on write but not
# return on read. OPNsense 25.7.11_1 sent ``valid_lifetime`` on
# ``addSubnet``/``setSubnet`` but left it out of the ``getSubnet`` response, so
# comparing it produced a false-positive diff ("current=''" vs "desired='86400'")
# on every plan. Current firmware returns the key, with ``""`` when it is unset
# (#2006); an empty value then means "not set", which is real drift when the
# configuration sets one. ``_drop_non_round_trip_subnet_fields`` therefore skips
# ``valid_lifetime`` only when the live response did not contain the key.
#
# ``interface`` is also listed, applied defensively (#1253): the DHCPv4 subnet
# returns no ``interface`` from ``getSubnet`` on OPNsense 26.1, but the DHCPv6
# behaviour is unconfirmed (the bundled specs carry no Kea field schemas and
# the test box has no subnet6 objects). The rule only skips the comparison when
# the box returns nothing for it; ``interface`` is still sent on write, and a
# live value that is present is still compared.
_ASYMMETRIC_SUBNET_FIELDS: Final[tuple[str, ...]] = ("valid_lifetime", "interface")

# Asymmetric fields whose empty live value is a real value ("not set") once the
# response carries the key (#2006). Every other asymmetric field is dropped
# whenever its live value is empty.
_EMPTY_IS_VALUE_WHEN_RETURNED: Final[frozenset[str]] = frozenset({"valid_lifetime"})

# Subnet fields a YAML entry may leave out, and what leaving them out means (#2048).
#
# A write to an existing subnet changes only the fields it sends, so a field that
# was dropped from YAML keeps its live value unless the update sends ``""``.
# ``pools``, ``valid_lifetime``, ``description`` and the DHCPv6 DNS options are
# *cleared*: the entry is the whole truth about them, and a stale pool or DNS server
# keeps being handed to clients. The DHCPv4 options are unmanaged instead unless
# ``auto_collect`` is explicitly off, see ``subnet4_update_payload``; the DHCPv4
# ``match_client_id`` / ``auto_collect`` flags are always unmanaged (a flag has no
# "removed" state); the DHCPv4 ``interface`` is never sent (#2134).
_CLEARED_SUBNET_FIELDS: Final[tuple[str, ...]] = ("pools", "valid_lifetime", "description")
_CLEARED_SUBNET6_OPTIONS: Final[tuple[str, ...]] = ("dns_servers", "domain_search")

# DHCPv4 subnet flags: (name in comparisons and plan output, key in the OPNsense API).
_SUBNET4_FLAG_WIRE_KEYS: Final[tuple[tuple[str, str], ...]] = (
    ("match_client_id", "match-client-id"),
    ("option_data_autocollect", "option_data_autocollect"),
)


def subnet6_update_payload(subnet_data: dict[str, Any]) -> dict[str, Any]:
    """Return the DHCPv6 subnet payload for an update, clearing what YAML left out.

    Args:
        subnet_data: Payload built from the YAML entry (a key is present only when
            YAML set the field).

    Returns:
        A copy that sends ``""`` for ``pools``, ``valid_lifetime``, ``description``,
        ``dns_servers`` and ``domain_search`` when they are absent, so the update
        removes the live value the YAML no longer declares (#2048).
    """
    payload = dict(subnet_data)
    for field in _CLEARED_SUBNET_FIELDS:
        payload.setdefault(field, "")
    option_data = dict(payload.get("option_data") or {})
    for option in _CLEARED_SUBNET6_OPTIONS:
        option_data.setdefault(option, "")
    payload["option_data"] = option_data
    return payload


def subnet4_update_payload(subnet_data: dict[str, Any]) -> dict[str, Any]:
    """Return the DHCPv4 subnet payload for an update, clearing what YAML left out.

    ``pools``, ``valid_lifetime`` and ``description`` that YAML left out are sent as
    ``""``. The ``option_data`` entries it left out are sent as ``""`` only when the
    payload sets ``option_data_autocollect`` to ``"0"``: with auto-collect on, or not
    managed, OPNsense fills the options (or the GUI owns them), so an empty option is
    left to it and not touched (#2048, #1165). ``match-client-id`` (YAML ``match_client_id``) and
    ``option_data_autocollect`` are never sent unless YAML sets them.

    Args:
        subnet_data: Payload built from the YAML entry (a key is present only when
            YAML set the field).

    Returns:
        A copy of ``subnet_data`` with the clearing values added.
    """
    payload = dict(subnet_data)
    for field in _CLEARED_SUBNET_FIELDS:
        payload.setdefault(field, "")
    if payload.get("option_data_autocollect") == "0":
        option_data = dict(payload.get("option_data") or {})
        for option in _SUBNET4_OPTION_DATA_FIELDS:
            option_data.setdefault(option, "")
        payload["option_data"] = option_data
    return payload


def _drop_non_round_trip_subnet_fields(
    current_fields: dict[str, str],
    desired_fields: dict[str, str],
    *,
    returned_fields: Collection[str] | None = None,
) -> None:
    """Drop subnet fields that the API doesn't round-trip via GET.

    Mutates both dicts in place. A field is dropped from both sides
    only when the live response is missing or empty for it — that
    way change-detection still works when the API does return the
    value.

    ``valid_lifetime`` is the exception when ``returned_fields`` names it:
    the live response then carried the key, so an empty value means "not
    set" and is compared (#2006). Without ``returned_fields`` an empty
    value is dropped, as before.

    The desired-side payload sent by ``update_dhcp6_subnet`` still
    includes these fields, so apply continues to set them; this
    helper only governs whether a diff is *triggered* by them.

    Args:
        current_fields: Normalized live fields.
        desired_fields: Normalized desired fields.
        returned_fields: Keys present in the raw live response, when known.
    """
    returned = returned_fields or ()
    for field in _ASYMMETRIC_SUBNET_FIELDS:
        if field in _EMPTY_IS_VALUE_WHEN_RETURNED and field in returned:
            continue
        if not current_fields.get(field):
            current_fields.pop(field, None)
            desired_fields.pop(field, None)


def _log_field_diff(
    resource_name: str,
    current_fields: dict[str, str],
    desired_fields: dict[str, str],
) -> None:
    """Log field-by-field differences between current and desired state.

    Only logs when DEBUG level is enabled to avoid noise in normal operation.

    Args:
        resource_name: Human-readable name of the resource for log messages
        current_fields: Normalized fields extracted from the API response
        desired_fields: Normalized fields built from the desired configuration
    """
    if not logger.isEnabledFor(logging.DEBUG):
        return

    for delta in field_differences(current_fields, desired_fields):
        logger.debug(
            "%s field %r differs: current=%r desired=%r",
            resource_name,
            delta.field,
            "<missing>" if delta.old is None else delta.old,
            "<missing>" if delta.new is None else delta.new,
        )


# ---------------------------------------------------------------------------
# DHCPv4 change-detection helpers (#777, #778). Parallel structure to the
# DHCPv6 helpers above; differences captured inline:
#
# - DHCPv4 options are nested under ``option_data`` on 26.1 (``routers``,
#   ``domain_name_servers``, ``ntp_servers``, ``domain_search``,
#   ``domain_name``); search rows flatten them to dotted keys such as
#   ``option_data.routers``. Only ``option_data_autocollect`` is a flat
#   top-level field. An earlier reading of flat ``option_data_*`` keys was
#   wrong: OPNsense ignored them on write (#1165).
# - Subnet GET is wrapped under the ``"subnet4"`` envelope key (parallel to
#   DHCPv6's ``"subnet6"``); reservation GET is wrapped under
#   ``"reservation"`` (same as DHCPv6).
# - Reservation identity uses ``hw_address`` (MAC) instead of DHCPv6's ``duid``.
# ---------------------------------------------------------------------------


#: DHCPv4 ``option_data`` entries InfraFoundry manages (#1165).
_SUBNET4_OPTION_DATA_FIELDS: Final[tuple[str, ...]] = (
    "domain_name_servers",
    "routers",
    "ntp_servers",
    "domain_search",
    "domain_name",
)


def _sorted_csv(value: str) -> str:
    """Sort a comma-joined value the way ``_select_option_dict_value`` sorts keys."""
    if "," not in value:
        return _normalize_field_value(value)
    return ",".join(sorted(part.strip() for part in value.split(",") if part.strip()))


def _extract_subnet4_fields(api_response: dict[str, Any]) -> dict[str, str]:
    """Extract and normalize subnet fields from a DHCPv4 GET response.

    The OPNsense API returns DHCPv4 GET responses wrapped under
    ``{"subnet4": {...}}``, with the DHCP options nested under
    ``option_data`` (#1165). Select fields like ``interface`` and the
    ``option_data`` entries may be returned as option-dicts (e.g.,
    ``{"": {"value": "", "selected": 1}}`` for "no value selected"); this
    helper normalizes either shape so they can be compared with the flat
    strings we send in update requests.

    Args:
        api_response: Raw response from ``get_dhcp4_subnet(uuid)``.

    Returns:
        Flat dictionary of normalized field values (all strings).
    """
    data = api_response.get("subnet4", {})
    result: dict[str, str] = {}

    # Simple string fields — normalize whitespace and sort multi-line values
    for field in ("subnet", "pools", "valid_lifetime", "description"):
        result[field] = _normalize_field_value(str(data.get(field, "") or ""))

    # Interface may be a dict with selected keys or a plain string
    result["interface"] = _select_option_dict_value(data.get("interface", ""))

    # Boolean-like fields, returned as ``"0"`` / ``"1"`` strings on the live API;
    # preserve as-is. The model names the first one ``match-client-id`` (hyphens);
    # it is kept as ``match_client_id`` here, the YAML key and the displayed name (#2132).
    for field, wire in _SUBNET4_FLAG_WIRE_KEYS:
        result[field] = _normalize_field_value(str(data.get(wire, "") or ""))

    # Nested option_data entries — option-dicts (the list options) or plain
    # strings (domain_name). Keyed "option_data.<name>" in the result.
    option_data = data.get("option_data") or {}
    if not isinstance(option_data, dict):
        option_data = {}
    for field in _SUBNET4_OPTION_DATA_FIELDS:
        result[f"option_data.{field}"] = _select_option_dict_value(option_data.get(field, ""))

    return result


def _build_desired_subnet4_fields(subnet_data: dict[str, Any]) -> dict[str, str]:
    """Build a normalized field dict from the desired DHCPv4 subnet data.

    Args:
        subnet_data: Subnet configuration dict prepared for the update call
            (built by ``_build_subnet_payload`` in
            ``components/kea_dhcp4_subnet.py``).

    Returns:
        Flat dictionary of normalized field values matching the format
        returned by :func:`_extract_subnet4_fields`.
    """
    result: dict[str, str] = {}
    for field in ("subnet", "pools", "valid_lifetime", "description"):
        result[field] = _normalize_field_value(str(subnet_data.get(field, "") or ""))
    result["interface"] = _normalize_field_value(str(subnet_data.get("interface", "") or ""))

    for field, wire in _SUBNET4_FLAG_WIRE_KEYS:
        result[field] = _normalize_field_value(str(subnet_data.get(wire, "") or ""))

    option_data = subnet_data.get("option_data") or {}
    for field in _SUBNET4_OPTION_DATA_FIELDS:
        result[f"option_data.{field}"] = _sorted_csv(str(option_data.get(field, "") or ""))

    return result


def _extract_reservation4_fields(api_response: dict[str, Any]) -> dict[str, str]:
    """Extract and normalize reservation fields from a DHCPv4 GET response.

    The OPNsense API returns DHCPv4 reservation GET responses wrapped under
    ``{"reservation": {...}}``. The ``subnet`` field is the parent subnet's
    UUID and may be returned as a select option-dict.

    Args:
        api_response: Raw response from ``get_dhcp4_reservation(uuid)``.

    Returns:
        Flat dictionary of normalized field values (all strings).
    """
    data = api_response.get("reservation", {})
    result: dict[str, str] = {}

    # Simple string fields
    for field in ("ip_address", "hw_address", "hostname", "description"):
        result[field] = str(data.get(field, "") or "")

    # Subnet may be a dict with selected UUID or a plain string
    subnet_raw = data.get("subnet", "")
    if isinstance(subnet_raw, dict):
        selected = [
            uuid
            for uuid, info in subnet_raw.items()
            if isinstance(info, dict) and info.get("selected", 0)
        ]
        result["subnet"] = selected[0] if selected else ""
    else:
        result["subnet"] = str(subnet_raw or "")

    return result


def _build_desired_reservation4_fields(reservation_data: dict[str, Any]) -> dict[str, str]:
    """Build a normalized field dict from the desired DHCPv4 reservation data.

    Args:
        reservation_data: Reservation configuration dict prepared for the
            update call.

    Returns:
        Flat dictionary of normalized field values matching the format
        returned by :func:`_extract_reservation4_fields`.
    """
    result: dict[str, str] = {}
    for field in ("subnet", "ip_address", "hw_address", "hostname", "description"):
        result[field] = str(reservation_data.get(field, "") or "")
    return result


# Fields the OPNsense Kea DHCPv4 subnet API may accept on write but not
# return on read (parallel to ``_ASYMMETRIC_SUBNET_FIELDS`` for DHCPv6).
# ``valid_lifetime`` follows the DHCPv6 rule: it is skipped only when the live
# response lacks the key; an empty value in a response that carries the key
# means "not set" and is compared (#2006).
#
# ``interface`` is in the same class on OPNsense 26.1: ``getSubnet`` returns
# ``subnet4`` with no ``interface`` key (Kea's listen interfaces are the global
# setting, managed via ``ensure_dhcpv4_enabled``). With the key absent the live
# value normalizes to ``""`` and would differ from the desired value forever, so
# it is not compared when the box does not return it (#1253). Since #2134 the
# DHCPv4 payload no longer carries ``interface`` at all (OPNsense 26.7 reads it as a
# shared-network binding), so it never differs and never causes an update; the
# entry stays for a caller that passes a desired ``interface`` to this helper.
_ASYMMETRIC_SUBNET4_FIELDS: Final[tuple[str, ...]] = ("valid_lifetime", "interface")


def _drop_non_round_trip_subnet4_fields(
    current_fields: dict[str, str],
    desired_fields: dict[str, str],
    *,
    returned_fields: Collection[str] | None = None,
) -> None:
    """Drop DHCPv4 subnet fields that the API doesn't round-trip via GET.

    Mutates both dicts in place. Mirrors
    :func:`_drop_non_round_trip_subnet_fields` for the DHCPv6 case; the
    desired-side payload sent to ``update_dhcp4_subnet`` still includes
    ``valid_lifetime``, so apply continues to set it. This helper only
    governs whether a diff is *triggered* by it. It also drops the fields
    the YAML does not manage (#2048). ``interface`` is
    included because OPNsense 26.1 returns no per-subnet interface on GET
    (#1253); the DHCPv4 payload does not send it (#2134), so it is dropped
    whenever the desired side has none. ``returned_fields``
    keeps an empty ``valid_lifetime`` in the comparison, as in the DHCPv6
    helper (#2006).

    Args:
        current_fields: Normalized live fields.
        desired_fields: Normalized desired fields.
        returned_fields: Keys present in the raw live response, when known.
    """
    returned = returned_fields or ()
    for field in _ASYMMETRIC_SUBNET4_FIELDS:
        if field in _EMPTY_IS_VALUE_WHEN_RETURNED and field in returned:
            continue
        if not current_fields.get(field):
            current_fields.pop(field, None)
            desired_fields.pop(field, None)
    # An option the YAML does not set is left to OPNsense (auto_collect, or the
    # GUI), so a live value for it is not drift (#1165). With ``auto_collect``
    # explicitly off nothing fills the options, so an omitted one is compared as
    # empty and cleared by the update (#2048, ``subnet4_update_payload``).
    if desired_fields.get("option_data_autocollect") != "0":
        for field in _SUBNET4_OPTION_DATA_FIELDS:
            key = f"option_data.{field}"
            if not desired_fields.get(key):
                current_fields.pop(key, None)
                desired_fields.pop(key, None)
    # A flag or the interface the YAML does not set is not managed (#2048).
    for field in ("match_client_id", "option_data_autocollect", "interface"):
        if not desired_fields.get(field):
            current_fields.pop(field, None)
            desired_fields.pop(field, None)


class KeaDHCPService(BaseService):
    """Service for Kea DHCP operations via OPNsense API.

    Provides low-level operations for managing Kea DHCPv4 and DHCPv6
    configurations including subnets, reservations, and service control.
    """

    def __init__(self, client: OPNsenseClient) -> None:
        """Initialize Kea DHCP service.

        Args:
            client: Configured OPNsense API client
        """
        super().__init__(client)
        self.kea_client = KeaClient(client)

    # DHCPv4 Operations
    def search_dhcpv4_reservations(self) -> list[dict[str, Any]]:
        """Search for all DHCPv4 reservations.

        Returns:
            List of reservation dictionaries with uuid, hostname, hw_address, etc.
        """
        return self.kea_client.search_dhcp4_reservations()

    def get_dhcpv4_reservation(self, uuid: str) -> dict[str, Any]:
        """Get a single DHCPv4 reservation by UUID.

        Args:
            uuid: Reservation UUID

        Returns:
            Reservation configuration dictionary (raw envelope ``{"reservation": {...}}``)
        """
        return self.kea_client.get_dhcp4_reservation(uuid)

    def add_dhcpv4_reservation(self, reservation_data: dict[str, Any]) -> dict[str, Any]:
        """Add a new DHCPv4 reservation.

        Args:
            reservation_data: Reservation configuration dict (wire-format fields).

        Returns:
            API response (typically ``{"result": "saved"}``).
        """
        return self.kea_client.add_dhcp4_reservation(reservation_data)

    def update_dhcpv4_reservation(
        self, uuid: str, reservation_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Update an existing DHCPv4 reservation by UUID.

        Args:
            uuid: Reservation UUID.
            reservation_data: Reservation configuration dict (wire-format fields).

        Returns:
            API response.
        """
        response = self.kea_client.update_dhcp4_reservation(uuid, reservation_data)
        raise_on_failed_write(response, f"update kea dhcpv4 reservation {uuid}")
        return response

    def delete_dhcpv4_reservation(self, uuid: str) -> None:
        """Delete a DHCPv4 reservation by UUID.

        Args:
            uuid: Reservation UUID
        """
        response = self.kea_client.delete_dhcp4_reservation(uuid)
        raise_on_failed_write(response, f"delete kea dhcpv4 reservation {uuid}")

    def delete_all_dhcpv4_reservations(self) -> int:
        """Delete all DHCPv4 reservations.

        Returns:
            Number of reservations deleted
        """
        reservations = self.search_dhcpv4_reservations()
        count = 0
        for reservation in reservations:
            if uuid := reservation.get("uuid"):
                self.delete_dhcpv4_reservation(uuid)
                count += 1
        return count

    def search_dhcpv4_subnets(self) -> list[dict[str, Any]]:
        """Search for all DHCPv4 subnets.

        Returns:
            List of subnet dictionaries with uuid, subnet, description, etc.
        """
        return self.kea_client.search_dhcp4_subnets()

    def search_dhcpv4_leases(self) -> list[dict[str, Any]]:
        """Search the live DHCPv4 leases (#2000).

        Returns:
            Lease rows with address, hwaddr, hostname and expire.
        """
        return self.kea_client.search_dhcp4_leases()

    def get_dhcpv4_subnet(self, uuid: str) -> dict[str, Any]:
        """Get a single DHCPv4 subnet by UUID.

        Args:
            uuid: Subnet UUID

        Returns:
            Subnet configuration dictionary (raw envelope ``{"subnet4": {...}}``)
        """
        return self.kea_client.get_dhcp4_subnet(uuid)

    def add_dhcpv4_subnet(self, subnet_data: dict[str, Any]) -> dict[str, Any]:
        """Add a new DHCPv4 subnet.

        Args:
            subnet_data: Subnet configuration dict (wire-format fields).

        Returns:
            API response (typically ``{"result": "saved"}``; the UUID is
            *not* included — callers must re-search to recover it).
        """
        return self.kea_client.add_dhcp4_subnet(subnet_data)

    def update_dhcpv4_subnet(self, uuid: str, subnet_data: dict[str, Any]) -> dict[str, Any]:
        """Update an existing DHCPv4 subnet by UUID.

        Args:
            uuid: Subnet UUID.
            subnet_data: Subnet configuration dict (wire-format fields).

        Returns:
            API response.
        """
        response = self.kea_client.update_dhcp4_subnet(uuid, subnet_data)
        raise_on_failed_write(response, f"update kea dhcpv4 subnet {uuid}")
        return response

    def delete_dhcpv4_subnet(self, uuid: str) -> None:
        """Delete a DHCPv4 subnet by UUID.

        Args:
            uuid: Subnet UUID
        """
        response = self.kea_client.delete_dhcp4_subnet(uuid)
        raise_on_failed_write(response, f"delete kea dhcpv4 subnet {uuid}")

    def ensure_dhcpv4_enabled(self, interfaces: list[str]) -> None:
        """Ensure Kea DHCPv4 is enabled with the specified interfaces selected.

        Thin pass-through to :meth:`KeaClient.ensure_dhcp4_enabled` so
        component managers do not need to reach through ``service.kea_client``.

        Args:
            interfaces: Interface names that must be enabled.
        """
        self.kea_client.ensure_dhcp4_enabled(interfaces)

    def delete_all_dhcpv4_subnets(self) -> int:
        """Delete all DHCPv4 subnets.

        Returns:
            Number of subnets deleted
        """
        subnets = self.search_dhcpv4_subnets()
        count = 0
        for subnet in subnets:
            if uuid := subnet.get("uuid"):
                self.delete_dhcpv4_subnet(uuid)
                count += 1
        return count

    # DHCPv6 Operations
    def search_dhcpv6_reservations(self) -> list[dict[str, Any]]:
        """Search for all DHCPv6 reservations.

        Returns:
            List of reservation dictionaries
        """
        return self.kea_client.search_dhcp6_reservations()

    def get_dhcpv6_reservation(self, uuid: str) -> dict[str, Any]:
        """Get a single DHCPv6 reservation by UUID.

        Args:
            uuid: Reservation UUID

        Returns:
            Reservation configuration dictionary (raw envelope ``{"reservation": {...}}``)
        """
        return self.kea_client.get_dhcp6_reservation(uuid)

    def add_dhcpv6_reservation(self, reservation_data: dict[str, Any]) -> dict[str, Any]:
        """Add a new DHCPv6 reservation.

        Args:
            reservation_data: Reservation configuration dict (wire-format fields).

        Returns:
            API response (typically ``{"result": "saved"}``).
        """
        return self.kea_client.add_dhcp6_reservation(reservation_data)

    def update_dhcpv6_reservation(
        self, uuid: str, reservation_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Update an existing DHCPv6 reservation by UUID.

        Args:
            uuid: Reservation UUID.
            reservation_data: Reservation configuration dict (wire-format fields).

        Returns:
            API response.
        """
        response = self.kea_client.update_dhcp6_reservation(uuid, reservation_data)
        raise_on_failed_write(response, f"update kea dhcpv6 reservation {uuid}")
        return response

    def delete_dhcpv6_reservation(self, uuid: str) -> None:
        """Delete a DHCPv6 reservation by UUID.

        Args:
            uuid: Reservation UUID
        """
        response = self.kea_client.delete_dhcp6_reservation(uuid)
        raise_on_failed_write(response, f"delete kea dhcpv6 reservation {uuid}")

    def delete_all_dhcpv6_reservations(self) -> int:
        """Delete all DHCPv6 reservations.

        Returns:
            Number of reservations deleted
        """
        reservations = self.search_dhcpv6_reservations()
        count = 0
        for reservation in reservations:
            if uuid := reservation.get("uuid"):
                self.delete_dhcpv6_reservation(uuid)
                count += 1
        return count

    def search_dhcpv6_subnets(self) -> list[dict[str, Any]]:
        """Search for all DHCPv6 subnets.

        Returns:
            List of subnet dictionaries
        """
        return self.kea_client.search_dhcp6_subnets()

    def get_dhcpv6_subnet(self, uuid: str) -> dict[str, Any]:
        """Get a single DHCPv6 subnet by UUID.

        Args:
            uuid: Subnet UUID

        Returns:
            Subnet configuration dictionary (raw envelope ``{"subnet6": {...}}``)
        """
        return self.kea_client.get_dhcp6_subnet(uuid)

    def add_dhcpv6_subnet(self, subnet_data: dict[str, Any]) -> dict[str, Any]:
        """Add a new DHCPv6 subnet.

        Args:
            subnet_data: Subnet configuration dict (wire-format fields).

        Returns:
            API response (typically ``{"result": "saved"}``; the UUID is
            *not* included — callers must re-search to recover it).
        """
        return self.kea_client.add_dhcp6_subnet(subnet_data)

    def update_dhcpv6_subnet(self, uuid: str, subnet_data: dict[str, Any]) -> dict[str, Any]:
        """Update an existing DHCPv6 subnet by UUID.

        Args:
            uuid: Subnet UUID.
            subnet_data: Subnet configuration dict (wire-format fields).

        Returns:
            API response.
        """
        response = self.kea_client.update_dhcp6_subnet(uuid, subnet_data)
        raise_on_failed_write(response, f"update kea dhcpv6 subnet {uuid}")
        return response

    def delete_dhcpv6_subnet(self, uuid: str) -> None:
        """Delete a DHCPv6 subnet by UUID.

        Args:
            uuid: Subnet UUID
        """
        response = self.kea_client.delete_dhcp6_subnet(uuid)
        raise_on_failed_write(response, f"delete kea dhcpv6 subnet {uuid}")

    def ensure_dhcpv6_enabled(self, interfaces: list[str]) -> None:
        """Ensure Kea DHCPv6 is enabled with the specified interfaces selected.

        Thin pass-through to :meth:`KeaClient.ensure_dhcp6_enabled` so
        component managers do not need to reach through ``service.kea_client``.

        Args:
            interfaces: Interface names that must be enabled.
        """
        self.kea_client.ensure_dhcp6_enabled(interfaces)

    def delete_all_dhcpv6_subnets(self) -> int:
        """Delete all DHCPv6 subnets.

        Returns:
            Number of subnets deleted
        """
        subnets = self.search_dhcpv6_subnets()
        count = 0
        for subnet in subnets:
            if uuid := subnet.get("uuid"):
                self.delete_dhcpv6_subnet(uuid)
                count += 1
        return count

    # Service Control
    def reconfigure(self) -> None:
        """Reconfigure Kea DHCP service to apply changes."""
        response = self.client.request(
            endpoints.KEA_RECONFIGURE.method, endpoints.KEA_RECONFIGURE.path()
        )
        raise_on_failed_write(response, "reconfigure kea")

    # Export Operations
    def export_to_yaml(
        self,
        *,
        existing: Mapping[str, Mapping[str, str]] | None = None,
        reserved: Collection[str] = (),
    ) -> str:
        """Export current Kea DHCP configuration to YAML.

        Emits all four Kea resource types (DHCPv4 subnets, DHCPv4
        reservations, DHCPv6 subnets, DHCPv6 reservations) in a single
        nested document under the ``opnsense:`` namespace per ADR-0016
        (#793 Phase 4):

        .. code-block:: yaml

            opnsense:
              kea:
                dhcp4:
                  subnets: [...]
                  reservations: [...]
                dhcp6:
                  subnets: [...]
                  reservations: [...]

        Empty branches are still emitted (as ``[]``) so the operator can
        see at a glance which Kea surfaces are unconfigured.

        Names are unique across the four types and avoid ``reserved`` (#1340):
        a clash gets a ``-2``, ``-3`` ... suffix, an empty name falls back to the
        subnet CIDR, MAC address, DUID or IP address, then to ``<type>-<index>``.
        An entry whose identity is in ``existing`` keeps that name.

        Args:
            existing: Resource type (``kea.dhcp4.subnets`` ...) to
                ``{identity: name}`` of entries already in the environment.
            reserved: Names of other opnsense resources already in the
                environment.

        Returns:
            YAML string with the nested ``opnsense:`` namespace and four
            list leaves under ``kea.dhcp4`` / ``kea.dhcp6``.
        """
        dhcp4_subnets = self.search_dhcpv4_subnets()
        dhcp4_reservations = self.search_dhcpv4_reservations()
        dhcp6_subnets = self.search_dhcpv6_subnets()
        dhcp6_reservations = self.search_dhcpv6_reservations()
        names = _assign_kea_names(
            {
                KEA_DHCP4_SUBNETS: [
                    (r.get("subnet", ""), _subnet_base(r), _slug_or_empty(r.get("subnet", "")))
                    for r in dhcp4_subnets
                ],
                KEA_DHCP4_RESERVATIONS: [
                    (
                        kea_identity(KEA_DHCP4_RESERVATIONS, r),
                        _host_base(r),
                        _slug_or_empty(r.get("hw_address", "")),
                    )
                    for r in dhcp4_reservations
                ],
                KEA_DHCP6_SUBNETS: [
                    (
                        r.get("subnet", ""),
                        _subnet_base(r, "_v6"),
                        _slug_or_empty(r.get("subnet", "")),
                    )
                    for r in dhcp6_subnets
                ],
                KEA_DHCP6_RESERVATIONS: [
                    (
                        kea_identity(KEA_DHCP6_RESERVATIONS, r),
                        _host_base(r, "_v6"),
                        _slug_or_empty(r.get("duid") or r.get("ip_address", "")),
                    )
                    for r in dhcp6_reservations
                ],
            },
            existing or {},
            reserved,
        )

        # DHCPv4 subnets
        dhcp4_subnet_entries: list[dict[str, Any]] = []
        for i, subnet in enumerate(dhcp4_subnets):
            entry_config: dict[str, Any] = {
                "subnet": subnet.get("subnet", ""),
                "pools": subnet.get("pools", []),
                "description": subnet.get("description", ""),
            }
            if subnet.get("option_data_autocollect") == "1":
                entry_config["auto_collect"] = True
            # 26.1 search rows carry the options as dotted keys (#1165).
            if dns_servers := subnet.get("option_data.domain_name_servers"):
                entry_config["dns_servers"] = [s.strip() for s in dns_servers.split(",")]
            if routers := subnet.get("option_data.routers"):
                entry_config["routers"] = [r.strip() for r in routers.split(",")]
            if domain_name := subnet.get("option_data.domain_name"):
                entry_config["domain_name"] = domain_name
            if ntp_servers := subnet.get("option_data.ntp_servers"):
                entry_config["ntp_servers"] = [n.strip() for n in ntp_servers.split(",")]
            dhcp4_subnet_entries.append(
                {
                    "name": names[KEA_DHCP4_SUBNETS][i],
                    "config": entry_config,
                }
            )

        # DHCPv4 reservations
        dhcp4_reservation_entries: list[dict[str, Any]] = []
        for i, reservation in enumerate(dhcp4_reservations):
            hostname = reservation.get("hostname", "")
            res_config: dict[str, Any] = {
                "subnet": reservation.get("subnet", ""),
                "hw_address": reservation.get("hw_address", ""),
                "ip_address": reservation.get("ip_address", ""),
            }
            if hostname:
                res_config["hostname"] = hostname
            if description := reservation.get("description"):
                res_config["description"] = description
            dhcp4_reservation_entries.append(
                {
                    "name": names[KEA_DHCP4_RESERVATIONS][i],
                    "config": res_config,
                }
            )

        # DHCPv6 subnets
        dhcp6_subnet_entries: list[dict[str, Any]] = []
        for i, subnet in enumerate(dhcp6_subnets):
            entry_config = {
                "subnet": subnet.get("subnet", ""),
                "description": subnet.get("description", ""),
            }
            if subnet.get("option_data_autocollect") == "1":
                entry_config["auto_collect"] = True
            if dns_servers := subnet.get("option_data_dns_servers"):
                entry_config["dns_servers"] = [s.strip() for s in dns_servers.split(",")]
            if domain_search := subnet.get("option_data_domain_search"):
                entry_config["domain_search"] = [d.strip() for d in domain_search.split(",")]
            dhcp6_subnet_entries.append(
                {
                    "name": names[KEA_DHCP6_SUBNETS][i],
                    "config": entry_config,
                }
            )

        # DHCPv6 reservations
        dhcp6_reservation_entries: list[dict[str, Any]] = []
        for i, reservation in enumerate(dhcp6_reservations):
            hostname = reservation.get("hostname", "")
            res_config = {
                "subnet": reservation.get("subnet", ""),
                "ip_address": reservation.get("ip_address", ""),
            }
            if duid := reservation.get("duid"):
                res_config["duid"] = duid
            if hostname:
                res_config["hostname"] = hostname
            if description := reservation.get("description"):
                res_config["description"] = description
            dhcp6_reservation_entries.append(
                {
                    "name": names[KEA_DHCP6_RESERVATIONS][i],
                    "config": res_config,
                }
            )

        return emit_nested_multi_yaml(
            {
                "kea.dhcp4.subnets": dhcp4_subnet_entries,
                "kea.dhcp4.reservations": dhcp4_reservation_entries,
                "kea.dhcp6.subnets": dhcp6_subnet_entries,
                "kea.dhcp6.reservations": dhcp6_reservation_entries,
            }
        )


KEA_DHCP4_SUBNETS: Final = "kea.dhcp4.subnets"
KEA_DHCP4_RESERVATIONS: Final = "kea.dhcp4.reservations"
KEA_DHCP6_SUBNETS: Final = "kea.dhcp6.subnets"
KEA_DHCP6_RESERVATIONS: Final = "kea.dhcp6.reservations"
_KEA_TYPES: Final = (
    KEA_DHCP4_SUBNETS,
    KEA_DHCP4_RESERVATIONS,
    KEA_DHCP6_SUBNETS,
    KEA_DHCP6_RESERVATIONS,
)


def _subnet_base(row: Mapping[str, Any], suffix: str = "") -> str:
    """Return the historical subnet name, or ``""`` when the description is empty.

    Args:
        row: A live subnet search row.
        suffix: Appended to a non-empty slug (``_v6`` for DHCPv6).

    Returns:
        The wanted name before collision handling.
    """
    slug = str(row.get("description", "")).lower().replace(" ", "_")
    return f"{slug}{suffix}" if slug else ""


def _host_base(row: Mapping[str, Any], suffix: str = "") -> str:
    """Return the historical reservation name, or ``""`` when there is no hostname.

    Args:
        row: A live reservation search row.
        suffix: Appended to a non-empty slug (``_v6`` for DHCPv6).

    Returns:
        The wanted name before collision handling.
    """
    slug = str(row.get("hostname", "")).lower().replace(" ", "_").replace("-", "_")
    return f"{slug}{suffix}" if slug else ""


def kea_identity(kea_type: str, fields: Mapping[str, Any]) -> str:
    """Return the re-run identity of a Kea entry, from a live row or an env config.

    Kea reserves one MAC (or DUID) once per subnet, so a reservation is told
    apart by the (MAC or DUID, IP) pair, joined with ``|``. Either part alone is
    used when the other is empty. Subnets are identified by their CIDR.

    Args:
        kea_type: One of the four ``kea.dhcp*`` resource types.
        fields: A live search row or an environment ``config`` mapping.

    Returns:
        The identity string, ``""`` when the entry has none.
    """

    def _get(key: str) -> str:
        return str(fields.get(key) or "").strip().lower()

    if kea_type in (KEA_DHCP4_SUBNETS, KEA_DHCP6_SUBNETS):
        return str(fields.get("subnet") or "").strip()
    owner = _get("hw_address") if kea_type == KEA_DHCP4_RESERVATIONS else _get("duid")
    ip = _get("ip_address")
    if owner and ip:
        return f"{owner}|{ip}"
    return owner or ip


def _identity_candidates(identity: str, pinned: Mapping[str, str]) -> list[str]:
    """Return the environment keys a live ``identity`` may pin to, best first."""
    if "|" in identity:
        return [identity, identity.split("|", 1)[0]]
    return [identity, *(k for k in pinned if k.startswith(f"{identity}|"))]


def _slug_or_empty(identity: str) -> str:
    """Return ``identity`` as a handle slug (no dots), ``""`` when nothing remains."""
    return slug_handle(identity)


def _assign_kea_names(
    rows: Mapping[str, list[tuple[str, str, str]]],
    existing: Mapping[str, Mapping[str, str]],
    reserved: Collection[str],
) -> dict[str, list[str]]:
    """Assign a unique, non-empty name to every live Kea entry.

    Pass 1 pins the first live entry of an identity already present in
    ``existing`` to its environment name. Pass 2 gives every other entry its
    base name, else its identity slug, else ``<type>-<index>``, suffixed
    ``-2``, ``-3`` ... until free of every reserved and assigned name.

    Args:
        rows: Resource type to ``(identity, base name, identity slug)`` per live
            entry, in search order.
        existing: Resource type to ``{identity: name}`` from the environment.
        reserved: Names of other opnsense resources in the environment.

    Returns:
        Resource type to the names, aligned with ``rows``.
    """
    taken: set[str] = set(reserved)
    result: dict[str, list[str | None]] = {t: [None] * len(rows.get(t, ())) for t in _KEA_TYPES}
    for kea_type in _KEA_TYPES:
        pinned = existing.get(kea_type, {})
        seen: set[str] = set()
        for i, (identity, _base, _slug) in enumerate(rows.get(kea_type, ())):
            if not identity:
                continue
            candidates = _identity_candidates(identity, pinned)
            key = next((c for c in candidates if c in pinned and c not in seen), None)
            if key is not None:
                seen.add(key)
                result[kea_type][i] = pinned[key]
                taken.add(pinned[key])
    for kea_type in _KEA_TYPES:
        suffix = "_v6" if "dhcp6" in kea_type else ""
        for i, (_identity, base, slug) in enumerate(rows.get(kea_type, ())):
            if result[kea_type][i] is not None:
                continue
            wanted = base or (f"{slug}{suffix}" if slug else "")
            wanted = wanted or f"{kea_type.replace('.', '-')}-{i + 1}"
            result[kea_type][i] = next_free_handle(wanted, taken)
    return {t: [n for n in names if n is not None] for t, names in result.items()}
