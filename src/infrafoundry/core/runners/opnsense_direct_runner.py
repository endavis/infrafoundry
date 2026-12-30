"""Direct-API runner for OPNsense components (ADR-0014).

This runner replaces the terraform/browningluke pipeline for components that
have migrated to the ``opnsense_openapi`` direct-API path. It implements the
ADR-0010 runner protocols (``Plannable``, ``Applyable``, ``Destroyable``,
``StateAware``) by delegating to component managers under
``infrafoundry.providers.opnsense.components``.

Components participate by declaring themselves in
``OPNsenseProvider.get_direct_api_resource_types()`` — the runner iterates
that dispatch table at plan/apply/destroy/get_resource_ids time. Adding a
new direct-API component is a one-entry change in the provider; no runner
edits are required.

The runner runs at ``priority = -10`` so that direct-API resources
(e.g., VLANs) are applied before any terraform-managed dependents within
the same provider. After #782, OPNsense itself has no terraform-managed
components left; the priority is retained for the cross-runner ordering
contract and for any future provider that introduces a terraform path
behind direct-API state.

Deletes are limited to the managed set (ADR-0018). The orchestrator and executor
read the objects InfraFoundry applied before from the state database and pass them
as ``managed_resources=``. A manager that declares ``DELETE_SCOPE`` deletes only
those, and a type whose last YAML entry was removed is still dispatched so its
managed objects go away. Live objects InfraFoundry never applied are left alone.
The orchestrator also dispatches the provider when the environment has no opnsense
YAML at all, if ``needs_managed_dispatch`` says managed objects remain (#1260).

A manager that declares ``SPLIT_DELETE_PHASE`` (every type that depends on another
table type: the kea managers, firewall rules, NAT, gateways, static routes and
virtual IPs, interface assignments) has its deletes run in a separate phase before any
adds, in reverse table order, so a child type such as reservations is deleted while its
parent subnet is still live (#1264, #1269). Interface assignments delete before their
VLAN (#1271). The forward pass then adds and updates only. ``destroy`` uses the same order.

A manager that reports ``moved_dhcp_clients`` (a renumbered Kea DHCPv4 subnet) or declares
``DHCP_LEASE_CHECK`` has both folded into the ``ApplyResult``; the orchestrator's DHCP client
step reads them (#2000).

A manager that declares ``CUTOVER`` (interface assignments) may change the address the run
connects through. ``apply`` asks it first (``find_cutover``, before any write, so a wrong
invocation fails with nothing changed), runs the delete phase and the forward pass without
that change, then ``apply_cutover`` (change the address, release ``--connect-address``, wait
for the configured address), then the types that declare ``AFTER_ADDRESS_CUTOVER`` (virtual
IPs, whose CARP address may sit in the new subnet), the finalization hooks and the
post-apply hook. A run that also updates the firmware must be split into two applies (#1903).

Drift detection (``DriftDetectable``, #2029) counts the changes of a read-only, add-only
plan: ``DriftDetector`` calls ``plan(add_only=True, read_only=True)`` and
``parse_plan_for_drift`` reads the counts from ``PlanResult["output"]``. A declared object
that is missing or different on the firewall is drift. A live managed object the YAML no
longer declares is not, because an add-only plan never deletes. A failed plan, such as an
unreachable firewall, is a check that failed, never "no drift".
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, override

import httpx
from rich.console import Console
from rich.markup import escape

from infrafoundry.core.approved_plan import plan_fingerprint, sorted_material
from infrafoundry.core.exceptions import ConnectionError as InfraConnectionError
from infrafoundry.core.exceptions import TimeoutError as InfraTimeoutError
from infrafoundry.core.exceptions import UnsupportedVersionError
from infrafoundry.core.managed_set import ManagedResources, ReleasedResource
from infrafoundry.core.plan_details import (
    DEFERRED_NOTE,
    clean_multiline,
    describe,
    render_changes,
)
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_instances import split_provider_id
from infrafoundry.core.result_types import (
    ApplyResult,
    DestroyResult,
    DriftInfo,
    MovedDhcpClient,
    PlanResult,
    drift_info_from_counts_plan,
)
from infrafoundry.core.runners.base_runner import BaseRunner
from infrafoundry.core.types import ResourceOutcome

logger = logging.getLogger(__name__)

_FIRMWARE_TYPE = "system.firmware"
# Types a fresh box needs before its firmware update: the gateway depends on its interface
# assignments, which depend on the VLANs (#1458).
_PRE_FIRMWARE_TYPES = ("interfaces.vlans", "interfaces.assignments", "routing.gateways")


def _diff_counts(diff: Any) -> dict[str, int]:
    """Count the adds, updates and deletes of one component's diff.

    A diff that is not empty but has none of the three (a manager whose ``is_empty``
    counts something else) counts as one update, so it can never read as no drift.

    Args:
        diff: A ``Diff``-like object exposing ``adds``/``updates``/``deletes`` lists.

    Returns:
        ``{"create": n, "update": n, "delete": n}``.
    """

    def size(name: str) -> int:
        value = getattr(diff, name, None)
        return len(value) if isinstance(value, list | tuple) else 0

    counts = {"create": size("adds"), "update": size("updates"), "delete": size("deletes")}
    if not diff.is_empty and not any(counts.values()):
        counts["update"] = 1
    return counts


# Ledger key for the HA sync a failed apply skipped; the next apply runs it with ``changed``.
POST_APPLY_PENDING = "post_apply_sync"


def _is_unreachable(exc: BaseException) -> bool:
    """Tell whether ``exc`` means the firewall cannot be reached (#2033).

    Args:
        exc: Exception a manager call or a reload raised.

    Returns:
        True for a transport failure, a timeout or a refused connection, where another call
        to the same box would wait for the same timeout again.
    """
    return isinstance(
        exc, httpx.TransportError | OSError | InfraConnectionError | InfraTimeoutError
    )


@dataclass
class _ReloadOutcome:
    """What ``_fire_finalization_hooks`` left: reloads still owed and their errors (#2033)."""

    outstanding: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)


class _BackupManagedSet(dict[str, list[ResourceConfig]]):
    """Managed rows of an HA backup, without the types its primary's config sync owns (#2152).

    The type tells ``_managed_kwargs`` to pass the rows to marker managers too, which then
    delete only what this firewall applied.
    """


@dataclass
class _HaScoped:
    """The dispatch table and managed rows of one run, after the HA sync scope (#2152)."""

    table: dict[str, type[Any]]
    managed: ManagedResources | None
    primary: str | None = None
    synced: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    release: list[ReleasedResource] = field(default_factory=list)


class _Deferred:
    """Marker returned when a type waits for the firmware update (#1458)."""


_DEFERRED = _Deferred()


@dataclass
class _ApplyTotals:
    """Counts and outcomes accumulated across the manager calls of one apply."""

    created: int = 0
    updated: int = 0
    deleted: int = 0
    outcomes: list[ResourceOutcome] = field(default_factory=list)
    released: list[ReleasedResource] = field(default_factory=list)
    hook_keys: set[str] = field(default_factory=set)
    moved_dhcp_clients: list[MovedDhcpClient] = field(default_factory=list)
    dhcp_lease_check: bool = False
    # Reload keys of components whose apply failed: possibly half written, so not fired.
    failed_hook_keys: set[str] = field(default_factory=set)
    # The firewall stopped answering, or the address cutover failed: no reload can work.
    reloads_unsafe: bool = False


class OPNsenseDirectRunner(BaseRunner):
    """Runner that drives OPNsense components via the direct-API path.

    The runner is dispatch-table driven: ``provider.get_direct_api_resource_types()``
    returns ``{type_name: ComponentManager}`` and each public method
    (``plan``/``apply``/``destroy``/``get_resource_ids``) iterates that
    table, filters resources by type, and delegates to the manager. New
    components opt in by adding a single entry to the provider's dispatch
    table; no runner code changes required.

    The provider must expose ``generate_opnsense_direct(resources)`` (a no-op
    is fine — see ``OPNsenseProvider.generate_opnsense_direct``) so the
    orchestrator's plan/apply dispatch loop selects this runner. Resource
    routing then happens inside each ``plan/apply/destroy`` method below by
    filtering ``resources`` on ``resource.type``.
    """

    _tool_name: str = "opnsense_direct"

    def __init__(self, console: Console | None = None) -> None:
        """Initialize OPNsense direct-API runner.

        Args:
            console: Rich console for output (creates default if None)
        """
        super().__init__(console)

    @property
    @override
    def tool_name(self) -> str:
        """Return the tool identifier used by the orchestrator dispatch loop."""
        return "opnsense_direct"

    @property
    @override
    def priority(self) -> int:
        """Run before terraform (priority 0) so direct-API VLANs apply first.

        The orchestrator sorts runners by priority before each phase; placing
        this runner at -10 keeps the cross-runner ordering contract stable.
        After #782, OPNsense has no terraform-managed components left, so
        the contract is currently inert for OPNsense — but future providers
        with mixed direct-API + terraform dispatch rely on the same priority.
        """
        return -10

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The direct-API runner is an IaC provisioner; it auto-runs in plan/apply."""
        return True

    @override
    def is_available(self) -> bool:
        """Return True if the ``opnsense_openapi`` package can be imported."""
        try:
            import opnsense_openapi  # noqa: F401  # availability probe only
        except ImportError:
            return False
        return True

    @override
    def initialize(self, working_dir: Path, **kwargs: Any) -> dict[str, Any]:
        """No-op initialization — the direct-API runner has nothing to provision.

        Args:
            working_dir: Provided for protocol compatibility with terraform's
                ``terraform init`` semantics; ignored here.
            **kwargs: Tool-specific options (ignored).

        Returns:
            Dict with success flag.
        """
        return {"success": True, "output": "no init required"}

    # ------------------------------------------------------------------
    # Provider-config helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _supports_direct_api(provider: ProviderBase) -> bool:
        """Return True if the provider opted into the direct-API dispatch path.

        Two conditions must hold:

        1. ``provider.name`` is ``opnsense`` or an instance ``opnsense@<firewall>`` (#1450) —
           direct-API runner is OPNsense-specific.
        2. ``generate_opnsense_direct`` is callable on the provider.

        The first check guards against the ``deployment_executor.apply_single_provider``
        path, which iterates every IaC runner against every provider (unlike
        the orchestrator's plan path, which gates on ``generate_<tool_name>``
        presence). The second check is the explicit opt-in marker per
        ADR-0014 §4 dispatch.
        """
        name = getattr(provider, "name", None)
        if not isinstance(name, str) or split_provider_id(name)[0] != "opnsense":
            return False
        return callable(getattr(provider, "generate_opnsense_direct", None))

    @staticmethod
    def _manager_kwargs(provider: ProviderBase) -> dict[str, Any]:
        """Return the extra manager kwargs a firewall instance needs (#1450).

        The primary ``opnsense`` provider passes nothing, so managers keep their
        ``provider_name="opnsense"`` default and the legacy call is unchanged.
        """
        name = getattr(provider, "name", None)
        if isinstance(name, str) and name != "opnsense":
            return {"provider_name": name}
        return {}

    def _label(self, provider: ProviderBase) -> str:
        """Return the output label: ``opnsense_direct`` or ``opnsense_direct[<firewall>]``.

        The bracket appears only when the provider reports a firewall label
        (``firewalls:`` declared); anything else, including a mock, gets the legacy label.
        """
        getter = getattr(provider, "firewall_label", None)
        env_name = getattr(provider, "_current_environment", None)
        if callable(getter) and isinstance(env_name, str) and env_name:
            firewall = getter(env_name)
            if isinstance(firewall, str) and firewall:
                # Escaped: Rich would read ``[fw-b]`` as a style tag and drop it.
                return escape(f"opnsense_direct[{firewall}]")
        return "opnsense_direct"

    @staticmethod
    def _resolve_env_name(provider: ProviderBase) -> str:
        """Return the active environment name from the provider.

        The orchestrator calls ``provider.set_environment(env_name)`` before
        runner dispatch; the env name is then exposed on the protected
        ``_current_environment`` attribute. We accept that coupling rather
        than threading the env through every protocol method.

        Raises:
            RuntimeError: If the provider has no active environment.
        """
        env_name = getattr(provider, "_current_environment", None)
        if not env_name:
            raise RuntimeError(
                "OPNsenseDirectRunner requires provider.set_environment(env_name) "
                "to be called before plan/apply/destroy."
            )
        return str(env_name)

    @staticmethod
    def _filter_by_type(
        resources: list[ResourceConfig],
        type_name: str,
        target_resources: list[str] | None,
    ) -> list[ResourceConfig]:
        """Pick out resources of a given type, optionally filtering by name.

        Args:
            resources: All provider resources for the current environment.
            type_name: ``ResourceConfig.type`` to keep
                (e.g., ``"interfaces.vlans"``).
            target_resources: Optional name filter (CLI ``--resource``).

        Returns:
            Matching ResourceConfig entries the runner should act on.
        """
        filtered = [r for r in resources if r.type == type_name]
        if target_resources:
            target_set = set(target_resources)
            filtered = [r for r in filtered if r.name in target_set]
        return filtered

    @staticmethod
    def _sibling_resources_for(
        manager_cls: type[Any],
        all_resources: list[ResourceConfig],
    ) -> list[ResourceConfig] | None:
        """Return the sibling-resource slice for a manager that opts in (#802).

        Managers that need cross-resource context at dispatch time (e.g.,
        the kea reservation managers needing the matching kea subnets to
        resolve ``subnet_ref`` to a CIDR) declare a class-level
        ``SIBLING_RESOURCE_TYPE: ClassVar[str | tuple[str, ...] | None]`` whose
        value is the dotted resource type (or a tuple of them, #790) to slice
        from ``all_resources``.

        Managers that don't declare the attribute return ``None`` here —
        the dispatch loops check for ``None`` before threading the
        ``sibling_resources`` kwarg, so existing managers keep their
        unchanged signatures.

        Args:
            manager_cls: The manager class registered in the dispatch
                table.
            all_resources: All provider resources for the active
                environment.

        Returns:
            The sibling slice (possibly empty if the type isn't present
            in YAML) or ``None`` when the manager doesn't opt in.
        """
        sibling_types = OPNsenseDirectRunner._sibling_types(manager_cls)
        if not sibling_types:
            return None
        return [r for r in all_resources if r.type in sibling_types]

    @staticmethod
    def _sibling_types(manager_cls: type[Any]) -> tuple[str, ...]:
        """Return the sibling resource types a manager declares (#802, #790).

        ``SIBLING_RESOURCE_TYPE`` is a type name, or a tuple of type names for a
        manager that resolves references into several types (the ACME certificate
        manager reads accounts, validations and actions).

        Args:
            manager_cls: The manager class registered in the dispatch table.

        Returns:
            The declared types; empty when the attribute is absent, empty or of
            another type.
        """
        declared = getattr(manager_cls, "SIBLING_RESOURCE_TYPE", None)
        if isinstance(declared, str):
            return (declared,) if declared else ()
        if (
            isinstance(declared, tuple)
            and declared
            and all(isinstance(t, str) and t for t in declared)
        ):
            return tuple(declared)
        return ()

    @staticmethod
    def _splits_deletes(manager_cls: type[Any]) -> bool:
        """Return True if a manager's deletes run in their own reverse-order phase (#1264).

        Uses ``is True`` because a plain ``MagicMock`` class returns a truthy mock for
        any attribute.

        Args:
            manager_cls: The manager class registered in the dispatch table.
        """
        return bool(getattr(manager_cls, "SPLIT_DELETE_PHASE", None) is True)

    @staticmethod
    def _has_cutover(manager_cls: type[Any]) -> bool:
        """Return True if a manager can change the address the run connects through (#1903).

        Uses ``is True`` because a plain ``MagicMock`` class returns a truthy mock for
        any attribute.
        """
        return bool(getattr(manager_cls, "CUTOVER", None) is True)

    @staticmethod
    def _after_cutover(manager_cls: type[Any]) -> bool:
        """Return True if a manager's type is applied after the address cutover (#1903)."""
        return bool(getattr(manager_cls, "AFTER_ADDRESS_CUTOVER", None) is True)

    def _dependent_kwargs(
        self,
        manager_cls: type[Any],
        resources: list[ResourceConfig],
        managed: ManagedResources | None,
    ) -> dict[str, Any]:
        """Build the dependent-resource kwargs for a manager that declares one (#1264).

        A kea subnet manager predicts, at plan time, which subnet deletes would orphan a
        reservation. It declares ``DEPENDENT_RESOURCE_TYPE`` and receives that type's
        YAML slice as ``dependent_resources``, plus the managed rows as
        ``managed_dependent_resources`` when it has a managed-set delete scope.

        Args:
            manager_cls: The manager class.
            resources: All provider resources for the environment.
            managed: Managed resources by type, or ``None``.

        Returns:
            The kwargs, empty for a manager without the marker.
        """
        dependent_type = getattr(manager_cls, "DEPENDENT_RESOURCE_TYPE", None)
        if not isinstance(dependent_type, str) or not dependent_type:
            return {}
        kwargs: dict[str, Any] = {
            "dependent_resources": [r for r in resources if r.type == dependent_type]
        }
        if managed is not None and self._delete_scope(manager_cls) == "managed_set":
            kwargs["managed_dependent_resources"] = list(managed.get(dependent_type, []))
        return kwargs

    @staticmethod
    def _delete_scope(manager_cls: type[Any]) -> str | None:
        """Return how a manager limits its deletes, or ``None`` if it does not opt in (#1256).

        Managers declare a class-level ``DELETE_SCOPE: ClassVar[str]``:

        - ``"managed_set"``: deletes only live objects InfraFoundry applied
          before. The runner passes ``managed_resources=`` to the manager.
        - ``"marker"``: the engine already deletes only objects carrying
          InfraFoundry's marker, so no managed set is needed.

        Args:
            manager_cls: The manager class registered in the dispatch table.

        Returns:
            ``"managed_set"``, ``"marker"`` or ``None``.
        """
        scope = getattr(manager_cls, "DELETE_SCOPE", None)
        if scope in ("managed_set", "marker"):
            return str(scope)
        return None

    def needs_managed_dispatch(
        self, provider: ProviderBase, managed_resources: ManagedResources
    ) -> bool:
        """Return True if managed objects need deleting though no YAML remains (#1260).

        Args:
            provider: Provider with no resources in the environment's YAML.
            managed_resources: Managed resources by type.

        Returns:
            True if some type with a delete scope has managed rows.
        """
        if not self._supports_direct_api(provider):
            return False
        table = self._resolve_dispatch_table(provider)
        return bool(
            self._types_to_dispatch(table, [], None, add_only=False, managed=managed_resources)
        )

    def _types_to_dispatch(
        self,
        dispatch_table: dict[str, type[Any]],
        resources: list[ResourceConfig],
        target_resources: list[str] | None,
        *,
        add_only: bool,
        managed: ManagedResources | None,
    ) -> list[tuple[str, type[Any], list[ResourceConfig]]]:
        """Pick the types to dispatch, with the YAML resources each one gets.

        A type with YAML entries is always dispatched. A type without any is
        dispatched only to delete what InfraFoundry managed (#1256): the run
        has a managed set, is not add-only, and the manager has a delete scope
        and managed rows. Everything else is skipped, so unmanaged objects of
        an unreferenced type are never touched.

        Args:
            dispatch_table: Provider dispatch table.
            resources: All provider resources for the environment.
            target_resources: Optional name filter.
            add_only: Whether deletes are suppressed (filtered runs are add-only).
            managed: Managed resources by type, or ``None`` when the caller
                did not supply any (legacy behaviour).

        Returns:
            ``(type_name, manager_class, typed_resources)`` in table order.
        """
        selected: list[tuple[str, type[Any], list[ResourceConfig]]] = []
        for type_name, manager_cls in dispatch_table.items():
            typed = self._filter_by_type(resources, type_name, target_resources)
            if typed:
                selected.append((type_name, manager_cls, typed))
                continue
            if managed is None or add_only or self._delete_scope(manager_cls) is None:
                continue
            if managed.get(type_name):
                selected.append((type_name, manager_cls, []))
        return selected

    def _managed_kwargs(
        self,
        type_name: str,
        manager_cls: type[Any],
        managed: ManagedResources | None,
    ) -> dict[str, Any]:
        """Build the managed-set kwargs for a manager that opted in (#1256).

        Args:
            type_name: Resource type being dispatched.
            manager_cls: The manager class.
            managed: Managed resources by type, or ``None``.

        Returns:
            ``managed_resources`` (and ``managed_sibling_resources`` for a
            manager with a sibling type) for ``"managed_set"`` managers;
            otherwise an empty dict.
        """
        scope = self._delete_scope(manager_cls)
        if managed is None or scope is None:
            return {}
        if scope == "marker":
            if not isinstance(managed, _BackupManagedSet):
                return {}
            return {"managed_resources": list(managed.get(type_name, []))}
        kwargs: dict[str, Any] = {"managed_resources": list(managed.get(type_name, []))}
        sibling_types = self._sibling_types(manager_cls)
        if sibling_types:
            kwargs["managed_sibling_resources"] = [
                row for sibling_type in sibling_types for row in managed.get(sibling_type, [])
            ]
        return kwargs

    def _apply_ha_scope(
        self,
        provider: ProviderBase,
        env_name: str,
        dispatch_table: dict[str, type[Any]],
        managed: ManagedResources | None,
    ) -> _HaScoped:
        """Take the types the primary's config sync owns out of this run (#2152).

        Asks the provider's duck-typed ``ha_sync_scope(env_name)`` hook. A firewall that is
        nobody's ``ha_backup`` (or a provider without the hook) is returned unchanged. On a
        backup, the synced types leave the dispatch table, the managed rows of synced and
        unknown types are dropped from the managed set (so nothing of them is deleted), and
        the rows of synced types are listed for release.

        Args:
            provider: OPNsense provider instance.
            env_name: Active environment name.
            dispatch_table: The provider's direct-API dispatch table.
            managed: Managed rows by type, or ``None``.

        Returns:
            The narrowed table and managed set with what was skipped and released.

        Raises:
            Exception: Whatever the hook raises; the caller fails the run.
        """
        hook = getattr(provider, "ha_sync_scope", None)
        scope = hook(env_name) if callable(hook) else None
        if not isinstance(scope, dict):
            return _HaScoped(dispatch_table, managed)
        synced_map = scope.get("synced")
        unknown_list = scope.get("unknown")
        synced_types = set(synced_map) if isinstance(synced_map, dict) else set()
        unknown_types = (
            {str(t) for t in unknown_list}
            if isinstance(unknown_list, list | set | tuple)
            else set()
        )
        table = {t: c for t, c in dispatch_table.items() if t not in synced_types}
        rows: dict[str, list[ResourceConfig]] = {}
        release: list[ReleasedResource] = []
        for type_name, type_rows in (managed or {}).items():
            if type_name in synced_types:
                seen: set[str] = set()
                for row in type_rows:
                    if row.name not in seen:
                        seen.add(row.name)
                        release.append({"resource_type": type_name, "name": row.name})
            elif type_name not in unknown_types:
                rows[type_name] = list(type_rows)
        return _HaScoped(
            table=table,
            managed=_BackupManagedSet(rows),
            primary=str(scope.get("primary", "")) or None,
            synced=sorted(t for t in dispatch_table if t in synced_types),
            unknown=sorted(t for t in dispatch_table if t in unknown_types),
            release=release,
        )

    def _print_ha_scope(self, provider: ProviderBase, scoped: _HaScoped) -> None:
        """Say which types the HA primary's config sync owns and were skipped (#2152)."""
        label = self._label(provider)
        primary = escape(scoped.primary or "the primary")
        if scoped.synced:
            self.console.print(
                f"  [dim]{label}: skipped, config sync from {primary} owns: "
                f"{escape(', '.join(scoped.synced))}[/dim]"
            )
        if scoped.unknown:
            self.console.print(
                f"  [yellow]{label}: {primary} declares no readable sync_items, so nothing is "
                f"deleted of: {escape(', '.join(scoped.unknown))}. Declare sync_items on "
                f"{primary} ([] if nothing is synced)[/yellow]"
            )

    @staticmethod
    def _released_for(
        type_name: str,
        manager_cls: type[Any],
        resources: list[ResourceConfig],
        managed: ManagedResources | None,
        unresolved: set[str] | None = None,
    ) -> list[ReleasedResource]:
        """List managed names of a type that left YAML (#1256).

        Called after a full-mode apply of the type succeeded, so the engine
        has deleted them (or found them already gone). Names in ``unresolved`` are
        managed rows whose key the manager could not derive (fail closed); they stay
        managed so the next run retries them and warns again.

        Args:
            type_name: Resource type just applied.
            manager_cls: The manager class.
            resources: All provider resources for the environment.
            managed: Managed resources by type, or ``None``.
            unresolved: Managed names the manager reported it could not resolve.

        Returns:
            One entry per managed name that is no longer in YAML and was resolved.
        """
        if managed is None or OPNsenseDirectRunner._delete_scope(manager_cls) is None:
            return []
        yaml_names = {r.name for r in resources if r.type == type_name}
        blocked = unresolved or set()
        seen: set[str] = set()
        released: list[ReleasedResource] = []
        for row in managed.get(type_name, []):
            if row.name in yaml_names or row.name in seen or row.name in blocked:
                continue
            seen.add(row.name)
            released.append({"resource_type": type_name, "name": row.name})
        return released

    @staticmethod
    def _filter_vlans(
        resources: list[ResourceConfig],
        target_resources: list[str] | None,
    ) -> list[ResourceConfig]:
        """Pick out the VLAN resources, optionally filtering by name.

        Thin compatibility wrapper around ``_filter_by_type`` retained
        because existing callers and tests reach for the VLAN-specific
        helper directly.

        Args:
            resources: All provider resources for the current environment.
            target_resources: Optional name filter (CLI ``--resource``).

        Returns:
            VLAN ResourceConfig entries the runner should act on.
        """
        return OPNsenseDirectRunner._filter_by_type(resources, "interfaces.vlans", target_resources)

    @staticmethod
    def _resolve_dispatch_table(provider: ProviderBase) -> dict[str, type[Any]]:
        """Return the provider's direct-API dispatch table or an empty dict.

        Centralizes the ``getattr`` + callable check so each method body
        stays readable. If the provider doesn't expose
        ``get_direct_api_resource_types``, the runner treats it as having
        no direct-API components — a safe default.
        """
        getter = getattr(provider, "get_direct_api_resource_types", None)
        if not callable(getter):
            return {}
        table = getter()
        if not isinstance(table, dict):
            return {}
        return table

    @staticmethod
    def _load_provider_resources(provider: ProviderBase) -> list[ResourceConfig]:
        """Read the provider's resources for the active environment.

        The runner needs the resource list at plan/apply time; the
        orchestrator does not pass it to runner methods directly. Mirroring
        the resource load path in ``orchestrator_workflows.py``, we go
        through ``ConfigManager`` to retrieve the resolved resource list for
        this provider.

        Returns an empty list rather than raising if the provider's
        ``config_dir`` isn't a real path (defensive against unit tests that
        substitute ``Mock()`` providers).
        """
        from pathlib import Path

        from infrafoundry.core.config import ConfigManager

        env_name = OPNsenseDirectRunner._resolve_env_name(provider)
        config_dir = getattr(provider, "config_dir", None)
        if not isinstance(config_dir, Path):
            logger.debug("OPNsenseDirectRunner: provider.config_dir is not a Path; skipping load")
            return []
        config_manager = ConfigManager(config_dir)
        env_config = config_manager.load_environment(env_name)
        if not env_config:
            return []

        # Load the whole environment, as the orchestrator does, and keep this
        # provider's resources. get_all_resources(env, provider) reads only
        # envs/<env>/<provider>/ and resource-centric files, so it missed
        # opnsense resources declared in other providers' packages, such as a
        # proxmox blueprint's DHCP reservations (#1128).
        return [
            resource
            for resource in config_manager.get_all_resources_all_providers(env_name)
            if resource.provider == provider.name
        ]

    # ------------------------------------------------------------------
    # Plannable / Applyable / Destroyable / StateAware
    # ------------------------------------------------------------------

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Compute a diff between desired YAML state and live OPNsense state.

        Iterates ``provider.get_direct_api_resource_types()`` and dispatches
        each registered component manager's ``plan``. Aggregates per-type
        results into a single ``PlanResult``: ``has_changes`` is True if any
        component reports changes; ``changes_summary`` concatenates each
        component's summary line.

        Args:
            provider: OPNsense provider instance (env must be set).
            **kwargs: Runner options:
                - target_resources: Optional list of resource names to scope to.
                - add_only: If True, suppress deletes (ADR-0014 §5).
                - managed_resources: Managed rows by type from the state
                  database (ADR-0018). Managers with a delete scope delete
                  only these; a type with no YAML entries is dispatched when
                  it has managed rows. ``None`` keeps the legacy behaviour.
                - verbose: If True, the plan details list every changed resource and
                  field instead of at most 20 resources per action (#2080).
                - read_only: If True (drift runs, #2029), a manager that would start a
                  job on the box to plan (``system.firmware`` with ``update: true``)
                  reads the cached result instead. Every plan reads only; this only
                  avoids that job. What a drift run cannot check fails the plan: a
                  firmware update the cached status cannot answer, and a type that
                  would wait for the firmware update.
                - skip_firmware_update: If True (drift remediation), a firmware update
                  the YAML asks for is not planned: the run says so, nothing waits for
                  the update, and a type the box cannot serve fails as it does without
                  an update.

        Returns:
            PlanResult with a human-readable changes summary. ``output`` is the JSON
            counts ``{"create": n, "update": n, "delete": n}`` that
            :meth:`parse_plan_for_drift` reads.
        """
        if not self._supports_direct_api(provider):
            return PlanResult(success=True, has_changes=False, changes_summary="No changes")

        dispatch_table = self._resolve_dispatch_table(provider)
        if not dispatch_table:
            return PlanResult(success=True, has_changes=False, changes_summary="No changes")

        env_name = self._resolve_env_name(provider)
        target_resources = kwargs.get("target_resources")
        # A filtered run hands each manager only the targeted resources, and the
        # managers reconcile fully, so anything else live would be deleted.
        # Scope the run to the targets by suppressing deletes (#1128).
        add_only = bool(kwargs.get("add_only", False)) or bool(target_resources)

        resources = self._load_provider_resources(provider)
        try:
            scoped = self._apply_ha_scope(
                provider, env_name, dispatch_table, kwargs.get("managed_resources")
            )
        except Exception as exc:
            logger.exception("opnsense_direct HA sync scope failed")
            return PlanResult(success=False, error=f"HA sync scope: {exc}")
        managed: ManagedResources | None = scoped.managed
        self._print_ha_scope(provider, scoped)
        selected = self._types_to_dispatch(
            scoped.table, resources, target_resources, add_only=add_only, managed=managed
        )

        # Reject resource types the box's OPNsense version cannot serve before
        # any manager touches the box (#1239). ``apply`` runs plan first. Types
        # dispatched only to delete managed objects are checked too (#1256).
        types_in_scope = [type_name for type_name, _, _ in selected]
        skip_update = bool(kwargs.get("skip_firmware_update", False))
        read_only = bool(kwargs.get("read_only", False))
        verbose = bool(kwargs.get("verbose", False))
        self._note_skipped_update(provider, selected, skip_update)
        update_run = self._firmware_update_requested(selected) and not skip_update
        deferred: set[str] = set()
        if types_in_scope:
            support_errors = self._check_endpoint_support(provider, env_name, types_in_scope)
            if support_errors:
                # With a firmware update in the run, a type the box cannot serve yet waits
                # for the update instead of failing the whole plan (#1458).
                unsupported = (
                    self._unsupported_by_type(provider, env_name, types_in_scope)
                    if update_run
                    else {}
                )
                if not unsupported or _FIRMWARE_TYPE in unsupported:
                    return PlanResult(success=False, error="\n".join(support_errors))
                deferred = set(unsupported)
                if read_only:
                    return PlanResult(
                        success=False,
                        error=(
                            "not checked: "
                            + ", ".join(sorted(deferred))
                            + " can only be planned after the firmware update that "
                            "system.firmware update: true runs first; run infra apply "
                            "to update, then check again"
                        ),
                    )

        any_changes = False
        summary_parts: list[str] = []
        counts = {"create": 0, "update": 0, "delete": 0}
        label = self._label(provider)
        plan_key: bytes | None = kwargs.get("plan_key")
        material: list[dict[str, Any]] = []

        for type_name, manager_cls, typed_resources in selected:
            if type_name in deferred:
                self._note_deferred(type_name, label, summary_parts)
                continue
            manager = manager_cls(provider.config_dir)
            sibling_resources = self._sibling_resources_for(manager_cls, resources)
            extra_kwargs: dict[str, Any] = self._managed_kwargs(type_name, manager_cls, managed)
            if sibling_resources is not None:
                extra_kwargs["sibling_resources"] = sibling_resources
            extra_kwargs.update(self._dependent_kwargs(manager_cls, resources, managed))
            extra_kwargs.update(self._manager_kwargs(provider))
            if getattr(manager_cls, "UPDATE_AWARE", False) is True:
                extra_kwargs["read_only"] = read_only
                extra_kwargs["skip_update"] = skip_update
            try:
                diff = manager.plan(env_name, typed_resources, add_only=add_only, **extra_kwargs)
            except UnsupportedVersionError as exc:
                if not update_run or type_name == _FIRMWARE_TYPE:
                    logger.exception("opnsense_direct %s plan failed", type_name)
                    return PlanResult(success=False, error=str(exc))
                self._note_deferred(type_name, label, summary_parts)
                continue
            except Exception as exc:
                logger.exception("opnsense_direct %s plan failed", type_name)
                return PlanResult(success=False, error=str(exc))

            type_summary = self._format_plan_summary(type_name, diff, add_only=add_only)
            summary_parts.append(type_summary)
            self.console.print(f"  [dim]{label}: {type_summary}[/dim]")
            self._print_changes(type_name, diff, verbose=verbose)
            self._print_warnings(getattr(diff, "warnings", None), label)
            if plan_key is not None:
                try:
                    material.append(self._diff_material(type_name, diff))
                except TypeError as exc:
                    logger.exception("opnsense_direct %s plan cannot be fingerprinted", type_name)
                    return PlanResult(
                        success=False,
                        error=f"{type_name}: the plan cannot be fingerprinted ({exc})",
                    )

            if not diff.is_empty:
                any_changes = True
                for key, count in _diff_counts(diff).items():
                    counts[key] += count

        if not summary_parts:
            self.console.print(f"  [dim]{label}: no direct-API resources to plan[/dim]")
            result = PlanResult(success=True, has_changes=False, changes_summary="No changes")
        else:
            result = PlanResult(
                success=True,
                has_changes=any_changes,
                changes_summary=" | ".join(summary_parts),
                output=json.dumps(counts),
            )
        if plan_key is not None:
            result["fingerprint"] = plan_fingerprint(
                plan_key,
                {"add_only": add_only, "deferred": sorted(deferred), "types": material},
            )
        if not read_only and self._reconciles_leases(selected):
            self._reconcile_lease_subnets(provider, env_name, fix=False)
        return result

    @staticmethod
    def _diff_material(type_name: str, diff: Any) -> dict[str, Any]:
        """Return what one component's diff would write, for the plan's fingerprint (#2083).

        The adds, updates and deletes (each in a stable order), the printed changes with the
        changed field names and old values, the cutover note and ``approved_values``, the
        unredacted desired values of a singleton whose diff shows them redacted. Raw live rows
        are left out (a dataclass field named ``raw``): they carry counters and status that
        change on their own.

        Raises:
            TypeError: If an entry holds a type with no stable form.
        """

        def entries(name: str) -> list[Any]:
            value = getattr(diff, name, None)
            return sorted_material(value) if isinstance(value, list | tuple) else []

        changes: list[Any] = []
        if not (getattr(diff, "read_only", False) or diff.is_empty):
            changes = sorted_material(describe(diff, type_name))
        cutover_note = getattr(diff, "cutover_note", None)
        return {
            "type": type_name,
            "adds": entries("adds"),
            "updates": entries("updates"),
            "deletes": entries("deletes"),
            "changes": changes,
            "cutover_note": cutover_note if isinstance(cutover_note, str) else None,
            "approved_values": getattr(diff, "approved_values", None),
        }

    def parse_plan_for_drift(self, plan_result: PlanResult) -> DriftInfo:
        """Count the changes of a plan run add-only, from its structured output (#2029).

        A failed plan, for example a firewall that cannot be reached, is a failed check
        (``parsed`` False), never "no drift".

        Args:
            plan_result: Result of :meth:`plan`.

        Returns:
            The drift information.
        """
        return drift_info_from_counts_plan(plan_result)

    def _check_endpoint_support(
        self,
        provider: ProviderBase,
        env_name: str,
        resource_types: list[str],
        *,
        print_warnings: bool = True,
    ) -> list[str]:
        """Ask the provider whether the box's version serves the types' endpoints (#1239).

        Reads the optional duck-typed ``check_endpoint_support`` hook; a provider
        without it, or a hook that does not return ``{"errors": [...], "warnings":
        [...]}``, is treated as having nothing to report.

        Args:
            provider: Provider being planned.
            env_name: Active environment name.
            resource_types: Resource types that have resources in scope.
            print_warnings: Whether to print the hook's warnings.

        Returns:
            The error messages; warnings are printed unless ``print_warnings`` is False.
        """
        hook = getattr(provider, "check_endpoint_support", None)
        if not callable(hook):
            return []
        result = hook(env_name, resource_types)
        if not isinstance(result, dict):
            return []
        errors = result.get("errors")
        warnings = result.get("warnings")
        if print_warnings and isinstance(warnings, list):
            for warning in warnings:
                self.console.print(f"  [yellow]{self._label(provider)}: {warning}[/yellow]")
        if isinstance(errors, list) and all(isinstance(e, str) for e in errors):
            return list(errors)
        return []

    @staticmethod
    def _firmware_update_requested(
        selected: list[tuple[str, type[Any], list[ResourceConfig]]],
    ) -> bool:
        """Whether ``system.firmware`` with ``update: true`` is in the run (#1458)."""
        for type_name, _, typed in selected:
            if type_name != _FIRMWARE_TYPE:
                continue
            for resource in typed:
                value = resource.config.get("update")
                if isinstance(value, str):
                    if value.strip() not in ("", "0", "false", "False", "no", "No", "off"):
                        return True
                elif value:
                    return True
        return False

    def _note_skipped_update(
        self,
        provider: ProviderBase,
        selected: list[tuple[str, type[Any], list[ResourceConfig]]],
        skip_update: bool,
    ) -> None:
        """Say that a firmware update the YAML asks for is not run in this run (#2029)."""
        if skip_update and self._firmware_update_requested(selected):
            self.console.print(
                f"  [yellow]{self._label(provider)}: system.firmware update: true skipped in "
                "this run (drift remediation never updates firmware); the rest of "
                "system.firmware is applied. Run infra apply to update.[/yellow]"
            )

    @staticmethod
    def _forward_order(
        selected: list[tuple[str, type[Any], list[ResourceConfig]]], update_run: bool
    ) -> list[tuple[str, type[Any], list[ResourceConfig]]]:
        """Order the forward pass of ``apply`` (#1458).

        Args:
            selected: Dispatched types in table order.
            update_run: Whether ``system.firmware`` has ``update: true`` in the run.

        Returns:
            ``selected`` unchanged without a firmware update. With one, the pre-firmware
            types (VLANs, assignments, gateways) first, then ``system.firmware``, then every
            other type in table order.
        """
        if not update_run:
            return selected
        by_name = {entry[0]: entry for entry in selected}
        head = [by_name[name] for name in (*_PRE_FIRMWARE_TYPES, _FIRMWARE_TYPE) if name in by_name]
        first = {entry[0] for entry in head}
        return head + [entry for entry in selected if entry[0] not in first]

    def _unsupported_by_type(
        self, provider: ProviderBase, env_name: str, resource_types: list[str]
    ) -> dict[str, list[str]]:
        """Split the endpoint-support errors by the type they belong to (#1458).

        Args:
            provider: Provider being planned.
            env_name: Active environment name.
            resource_types: Types in scope.

        Returns:
            Error messages by type, only for the types the box cannot serve.
        """
        unsupported: dict[str, list[str]] = {}
        for type_name in resource_types:
            errors = self._check_endpoint_support(
                provider, env_name, [type_name], print_warnings=False
            )
            if errors:
                unsupported[type_name] = errors
        return unsupported

    def _note_deferred(self, type_name: str, label: str, summary_parts: list[str]) -> None:
        """Record that a type waits for the firmware update (#1458)."""
        note = f"{type_name}: {DEFERRED_NOTE}"
        summary_parts.append(note)
        self.console.print(f"  [dim]{label}: {note}[/dim]")

    @staticmethod
    def _format_plan_summary(type_name: str, diff: Any, *, add_only: bool) -> str:
        """Render a one-line plan summary for a single component's diff.

        Args:
            type_name: Resource type name (e.g., ``"interfaces.vlans"``).
            diff: A ``Diff``-like object exposing ``adds``/``updates``/
                ``deletes``/``locked`` lists. Read-only components may
                supply additional attributes (e.g., ``read_only``,
                ``message``) which are surfaced verbatim when present.
            add_only: Whether the runner is in add-only mode.

        Returns:
            Human-readable summary line; downstream code joins these with
            " | " for the aggregate ``PlanResult``.
        """
        if getattr(diff, "read_only", False):
            note = getattr(diff, "message", "read-only")
            return f"{type_name}: {note}"
        summary = (
            f"{type_name}: {len(diff.adds)} to add, {len(diff.updates)} to update, "
            f"{len(diff.deletes)} to delete, {len(diff.locked)} locked."
        )
        unmanaged = getattr(diff, "unmanaged", None)
        if isinstance(unmanaged, list) and unmanaged:
            summary = summary[:-1] + f", {len(unmanaged)} unmanaged (kept)."
        blocked = getattr(diff, "blocked", None)
        if isinstance(blocked, list) and blocked:
            summary = summary[:-1] + f", {len(blocked)} blocked (kept)."
        if add_only:
            summary += " (add-only mode)"
        cutover_note = getattr(diff, "cutover_note", None)
        if isinstance(cutover_note, str):
            summary += f" {cutover_note}"
        return summary

    def apply(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Apply direct-API changes for managed components.

        Iterates ``provider.get_direct_api_resource_types()`` and dispatches
        each registered component manager's ``apply``. Aggregates counts
        and ``resource_outcomes`` across types into a single ``ApplyResult``.

        Args:
            provider: OPNsense provider instance (env must be set).
            auto_approve: Always treated as True (the diff engine is the gate).
            **kwargs: Runner options:
                - target_resources: Optional list of resource names.
                - add_only: If True, suppress deletes.
                - managed_resources: Managed rows by type, as for ``plan``
                  (ADR-0018).
                - skip_firmware_update: If True (drift remediation, #2029), no firmware
                  check or update is started, the run says so, and the rest of
                  ``system.firmware`` (plugins, settings) is applied. A type the box
                  cannot serve fails instead of waiting for the update.
                - pending_reloads: Reload keys an earlier failed apply left owed (#2033).

        After the finalization hooks, a provider that exposes
        ``post_apply_hook(env_name, changed)`` has it called once (#1390). It runs
        only when every component and every reload succeeded, never on ``plan``, and its
        errors fail the apply. When a component fails, the hooks of the components that
        were written still run and the apply fails with the original error first; what
        did not run is returned as ``pending_reloads`` and handed back as the
        ``pending_reloads`` keyword on the next apply (#2033, see ``_finish``).

        Returns:
            ApplyResult with resource counts and a ``resource_outcomes`` list
            for downstream lifecycle event firing.
        """
        if not self._supports_direct_api(provider):
            return self._empty_apply_result()

        dispatch_table = self._resolve_dispatch_table(provider)
        if not dispatch_table:
            return self._empty_apply_result()

        env_name = self._resolve_env_name(provider)
        target_resources = kwargs.get("target_resources")
        # A filtered run hands each manager only the targeted resources, and the
        # managers reconcile fully, so anything else live would be deleted.
        # Scope the run to the targets by suppressing deletes (#1128).
        add_only = bool(kwargs.get("add_only", False)) or bool(target_resources)

        resources = self._load_provider_resources(provider)
        try:
            scoped = self._apply_ha_scope(
                provider, env_name, dispatch_table, kwargs.get("managed_resources")
            )
        except Exception as exc:
            logger.exception("opnsense_direct HA sync scope failed")
            failed = self._empty_apply_result()
            failed["success"] = False
            failed["error"] = f"HA sync scope: {exc}"
            return failed
        managed: ManagedResources | None = scoped.managed
        self._print_ha_scope(provider, scoped)
        selected = self._types_to_dispatch(
            scoped.table, resources, target_resources, add_only=add_only, managed=managed
        )

        totals = _ApplyTotals()
        if not add_only:
            # Rows of types the primary's sync owns are not this firewall's: release them
            # without touching the box.
            totals.released.extend(scoped.release)
        any_dispatched = bool(selected)
        # Reloads an earlier failed apply left owed (#2033), read from the state ledger.
        raw_pending = kwargs.get("pending_reloads")
        pending_in: set[str] = (
            {str(key) for key in raw_pending}
            if isinstance(raw_pending, list | set | tuple)
            else set()
        )

        def fail(message: str) -> ApplyResult:
            return self._finish(
                provider,
                env_name,
                totals,
                pending_in,
                error=message,
                any_dispatched=any_dispatched,
                reconcile_leases=False,
            )

        # A change to the address this run connects through is checked before any write,
        # then applied after the forward pass (#1903).
        pending_cutover: list[tuple[str, type[Any], list[ResourceConfig]]] = []
        for type_name, manager_cls, typed_resources in selected:
            if not (self._has_cutover(manager_cls) and typed_resources):
                continue
            try:
                found = manager_cls(provider.config_dir).find_cutover(
                    env_name,
                    typed_resources,
                    add_only=add_only,
                    **self._managed_kwargs(type_name, manager_cls, managed),
                    **self._manager_kwargs(provider),
                )
            except Exception as exc:
                logger.exception("opnsense_direct %s cutover check failed", type_name)
                totals.reloads_unsafe = _is_unreachable(exc)
                return fail(str(exc))
            if found is not None:
                pending_cutover.append((type_name, manager_cls, typed_resources))
        skip_update = bool(kwargs.get("skip_firmware_update", False))
        self._note_skipped_update(provider, selected, skip_update)
        if pending_cutover and self._firmware_update_requested(selected) and not skip_update:
            # A firmware update can reboot the box mid-run; keep it out of a cutover run.
            # It runs on the next apply, which no longer carries the address change.
            selected = [entry for entry in selected if entry[0] != _FIRMWARE_TYPE]
            self.console.print(
                f"  [yellow]{self._label(provider)}: system.firmware skipped in this run "
                "because of the management address cutover; it runs on the next apply"
                "[/yellow]"
            )
        # A firmware update in the run lets a type the box cannot serve yet wait: it is
        # applied after every other type, so after system.firmware, and fails with its
        # normal error only if the box still cannot serve it (#1458).
        update_run = self._firmware_update_requested(selected) and not skip_update
        deferred: dict[str, tuple[type[Any], list[ResourceConfig]]] = {}
        if update_run:
            in_scope = [type_name for type_name, _, _ in selected]
            if self._check_endpoint_support(provider, env_name, in_scope, print_warnings=False):
                unsupported = self._unsupported_by_type(provider, env_name, in_scope)
                if _FIRMWARE_TYPE in unsupported:
                    return fail("\n".join(unsupported[_FIRMWARE_TYPE]))
                for type_name, manager_cls, typed_resources in selected:
                    if type_name in unsupported:
                        deferred[type_name] = (manager_cls, typed_resources)
                        self._note_deferred(type_name, self._label(provider), [])

        after_cutover: list[tuple[str, type[Any], list[ResourceConfig]]] = []

        # Deletes of types that split them run first, in reverse table order, so a
        # child (reservations) is deleted while its parent (subnets) is still live;
        # the forward pass below then only adds and updates them (#1264). Add-only and
        # filtered runs have no deletes and make one add-only call as before.
        two_phase = not add_only

        def run_deletes(
            type_name: str,
            manager_cls: type[Any],
            typed_resources: list[ResourceConfig],
            defer: bool = True,
        ) -> str | _Deferred | None:
            if not self._splits_deletes(manager_cls):
                return None
            return self._apply_one(
                provider,
                env_name,
                auto_approve,
                type_name,
                manager_cls,
                typed_resources,
                resources,
                managed,
                totals,
                add_only=False,
                deletes_only=True,
                release=True,
                defer_unsupported=defer and update_run and type_name != _FIRMWARE_TYPE,
                skip_update=skip_update,
            )

        def run_forward(
            type_name: str,
            manager_cls: type[Any],
            typed_resources: list[ResourceConfig],
            defer: bool = True,
        ) -> str | _Deferred | None:
            splits = two_phase and self._splits_deletes(manager_cls)
            if splits and not typed_resources:
                return None  # only had managed rows to delete, done in the first phase
            return self._apply_one(
                provider,
                env_name,
                auto_approve,
                type_name,
                manager_cls,
                typed_resources,
                resources,
                managed,
                totals,
                add_only=add_only or splits,
                deletes_only=False,
                release=not add_only and not splits,
                defer_unsupported=defer and update_run and type_name != _FIRMWARE_TYPE,
                skip_update=skip_update,
            )

        if two_phase:
            for type_name, manager_cls, typed_resources in reversed(selected):
                if type_name in deferred:
                    continue
                outcome = run_deletes(type_name, manager_cls, typed_resources)
                if isinstance(outcome, _Deferred):
                    deferred[type_name] = (manager_cls, typed_resources)
                elif outcome is not None:
                    return fail(outcome)

        # With a firmware update in the run, the gateway step goes first so a fresh box has
        # a route to fetch the update, then the update, then the rest (#1458).
        for type_name, manager_cls, typed_resources in self._forward_order(selected, update_run):
            if type_name in deferred:
                continue
            if pending_cutover and self._after_cutover(manager_cls):
                after_cutover.append((type_name, manager_cls, typed_resources))
                continue
            outcome = run_forward(type_name, manager_cls, typed_resources)
            if isinstance(outcome, _Deferred):
                deferred[type_name] = (manager_cls, typed_resources)
            elif outcome is not None:
                return fail(outcome)

        for type_name, manager_cls, typed_resources in pending_cutover:
            cutover_error = self._run_cutover(
                provider,
                env_name,
                type_name,
                manager_cls,
                typed_resources,
                resources,
                managed,
                totals,
                add_only=add_only,
            )
            if cutover_error is not None:
                return fail(cutover_error)
        for type_name, manager_cls, typed_resources in after_cutover:
            outcome = run_forward(type_name, manager_cls, typed_resources)
            if isinstance(outcome, str):
                return fail(outcome)

        if deferred:
            # The firmware update has run: re-check, and fail as the plan would have
            # without an update if a deferred type is still unsupported (#1458).
            late_errors = self._check_endpoint_support(
                provider, env_name, list(deferred), print_warnings=False
            )
            if late_errors:
                return fail("\n".join(late_errors))
            items = list(deferred.items())
            if two_phase:
                for type_name, (manager_cls, typed_resources) in reversed(items):
                    outcome = run_deletes(type_name, manager_cls, typed_resources, defer=False)
                    if isinstance(outcome, str):
                        return fail(outcome)
            for type_name, (manager_cls, typed_resources) in items:
                outcome = run_forward(type_name, manager_cls, typed_resources, defer=False)
                if isinstance(outcome, str):
                    return fail(outcome)

        return self._finish(
            provider,
            env_name,
            totals,
            pending_in,
            error=None,
            any_dispatched=any_dispatched,
            reconcile_leases=self._reconciles_leases(selected),
        )

    def _finish(
        self,
        provider: ProviderBase,
        env_name: str,
        totals: _ApplyTotals,
        pending_in: set[str],
        *,
        error: str | None,
        any_dispatched: bool,
        reconcile_leases: bool = False,
    ) -> ApplyResult:
        """End an apply, whether every component applied or one failed (#2033).

        The reloads of the components that were written run on every path, so a failure
        never leaves written configuration inactive. The apply then fails with the original
        error first and any reload error after it. A reload that cannot run or fails stays
        owed: the result lists it in ``pending_reloads`` and the executor records it in the
        state ledger, so the next apply runs it although its plan shows no change.

        Reloads are skipped (and stay owed) when the firewall stopped answering or the
        address cutover failed, since each hook would wait for its own timeout against a
        box the run cannot reach. After a failure two more kinds of reload are held back and
        stay owed, because they could activate half-written configuration: the failed
        component's (``FINALIZATION_HOOK`` or ``FAILURE_HOOK``), even when a written component
        shares it, and every reload an earlier apply left owed. The HA sync (post-apply hook)
        runs only when every component and reload succeeded; after a failure it stays owed when
        something was written.

        Args:
            provider: Provider whose components were applied.
            env_name: Active environment name.
            totals: Counts, outcomes and reload keys collected so far.
            pending_in: Keys an earlier apply left owed (reload keys and the HA sync).
            error: Original error of the failed step, or ``None`` on success.
            any_dispatched: Whether any component type was in scope.
            reconcile_leases: Whether Kea DHCPv4 was in scope, so the lease subnet IDs are
                reconciled once the reloads ran (#2105). Only on the success path.

        Returns:
            The apply result: success only without ``error`` and without reload errors.
        """
        label = self._label(provider)
        if error is None and not any_dispatched and not pending_in and not totals.released:
            self.console.print(f"  [dim]{label}: no direct-API resources to apply[/dim]")
            return self._empty_apply_result()

        changed = (totals.created + totals.updated + totals.deleted) > 0
        owed_hooks = {key for key in pending_in if key != POST_APPLY_PENDING}
        if owed_hooks and error is None:
            self.console.print(
                f"  [yellow]{label}: retrying reload(s) left over from an earlier failed apply: "
                f"{', '.join(sorted(owed_hooks))}[/yellow]"
            )
        keys = totals.hook_keys | owed_hooks
        reloads = _ReloadOutcome(outstanding=set(totals.failed_hook_keys))
        if error is not None and totals.reloads_unsafe:
            if keys:
                self.console.print(
                    f"  [yellow]{label}: skipping reload(s) {', '.join(sorted(keys))}: the "
                    "firewall is unreachable or its address cutover failed; they run on "
                    "the next apply[/yellow]"
                )
            reloads.outstanding |= keys
        else:
            if error is not None:
                # Either may load what a failed component left half written.
                reloads.outstanding |= owed_hooks
                keys -= reloads.outstanding
            if keys:
                fired = self._fire_finalization_hooks(provider, env_name, keys)
                reloads.outstanding |= fired.outstanding
                reloads.errors.extend(fired.errors)

        errors = [error] if error is not None else []
        errors.extend(reloads.errors)
        if reconcile_leases and not errors:
            self._reconcile_lease_subnets(provider, env_name, fix=True)
        sync_due = changed or POST_APPLY_PENDING in pending_in
        sync_owed = False
        if errors:
            sync_owed = sync_due
        elif any_dispatched or POST_APPLY_PENDING in pending_in:
            # Provider post-apply hook (#1390): after every component applied and every
            # reload ran, so a sync sees the final state.
            try:
                self._fire_post_apply_hook(provider, env_name, changed=sync_due)
            except Exception as exc:
                logger.exception("opnsense_direct post-apply hook failed")
                errors.append(f"post-apply hook failed: {exc}")
                sync_owed = sync_due
        owed = set(reloads.outstanding)
        if sync_owed:
            owed.add(POST_APPLY_PENDING)
        if owed - pending_in:
            self.console.print(
                f"  [yellow]{label}: {', '.join(sorted(owed))} did not run; the next apply "
                "runs it even if the plan shows no change[/yellow]"
            )

        result: ApplyResult = {
            "success": not errors,
            "resources_created": totals.created,
            "resources_updated": totals.updated,
            "resources_deleted": totals.deleted,
        }
        if errors:
            result["error"] = "\n".join(errors)
        result["resource_outcomes"] = totals.outcomes
        result["resource_outcomes_summary"] = [o.to_dict() for o in totals.outcomes]
        result["pending_reloads"] = sorted(owed)
        if totals.released:
            result["released_resources"] = totals.released
        if totals.moved_dhcp_clients:
            result["moved_dhcp_clients"] = totals.moved_dhcp_clients
        if totals.dhcp_lease_check:
            result["dhcp_lease_check"] = True
        return result

    def _apply_one(
        self,
        provider: ProviderBase,
        env_name: str,
        auto_approve: bool,
        type_name: str,
        manager_cls: type[Any],
        typed_resources: list[ResourceConfig],
        resources: list[ResourceConfig],
        managed: ManagedResources | None,
        totals: _ApplyTotals,
        *,
        add_only: bool,
        deletes_only: bool,
        release: bool,
        defer_unsupported: bool = False,
        skip_update: bool = False,
    ) -> str | _Deferred | None:
        """Run one manager's apply and fold its result into ``totals``.

        Args:
            provider: OPNsense provider instance.
            env_name: Active environment name.
            auto_approve: Passed through to the manager.
            type_name: Resource type being applied.
            manager_cls: The manager class.
            typed_resources: YAML resources of the type.
            resources: All provider resources for the environment.
            managed: Managed resources by type, or ``None``.
            totals: Accumulator updated in place.
            add_only: Passed to the manager (suppresses deletes).
            deletes_only: When True, passes ``deletes_only=True`` (the delete phase).
            release: Whether managed names that left YAML are released after this call.
            defer_unsupported: When True, a version-gated ``UnsupportedVersionError`` from
                the manager returns ``_DEFERRED`` instead of an error (#1458).
            skip_update: When True, a manager that can update firmware does not (#2029).

        Returns:
            ``None`` on success, ``_DEFERRED`` when the type was deferred, otherwise the
            error message of the failed call.
        """
        manager = manager_cls(provider.config_dir)
        sibling_resources = self._sibling_resources_for(manager_cls, resources)
        extra_kwargs: dict[str, Any] = self._managed_kwargs(type_name, manager_cls, managed)
        if sibling_resources is not None:
            extra_kwargs["sibling_resources"] = sibling_resources
        extra_kwargs.update(self._dependent_kwargs(manager_cls, resources, managed))
        extra_kwargs.update(self._manager_kwargs(provider))
        if deletes_only:
            extra_kwargs["deletes_only"] = True
        if skip_update and getattr(manager_cls, "UPDATE_AWARE", False) is True:
            extra_kwargs["skip_update"] = True
        try:
            result = manager.apply(
                env_name,
                typed_resources,
                auto_approve=auto_approve,
                add_only=add_only,
                **extra_kwargs,
            )
        except UnsupportedVersionError as exc:
            if defer_unsupported:
                self._note_deferred(type_name, self._label(provider), [])
                return _DEFERRED
            logger.exception("opnsense_direct %s apply failed", type_name)
            self._note_failed(manager_cls, totals, exc)
            return str(exc)
        except Exception as exc:
            logger.exception("opnsense_direct %s apply failed", type_name)
            self._note_failed(manager_cls, totals, exc)
            return str(exc)

        self._fold_result(
            provider,
            type_name,
            manager_cls,
            result,
            resources,
            managed,
            totals,
            release=release,
            deletes_only=deletes_only,
        )
        return None

    @staticmethod
    def _note_failed(manager_cls: type[Any], totals: _ApplyTotals, exc: BaseException) -> None:
        """Record that a manager failed: its reload is held back, and a dead box stops them all.

        A manager that reloads inside its own ``apply`` has no ``FINALIZATION_HOOK``. It names
        in ``FAILURE_HOOK`` the hook that would activate what it left half written.
        """
        for attribute in ("FINALIZATION_HOOK", "FAILURE_HOOK"):
            hook_key = getattr(manager_cls, attribute, None)
            if isinstance(hook_key, str) and hook_key:
                totals.failed_hook_keys.add(hook_key)
        if _is_unreachable(exc):
            totals.reloads_unsafe = True

    def _fold_result(
        self,
        provider: ProviderBase,
        type_name: str,
        manager_cls: type[Any],
        result: dict[str, Any],
        resources: list[ResourceConfig],
        managed: ManagedResources | None,
        totals: _ApplyTotals,
        *,
        release: bool,
        deletes_only: bool,
    ) -> None:
        """Fold one manager call's result into ``totals`` and report its progress."""
        created = int(result.get("resources_created", 0))
        updated = int(result.get("resources_updated", 0))
        deleted = int(result.get("resources_deleted", 0))
        totals.created += created
        totals.updated += updated
        totals.deleted += deleted
        totals.outcomes.extend(result.get("resource_outcomes", []))
        if release:
            reported = result.get("unresolved_managed")
            unresolved = (
                {str(n) for n in reported} if isinstance(reported, (list, set, tuple)) else set()
            )
            totals.released.extend(
                self._released_for(type_name, manager_cls, resources, managed, unresolved)
            )

        if (created + updated + deleted) > 0:
            hook_key = getattr(manager_cls, "FINALIZATION_HOOK", None)
            if isinstance(hook_key, str) and hook_key:
                totals.hook_keys.add(hook_key)
            if getattr(manager_cls, "DHCP_LEASE_CHECK", False) is True:
                totals.dhcp_lease_check = True
        moved = result.get("moved_dhcp_clients")
        if isinstance(moved, list):
            totals.moved_dhcp_clients.extend(moved)

        label = self._label(provider)
        self._log_apply_progress(
            type_name, result, created, updated, deleted, label, deletes_only=deletes_only
        )
        self._print_warnings(result.get("warnings"), label)

    def _run_cutover(
        self,
        provider: ProviderBase,
        env_name: str,
        type_name: str,
        manager_cls: type[Any],
        typed_resources: list[ResourceConfig],
        resources: list[ResourceConfig],
        managed: ManagedResources | None,
        totals: _ApplyTotals,
        *,
        add_only: bool,
    ) -> str | None:
        """Run one manager's address cutover and fold its result into ``totals`` (#1903).

        Returns:
            ``None`` on success, otherwise the error message.
        """
        try:
            result = manager_cls(provider.config_dir).apply_cutover(
                env_name,
                typed_resources,
                add_only=add_only,
                **self._managed_kwargs(type_name, manager_cls, managed),
                **self._manager_kwargs(provider),
            )
        except Exception as exc:
            logger.exception("opnsense_direct %s cutover failed", type_name)
            self._note_failed(manager_cls, totals, exc)
            # The address may or may not have changed: no reload can pick the right one.
            totals.reloads_unsafe = True
            return str(exc)
        self._fold_result(
            provider,
            type_name,
            manager_cls,
            result,
            resources,
            managed,
            totals,
            release=False,
            deletes_only=False,
        )
        self.console.print(
            f"  [dim]{self._label(provider)}: management address cutover done; "
            "now connected at the configured address[/dim]"
        )
        return None

    def _print_changes(self, type_name: str, diff: Any, *, verbose: bool) -> None:
        """Print the resources one type adds, updates and deletes, with changed fields (#2080).

        Below the count line. Nothing prints for an empty or read-only diff, which keeps
        the count line alone. The text is built as ``rich.text.Text``, so device text is
        never read as markup, and secret fields show only that they change.

        Args:
            type_name: Resource type of the diff.
            diff: The component's diff.
            verbose: Lift the per-action cap.
        """
        if getattr(diff, "read_only", False) or diff.is_empty:
            return
        for line in render_changes(describe(diff, type_name), verbose=verbose):
            self.console.print(line)

    def _print_warnings(self, warnings: Any, label: str = "opnsense_direct") -> None:
        """Print a manager's warnings in yellow; ignore anything but a list of strings.

        A warning can carry device text (names, descriptions), so control characters are
        dropped and ``[`` is escaped before it goes into the markup.
        """
        if not isinstance(warnings, list):
            return
        for warning in warnings:
            if isinstance(warning, str):
                text = escape(clean_multiline(warning))
                self.console.print(f"  [yellow]{label}: {text}[/yellow]")

    def _fire_finalization_hooks(
        self,
        provider: ProviderBase,
        env_name: str,
        hook_keys: set[str],
    ) -> _ReloadOutcome:
        """Run end-of-apply finalization hooks the provider exposes (#758, #2033).

        The runner discovers hook keys from each manager class's optional
        ``FINALIZATION_HOOK`` ClassVar during the apply loop and dispatches
        them here exactly once per unique key. Each provider that needs
        finalization (Kea, Unbound, ...) exposes
        a ``get_finalization_hooks()`` method returning
        ``{hook_key: callable(env_name) -> None}``. The runner stays
        provider-agnostic: it never imports a provider module, and a provider
        without that method (or a key it does not register) is a graceful no-op
        and counts as done. See ADR-0014 §"Finalization hooks".

        A hook that raises does not stop the others. Its error is collected and its key
        stays outstanding. A hook that fails because the firewall is unreachable ends the
        run of hooks, and the remaining keys stay outstanding, so a dead box costs one
        timeout, not one per hook.

        Args:
            provider: Provider exposing ``get_finalization_hooks``.
            env_name: Active environment name; passed verbatim to each hook.
            hook_keys: Hook keys triggered by managers that mutated state.

        Returns:
            The keys still owed and one error message per failed hook.
        """
        outcome = _ReloadOutcome()
        getter = getattr(provider, "get_finalization_hooks", None)
        if not callable(getter):
            logger.debug(
                "opnsense_direct: provider %r does not expose get_finalization_hooks; "
                "skipping %d triggered hook(s)",
                getattr(provider, "name", provider),
                len(hook_keys),
            )
            return outcome

        hooks = getter()
        if not isinstance(hooks, dict):
            logger.debug(
                "opnsense_direct: provider.get_finalization_hooks() did not return a dict; "
                "skipping %d triggered hook(s)",
                len(hook_keys),
            )
            return outcome

        ordered = sorted(hook_keys)
        for index, key in enumerate(ordered):
            hook = hooks.get(key)
            if hook is None:
                logger.debug(
                    "opnsense_direct: no finalization hook registered for key %r; skipping", key
                )
                continue
            self.console.print(
                f"  [dim]{self._label(provider)}: running finalization hook {key}[/dim]"
            )
            try:
                hook(env_name)
            except Exception as exc:
                logger.exception("opnsense_direct finalization hook %s failed", key)
                outcome.errors.append(f"reload {key} failed: {exc}")
                outcome.outstanding.add(key)
                if _is_unreachable(exc):
                    outcome.outstanding.update(ordered[index + 1 :])
                    break
        return outcome

    @staticmethod
    def _reconciles_leases(selected: list[tuple[str, type[Any], list[ResourceConfig]]]) -> bool:
        """Whether a component in scope asks for the lease subnet ID reconcile (#2105)."""
        return any(
            getattr(manager_cls, "LEASE_SUBNET_RECONCILE", False) is True
            for _, manager_cls, _ in selected
        )

    def _reconcile_lease_subnets(self, provider: ProviderBase, env_name: str, *, fix: bool) -> None:
        """Run the provider's optional ``reconcile_dhcp_lease_subnets(env_name, fix)`` (#2105).

        Warn-only: a provider without the hook is a no-op, an exception or a result that is
        not a dict is ignored, and nothing here changes the plan or apply outcome.

        Args:
            provider: Provider whose Kea DHCPv4 components are in scope.
            env_name: Active environment name.
            fix: ``False`` in a plan (list only), ``True`` in an apply (correct).
        """
        hook = getattr(provider, "reconcile_dhcp_lease_subnets", None)
        if not callable(hook):
            return
        label = self._label(provider)
        try:
            outcome = hook(env_name, fix)
        except Exception:
            logger.exception("opnsense_direct lease subnet reconcile failed")
            return
        if not isinstance(outcome, dict):
            return
        self._print_warnings(outcome.get("report"), label)
        self._print_warnings(outcome.get("warnings"), label)

    def _fire_post_apply_hook(self, provider: ProviderBase, env_name: str, changed: bool) -> None:
        """Run the provider's optional ``post_apply_hook(env_name, changed)`` (#1390, #1442).

        Called once at the end of a successful ``apply`` or ``destroy``.

        Duck-typed: a provider without a callable hook is a no-op, and a ``str``
        result is printed dim while any other result is ignored.

        Args:
            provider: Provider whose components were applied or destroyed.
            env_name: Active environment name.
            changed: True when the apply or destroy created, updated or deleted anything.

        Raises:
            Any exception the hook raises, so a failing hook fails the apply or destroy.
        """
        hook = getattr(provider, "post_apply_hook", None)
        if not callable(hook):
            return
        message = hook(env_name, changed)
        if isinstance(message, str):
            self.console.print(f"  [dim]{self._label(provider)}: {message}[/dim]")

    @staticmethod
    def _empty_apply_result() -> ApplyResult:
        """Build an ``ApplyResult`` with zero counts and an empty outcomes list."""
        empty: ApplyResult = {
            "success": True,
            "resources_created": 0,
            "resources_updated": 0,
            "resources_deleted": 0,
        }
        empty["resource_outcomes"] = []
        return empty

    def _log_apply_progress(
        self,
        type_name: str,
        result: dict[str, Any],
        created: int,
        updated: int,
        deleted: int,
        label: str = "opnsense_direct",
        *,
        deletes_only: bool = False,
    ) -> None:
        """Log per-type apply progress, surfacing read-only informational messages.

        Read-only components (e.g., ``interface_assignments``) include a
        ``message`` key in their result so the no-op is loud, not silent.

        The delete pass of a split type prints a distinct line, and only when it
        deleted something, so it is not mistaken for the forward pass (#1877).
        """
        if deletes_only:
            if deleted > 0:
                self.console.print(
                    f"  [dim]{label}: {type_name}: deleted {deleted} (delete pass)[/dim]"
                )
            return
        message = result.get("message")
        if message:
            self.console.print(f"  [dim]{label}: {type_name}: {message}[/dim]")
            return
        self.console.print(
            f"  [dim]{label}: {type_name}: applied "
            f"{created} adds, {updated} updates, {deleted} deletes[/dim]"
        )

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Delete direct-API resources for managed components.

        Iterates ``provider.get_direct_api_resource_types()`` and dispatches
        each registered component manager's ``destroy``. Aggregates counts
        across types. After every component has destroyed, the provider's optional
        ``post_apply_hook(env_name, changed)`` fires once (#1442); a hook error
        returns a failed result, and a failed component skips the hook. The skipped
        HA sync is returned as ``pending_reloads`` (``post_apply_sync``), which the
        orchestrator keeps in the state ledger and hands back on the next run, so a
        destroy that failed partway does not leave the HA backup unsynced (#2034).

        Args:
            provider: OPNsense provider instance (env must be set).
            auto_approve: Always treated as True.
            **kwargs: Runner options:
                - target_resources: Optional list of resource names.
                - pending_reloads: Keys an earlier failed run left owed (#2034).

        Returns:
            DestroyResult with the count of resources removed.
        """
        if not self._supports_direct_api(provider):
            return DestroyResult(success=True, resources_destroyed=0)

        dispatch_table = self._resolve_dispatch_table(provider)
        if not dispatch_table:
            return DestroyResult(success=True, resources_destroyed=0)

        env_name = self._resolve_env_name(provider)
        target_resources = kwargs.get("target_resources")
        # Work an earlier failed run left owed (#2034): the HA sync runs with ``changed``.
        raw_owed = kwargs.get("pending_reloads")
        owed: set[str] = (
            {str(key) for key in raw_owed} if isinstance(raw_owed, list | set | tuple) else set()
        )

        resources = self._load_provider_resources(provider)
        try:
            scoped = self._apply_ha_scope(provider, env_name, dispatch_table, None)
        except Exception as exc:
            logger.exception("opnsense_direct HA sync scope failed")
            return DestroyResult(
                success=False,
                error=f"HA sync scope: {exc}",
                pending_reloads=sorted(owed),
            )
        dispatch_table = scoped.table
        self._print_ha_scope(provider, scoped)

        total_destroyed = 0
        any_dispatched = False
        label = self._label(provider)

        # Types that split deletes go first in reverse table order, so a subnet's
        # reservations are gone before the subnet is (#1264); the rest keep table order.
        ordered = [(t, c) for t, c in reversed(dispatch_table.items()) if self._splits_deletes(c)]
        ordered += [(t, c) for t, c in dispatch_table.items() if not self._splits_deletes(c)]

        for type_name, manager_cls in ordered:
            typed_resources = self._filter_by_type(resources, type_name, target_resources)
            if not typed_resources:
                continue
            any_dispatched = True

            manager = manager_cls(provider.config_dir)
            sibling_resources = self._sibling_resources_for(manager_cls, resources)
            extra_kwargs: dict[str, Any] = {}
            if sibling_resources is not None:
                extra_kwargs["sibling_resources"] = sibling_resources
            extra_kwargs.update(self._manager_kwargs(provider))
            try:
                result = manager.destroy(
                    env_name, typed_resources, auto_approve=auto_approve, **extra_kwargs
                )
            except Exception as exc:
                logger.exception("opnsense_direct %s destroy failed", type_name)
                # Earlier types are already gone from the box, and this one may be partly gone:
                # the HA backup must be synced on a later run (#2034).
                return DestroyResult(
                    success=False,
                    error=str(exc),
                    pending_reloads=sorted(owed | {POST_APPLY_PENDING}),
                )

            destroyed = int(result.get("resources_destroyed", 0))
            total_destroyed += destroyed

            message = result.get("message")
            if message:
                self.console.print(f"  [dim]{label}: {type_name}: {message}[/dim]")
            else:
                self.console.print(
                    f"  [dim]{label}: {type_name}: destroyed {destroyed} resources[/dim]"
                )
            self._print_warnings(result.get("warnings"), label)

        if not any_dispatched:
            self.console.print(f"  [dim]{label}: no direct-API resources to destroy[/dim]")
            return DestroyResult(success=True, resources_destroyed=0)

        try:
            self._fire_post_apply_hook(
                provider, env_name, changed=total_destroyed > 0 or POST_APPLY_PENDING in owed
            )
        except Exception as exc:
            logger.exception("opnsense_direct post-destroy hook failed")
            return DestroyResult(
                success=False,
                error=str(exc),
                pending_reloads=sorted(owed | {POST_APPLY_PENDING}),
            )

        return DestroyResult(
            success=True,
            resources_destroyed=total_destroyed,
            pending_reloads=sorted(owed - {POST_APPLY_PENDING}),
        )

    def get_resource_ids(self, provider: ProviderBase) -> dict[str, str]:
        """Return ``{resource_name: opnsense_uuid}`` for live direct-API resources.

        Iterates ``provider.get_direct_api_resource_types()`` and merges
        each component's ``get_resource_ids`` mapping. Used by
        ``DeploymentExecutor`` (``deployment_executor.py:531-540``) to
        persist UUIDs after a successful apply via ``StateManager``.

        Args:
            provider: OPNsense provider instance (env must be set).

        Returns:
            Mapping from resource name to OPNsense UUID. Returns an empty
            dict on failure rather than raising — the runner should not
            block the apply pipeline if state lookup fails.
        """
        if not self._supports_direct_api(provider):
            return {}

        dispatch_table = self._resolve_dispatch_table(provider)
        if not dispatch_table:
            return {}

        env_name = self._resolve_env_name(provider)
        resources = self._load_provider_resources(provider)
        try:
            dispatch_table = self._apply_ha_scope(provider, env_name, dispatch_table, None).table
        except Exception as exc:
            logger.warning("opnsense_direct HA sync scope failed: %s", exc)
            return {}

        merged: dict[str, str] = {}
        for type_name, manager_cls in dispatch_table.items():
            typed_resources = self._filter_by_type(resources, type_name, target_resources=None)
            if not typed_resources:
                continue

            manager = manager_cls(provider.config_dir)
            sibling_resources = self._sibling_resources_for(manager_cls, resources)
            extra_kwargs: dict[str, Any] = {}
            if sibling_resources is not None:
                extra_kwargs["sibling_resources"] = sibling_resources
            extra_kwargs.update(self._manager_kwargs(provider))
            try:
                ids = manager.get_resource_ids(env_name, typed_resources, **extra_kwargs)
            except Exception as exc:
                logger.warning("opnsense_direct %s get_resource_ids failed: %s", type_name, exc)
                continue
            if isinstance(ids, dict):
                merged.update(ids)

        return merged
