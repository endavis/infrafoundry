"""Planner, applier and destroyer for the LIFs of one ONTAP cluster.

``OntapManager.plan`` reads the interfaces of the SVMs the YAML (and the managed set)
mention once, diffs the declared LIFs against them and turns the changes into ordered
write steps. ``apply`` runs the steps and stops at the first error; ``destroy`` deletes
the declared LIFs that exist. Create is read-first: the plan, built from the live read of
the same run, decides, because a POST is not idempotent.

The management LIFs (``network.ip.management_interface``, update only) run after the data
LIF steps: node LIFs first, the cluster LIF last. Routes (``network.ip.route``, #1923) fit
around them: route creates run after the node LIFs and before the cluster LIF, route deletes
run after the cluster LIF. NTP servers (``cluster.ntp.server``, #1927) run after that,
because the cluster validates a new server when it is created and must already sit on its
new subnet with its new routes. NFS export-policy rules (``protocols.nfs.export_policy.rule``,
#1931) run last: updates, creates, then deletes from the highest index down (ONTAP renumbers
the indexes above a deleted rule, so the lower ones stay valid). So the order is data LIFs,
node LIFs, route creates, cluster LIF, route deletes, NTP creates, NTP deletes, export
updates, export creates, export deletes.
When ``--connect-address ontap=<old>`` carries the run, the cluster LIF update is the
cutover: the run sends it, treats a lost connection as possibly applied, releases the
override and waits for the cluster to show the new address at the configured host (#1915).
The steps after it (the route deletes, the NTP and the export-rule steps) run on a fresh
service at the new address.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import time
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from infrafoundry.core.connect_address import poll_until, release_connect_address
from infrafoundry.core.managed_set import ReleasedResource
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers._netapp.ontap import (
    OntapAPIError,
    OntapConnectionError,
    OntapError,
    OntapService,
    connect_ontap,
)

from .. import export_rule_schema, management_schema, ntp_schema, route_schema
from ..schema import (
    SLUG,
    TYPE_NAME,
    DesiredInterface,
    desired_from_resources,
    live_view,
    to_api_kwargs,
)
from ..settings import PROVIDER_NAME, OntapSettings, load_settings
from ._managed import ManagedIndex, managed_index
from .export_rule import ExportRuleChange, ExportRuleDiff, compute_export_rule_diff
from .interface import (
    CREATE,
    DELETE,
    UPDATE,
    Change,
    InterfaceDiff,
    compute_interface_diff,
    label,
    lockout_refusals,
)
from .management import ManagementChange, ManagementDiff, compute_management_diff
from .ntp import NtpChange, NtpDiff, compute_ntp_diff
from .route import (
    RouteChange,
    RouteDiff,
    compute_route_diff,
    route_lockout_refusals,
)

logger = logging.getLogger(__name__)

ServiceFactory = Callable[[OntapSettings], OntapService]
HostResolver = Callable[[str], str | None]

_ACTION_RANK = {CREATE: 0, DELETE: 1, UPDATE: 2}
_KIND_ORDER = {DELETE: 0, UPDATE: 1, CREATE: 2}
"""Deletes first (they free addresses), then updates, then creates."""

#: How long ``apply`` waits for the cluster to answer at its new management address.
_CUTOVER_TIMEOUT_S = 180
_CUTOVER_POLL_S = 5.0
_CUTOVER_POLL_REQUEST_TIMEOUT_S = 10

_CUTOVER_RECOVERY_HINT = (
    "the cluster did not show {name} at {new} within {timeout}s after the management address "
    "change; it may still be at {old}. Check from the console. Once it answers at the new "
    "address, rerun without --connect-address, or with --connect-address ontap={old} if it is "
    "still at the old one."
)


def default_service_factory(settings: OntapSettings) -> OntapService:
    """Connect to the cluster the settings name."""
    return connect_ontap(settings.connection_params())


def resolve_host(host: str) -> str | None:
    """Return the canonical IP of an IP literal or a host name, else ``None``."""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        return str(ipaddress.ip_address(socket.getaddrinfo(host, None)[0][4][0]))
    except (OSError, ValueError, IndexError):
        return None


@dataclass(frozen=True)
class Step:
    """One write to the cluster."""

    kind: str
    resource_name: str
    key: tuple[str, ...]
    part: str
    """What changes: ``interface`` (create, delete), ``settings``, ``address`` or ``home``."""
    uuid: str | None = None
    fields: dict[str, Any] = field(default_factory=dict)
    """Flat dotted REST field names for the write."""
    management: bool = False
    """True for a management LIF update (``key`` is ``(role, name)``)."""
    cutover: bool = False
    """True for the cluster LIF update that moves the management connection."""
    route: bool = False
    """True for a route create or delete (``key`` is ``(svm or "", destination, gateway)``)."""
    ntp: bool = False
    """True for an NTP server create or delete (``key`` is ``(server,)``)."""
    export_rule: bool = False
    """True for an export-rule create, update or delete (``key`` is ``(svm, policy, clients)``)."""
    policy_id: int | None = None
    """The export policy id of an export-rule step."""
    index: int | None = None
    """The live rule index of an export-rule update or delete."""


@dataclass
class OntapPlan:
    """The outcome of planning one environment against one cluster."""

    diff: InterfaceDiff = field(default_factory=InterfaceDiff)
    steps: list[Step] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    resources: list[ResourceConfig] = field(default_factory=list)
    """The YAML resources the plan was built from (apply derives the released names)."""
    add_only: bool = False
    managed_resources: Mapping[str, list[ResourceConfig]] | None = None
    names: dict[tuple[str, str], str] = field(default_factory=dict)
    """Managed row names by identity key, for the outcomes of deletes."""
    management: ManagementDiff = field(default_factory=ManagementDiff)
    cutover: tuple[str, str] | None = None
    """``(old, new)`` addresses when ``--connect-address`` moves the cluster LIF."""
    routes: RouteDiff = field(default_factory=RouteDiff)
    route_names: dict[route_schema.RouteKey, str] = field(default_factory=dict)
    """Managed route row names by identity key, for the outcomes of deletes."""
    ntp: NtpDiff = field(default_factory=NtpDiff)
    ntp_names: dict[ntp_schema.NtpKey, str] = field(default_factory=dict)
    """Managed NTP server row names by identity key, for the outcomes of deletes."""
    export_rules: ExportRuleDiff = field(default_factory=ExportRuleDiff)
    export_rule_names: dict[export_rule_schema.ExportRuleKey, str] = field(default_factory=dict)
    """Managed export-rule row names by identity key, for the outcomes of deletes."""

    @property
    def counts(self) -> dict[str, int]:
        """Number of creates, updates and deletes."""
        counts = {kind: self.diff.count(kind) for kind in (CREATE, UPDATE, DELETE)}
        counts[UPDATE] += len(self.management.changes)
        counts[CREATE] += self.routes.count(CREATE)
        counts[DELETE] += self.routes.count(DELETE)
        counts[CREATE] += self.ntp.count(CREATE)
        counts[DELETE] += self.ntp.count(DELETE)
        counts[CREATE] += self.export_rules.count(CREATE)
        counts[UPDATE] += self.export_rules.count(UPDATE)
        counts[DELETE] += self.export_rules.count(DELETE)
        return counts

    @property
    def has_changes(self) -> bool:
        """True when there is a change."""
        return (
            not self.diff.is_empty
            or not self.management.is_empty
            or not self.routes.is_empty
            or not self.ntp.is_empty
            or not self.export_rules.is_empty
        )

    @property
    def unmanaged(self) -> dict[str, list[str]]:
        """Undeclared live LIFs and routes that stay."""
        kept: dict[str, list[str]] = {}
        if self.diff.unmanaged:
            kept[TYPE_NAME] = self.diff.unmanaged
        if self.routes.unmanaged:
            kept[route_schema.TYPE_NAME] = self.routes.unmanaged
        if self.ntp.unmanaged:
            kept[ntp_schema.TYPE_NAME] = self.ntp.unmanaged
        if self.export_rules.unmanaged:
            kept[export_rule_schema.TYPE_NAME] = self.export_rules.unmanaged
        return kept

    def summary_lines(self) -> list[str]:
        """One line with the counts and the kept LIFs; empty when there is nothing to say."""
        lines: list[str] = []
        if not self.diff.is_empty or self.diff.unmanaged:
            text = (
                f"{TYPE_NAME}: {self.diff.count(CREATE)} to create, {self.diff.count(UPDATE)} "
                f"to update, {self.diff.count(DELETE)} to delete"
            )
            if self.diff.unmanaged:
                text += f", {len(self.diff.unmanaged)} unmanaged (kept)"
            lines.append(text)
        if not self.management.is_empty:
            lines.append(f"{management_schema.TYPE_NAME}: {len(self.management.changes)} to update")
        if not self.routes.is_empty or self.routes.unmanaged:
            text = (
                f"{route_schema.TYPE_NAME}: {self.routes.count(CREATE)} to create, "
                f"{self.routes.count(DELETE)} to delete"
            )
            if self.routes.unmanaged:
                text += f", {len(self.routes.unmanaged)} unmanaged (kept)"
            lines.append(text)
        if not self.ntp.is_empty or self.ntp.unmanaged:
            text = (
                f"{ntp_schema.TYPE_NAME}: {self.ntp.count(CREATE)} to create, "
                f"{self.ntp.count(DELETE)} to delete"
            )
            if self.ntp.unmanaged:
                text += f", {len(self.ntp.unmanaged)} unmanaged (kept)"
            lines.append(text)
        if not self.export_rules.is_empty or self.export_rules.unmanaged:
            text = (
                f"{export_rule_schema.TYPE_NAME}: {self.export_rules.count(CREATE)} to create, "
                f"{self.export_rules.count(UPDATE)} to update, "
                f"{self.export_rules.count(DELETE)} to delete"
            )
            if self.export_rules.unmanaged:
                text += f", {len(self.export_rules.unmanaged)} unmanaged (kept)"
            lines.append(text)
        return lines


@dataclass
class OntapApplyResult:
    """The outcome of running a plan's steps."""

    completed: list[Step] = field(default_factory=list)
    failed: Step | None = None
    error: str | None = None
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    outcomes: list[ResourceOutcome] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    released: list[ReleasedResource] = field(default_factory=list)
    cutover_to: str | None = None
    """The address the cluster answers at after a ``--connect-address`` cutover."""

    @property
    def success(self) -> bool:
        """True when nothing was refused and every step ran."""
        return not self.refusals and self.failed is None and self.error is None


def build_steps(changes: list[Change]) -> list[Step]:
    """Turn changes into write steps: deletes, then updates, then creates.

    An update becomes up to three PATCHes: ``settings`` (``auto_revert`` and the service
    policy), ``address`` (address with its netmask) and ``home`` (home node and port, the
    port sent with its node).
    """
    steps: list[Step] = []
    for change in sorted(changes, key=lambda c: _KIND_ORDER[c.kind]):
        if change.kind == DELETE:
            steps.append(Step(DELETE, change.resource_name, change.key, "interface", change.uuid))
        elif change.kind == CREATE:
            fields = to_api_kwargs({"svm": change.key[0], "name": change.key[1], **change.after})
            steps.append(Step(CREATE, change.resource_name, change.key, "interface", None, fields))
        else:
            steps.extend(_update_steps(change))
    return steps


def build_management_steps(changes: list[ManagementChange], cutover: str | None) -> list[Step]:
    """Turn management updates into steps: node LIFs first, the cluster LIF last.

    Args:
        changes: The planned management LIF updates.
        cutover: Name of the cluster LIF whose update moves the connection, if any.
    """
    steps: list[Step] = []
    for change in sorted(changes, key=lambda c: c.role == management_schema.CLUSTER):
        fields = management_schema.to_api_kwargs(
            {
                "address": change.after.get("address", change.before["address"]),
                "netmask": change.after.get("netmask", change.before["netmask"]),
            }
        )
        steps.append(
            Step(
                UPDATE,
                change.resource_name,
                (change.role, change.name),
                "address",
                change.uuid,
                fields,
                management=True,
                cutover=change.name == cutover,
            )
        )
    return steps


def build_route_steps(changes: list[RouteChange]) -> tuple[list[Step], list[Step]]:
    """Turn route changes into ``(creates, deletes)`` steps."""
    creates: list[Step] = []
    deletes: list[Step] = []
    for change in changes:
        if change.kind == DELETE:
            deletes.append(
                Step(DELETE, change.resource_name, change.key, "route", change.uuid, route=True)
            )
            continue
        svm, destination, gateway = change.key
        route = route_schema.DesiredRoute(change.resource_name, svm, destination, gateway)
        creates.append(
            Step(
                CREATE,
                change.resource_name,
                change.key,
                "route",
                None,
                route_schema.to_api_kwargs(route),
                route=True,
            )
        )
    return creates, deletes


def build_ntp_steps(changes: list[NtpChange]) -> list[Step]:
    """Turn NTP server changes into steps: creates, then deletes."""
    creates: list[Step] = []
    deletes: list[Step] = []
    for change in changes:
        if change.kind == DELETE:
            deletes.append(Step(DELETE, change.resource_name, change.key, "ntp", ntp=True))
        else:
            fields = {"server": change.key[0]}
            creates.append(
                Step(CREATE, change.resource_name, change.key, "ntp", None, fields, ntp=True)
            )
    return creates + deletes


def build_export_rule_steps(changes: list[ExportRuleChange]) -> list[Step]:
    """Turn export-rule changes into steps: updates, creates, then deletes by highest index."""
    updates: list[Step] = []
    creates: list[Step] = []
    deletes: list[ExportRuleChange] = []
    for change in changes:
        if change.kind == DELETE:
            deletes.append(change)
        elif change.kind == UPDATE:
            updates.append(_export_step(change, "update"))
        else:
            creates.append(_export_step(change, "create"))
    deletes.sort(key=lambda c: (c.policy_id or 0, -(c.index or 0)))
    return updates + creates + [_export_step(c, "delete") for c in deletes]


def _export_step(change: ExportRuleChange, part: str) -> Step:
    return Step(
        change.kind,
        change.resource_name,
        change.key,
        part,
        None,
        change.fields,
        export_rule=True,
        policy_id=change.policy_id,
        index=change.index,
    )


def _export_key(key: tuple[str, ...]) -> export_rule_schema.ExportRuleKey:
    """Narrow an export-rule step's key to ``(svm, policy, clients)``."""
    svm, policy, clients = key
    return (svm, policy, clients)


def _route_key(key: tuple[str, ...]) -> route_schema.RouteKey:
    """Narrow a route step's key to ``(svm, destination, gateway)``."""
    svm, destination, gateway = key
    return (svm, destination, gateway)


def _step_meta(step: Step) -> tuple[str, str, str]:
    """Return ``(type name, slug, label)`` for a step."""
    if step.export_rule:
        return (
            export_rule_schema.TYPE_NAME,
            export_rule_schema.SLUG,
            export_rule_schema.export_rule_label(_export_key(step.key)),
        )
    if step.ntp:
        return ntp_schema.TYPE_NAME, ntp_schema.SLUG, step.key[0]
    if step.route:
        return (
            route_schema.TYPE_NAME,
            route_schema.SLUG,
            route_schema.route_label(_route_key(step.key)),
        )
    if step.management:
        return management_schema.TYPE_NAME, management_schema.SLUG, "/".join(step.key)
    return TYPE_NAME, SLUG, "/".join(step.key)


def _update_steps(change: Change) -> list[Step]:
    after, before, changed = change.after, change.before, set(change.changed)
    groups: list[tuple[str, dict[str, Any]]] = []
    settings: dict[str, Any] = {
        n: after[n] for n in ("auto_revert", "service_policy") if n in changed
    }
    if settings:
        groups.append(("settings", to_api_kwargs(settings)))
    if changed & {"address", "netmask"}:
        address = {
            "address": after.get("address", before["address"]),
            "netmask": after.get("netmask", before["netmask"]),
        }
        groups.append(("address", to_api_kwargs(address)))
    if changed & {"home_node", "home_port"}:
        home = {
            "home_node": after.get("home_node", before["home_node"]),
            "home_port": after.get("home_port", before["home_port"]),
        }
        groups.append(("home", to_api_kwargs(home)))
    return [
        Step(UPDATE, change.resource_name, change.key, part, change.uuid, fields)
        for part, fields in groups
    ]


def _failure_message(steps: list[Step], completed: list[Step], failed: Step, error: str) -> str:
    """Name the failed step, ONTAP's message and the steps that already ran."""
    type_name, _, name = _step_meta(failed)
    lines = [
        f"ontap apply failed at step {len(completed) + 1} of {len(steps)} "
        f"({failed.kind} {type_name} '{name}', {failed.part}): {error}"
    ]
    if completed:
        lines.append(f"{len(completed)} step(s) completed before it:")
        lines.extend(
            f"- {s.kind} {_step_meta(s)[0]} '{_step_meta(s)[2]}' ({s.part})" for s in completed
        )
    else:
        lines.append("No step completed before it.")
    return "\n".join(lines)


def _outcomes(
    steps: list[Step],
    names: dict[tuple[str, str], str],
    route_names: dict[route_schema.RouteKey, str] | None = None,
    ntp_names: dict[ntp_schema.NtpKey, str] | None = None,
    export_rule_names: dict[export_rule_schema.ExportRuleKey, str] | None = None,
) -> list[ResourceOutcome]:
    """One outcome per LIF, route, NTP server or export rule: create beats delete beats update."""
    best: dict[tuple[str, tuple[str, ...]], Step] = {}
    for step in steps:
        ident = (_step_meta(step)[0], step.key)
        current = best.get(ident)
        if current is None or _ACTION_RANK[step.kind] < _ACTION_RANK[current.kind]:
            best[ident] = step
    outcomes: list[ResourceOutcome] = []
    for (_, key), step in best.items():
        name = step.resource_name
        if step.kind == DELETE and step.export_rule:
            if name == _step_meta(step)[2]:
                name = (export_rule_names or {}).get(_export_key(key), name)
        elif step.kind == DELETE and step.ntp:
            if name == _step_meta(step)[2]:
                name = (ntp_names or {}).get((key[0],), name)
        elif step.kind == DELETE and step.route:
            if name == _step_meta(step)[2]:
                name = (route_names or {}).get(_route_key(key), name)
        elif step.kind == DELETE and name == label((key[0], key[1])):
            name = names.get((key[0], key[1]), name)
        slug = _step_meta(step)[1]
        outcomes.append(
            ResourceOutcome(address=f"ontap_{slug}.{name}", action=step.kind, resource_name=name)
        )
    return outcomes


class OntapManager:
    """Plans, applies and destroys data LIF changes for one ONTAP cluster."""

    def __init__(
        self,
        config_dir: Path,
        service_factory: ServiceFactory | None = None,
        host_resolver: HostResolver | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize the manager.

        Args:
            config_dir: Configuration directory (for the settings).
            service_factory: Builds the service from settings; replaced in tests.
            host_resolver: Resolves the ``host`` setting to an IP; replaced in tests.
            sleep: Sleep function for the cutover poll; a test seam.
            monotonic: Clock for the cutover poll; a test seam.
        """
        self._sleep = sleep
        self._monotonic = monotonic
        self.config_dir = config_dir
        self._factory: ServiceFactory = service_factory or default_service_factory
        self._resolver: HostResolver = host_resolver or resolve_host
        self._settings: dict[str, OntapSettings] = {}
        self._services: dict[str, OntapService] = {}

    def _service(self, env_name: str) -> tuple[OntapSettings, OntapService]:
        """Return the settings and the one service of this manager for the environment."""
        if env_name not in self._services:
            settings = load_settings(self.config_dir, env_name)
            self._settings[env_name] = settings
            self._services[env_name] = self._factory(settings)
        return self._settings[env_name], self._services[env_name]

    def plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> OntapPlan:
        """Diff the declared LIFs against the cluster and order the writes.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
            add_only: Suppress deletes (drift runs).
            managed_resources: Managed rows by type; only these are deleted when undeclared.
            target_resources: Restrict to these resource names; implies add-only.

        Returns:
            The plan. ``refusals`` is non-empty when a change could cut the connection.
        """
        desired = desired_from_resources(resources)
        if target_resources:
            wanted = set(target_resources)
            desired = [d for d in desired if d.resource_name in wanted]
            add_only = True
        managed = managed_resources.get(TYPE_NAME, []) if managed_resources is not None else None
        index: ManagedIndex[tuple[str, str]] = managed_index(managed)
        plan = OntapPlan(
            resources=list(resources),
            add_only=add_only,
            managed_resources=managed_resources,
            names=index.names,
        )
        report_svms = {d.svm for d in desired}
        svms = sorted(report_svms | ({k[0] for k in index.names} if managed else set()))
        if svms:
            settings, service = self._service(env_name)
            plan.diff = compute_interface_diff(
                desired,
                service.list_interfaces(svms),
                add_only=add_only,
                managed_keys=set(index.names) if managed_resources is not None else None,
                report_svms=report_svms,
                host=settings.host,
                resolve_management=lambda: self._resolver(settings.host),
            )
        route_wanted = set(target_resources) if target_resources else None
        routes = [
            r
            for r in route_schema.desired_from_resources(resources)
            if route_wanted is None or r.resource_name in route_wanted
        ]
        self._plan_management(
            env_name,
            resources,
            plan,
            target_resources,
            route_gateways={r.gateway for r in routes if not r.svm and not r.absent},
        )
        self._plan_routes(env_name, routes, plan, add_only, managed_resources)
        ntp_servers = [
            n
            for n in ntp_schema.desired_from_resources(resources)
            if route_wanted is None or n.resource_name in route_wanted
        ]
        self._plan_ntp(env_name, ntp_servers, plan, add_only, managed_resources)
        export_rules = [
            x
            for x in export_rule_schema.desired_from_resources(resources)
            if route_wanted is None or x.resource_name in route_wanted
        ]
        self._plan_export_rules(env_name, export_rules, plan, add_only, managed_resources)
        return self._finish(plan)

    def _plan_routes(
        self,
        env_name: str,
        desired: list[route_schema.DesiredRoute],
        plan: OntapPlan,
        add_only: bool,
        managed_resources: Mapping[str, list[ResourceConfig]] | None,
    ) -> None:
        """Diff the declared routes; the cluster is read only when a route is in play."""
        managed = (
            managed_resources.get(route_schema.TYPE_NAME, [])
            if managed_resources is not None
            else None
        )
        index: ManagedIndex[route_schema.RouteKey] = managed_index(
            managed, parse=route_schema.desired_from_resources
        )
        if not desired and not index.names:
            return
        plan.route_names = index.names
        _, service = self._service(env_name)
        plan.routes = compute_route_diff(
            desired,
            service.list_routes(),
            add_only=add_only,
            managed_keys=set(index.names) if managed_resources is not None else None,
            report_scopes={d.svm for d in desired},
        )

    def _plan_ntp(
        self,
        env_name: str,
        desired: list[ntp_schema.DesiredNtpServer],
        plan: OntapPlan,
        add_only: bool,
        managed_resources: Mapping[str, list[ResourceConfig]] | None,
    ) -> None:
        """Diff the declared NTP servers; the cluster is read only when one is in play."""
        managed = (
            managed_resources.get(ntp_schema.TYPE_NAME, [])
            if managed_resources is not None
            else None
        )
        index: ManagedIndex[ntp_schema.NtpKey] = managed_index(
            managed, parse=ntp_schema.desired_from_resources
        )
        if not desired and not index.names:
            return
        plan.ntp_names = index.names
        _, service = self._service(env_name)
        plan.ntp = compute_ntp_diff(
            desired,
            service.list_ntp_servers(),
            add_only=add_only,
            managed_keys=set(index.names) if managed_resources is not None else None,
            report_unmanaged=bool(desired),
        )

    def _plan_export_rules(
        self,
        env_name: str,
        desired: list[export_rule_schema.DesiredExportRule],
        plan: OntapPlan,
        add_only: bool,
        managed_resources: Mapping[str, list[ResourceConfig]] | None,
    ) -> None:
        """Diff the declared export rules; the cluster is read only when one is in play."""
        managed = (
            managed_resources.get(export_rule_schema.TYPE_NAME, [])
            if managed_resources is not None
            else None
        )
        index: ManagedIndex[export_rule_schema.ExportRuleKey] = managed_index(
            managed, parse=export_rule_schema.desired_from_resources
        )
        if not desired and not index.names:
            return
        plan.export_rule_names = index.names
        _, service = self._service(env_name)
        plan.export_rules = compute_export_rule_diff(
            desired,
            service.list_export_policies(),
            add_only=add_only,
            managed_keys=set(index.names) if managed_resources is not None else None,
            report_scopes={(d.svm, d.policy) for d in desired},
        )

    def _plan_management(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        plan: OntapPlan,
        target_resources: list[str] | None,
        route_gateways: Collection[str] = (),
    ) -> None:
        """Diff the declared management LIFs; plan the cutover when the run needs one."""
        wanted = set(target_resources) if target_resources else None
        desired = [
            d
            for d in management_schema.desired_from_resources(resources)
            if wanted is None or d.resource_name in wanted
        ]
        if not desired:
            return
        settings, service = self._service(env_name)
        connection_ip = self._resolver(settings.host)
        target_ip = self._resolver(settings.target_host)
        plan.management = compute_management_diff(
            desired,
            service.list_management_interfaces(),
            connection_ip=connection_ip,
            target_ip=target_ip,
            host=settings.target_host,
            route_gateways=route_gateways,
        )
        cutover = plan.management.cutover
        if cutover is not None and connection_ip and target_ip:
            plan.cutover = (connection_ip, target_ip)
            plan.warnings.append(
                f"management LIF '{cutover.label}' moves from {connection_ip} to {target_ip}; "
                "it is applied last, then the run reconnects at the configured host"
            )

    @staticmethod
    def _finish(plan: OntapPlan) -> OntapPlan:
        """Order the changes into steps and carry the diffs' warnings and refusals."""
        cutover = plan.management.cutover
        management = build_management_steps(
            plan.management.changes, cutover.name if cutover else None
        )
        node_steps = [s for s in management if s.key[0] != management_schema.CLUSTER]
        cluster_steps = [s for s in management if s.key[0] == management_schema.CLUSTER]
        route_creates, route_deletes = build_route_steps(plan.routes.changes)
        plan.steps = (
            build_steps(plan.diff.changes)
            + node_steps
            + route_creates
            + cluster_steps
            + route_deletes
            + build_ntp_steps(plan.ntp.changes)
            + build_export_rule_steps(plan.export_rules.changes)
        )
        plan.warnings.extend(plan.diff.warnings)
        plan.warnings.extend(plan.management.warnings)
        plan.warnings.extend(plan.routes.warnings)
        plan.warnings.extend(plan.ntp.warnings)
        plan.warnings.extend(plan.export_rules.warnings)
        plan.refusals.extend(plan.diff.refusals)
        plan.refusals.extend(plan.management.refusals)
        plan.refusals.extend(plan.routes.refusals)
        plan.refusals.extend(plan.ntp.refusals)
        plan.refusals.extend(plan.export_rules.refusals)
        return plan

    def plan_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> OntapPlan:
        """Plan the deletion of the declared LIFs that exist on the cluster.

        ``absent: true`` entries and undeclared LIFs are never touched. The same lock-out
        refusal as ``plan`` applies.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
            target_resources: Restrict to these resource names.
        """
        desired = [d for d in desired_from_resources(resources) if not d.absent]
        if target_resources:
            wanted = set(target_resources)
            desired = [d for d in desired if d.resource_name in wanted]
        routes = [r for r in route_schema.desired_from_resources(resources) if not r.absent]
        if target_resources:
            routes = [r for r in routes if r.resource_name in set(target_resources)]
        ntp_servers = [n for n in ntp_schema.desired_from_resources(resources) if not n.absent]
        if target_resources:
            ntp_servers = [n for n in ntp_servers if n.resource_name in set(target_resources)]
        export_rules = [
            x for x in export_rule_schema.desired_from_resources(resources) if not x.absent
        ]
        if target_resources:
            export_rules = [x for x in export_rules if x.resource_name in set(target_resources)]
        plan = OntapPlan(resources=list(resources), add_only=True)
        svms = sorted({d.svm for d in desired})
        if not svms and not routes and not ntp_servers and not export_rules:
            return plan
        settings, service = self._service(env_name)
        if svms:
            live = _live_by_key(service.list_interfaces(svms))
            for obj in desired:
                found = live.get(obj.key)
                if found is not None:
                    plan.diff.changes.append(
                        Change(DELETE, obj.key, obj.resource_name, found["uuid"], found)
                    )
            if plan.diff.changes:
                plan.diff.refusals.extend(
                    lockout_refusals(
                        plan.diff.changes, settings.host, self._resolver(settings.host)
                    )
                )
        if routes:
            live_routes = _live_routes(service.list_routes())
            for route in routes:
                found_route = live_routes.get(route.key)
                if found_route is not None:
                    plan.routes.changes.append(
                        RouteChange(
                            DELETE, route.key, route.resource_name, found_route["uuid"], found_route
                        )
                    )
            plan.routes.refusals.extend(route_lockout_refusals(plan.routes.changes, live_routes))
        if ntp_servers:
            live_ntp = _live_ntp(service.list_ntp_servers())
            for server in ntp_servers:
                found_ntp = live_ntp.get(server.key)
                if found_ntp is not None:
                    plan.ntp.changes.append(
                        NtpChange(DELETE, server.key, server.resource_name, found_ntp)
                    )
        if export_rules:
            live_rules = _live_export_rules(service.list_export_policies())
            for rule in export_rules:
                found_rule = live_rules.get(rule.key)
                if found_rule is not None:
                    plan.export_rules.changes.append(
                        ExportRuleChange(
                            DELETE,
                            rule.key,
                            rule.resource_name,
                            found_rule["policy_id"],
                            found_rule["index"],
                            {},
                            found_rule,
                        )
                    )
        return self._finish(plan)

    def apply(self, env_name: str, plan: OntapPlan) -> OntapApplyResult:
        """Run a plan's steps, stopping at the first error.

        A plan with refusals is never written: the refusals come back and nothing is sent.

        Args:
            env_name: Environment name (for the settings).
            plan: A plan built against the cluster in this run.

        Returns:
            What ran, what failed, the per-resource outcomes and the released managed rows.
        """
        result = OntapApplyResult(refusals=list(plan.refusals), warnings=list(plan.warnings))
        if plan.refusals:
            return result
        if plan.steps:
            _, service = self._service(env_name)
            if plan.cutover is None:
                self._run(service, plan.steps, result)
            else:
                self._run_cutover(env_name, service, plan, result)
        result.outcomes = _outcomes(
            result.completed,
            plan.names,
            plan.route_names,
            plan.ntp_names,
            plan.export_rule_names,
        )
        result.counts = {
            kind: sum(1 for o in result.outcomes if o.action == kind)
            for kind in (CREATE, UPDATE, DELETE)
        }
        if result.failed is None and result.error is None:
            result.released = self._released(plan)
        return result

    @staticmethod
    def _send(service: OntapService, step: Step) -> None:
        """Send one step to the cluster."""
        if step.export_rule:
            if step.policy_id is None:
                raise OntapError(f"{step.kind} step has no export policy id")
            if step.kind == CREATE:
                service.create_export_rule(step.policy_id, step.fields)
            elif step.index is None:
                raise OntapError(f"{step.kind} step has no export rule index")
            elif step.kind == UPDATE:
                service.update_export_rule(step.policy_id, step.index, step.fields)
            else:
                service.delete_export_rule(step.policy_id, step.index)
        elif step.ntp:
            if step.kind == CREATE:
                service.create_ntp_server(step.fields["server"])
            else:
                service.delete_ntp_server(step.key[0])
        elif step.route:
            if step.kind == CREATE:
                service.create_route(**step.fields)
            elif step.uuid is None:
                raise OntapError(f"{step.kind} step has no route uuid")
            else:
                service.delete_route(step.uuid)
        elif step.kind == CREATE:
            service.create_interface(**step.fields)
        elif step.uuid is None:
            raise OntapError(f"{step.kind} step has no interface uuid")
        elif step.kind == UPDATE:
            service.update_interface(step.uuid, **step.fields)
        else:
            service.delete_interface(step.uuid)

    @staticmethod
    def _fail(steps: list[Step], step: Step, exc: OntapError, result: OntapApplyResult) -> None:
        result.failed = step
        result.error = _failure_message(steps, result.completed, step, str(exc))
        logger.error("ontap apply failed at '%s' (%s)", _step_meta(step)[2], step.part)

    @classmethod
    def _run(
        cls,
        service: OntapService,
        steps: list[Step],
        result: OntapApplyResult,
        upto: int | None = None,
        start: int = 0,
    ) -> None:
        """Send the steps ``start`` to ``upto``; record the first failure and stop."""
        for step in steps[start:upto]:
            try:
                cls._send(service, step)
            except OntapError as exc:
                cls._fail(steps, step, exc, result)
                return
            result.completed.append(step)

    def _run_cutover(
        self,
        env_name: str,
        service: OntapService,
        plan: OntapPlan,
        result: OntapApplyResult,
    ) -> None:
        """Run the steps before the cluster LIF update, it, then the rest at the new address.

        A lost connection on the cutover step is taken as possibly applied; the run then
        releases the override and waits for the cluster to show the new address at the
        configured host. The steps after it (the route deletes, the NTP and the export-rule
        steps) run on a fresh service at that address.
        """
        if plan.cutover is None:
            return
        steps = plan.steps
        split = next(i for i, s in enumerate(steps) if s.cutover)
        self._run(service, steps, result, split)
        if result.failed is not None:
            return
        step = steps[split]
        try:
            self._send(service, step)
        except OntapConnectionError as exc:
            logger.debug("ontap: no answer to the management LIF update, going on: %s", exc)
        except OntapError as exc:
            self._fail(steps, step, exc, result)
            return
        old, new = plan.cutover
        release_connect_address(PROVIDER_NAME)
        new_settings = load_settings(self.config_dir, env_name)
        poll_service = self._factory(replace(new_settings, timeout=_CUTOVER_POLL_REQUEST_TIMEOUT_S))

        def shows_new_address() -> bool:
            for row in poll_service.list_management_interfaces():
                view = live_view(row)
                if view["name"] == step.key[1] and view["address"] == new:
                    return True
            return False

        if not poll_until(
            shows_new_address,
            timeout=_CUTOVER_TIMEOUT_S,
            interval=_CUTOVER_POLL_S,
            retry_on=(OntapConnectionError, OntapAPIError, OSError),
            label=PROVIDER_NAME,
            sleep=self._sleep,
            monotonic=self._monotonic,
        ):
            result.error = _CUTOVER_RECOVERY_HINT.format(
                name=step.key[1], new=new, old=old, timeout=_CUTOVER_TIMEOUT_S
            )
            return
        result.completed.append(step)
        result.cutover_to = new
        self._settings[env_name] = new_settings
        self._services.pop(env_name, None)
        rest = split + 1
        if rest < len(steps):
            _, new_service = self._service(env_name)
            self._run(new_service, steps, result, start=rest)

    @staticmethod
    def _released(plan: OntapPlan) -> list[ReleasedResource]:
        """List managed rows that left the YAML (ADR-0018), after a full-mode apply."""
        if plan.add_only or plan.managed_resources is None:
            return []
        rows = plan.managed_resources.get(TYPE_NAME, [])
        yaml_names = {r.name for r in plan.resources if r.type == TYPE_NAME}
        unparsed = managed_index(rows).unparsed
        released: list[ReleasedResource] = []
        seen: set[str] = set()
        for row in rows:
            if row.name in yaml_names or row.name in unparsed or row.name in seen:
                continue
            seen.add(row.name)
            released.append({"resource_type": TYPE_NAME, "name": row.name})
        released.extend(
            OntapManager._released_of(
                plan, route_schema.TYPE_NAME, route_schema.desired_from_resources
            )
        )
        released.extend(
            OntapManager._released_of(plan, ntp_schema.TYPE_NAME, ntp_schema.desired_from_resources)
        )
        released.extend(
            OntapManager._released_of(
                plan, export_rule_schema.TYPE_NAME, export_rule_schema.desired_from_resources
            )
        )
        # Management LIFs are never deleted; a row that left the YAML is only released.
        mgmt_rows = plan.managed_resources.get(management_schema.TYPE_NAME, [])
        mgmt_names = {r.name for r in plan.resources if r.type == management_schema.TYPE_NAME}
        for row in mgmt_rows:
            if row.name in mgmt_names or row.name in seen:
                continue
            seen.add(row.name)
            released.append({"resource_type": management_schema.TYPE_NAME, "name": row.name})
        return released

    @staticmethod
    def _released_of(
        plan: OntapPlan,
        type_name: str,
        parse: Callable[[list[ResourceConfig]], Iterable[Any]],
    ) -> list[ReleasedResource]:
        """List managed rows of a type that left the YAML (ADR-0018)."""
        rows = (plan.managed_resources or {}).get(type_name, [])
        seen: set[str] = set()
        yaml_names = {r.name for r in plan.resources if r.type == type_name}
        unparsed = managed_index(rows, parse=parse).unparsed
        released: list[ReleasedResource] = []
        for row in rows:
            if row.name in yaml_names or row.name in unparsed or row.name in seen:
                continue
            seen.add(row.name)
            released.append({"resource_type": type_name, "name": row.name})
        return released

    def destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> OntapApplyResult:
        """Delete the declared LIFs that exist on the cluster.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
            target_resources: Restrict to these resource names.
        """
        return self.apply(
            env_name, self.plan_destroy(env_name, resources, target_resources=target_resources)
        )

    def resource_ids(self, env_name: str, resources: list[ResourceConfig]) -> dict[str, str]:
        """Return ``{resource_name: uuid}`` for the declared LIFs that exist live.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
        """
        desired: list[DesiredInterface] = [
            d for d in desired_from_resources(resources) if not d.absent
        ]
        svms = sorted({d.svm for d in desired})
        mgmt = management_schema.desired_from_resources(resources)
        routes = [r for r in route_schema.desired_from_resources(resources) if not r.absent]
        ntp_servers = [n for n in ntp_schema.desired_from_resources(resources) if not n.absent]
        export_rules = [
            x for x in export_rule_schema.desired_from_resources(resources) if not x.absent
        ]
        if not svms and not mgmt and not routes and not ntp_servers and not export_rules:
            return {}
        _, service = self._service(env_name)
        ids: dict[str, str] = {}
        if svms:
            live = _live_by_key(service.list_interfaces(svms))
            ids.update(
                {
                    d.resource_name: str(live[d.key]["uuid"])
                    for d in desired
                    if d.key in live and live[d.key]["uuid"]
                }
            )
        if mgmt:
            views = {v["name"]: v for v in map(live_view, service.list_management_interfaces())}
            ids.update(
                {
                    d.resource_name: str(views[d.name]["uuid"])
                    for d in mgmt
                    if d.name in views and views[d.name]["uuid"]
                }
            )
        if routes:
            live_routes = _live_routes(service.list_routes())
            ids.update(
                {
                    r.resource_name: str(live_routes[r.key]["uuid"])
                    for r in routes
                    if r.key in live_routes and live_routes[r.key]["uuid"]
                }
            )
        if ntp_servers:
            live_ntp = _live_ntp(service.list_ntp_servers())
            ids.update({n.resource_name: n.server for n in ntp_servers if n.key in live_ntp})
        if export_rules:
            live_rules = _live_export_rules(service.list_export_policies())
            ids.update(
                {
                    x.resource_name: export_rule_schema.export_rule_label(x.key)
                    for x in export_rules
                    if x.key in live_rules
                }
            )
        return ids


def _live_export_rules(
    policies: list[dict[str, Any]],
) -> dict[export_rule_schema.ExportRuleKey, dict[str, Any]]:
    """Index the live export rules by identity (the lowest index wins), as views."""
    views: dict[export_rule_schema.ExportRuleKey, dict[str, Any]] = {}
    for view in sorted(export_rule_schema.live_rules(policies), key=lambda v: v["index"] or 0):
        views.setdefault((view["svm"], view["policy"], ",".join(view["clients"])), view)
    return views


def _live_ntp(rows: list[dict[str, Any]]) -> dict[ntp_schema.NtpKey, dict[str, Any]]:
    """Index the live NTP servers by identity, as comparison views."""
    views: dict[ntp_schema.NtpKey, dict[str, Any]] = {}
    for record in rows:
        view = ntp_schema.live_view(record)
        if view["server"]:
            views.setdefault((view["server"],), view)
    return views


def _live_routes(rows: list[dict[str, Any]]) -> dict[route_schema.RouteKey, dict[str, Any]]:
    """Index the live routes by identity, as comparison views."""
    views: dict[route_schema.RouteKey, dict[str, Any]] = {}
    for record in rows:
        view = route_schema.live_view(record)
        if view["destination"] and view["gateway"]:
            views.setdefault((view["svm"], view["destination"], view["gateway"]), view)
    return views


def _live_by_key(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Index the SVM-scoped live records by identity, as comparison views."""
    views: dict[tuple[str, str], dict[str, Any]] = {}
    for record in rows:
        view = live_view(record)
        if view["scope"] == "svm" and view["svm"] and view["name"]:
            views.setdefault((view["svm"], view["name"]), view)
    return views
