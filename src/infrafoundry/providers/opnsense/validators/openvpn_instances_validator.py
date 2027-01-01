"""OpenVPN client-instance validator for OPNsense (#808).

Plan-time checks for ``openvpn.instances`` (no live-box access). Messages name the
resource and the field, never a value: ``username`` and ``password`` are secrets.

- Unknown keys are ERRORs; box-assigned (``uuid``) and refused keys
  (``role``, ``ca``, ``cert``, ``tls_key``, hyphenated wire spellings) carry a hint.
- ``remote`` and ``ca_ref`` are required; ``ca_ref`` must name a ``trust.cas`` resource.
- ``cert_ref`` is optional; set, it must name a ``trust.certs`` resource (#1320).
- ``tls_key_ref`` is optional; set, it must name an ``openvpn.static_keys`` resource (#1319).
- ``carp_depend_on`` is optional; set, it needs ``interface`` and ``vhid`` (1-255) (#2182).
  When the firewall, or its HA primary's config sync, declares CARP virtual IPs, the
  pair must match one. With none declared the live lookup decides.
- ``username`` and ``password`` must be ``secret://`` URIs; a literal is an ERROR.
- Enums, integer ranges and list shapes are checked with the parser's own rules.
- Duplicate descriptions and duplicate explicit ``vpnid`` values within the type.
"""

from __future__ import annotations

import re
from typing import Any, override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense.services import openvpn_instances as svc
from infrafoundry.providers.opnsense.validators._xref import resolve_xref
from infrafoundry.providers.opnsense.validators.context import OPNsenseValidationContext
from infrafoundry.providers.opnsense.validators.virtual_ip_topology_validator import (
    declared_carp_vips,
)

_SECRET_URI = re.compile(r"^secret://[^/]+/.+$")


class OpenVpnInstanceValidator(SpecializedValidator[OPNsenseValidationContext]):
    """Validates ``openvpn.instances`` resources at plan time."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize the validator.

        Args:
            report: ``ValidationReport`` to add results to.
        """
        self.report = report

    @override
    def validate(self, context: OPNsenseValidationContext) -> None:
        """Validate all OpenVPN instance resources.

        Args:
            context: Context whose ``resources`` hold the instances; ``index``
                resolves ``ca_ref``.
        """
        resources = [r for r in context.resources if r.type == "openvpn.instances"]
        if not resources:
            return
        self._check_duplicates(resources)
        self._check_duplicate_vpnids(resources)
        for resource in resources:
            self._validate_one(resource, context)

    def _error(self, check: str, message: str) -> None:
        self.report.add_check(
            check_name=check, passed=False, message=message, level=ValidationLevel.ERROR
        )

    def _check_duplicates(self, resources: list[ResourceConfig]) -> None:
        seen: set[str] = set()
        dupes: set[str] = set()
        for r in resources:
            description = svc.description_of(r.name, r.config)
            (dupes if description in seen else seen).add(description)
        if dupes:
            self._error(
                "openvpn_instances_unique_descriptions",
                f"openvpn.instances resources share descriptions: {sorted(dupes)!r}. "
                f"The description is the identity on the box; make each unique.",
            )

    def _check_duplicate_vpnids(self, resources: list[ResourceConfig]) -> None:
        seen: set[int] = set()
        dupes: set[int] = set()
        for r in resources:
            value = r.config.get("vpnid")
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                (dupes if value in seen else seen).add(value)
        if dupes:
            self._error(
                "openvpn_instances_unique_vpnids",
                f"openvpn.instances resources share vpnid values: {sorted(dupes)!r}. "
                f"The vpnid names the tunnel device; make each unique.",
            )

    def _validate_one(self, resource: ResourceConfig, context: OPNsenseValidationContext) -> None:
        name, config = resource.name, resource.config
        label = f"openvpn instance '{name}'"
        prefix = f"openvpn_instance_{name}"
        self._check_keys(prefix, label, config)
        self._check_secrets(prefix, label, config)
        self._check_ca_ref(prefix, label, config, context)
        self._check_cert_ref(prefix, label, config, context)
        self._check_tls_key_ref(prefix, label, config, context)
        self._check_carp_depend_on(prefix, label, config, context)
        if not config.get("remote"):
            self._error(f"{prefix}_remote_required", f"{label} requires a non-empty 'remote' list")
        for key in ("lock", "update_password"):
            if key in config and not isinstance(config[key], bool):
                self._error(f"{prefix}_{key}", f"{label} {key} must be a boolean")
        if config.get("update_password") is True and not config.get("password"):
            self._error(
                f"{prefix}_update_password", f"{label} sets update_password but no password"
            )
        description = config.get("description")
        if description is not None and not isinstance(description, str):
            self._error(f"{prefix}_description", f"{label} description must be a string")
        for key, spec in svc.FIELD_SPECS.items():
            if key not in config:
                continue
            try:
                svc.serialize_value(label, key, spec, config[key])
            except ValueError as exc:
                self._error(f"{prefix}_{key}", str(exc))

    def _check_keys(self, prefix: str, label: str, config: dict[str, Any]) -> None:
        for key in sorted(set(config) - svc.ALLOWED_KEYS):
            if key in svc.BOX_ASSIGNED_KEYS:
                message = f"{label} must not set '{key}': the box assigns it"
            elif key in svc.REJECTED_KEY_HINTS:
                message = f"{label} has refused key '{key}' ({svc.REJECTED_KEY_HINTS[key]})"
            else:
                message = f"{label} has unknown key '{key}'; allowed: {sorted(svc.ALLOWED_KEYS)}"
            self._error(f"{prefix}_unknown_key_{key}", message)

    def _check_secrets(self, prefix: str, label: str, config: dict[str, Any]) -> None:
        for key in svc.SECRET_FIELDS:
            value = config.get(key)
            if value is None or value == "":
                continue
            if not isinstance(value, str) or not _SECRET_URI.match(value):
                self._error(
                    f"{prefix}_{key}_literal_secret",
                    f"{label} {key} must be a secret:// reference, not a literal value",
                )

    def _check_cert_ref(
        self, prefix: str, label: str, config: dict[str, Any], context: OPNsenseValidationContext
    ) -> None:
        if "cert_ref" not in config or config["cert_ref"] is None:
            return
        cert_ref = config["cert_ref"]
        if not isinstance(cert_ref, str) or not cert_ref:
            self._error(f"{prefix}_cert_ref_type", f"{label} cert_ref must be a non-empty string")
            return
        try:
            found = (
                resolve_xref(cert_ref, "trust.certs", context.index, current_plugin="openvpn")
                if context.index is not None
                else None
            )
        except ValueError:
            found = None
        if found is None:
            self._error(
                f"{prefix}_cert_ref",
                f"{label} cert_ref '{cert_ref}' does not match any trust.certs resource",
            )

    def _check_tls_key_ref(
        self, prefix: str, label: str, config: dict[str, Any], context: OPNsenseValidationContext
    ) -> None:
        if "tls_key_ref" not in config or config["tls_key_ref"] is None:
            return
        tls_key_ref = config["tls_key_ref"]
        if not isinstance(tls_key_ref, str) or not tls_key_ref:
            self._error(
                f"{prefix}_tls_key_ref_type", f"{label} tls_key_ref must be a non-empty string"
            )
            return
        try:
            found = (
                resolve_xref(
                    tls_key_ref, "openvpn.static_keys", context.index, current_plugin="openvpn"
                )
                if context.index is not None
                else None
            )
        except ValueError:
            found = None
        if found is None:
            self._error(
                f"{prefix}_tls_key_ref",
                f"{label} tls_key_ref '{tls_key_ref}' does not match any "
                f"openvpn.static_keys resource",
            )

    def _check_carp_depend_on(
        self, prefix: str, label: str, config: dict[str, Any], context: OPNsenseValidationContext
    ) -> None:
        value = config.get("carp_depend_on")
        if value is None:
            return
        try:
            interface, vhid = svc.parse_carp_depend_on(label, value)
        except ValueError as exc:
            self._error(f"{prefix}_carp_depend_on", str(exc))
            return
        index = context.index or {}
        written = value["interface"]
        if "." in written:
            found = resolve_xref(written, "interfaces.assignments", index)
            if found is None:
                self._error(
                    f"{prefix}_carp_depend_on_interface",
                    f"{label} carp_depend_on interface '{written}' does not match any "
                    f"interfaces.assignments resource",
                )
                return
        # The index holds the whole firewall, so a package filter cannot hide a VIP.
        declared = declared_carp_vips(index.get("interfaces.virtual_ips", {}).values(), index)
        candidates = declared | context.ha_primary_carp_vips
        if candidates and (interface, int(vhid)) not in candidates:
            self._error(
                f"{prefix}_carp_depend_on",
                f"{label} carp_depend_on (interface '{interface}', vhid {vhid}) does not "
                f"match any declared CARP virtual IP",
            )

    def _check_ca_ref(
        self, prefix: str, label: str, config: dict[str, Any], context: OPNsenseValidationContext
    ) -> None:
        ca_ref = config.get("ca_ref")
        if ca_ref in (None, ""):
            self._error(f"{prefix}_ca_ref_required", f"{label} requires 'ca_ref'")
            return
        if not isinstance(ca_ref, str):
            self._error(f"{prefix}_ca_ref_type", f"{label} ca_ref must be a string")
            return
        try:
            found = (
                resolve_xref(ca_ref, "trust.cas", context.index, current_plugin="openvpn")
                if context.index is not None
                else None
            )
        except ValueError:
            found = None
        if found is None:
            self._error(
                f"{prefix}_ca_ref",
                f"{label} ca_ref '{ca_ref}' does not match any trust.cas resource",
            )
