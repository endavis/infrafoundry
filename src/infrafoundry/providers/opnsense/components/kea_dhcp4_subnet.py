"""Kea DHCPv4 subnet component manager for OPNsense (ADR-0014, #777).

Implements the standard ``plan`` / ``apply`` / ``destroy`` / ``get_resource_ids``
surface against ``KeaDHCPService`` so that ``OPNsenseDirectRunner`` can dispatch
DHCPv4 subnets alongside the other direct-API components. Replaces the
terraform write path (``opnsense_kea_subnet`` via ``browningluke/opnsense``)
that previously ran under ``generate_terraform()``.

Mirrors :mod:`.kea_dhcp6_subnet` line-for-line; differences are flagged inline:

- Identity is the natural key ``subnet`` (the IPv4 CIDR string, e.g.,
  ``192.0.2.0/24``).
- DHCP options are nested under ``option_data`` on the wire (``routers``,
  ``domain_name_servers``, ``ntp_servers``, ``domain_search``,
  ``domain_name``), as in DHCPv6; only ``option_data_autocollect`` is flat.
  Flat ``option_data_*`` option keys are ignored by OPNsense 26.1 (#1165).
  An option the YAML does not set is left to OPNsense and not diffed.
- With ``auto_collect: true``, ``routers`` and ``dns_servers`` the YAML leaves out are
  filled with the static IPv4 address of the subnet's interface, the value OPNsense's
  auto-collect writes on a GUI save; an API write alone leaves them empty (#2001).
- ``interface`` in YAML is never sent in a subnet write (#2134). It selects Kea's listen
  interfaces and the interface ``auto_collect`` takes the address from; a shared-network
  binding set in the GUI is kept.
- A subnet whose CIDR changes is a delete plus an add. The old subnet is paired with the new
  one by resource name through the managed rows, and for a renamed entry by a shared declared
  ``interface`` (#2133). The pair is reported with its live leases and reservations in the plan
  warnings, and the leases of the deleted subnet are returned as ``moved_dhcp_clients`` so the
  orchestrator can restart the guests (``restart_guests_on_renumber``, never sent to the box)
  and check the new leases (#2000, ADR-0058). The guests restarted are those whose MAC a
  declared reservation names.
- The ``add`` API response does not include the new UUID; the manager
  re-runs ``search_dhcpv4_subnets`` after each create to recover it.

Reconfigure semantics:

- This manager **does not** call ``service.reconfigure()`` directly.
  Instead it declares ``FINALIZATION_HOOK = "kea_reconfigure"`` and
  ``OPNsenseDirectRunner`` fires the matching hook from
  ``OPNsenseProvider.get_finalization_hooks()`` exactly once after the
  apply loop, so DHCPv4 + DHCPv6 subnets and reservations share a single
  Kea reconfigure (preserving today's "one reconfigure per plan/apply"
  operational behavior).
"""

from __future__ import annotations

import ipaddress
import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar, Final, Literal

from infrafoundry.core.plan_details import safe_name
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.result_types import MovedDhcpClient
from infrafoundry.core.types import ResourceOutcome

from ..plan_details import Delta, KeaDescribes, field_differences
from ..services.interface_assignment import (
    InterfaceAssignmentService,
    LiveInterfaceAssignment,
    _project_live_ipv4,
)
from ..services.kea_dhcp import (
    KeaDHCPService,
    _build_desired_subnet4_fields,
    _drop_non_round_trip_subnet4_fields,
    _extract_subnet4_fields,
    _log_field_diff,
    subnet4_update_payload,
)
from ._kea_blockers import live_reservations_by_subnet, split_blocked_deletes
from ._kea_leases import (
    Lease,
    active_leases,
    on_network,
    renumber_warning,
    reserved_set,
    sanitize,
)
from ._managed import subnet_cidr_keys
from .base import BaseComponentManager
from .kea_dhcp4_reservation import _build_subnet_name_to_cidr, reservations_kept_on_subnets

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Renumber:
    """A live subnet that goes away and the subnet that replaces it (#2000, #2133).

    ``interface`` may be empty: the box does not return it for a subnet written without one.
    """

    uuid: str
    interface: str
    old_cidr: str
    new_cidr: str
    restart: bool
    valid_lifetime: int | None
    leases: list[Lease]
    reservations: list[dict[str, Any]]
    reserved_macs: frozenset[str] = frozenset()


class _Diff(KeaDescribes):
    """Add/update/delete plan for DHCPv4 subnets.

    Lightweight container shaped after the other direct-API services'
    ``Diff`` dataclasses so the runner's ``_format_plan_summary`` can
    read ``adds``/``updates``/``deletes``/``locked`` and ``is_empty``
    uniformly. ``unmanaged`` holds live subnets kept because InfraFoundry never
    applied them (ADR-0018). ``locked`` is always empty here — DHCPv4 subnets do not
    yet support the per-resource ``lock: true`` annotation; promoting
    it is a separate change.
    """

    def __init__(
        self,
        *,
        adds: list[dict[str, Any]] | None = None,
        updates: list[tuple[str, dict[str, Any]]] | None = None,
        deletes: list[tuple[str, str]] | None = None,
        unmanaged: list[tuple[str, str]] | None = None,
        blocked: list[tuple[str, str, list[str]]] | None = None,
        warnings: list[str] | None = None,
        renumbered: list[_Renumber] | None = None,
        update_deltas: dict[str, list[Delta]] | None = None,
    ) -> None:
        self.adds: list[dict[str, Any]] = adds or []
        self.updates: list[tuple[str, dict[str, Any]]] = updates or []
        self.deletes: list[tuple[str, str]] = deletes or []
        self.unmanaged: list[tuple[str, str]] = unmanaged or []
        # Deletes refused because reservations InfraFoundry does not manage still use the
        # subnet: (uuid, cidr, descriptors). ``is_empty`` ignores them (#1264).
        self.blocked: list[tuple[str, str, list[str]]] = blocked or []
        self.warnings: list[str] = warnings or []
        # Deleted or blocked subnets that a new subnet on the same interface replaces.
        self.renumbered: list[_Renumber] = renumbered or []
        self.locked: list[Any] = []
        # Changed fields of each update, by uuid, for the plan details (#2080).
        self.update_deltas: dict[str, list[Delta]] = update_deltas or {}

    @property
    def is_empty(self) -> bool:
        """Return True when there are no add/update/delete operations to apply."""
        return not (self.adds or self.updates or self.deletes)


class KeaDHCPv4SubnetManager(BaseComponentManager):
    """Manager for OPNsense Kea DHCPv4 subnet operations.

    Plan/apply/destroy delegate to ``KeaDHCPService``; the runner is
    responsible for translating exceptions into ``PlanResult.error`` /
    ``ApplyResult.error``. Reconfigure is deferred to the runner's
    finalization-hook plumbing — see module docstring.
    """

    #: Runner-level finalization hook key. Matched against the keys
    #: returned by ``OPNsenseProvider.get_finalization_hooks()``; the
    #: reservation manager declares the same value, and so do the
    #: DHCPv6 subnet/reservation managers, so a single Kea reconfigure
    #: fires per apply regardless of which Kea components changed.
    FINALIZATION_HOOK: ClassVar[str] = "kea_reconfigure"

    #: Deletes are limited to the rows InfraFoundry applied before (ADR-0018).
    DELETE_SCOPE: ClassVar[str] = "managed_set"

    #: The runner deletes in a separate phase after the reservation manager, so a
    #: subnet is deleted only once its reservations are gone (#1264).
    SPLIT_DELETE_PHASE: ClassVar[bool] = True

    #: Resource type whose YAML and managed rows the runner threads in as
    #: ``dependent_resources`` / ``managed_dependent_resources``, to predict which
    #: subnet deletes would orphan a reservation (#1264).
    DEPENDENT_RESOURCE_TYPE: ClassVar[str | None] = "kea.dhcp4.reservations"

    #: A mutation here makes the runner ask for the post-apply lease check (#2000).
    DHCP_LEASE_CHECK: ClassVar[bool] = True

    #: With this type in scope, the runner reconciles the lease subnet IDs (#2105).
    LEASE_SUBNET_RECONCILE: ClassVar[bool] = True

    #: Resource type threaded in as ``sibling_resources``, to find the interface address an
    #: ``auto_collect`` subnet's routers and DNS servers are filled with (#2001).
    SIBLING_RESOURCE_TYPE: ClassVar[str | None] = "interfaces.assignments"

    # ------------------------------------------------------------------
    # Plan / apply / destroy
    # ------------------------------------------------------------------

    def plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: list[ResourceConfig] | None = None,
        dependent_resources: list[ResourceConfig] | None = None,
        managed_dependent_resources: list[ResourceConfig] | None = None,
        sibling_resources: list[ResourceConfig] | None = None,
        managed_sibling_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
    ) -> _Diff:
        """Compute the add/update/delete diff for the given subnets.

        Args:
            env_name: Active environment name.
            resources: DHCPv4 subnet ``ResourceConfig`` entries (filtered upstream).
            add_only: If True, suppress deletes for live subnets not in YAML.
            managed_resources: Rows InfraFoundry applied before (ADR-0018). When given,
                only live subnets matching them may be deleted; ``None`` deletes every
                live subnet missing from YAML.
            dependent_resources: ``kea.dhcp4.reservations`` in YAML, used to predict which
                subnet deletes a reservation would block (#1264).
            managed_dependent_resources: Managed reservation rows, as for ``managed_resources``.
            sibling_resources: ``interfaces.assignments`` in YAML, the config source of the
                interface address ``auto_collect`` subnets are filled with (#2001).
            managed_sibling_resources: Managed ``interfaces.assignments`` rows; ignored.
            provider_name: Provider identifier (defaults to ``opnsense``).

        Returns:
            ``_Diff`` describing what apply would do.
        """
        del managed_sibling_resources
        service = KeaDHCPService.from_environment(env_name, provider_name, self.config_dir)
        return self._compute_diff(
            service,
            resources,
            add_only=add_only,
            managed_keys=subnet_cidr_keys(managed_resources),
            managed_subnets=managed_resources,
            dependent_resources=dependent_resources,
            managed_dependent_resources=managed_dependent_resources,
            address_resolver=self._address_resolver(env_name, provider_name, sibling_resources),
        )

    def apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        add_only: bool = False,
        deletes_only: bool = False,
        managed_resources: list[ResourceConfig] | None = None,
        dependent_resources: list[ResourceConfig] | None = None,
        managed_dependent_resources: list[ResourceConfig] | None = None,
        sibling_resources: list[ResourceConfig] | None = None,
        managed_sibling_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
    ) -> dict[str, Any]:
        """Apply the diff: add / update / delete DHCPv4 subnets.

        Does **not** call ``service.reconfigure()`` directly — the runner
        fires the ``kea_reconfigure`` finalization hook once after every
        component has applied. This preserves today's "one reconfigure
        per plan/apply" operational behavior across both the subnet and
        reservation managers (DHCPv4 + DHCPv6).

        Args:
            env_name: Active environment name.
            resources: DHCPv4 subnet ``ResourceConfig`` entries.
            auto_approve: Currently a no-op; the diff engine is the gate.
            add_only: If True, suppress deletes.
            deletes_only: If True, only delete: the runner's delete phase, run after the
                reservation manager deleted its reservations (#1264). Any reservation
                still on a subnet then blocks its delete.
            managed_resources: Rows InfraFoundry applied before (ADR-0018). When given,
                only live subnets matching them may be deleted; ``None`` deletes every
                live subnet missing from YAML.
            dependent_resources: ``kea.dhcp4.reservations`` in YAML, used to predict which
                subnet deletes a reservation would block (#1264).
            managed_dependent_resources: Managed reservation rows, as for ``managed_resources``.
            sibling_resources: ``interfaces.assignments`` in YAML, the config source of the
                interface address ``auto_collect`` subnets are filled with (#2001).
            managed_sibling_resources: Managed ``interfaces.assignments`` rows; ignored.
            provider_name: Provider identifier (defaults to ``opnsense``).

        Returns:
            Dict with ``resources_created``, ``resources_updated``,
            ``resources_deleted`` counts and a ``resource_outcomes`` list.
        """
        del auto_approve  # diff engine is the gate; flag accepted for protocol shape
        del managed_sibling_resources
        service = KeaDHCPService.from_environment(env_name, provider_name, self.config_dir)

        # Ensure DHCPv4 service is enabled with the required interfaces before
        # we mutate subnets — preserves the legacy provider behavior (the
        # terraform path implicitly enabled the service via the browningluke
        # provider's resource creation).
        required_interfaces = sorted(
            {str(r.config.get("interface")) for r in resources if r.config.get("interface")}
        )
        if required_interfaces and not deletes_only:
            service.ensure_dhcpv4_enabled(required_interfaces)

        unresolved_managed: set[str] = set()
        diff = self._compute_diff(
            service,
            resources,
            add_only=add_only,
            managed_keys=subnet_cidr_keys(managed_resources, unresolved_managed),
            managed_subnets=managed_resources,
            dependent_resources=dependent_resources,
            managed_dependent_resources=managed_dependent_resources,
            deletes_only=deletes_only,
            address_resolver=self._address_resolver(env_name, provider_name, sibling_resources),
        )
        for _, blocked_cidr, _ in diff.blocked:
            # Keep the row managed so the next run retries the delete and warns again.
            unresolved_managed.update(
                row.name
                for row in managed_resources or []
                if str(row.config.get("subnet", "")) == blocked_cidr
            )
        for warning in diff.warnings:
            logger.warning("kea subnet: %s", warning)

        outcomes: list[ResourceOutcome] = []
        created = 0
        updated = 0
        deleted = 0

        for subnet_data in diff.adds:
            subnet_name = str(subnet_data.pop("__name__"))
            result = service.add_dhcpv4_subnet(subnet_data)
            if result.get("result") == "failed":
                raise ValueError(f"Failed to create DHCPv4 subnet {subnet_name}: {result}")
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_kea_subnet.{subnet_name}",
                    action="add",
                    resource_name=subnet_name,
                )
            )
            created += 1

        for uuid, subnet_data in diff.updates:
            subnet_name = str(subnet_data.pop("__name__"))
            service.update_dhcpv4_subnet(uuid, subnet_data)
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_kea_subnet.{subnet_name}",
                    action="update",
                    resource_name=subnet_name,
                )
            )
            updated += 1

        for uuid, subnet_address in diff.deletes:
            service.delete_dhcpv4_subnet(uuid)
            synthetic_name = f"subnet-{subnet_address}"
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_kea_subnet.{synthetic_name}",
                    action="delete",
                    resource_name=synthetic_name,
                )
            )
            deleted += 1

        deleted_uuids = {uuid for uuid, _ in diff.deletes}
        moved: list[MovedDhcpClient] = [
            MovedDhcpClient(
                mac=lease.mac,
                address=sanitize(lease.address),
                hostname=sanitize(lease.hostname),
                subnet=sanitize(pair.old_cidr),
                new_subnet=sanitize(pair.new_cidr),
                interface=sanitize(pair.interface),
                restart=pair.restart,
                reserved=lease.mac in pair.reserved_macs,
            )
            for pair in diff.renumbered
            if pair.uuid in deleted_uuids
            for lease in pair.leases
        ]
        return {
            "success": True,
            "resources_created": created,
            "resources_updated": updated,
            "resources_deleted": deleted,
            "resource_outcomes": outcomes,
            "unresolved_managed": sorted(unresolved_managed),
            "warnings": list(diff.warnings),
            "moved_dhcp_clients": moved,
        }

    def destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        sibling_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
    ) -> dict[str, Any]:
        """Delete every live subnet whose ``subnet`` CIDR is in ``resources``.

        DHCPv4 subnets do not yet honor a per-resource ``lock`` flag at
        the diff layer; ``locked_skipped`` is always 0 today. Adding
        ``lock`` support is a separate change.

        Args:
            env_name: Active environment name.
            resources: DHCPv4 subnet ``ResourceConfig`` entries to destroy.
            auto_approve: Currently a no-op.
            sibling_resources: Accepted and ignored.
            provider_name: Provider identifier (defaults to ``opnsense``).

        Returns:
            Dict with ``resources_destroyed`` and ``locked_skipped`` counts.
        """
        del auto_approve, sibling_resources
        service = KeaDHCPService.from_environment(env_name, provider_name, self.config_dir)

        existing = service.search_dhcpv4_subnets()
        existing_by_subnet = {str(s.get("subnet", "")): str(s.get("uuid", "")) for s in existing}

        deleted = 0
        candidates = [
            (existing_by_subnet[addr], addr)
            for addr in (str(r.config.get("subnet", "")) for r in resources)
            if existing_by_subnet.get(addr)
        ]
        # The reservation destroy ran first; refuse any subnet that still has reservations.
        still_used = live_reservations_by_subnet(
            service.search_dhcpv4_reservations(), {u for u, _ in candidates}, "hw_address"
        )
        _, blocked, warnings = split_blocked_deletes(candidates, still_used, "kea.dhcp4.subnets")
        blocked_uuids = {uuid for uuid, _, _ in blocked}
        for warning in warnings:
            logger.warning("kea subnet: %s", warning)
        for resource in resources:
            subnet_address = str(resource.config.get("subnet", ""))
            uuid = existing_by_subnet.get(subnet_address)
            if not uuid or uuid in blocked_uuids:
                continue
            service.delete_dhcpv4_subnet(uuid)
            deleted += 1

        return {
            "success": True,
            "resources_destroyed": deleted,
            "locked_skipped": 0,
            "blocked_skipped": len(blocked),
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # State / migration helpers
    # ------------------------------------------------------------------

    def get_resource_ids(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        sibling_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
    ) -> dict[str, str]:
        """Return ``{resource_name: opnsense_uuid}`` for live DHCPv4 subnets.

        Matches by the natural-key ``subnet`` CIDR; the operator-facing
        ``name`` is only used as the dict key in the return value.

        Args:
            env_name: Active environment name.
            resources: DHCPv4 subnet ``ResourceConfig`` entries.
            sibling_resources: Accepted and ignored.
            provider_name: Provider identifier (defaults to ``opnsense``).

        Returns:
            Mapping from operator-facing resource name to OPNsense UUID.
            Resources without a matching live record are omitted.
        """
        del sibling_resources
        service = KeaDHCPService.from_environment(env_name, provider_name, self.config_dir)
        existing = service.search_dhcpv4_subnets()
        existing_by_subnet = {str(s.get("subnet", "")): str(s.get("uuid", "")) for s in existing}

        result: dict[str, str] = {}
        for resource in resources:
            subnet_address = str(resource.config.get("subnet", ""))
            uuid = existing_by_subnet.get(subnet_address)
            if uuid:
                result[resource.name] = uuid
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _address_resolver(
        self,
        env_name: str,
        provider_name: str,
        sibling_resources: list[ResourceConfig] | None,
    ) -> _InterfaceAddressResolver:
        """Build the resolver for one plan/apply call; the live read is lazy."""

        def _live() -> list[LiveInterfaceAssignment]:
            return InterfaceAssignmentService.from_environment(
                env_name, provider_name, self.config_dir
            ).list()

        return _InterfaceAddressResolver(sibling_resources or [], _live)

    @staticmethod
    def _compute_diff(
        service: KeaDHCPService,
        resources: list[ResourceConfig],
        *,
        add_only: bool,
        managed_keys: set[str] | None = None,
        managed_subnets: list[ResourceConfig] | None = None,
        dependent_resources: list[ResourceConfig] | None = None,
        managed_dependent_resources: list[ResourceConfig] | None = None,
        deletes_only: bool = False,
        address_resolver: _InterfaceAddressResolver | None = None,
    ) -> _Diff:
        """Compute the add/update/delete diff against live state.

        Adds carry the wire-format ``subnet_data`` dict (with the
        operator-facing ``name`` injected as ``__name__`` so ``apply``
        can attribute outcomes); updates carry ``(uuid, subnet_data)``;
        deletes carry ``(uuid, subnet_address)`` for synthetic-name
        construction. With ``managed_keys`` set, live subnets outside it are
        reported in ``unmanaged`` instead of ``deletes``.

        A delete is refused (moved to ``blocked``, with a warning) while a reservation
        InfraFoundry will not delete still uses the subnet (#1264). With ``deletes_only``
        the reservation phase has run, so any live reservation on the subnet blocks it;
        otherwise the reservations apply will delete are predicted from
        ``dependent_resources`` and ``managed_dependent_resources``.

        With ``address_resolver``, an ``auto_collect`` subnet's missing ``routers`` and
        ``dns_servers`` are filled with the interface address (#2001).
        """
        existing = service.search_dhcpv4_subnets()
        existing_by_subnet = {str(s.get("subnet", "")): str(s.get("uuid", "")) for s in existing}

        adds: list[dict[str, Any]] = []
        updates: list[tuple[str, dict[str, Any]]] = []
        update_deltas: dict[str, list[Delta]] = {}
        seen_subnets: set[str] = set()
        fill_warnings: list[str] = []
        added_subnets: list[tuple[str, ResourceConfig]] = []

        for resource in resources:
            subnet_data = _build_subnet_payload(resource)
            subnet_address = str(subnet_data["subnet"])
            seen_subnets.add(subnet_address)
            existing_uuid = existing_by_subnet.get(subnet_address)
            if not existing_uuid:
                added_subnets.append((subnet_address, resource))
            if deletes_only:
                continue

            current_fields: dict[str, str] | None = None
            returned_fields: set[str] = set()
            if existing_uuid:
                live_subnet = service.get_dhcpv4_subnet(existing_uuid)
                current_fields = _extract_subnet4_fields(live_subnet)
                returned_fields = set(live_subnet.get("subnet4") or {})
            if address_resolver is not None:
                unfilled = _fill_auto_collected_options(resource, subnet_data, address_resolver)
                if unfilled is not None:
                    live_empty = [
                        wire
                        for wire in unfilled.wire_keys
                        if current_fields is None or not current_fields.get(f"option_data.{wire}")
                    ]
                    if live_empty:
                        fill_warnings.append(
                            f"kea subnet '{resource.name}' ({subnet_address}): auto_collect is "
                            f"on but the static address of its interface is not known "
                            f"({unfilled.reason}); routers and dns_servers stay empty. "
                            f"Set routers and dns_servers explicitly."
                        )

            if existing_uuid and current_fields is not None:
                desired_fields = _build_desired_subnet4_fields(subnet_data)
                _drop_non_round_trip_subnet4_fields(
                    current_fields, desired_fields, returned_fields=returned_fields
                )
                if current_fields != desired_fields:
                    router_warning = _router_loss_warning(
                        resource, subnet_address, current_fields, desired_fields
                    )
                    if router_warning:
                        fill_warnings.append(router_warning)
                    update_deltas[existing_uuid] = field_differences(current_fields, desired_fields)
                    _log_field_diff(
                        f"DHCPv4 subnet {resource.name}", current_fields, desired_fields
                    )
                    updates.append(
                        (
                            existing_uuid,
                            {**subnet4_update_payload(subnet_data), "__name__": resource.name},
                        ),
                    )
            else:
                adds.append({**subnet_data, "__name__": resource.name})

        deletes: list[tuple[str, str]] = []
        unmanaged: list[tuple[str, str]] = []
        if not add_only:
            for subnet_address, uuid in existing_by_subnet.items():
                if not subnet_address or subnet_address in seen_subnets:
                    continue
                if managed_keys is not None and subnet_address not in managed_keys:
                    unmanaged.append((uuid, subnet_address))
                    continue
                deletes.append((uuid, subnet_address))

        blocked: list[tuple[str, str, list[str]]] = []
        warnings: list[str] = list(fill_warnings)
        live_reservations: list[dict[str, Any]] | None = None
        if deletes:
            live_reservations = service.search_dhcpv4_reservations()
            candidate_uuids = {uuid for uuid, _ in deletes}
            if deletes_only:
                kept = live_reservations_by_subnet(live_reservations, candidate_uuids, "hw_address")
            else:
                kept = reservations_kept_on_subnets(
                    live_reservations,
                    candidate_uuids,
                    yaml_reservations=dependent_resources or [],
                    managed_reservations=managed_dependent_resources,
                    name_to_cidr={
                        **_build_subnet_name_to_cidr(managed_subnets),
                        **_build_subnet_name_to_cidr(resources),
                    },
                    cidr_to_uuid={c: u for c, u in existing_by_subnet.items() if c and u},
                    applied_name_to_cidr=_build_subnet_name_to_cidr(managed_subnets),
                )
            deletes, blocked, delete_warnings = split_blocked_deletes(
                deletes, kept, "kea.dhcp4.subnets"
            )
            warnings.extend(delete_warnings)

        old_subnets = [*deletes, *((uuid, cidr) for uuid, cidr, _ in blocked)]
        pairs = _pair_subnets(service, old_subnets, resources, managed_subnets, added_subnets)
        renumbered = _build_renumbers(service, pairs, live_reservations, dependent_resources)
        # Without a lease or the flag nothing depends on the move; the reservation move shows
        # as its own delete and add.
        warnings.extend(
            renumber_warning(
                pair.interface,
                pair.old_cidr,
                pair.new_cidr,
                pair.leases,
                pair.reservations,
                pair.valid_lifetime,
                pair.restart,
                pair.reserved_macs,
            )
            for pair in renumbered
            if pair.leases or pair.restart
        )
        if not add_only:
            warnings.extend(
                _unpaired_restart_warnings(
                    resources,
                    managed_subnets,
                    existing_by_subnet,
                    paired_names={pair.resource.name for pair in pairs},
                    removed_uuids={uuid for uuid, _ in old_subnets},
                    unpaired_old=len(old_subnets) - len(pairs),
                )
            )

        return _Diff(
            adds=adds,
            updates=updates,
            deletes=deletes,
            unmanaged=unmanaged,
            blocked=blocked,
            warnings=warnings,
            renumbered=renumbered,
            update_deltas=update_deltas,
        )


def _router_loss_warning(
    resource: ResourceConfig,
    subnet_address: str,
    current_fields: dict[str, str],
    desired_fields: dict[str, str],
) -> str | None:
    """Warn when an update of an ``auto_collect: false`` subnet would clear its router (#2080).

    An entry that sets ``auto_collect: false`` and leaves out ``routers`` clears the router
    option the box has, so clients get no default gateway. Names and the CIDR come from the
    YAML and are sanitized.

    Args:
        resource: The subnet entry.
        subnet_address: The subnet CIDR.
        current_fields: Live fields.
        desired_fields: Desired fields.

    Returns:
        The warning, or ``None`` when the router is kept.
    """
    if resource.config.get("auto_collect") is not False:
        return None
    if not current_fields.get("option_data.routers") or desired_fields.get("option_data.routers"):
        return None
    name = safe_name(resource.name, "(name hidden)")
    cidr = safe_name(subnet_address, "(subnet hidden)")
    return (
        f"kea subnet '{name}' ({cidr}): the change clears the live routers option, so clients "
        "would get no default gateway. Declare routers on the entry to keep it, or use "
        "auto_collect: true to have it filled with the interface address."
    )


@dataclass(frozen=True)
class _Pair:
    """A subnet that goes away, the new CIDR that replaces it and the entry that declares it."""

    uuid: str
    old_cidr: str
    new_cidr: str
    resource: ResourceConfig
    interface: str
    valid_lifetime: int | None


def _pair_subnets(
    service: KeaDHCPService,
    old_subnets: list[tuple[str, str]],
    resources: list[ResourceConfig],
    managed_subnets: list[ResourceConfig] | None,
    added: list[tuple[str, ResourceConfig]],
) -> list[_Pair]:
    """Pair each subnet that goes away with the entry that replaces it (#2000, #2133).

    Pass 1 is by name: the managed row of an entry holds the CIDR it was last applied with,
    so an entry whose managed CIDR is going away and whose YAML CIDR differs is the
    successor. Pass 2 is for a renamed entry: an added entry whose name has no managed row,
    matched on its declared ``interface`` against the old managed row's, or the live one.
    It needs exactly one candidate on that interface and one old subnet on it.

    The live subnet is read only for a paired subnet (its lifetime) or when pass 2 has
    candidates.

    Args:
        service: The Kea service.
        old_subnets: ``(uuid, cidr)`` of the live subnets that are deleted or blocked.
        resources: The subnet entries in YAML.
        managed_subnets: The managed rows, or ``None`` for the legacy full reconcile.
        added: ``(cidr, resource)`` of the entries whose CIDR is not live.

    Returns:
        One ``_Pair`` per paired subnet, in ``old_subnets`` order.
    """
    if not old_subnets:
        return []
    managed_cidr = {row.name: str(row.config.get("subnet", "")) for row in managed_subnets or []}
    matched: dict[str, tuple[str, ResourceConfig]] = {}
    used: set[str] = set()
    for uuid, old_cidr in old_subnets:
        for resource in resources:
            new_cidr = str(resource.config.get("subnet", ""))
            if resource.name in used or managed_cidr.get(resource.name) != old_cidr:
                continue
            if new_cidr in ("", old_cidr):
                continue
            matched[uuid] = (new_cidr, resource)
            used.add(resource.name)
            break

    live: dict[str, dict[str, str]] = {}

    def _live_fields(uuid: str) -> dict[str, str]:
        if uuid not in live:
            live[uuid] = _extract_subnet4_fields(service.get_dhcpv4_subnet(uuid))
        return live[uuid]

    def _managed_interface(old_cidr: str) -> str:
        for row in managed_subnets or []:
            if str(row.config.get("subnet", "")) == old_cidr:
                return str(row.config.get("interface") or "")
        return ""

    unpaired = [(uuid, cidr) for uuid, cidr in old_subnets if uuid not in matched]
    candidates: dict[str, list[tuple[str, ResourceConfig]]] = {}
    for cidr, resource in added:
        interface = str(resource.config.get("interface") or "")
        if interface and resource.name not in managed_cidr and resource.name not in used:
            candidates.setdefault(interface, []).append((cidr, resource))
    if unpaired and candidates:
        old_interface = {
            uuid: _managed_interface(cidr) or _live_fields(uuid).get("interface", "")
            for uuid, cidr in unpaired
        }
        per_interface = Counter(old_interface.values())
        for uuid, _ in unpaired:
            interface = old_interface[uuid]
            options = candidates.get(interface, [])
            if interface and len(options) == 1 and per_interface[interface] == 1:
                matched[uuid] = options[0]

    pairs: list[_Pair] = []
    for uuid, old_cidr in old_subnets:
        if uuid not in matched:
            continue
        new_cidr, resource = matched[uuid]
        fields = _live_fields(uuid)
        interface = (
            str(resource.config.get("interface") or "")
            or _managed_interface(old_cidr)
            or fields.get("interface", "")
        )
        lifetime = fields.get("valid_lifetime", "")
        pairs.append(
            _Pair(
                uuid,
                old_cidr,
                new_cidr,
                resource,
                interface,
                int(lifetime) if lifetime.isdigit() else None,
            )
        )
    return pairs


def _build_renumbers(
    service: KeaDHCPService,
    pairs: list[_Pair],
    live_reservations: list[dict[str, Any]] | None,
    dependent_resources: list[ResourceConfig] | None,
) -> list[_Renumber]:
    """Read the leases and reservations of each pair once, and only when there is a pair.

    The MACs to reboot are those the YAML reservations declare, so the plan and the apply name
    the same set: the delete phase has already removed the live reservations of the old
    subnet by the time the apply reads them. A declared reservation counts whatever subnet it
    sits on. Without ``dependent_resources`` (not threaded in), every live reservation counts.

    Args:
        service: The Kea service.
        pairs: The paired subnets.
        live_reservations: The live reservations when already read, else None.
        dependent_resources: The ``kea.dhcp4.reservations`` in YAML, or ``None``.

    Returns:
        One ``_Renumber`` per pair, with the leases and reservations on the old network.
    """
    if not pairs:
        return []
    leases = active_leases(service.search_dhcpv4_leases(), time.time())
    reservations = (
        live_reservations if live_reservations is not None else service.search_dhcpv4_reservations()
    )
    if dependent_resources is None:
        reserved = frozenset(reserved_set(reservations))
    else:
        reserved = frozenset(
            reserved_set([], {str(r.config.get("hw_address") or "") for r in dependent_resources})
        )
    return [
        _Renumber(
            uuid=pair.uuid,
            interface=pair.interface,
            old_cidr=pair.old_cidr,
            new_cidr=pair.new_cidr,
            restart=bool(pair.resource.config.get("restart_guests_on_renumber")),
            valid_lifetime=pair.valid_lifetime,
            leases=on_network(leases, pair.old_cidr, "address"),
            reservations=on_network(reservations, pair.old_cidr, "ip_address"),
            reserved_macs=reserved,
        )
        for pair in pairs
    ]


def _unpaired_restart_warnings(
    resources: list[ResourceConfig],
    managed_subnets: list[ResourceConfig] | None,
    existing_by_subnet: dict[str, str],
    *,
    paired_names: set[str],
    removed_uuids: set[str],
    unpaired_old: int,
) -> list[str]:
    """Warn that ``restart_guests_on_renumber`` has no effect on an entry with no pair (#2133).

    Two cases, for an entry that sets the flag and has no pair:

    1. Its managed CIDR differs from its YAML CIDR and is still live, not being deleted: a
       chain or a swap.
    2. It is added under a name with no managed row while a deleted or blocked subnet has no
       pair: a renamed entry that declares no ``interface``, or a lone add beside an unrelated
       delete.

    Args:
        resources: The subnet entries in YAML.
        managed_subnets: The managed rows, or ``None``.
        existing_by_subnet: Live CIDR to UUID.
        paired_names: Names of the entries that have a pair.
        removed_uuids: UUIDs of the live subnets that are deleted or blocked.
        unpaired_old: How many deleted or blocked subnets have no pair.

    Returns:
        The sanitized warnings.
    """
    managed_cidr = {row.name: str(row.config.get("subnet", "")) for row in managed_subnets or []}
    warnings: list[str] = []
    for resource in resources:
        if not resource.config.get("restart_guests_on_renumber") or resource.name in paired_names:
            continue
        new_cidr = str(resource.config.get("subnet", ""))
        old_cidr = managed_cidr.get(resource.name)
        if old_cidr is not None:
            old_uuid = existing_by_subnet.get(old_cidr, "")
            applies = bool(old_cidr and old_cidr != new_cidr and old_uuid)
            applies = applies and old_uuid not in removed_uuids
        else:
            applies = unpaired_old > 0 and new_cidr not in existing_by_subnet
        if not applies:
            continue
        name = safe_name(resource.name, "(name hidden)")
        cidr = safe_name(new_cidr, "(subnet hidden)")
        warnings.append(
            f"kea subnet '{name}' ({cidr}): restart_guests_on_renumber has no effect on this "
            "change, because the entry could not be matched with the subnet it replaces; no "
            "guest will be rebooted. Keep the entry's name when changing its subnet, or see "
            "docs/guides/renumbering.md"
        )
    return warnings


# (YAML key, option_data wire key) for the comma-joined list options.
_OPTION_DATA_LIST_FIELDS: tuple[tuple[str, str], ...] = (
    ("dns_servers", "domain_name_servers"),
    ("routers", "routers"),
    ("ntp_servers", "ntp_servers"),
    ("domain_search", "domain_search"),
)


def _build_subnet_payload(resource: ResourceConfig) -> dict[str, Any]:
    """Build the wire-format payload sent to OPNsense for a DHCPv4 subnet.

    Mirrors the legacy terraform template (``kea_subnet.tf.j2``) field
    coverage. DHCP options (routers, DNS servers, NTP servers, domain
    search, domain name) go in a nested ``option_data`` dict, which is
    where the 26.1 subnet model keeps them; flat ``option_data_*`` keys
    are silently ignored (#1165).

    Args:
        resource: DHCPv4 subnet resource (validated upstream).

    Returns:
        Dict suitable for passing to ``service.add_dhcpv4_subnet`` /
        ``service.update_dhcpv4_subnet``.
    """
    config = resource.config
    subnet_data: dict[str, Any] = {
        "subnet": config.get("subnet"),
    }

    # ``interface`` is not sent (#2134). In YAML it names an interface Kea listens on (the
    # general ``interfaces`` list) and the one ``auto_collect`` takes the address from. The
    # model field of OPNsense 26.7 is something else: it binds the subnet to a shared
    # network and is rejected without a ``match_code``.

    # Pools is a newline-separated string of ranges. The legacy terraform
    # template accepted plain string entries (e.g., "198.51.100.10-198.51.100.99"),
    # not the dict-with-range shape DHCPv6 uses.
    if "pools" in config:
        pool_strings: list[str] = []
        for pool in config["pools"]:
            if isinstance(pool, dict) and "range" in pool:
                pool_strings.append(str(pool["range"]))
            else:
                pool_strings.append(str(pool))
        subnet_data["pools"] = "\n".join(pool_strings)

    if "valid_lifetime" in config:
        subnet_data["valid_lifetime"] = str(config["valid_lifetime"])
    if "description" in config:
        subnet_data["description"] = config["description"]

    if "match_client_id" in config:
        # The OPNsense model field is hyphenated; the YAML key is not (#2132).
        subnet_data["match-client-id"] = "1" if config["match_client_id"] else "0"
    if "auto_collect" in config:
        subnet_data["option_data_autocollect"] = "1" if config["auto_collect"] else "0"

    # Nested option_data — comma-joined strings for the list-valued options.
    option_data: dict[str, str] = {}
    for yaml_key, wire_key in _OPTION_DATA_LIST_FIELDS:
        if yaml_key in config:
            option_data[wire_key] = ",".join(config[yaml_key])
    if "domain_name" in config:
        option_data["domain_name"] = str(config["domain_name"])
    if option_data:
        subnet_data["option_data"] = option_data

    return subnet_data


# (YAML key, option_data wire key) of the options OPNsense auto-collect fills with the
# interface address.
_AUTO_COLLECT_FILLED: tuple[tuple[str, str], ...] = (
    ("routers", "routers"),
    ("dns_servers", "domain_name_servers"),
)

_NOT_STATIC: Final = "not-static"
_ConfigAddress = ipaddress.IPv4Interface | Literal["not-static"] | None


class _Unfilled:
    """Why an ``auto_collect`` subnet's options could not be filled, and which."""

    def __init__(self, reason: str, wire_keys: list[str]) -> None:
        self.reason = reason
        self.wire_keys = wire_keys


def _config_ipv4(assignment: ResourceConfig) -> _ConfigAddress:
    """Return the declared IPv4 of an interface assignment.

    Mirrors ``VirtualIPTopologyValidator._interface_network``. ``None`` means the YAML
    leaves the IPv4 block unmanaged; ``"not-static"`` means it is declared but not static
    (or malformed), so no address is known.
    """
    config: Any = assignment.config  # YAML may hold a non-mapping; guard below
    block = config.get("ipv4") if isinstance(config, dict) else None
    if block is None:
        return None
    if not isinstance(block, dict) or block.get("type") != "static":
        return _NOT_STATIC
    address = block.get("address")
    subnet = block.get("subnet")
    if not isinstance(address, str) or subnet is None or isinstance(subnet, bool):
        return _NOT_STATIC
    try:
        iface = ipaddress.ip_interface(f"{address}/{subnet}")
    except ValueError:
        return _NOT_STATIC
    if not isinstance(iface, ipaddress.IPv4Interface):
        return _NOT_STATIC
    return iface


class _InterfaceAddressResolver:
    """Find the static IPv4 address of the interface a Kea subnet is served on (#2001).

    The ``interfaces.assignments`` YAML is read first, since it holds the address the box
    has after the apply (renumbering); the live box is read only for an interface the YAML
    leaves unmanaged, once per resolver.
    """

    def __init__(
        self,
        assignments: list[ResourceConfig],
        live_rows: Callable[[], list[LiveInterfaceAssignment]],
    ) -> None:
        self._config = {a.name: _config_ipv4(a) for a in assignments}
        self._live_rows = live_rows
        self._live: dict[str, ipaddress.IPv4Interface | None] | None = None
        self._live_error: Exception | None = None

    def _live_addresses(self) -> dict[str, ipaddress.IPv4Interface | None]:
        """Return the live static address per interface, ``None`` when not static."""
        if self._live_error is not None:
            raise self._live_error
        if self._live is None:
            live: dict[str, ipaddress.IPv4Interface | None] = {}
            try:
                rows = self._live_rows()
            except Exception as exc:
                self._live_error = exc
                raise
            for row in rows:
                try:
                    mode, address, prefix = _project_live_ipv4(row)
                except ValueError:
                    live[row.identifier] = None
                    continue
                live[row.identifier] = (
                    ipaddress.IPv4Interface(f"{address}/{prefix}")
                    if mode == "static" and address and prefix is not None
                    else None
                )
            self._live = live
        return self._live

    def _by_name(self, name: str) -> tuple[ipaddress.IPv4Interface | None, str]:
        declared = self._config.get(name)
        if isinstance(declared, ipaddress.IPv4Interface):
            return declared, ""
        if declared == _NOT_STATIC:
            return None, f"interface '{name}' is not declared with a static IPv4 address"
        try:
            found = self._live_addresses().get(name)
        except Exception as exc:
            return None, f"live interfaces could not be read: {exc}"
        if found is None:
            return None, f"interface '{name}' has no static IPv4 address"
        return found, ""

    def _by_network(
        self, network: ipaddress.IPv4Network
    ) -> tuple[ipaddress.IPv4Interface | None, str]:
        def matches(candidates: list[ipaddress.IPv4Interface]) -> list[ipaddress.IPv4Interface]:
            return [c for c in candidates if network.subnet_of(c.network)]

        found = matches(
            [a for a in self._config.values() if isinstance(a, ipaddress.IPv4Interface)]
        )
        if not found:
            try:
                live = [a for a in self._live_addresses().values() if a is not None]
            except Exception as exc:
                return None, f"live interfaces could not be read: {exc}"
            found = matches(live)
        if len(found) > 1:
            return None, "more than one interface contains the subnet; set interface"
        if not found:
            return None, "no interface with a static IPv4 address contains the subnet"
        return found[0], ""

    def resolve(self, resource: ResourceConfig) -> tuple[str | None, str]:
        """Return ``(address, reason)``; ``address`` is None when it is not known."""
        try:
            network = ipaddress.IPv4Network(str(resource.config.get("subnet")), strict=False)
        except ValueError:
            return None, "the subnet is not an IPv4 CIDR"
        name = resource.config.get("interface")
        if name:
            iface, reason = self._by_name(str(name))
        else:
            iface, reason = self._by_network(network)
        if iface is None:
            return None, reason
        if iface.ip not in network:
            return None, f"the interface address is outside {network}"
        return str(iface.ip), ""


def _fill_auto_collected_options(
    resource: ResourceConfig,
    subnet_data: dict[str, Any],
    resolver: _InterfaceAddressResolver,
) -> _Unfilled | None:
    """Fill the options an ``auto_collect`` subnet leaves out with the interface address.

    OPNsense auto-collect writes the interface address into ``routers`` and
    ``domain_name_servers`` on a GUI save, but not on an API write (#2001). Mutates
    ``subnet_data["option_data"]``; an option the YAML sets is kept.

    Returns:
        ``None`` when nothing was missing or everything was filled, else an ``_Unfilled``
        naming the options left empty and why.
    """
    if resource.config.get("auto_collect") is not True:
        return None
    missing = [
        (yaml_key, wire_key)
        for yaml_key, wire_key in _AUTO_COLLECT_FILLED
        if yaml_key not in resource.config
    ]
    if not missing:
        return None
    address, reason = resolver.resolve(resource)
    if address is None:
        return _Unfilled(reason, [wire for _, wire in missing])
    option_data: dict[str, str] = subnet_data.setdefault("option_data", {})
    for _, wire_key in missing:
        option_data[wire_key] = address
    return None
