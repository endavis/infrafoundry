"""Interface-assignment component manager for OPNsense (ADR-0014, #720).

This manager mirrors the ``VlanManager`` shape: a thin orchestration
layer that loads ``InterfaceAssignmentService`` from the environment
and dispatches add/update/delete operations through the gist-derived
PHP controller. The runner (``OPNsenseDirectRunner``) instantiates
this manager once per plan/apply/destroy and delegates.

Apply flow:

1. ``apply()`` lists live state and computes the diff first (the list
   endpoint needs no controller; with it, assignments on an absent device
   are listed too, #1499), then checks for lockout conflicts.
2. Only when the (filtered) diff is non-empty does it run the
   SSH-target resolution (from ``provider_settings.opnsense``: ``ssh_host``,
   ``ssh_user``, ``ssh_port``, ``ssh_key``, falling back to the ``api_url``
   host; ``OPNSENSE_SSH_HOST`` only under ``INFRAFOUNDRY_ALLOW_ENV_OVERRIDE``;
   an unresolved host raises ``RuntimeError`` with an actionable message, #1274)
   and ``installer.ensure_installed(target)``, which SCPs the controller PHP if its
   on-box checksum doesn't match the local source. Idempotent.
   The runner calls ``apply`` twice (``deletes_only`` first, #1271), so
   each pass installs only when it has writes.
3. The service ``compute_diff`` + ``apply_diff`` does the actual
   CRUD against the controller's REST endpoints. Each REST call
   triggers ``interface reconfigure all`` server-side via configd;
   there is no end-of-batch reconfigure step (differs from VLAN's
   pattern).

Management address cutover (#1903, #1908, ADR-0056): an update that changes the static
IPv4 or IPv6 address the run connects through is held back from the forward writes.
``find_cutover`` checks it before any write, ``apply_cutover`` runs it after the forward
pass (install the controller, ``setAddress`` detached, release ``--connect-address``,
poll at the configured ``api_url`` until the new address answers).

A device change, or a mode change that drops a runtime (DHCP) address, on the interface the
run connects through is refused before any write (#2147). Connect through another interface
to make it.

Destroy flow honors ``lock: true`` per-resource — locked entries are
skipped and reported under ``locked_skipped``.
"""

from __future__ import annotations

import dataclasses
import ipaddress
import logging
import socket
import time
from collections.abc import Callable
from typing import Any, ClassVar, Literal
from urllib.parse import urlsplit

import httpx

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.connect_address import (
    connect_address_for,
    poll_until,
    release_connect_address,
)
from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.types import ResourceOutcome

from ..extensions.interface_assignments import SshTarget, build_ssh_target, installer
from ..firewalls import allows_env_override, firewall_settings
from ..services._credentials import resolve_credentials, resolve_ssh_settings
from ..services.interface_assignment import (
    Diff,
    InterfaceAssignmentConfig,
    InterfaceAssignmentService,
    LiveInterfaceAssignment,
    _describe_failure,
    _is_success,
    _needs_update,
    _project_live_ipv4,
    _project_live_ipv6,
    find_connection_lockouts,
    find_disable_lockouts,
    find_lockout_conflicts,
    interface_assignment_configs_from_resources,
    management_family,
    management_update,
)
from ._managed import managed_keys as derive_managed_keys
from .base import BaseComponentManager

logger = logging.getLogger(__name__)


# Pre-flight credential check: SSH credentials are required for the
# one-time controller install. Missing credentials must fail the
# manager with a clear actionable message before any diff is computed.
_SSH_PREFLIGHT_MESSAGE = (
    "interface_assignments writes require SSH credentials for one-time "
    "controller install, but no SSH host resolved. Set ssh_host (and optionally "
    "ssh_user, ssh_port, ssh_key) in provider_settings.opnsense, or set api_url "
    "so the host is derived from it. OPNSENSE_SSH_HOST / OPNSENSE_API_URL apply "
    "only with INFRAFOUNDRY_ALLOW_ENV_OVERRIDE=1; OPNSENSE_SSH_USER/PORT/KEY "
    "always apply. Key auth only (ssh-agent or ~/.ssh/config); no password support. "
    "See src/infrafoundry/providers/opnsense/extensions/interface_assignments/PROVENANCE.md."
)

#: How long ``apply_cutover`` waits for the firewall to answer at the new address.
_CUTOVER_TIMEOUT_S = 180
_CUTOVER_POLL_S = 5.0
_CUTOVER_POLL_REQUEST_TIMEOUT_S = 10

_CUTOVER_RECOVERY_HINT = (
    "interface '{name}': the firewall did not answer at {new} within {timeout}s after "
    "the address change; it may still be at {old}. Check from the console (OPNsense "
    "console option 2, 'Set interface IP address') or the GUI at the old address. Once "
    "it answers at the new address, rerun without --connect-address, or with "
    "--connect-address {provider}={old} if it is still at the old one."
)

_CUTOVER_MISSING_OPTION = (
    "interfaces.assignments: '{name}' carries the address this run connects through "
    "({old}); changing it cuts the connection. Set api_url to the new address and rerun "
    "with --connect-address {provider}={old} (see docs/guides/renumbering.md)."
)

_CUTOVER_API_URL_MISMATCH = (
    "interfaces.assignments: api_url still points at {current}; set it to the new "
    "address {new} before changing the management address of '{name}'."
)


def _cutover_addresses(
    live: LiveInterfaceAssignment,
    want: InterfaceAssignmentConfig,
    family: Literal["ipv4", "ipv6"],
) -> tuple[str, int | None, str, int]:
    """Return ``(old address, old subnet, new address, new subnet)`` of the cutover.

    Raises:
        RuntimeError: If the desired config has no static address of that family.
    """
    if family == "ipv6":
        _, old_address, old_subnet, _ = _project_live_ipv6(live)
        new_address, new_subnet = want.ipv6_address, want.ipv6_subnet
    else:
        _, old_address, old_subnet = _project_live_ipv4(live)
        new_address, new_subnet = want.ipv4_address, want.ipv4_subnet
    if new_address is None or new_subnet is None:
        raise RuntimeError(
            f"interface '{want.name}': no static {'IPv6' if family == 'ipv6' else 'IPv4'} "
            "address to change to"
        )
    return (old_address or "", old_subnet, new_address, new_subnet)


def _host_addresses(host: str) -> set[str]:
    """Return the IP addresses ``host`` is, or resolves to (best effort).

    Args:
        host: An IP literal or a hostname.

    Returns:
        Normalised addresses; empty when a hostname does not resolve.
    """
    try:
        return {str(ipaddress.ip_address(host))}
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        # The host comes from the resolved credentials, so it is not logged.
        logger.debug("could not resolve the api_url host; no management address detected")
        return set()
    found: set[str] = set()
    for info in infos:
        raw = str(info[4][0]).split("%", 1)[0]
        try:
            found.add(str(ipaddress.ip_address(raw)))
        except ValueError:
            continue
    return found


class InterfaceAssignmentManager(BaseComponentManager):
    """Manager for OPNsense interface-assignment operations (full CRUD).

    Public interface mirrors ``VlanManager`` so the runner's dispatch
    table can call any registered manager uniformly.
    """

    #: Deletes are limited to the rows InfraFoundry applied before (ADR-0018).
    DELETE_SCOPE: ClassVar[str] = "managed_set"

    #: The runner deletes in a separate phase before this type's adds and updates,
    #: and before the VLAN delete, since OPNsense refuses to delete an assigned
    #: VLAN (#1271).
    SPLIT_DELETE_PHASE: ClassVar[bool] = True

    #: The runner calls ``find_cutover`` before any write and ``apply_cutover`` after the
    #: forward pass, so a change to the management address goes last (#1903).
    CUTOVER: ClassVar[bool] = True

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
        provider_name: str = "opnsense",
    ) -> Diff:
        """Compute the add/update/delete diff for the given resources.

        Args:
            env_name: Active environment name.
            resources: ``interface_assignments`` ``ResourceConfig``
                entries (filtered upstream).
            add_only: If ``True``, suppress deletes for live entries
                not in YAML.
            managed_resources: Rows InfraFoundry applied before (ADR-0018). When given,
                only live assignments matching them may be deleted, and ``lan`` and
                ``wan`` never are; ``None`` deletes every live assignment missing
                from YAML.
            provider_name: Provider identifier (defaults to
                ``opnsense``).

        Returns:
            ``Diff`` describing what apply would do.
        """
        service = InterfaceAssignmentService.from_environment(
            env_name, provider_name, self.config_dir
        )
        desired = interface_assignment_configs_from_resources(resources)
        live = service.list()
        diff = service.compute_diff(
            desired,
            live,
            add_only=add_only,
            managed_keys=derive_managed_keys(
                managed_resources,
                interface_assignment_configs_from_resources,
                type_name="interfaces.assignments",
            ),
        )
        self._check_disable_lockout(diff, env_name, provider_name)
        self._check_connection_lockout(diff, env_name, provider_name)
        checked = self._check_cutover(diff, env_name, provider_name)
        if checked is not None:
            diff.cutover = (checked[0], checked[1])
            diff.cutover_family = checked[2]
        return diff

    def find_cutover(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
    ) -> tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig] | None:
        """Find the update that changes the address this run connects through.

        The runner calls this before any write, so a wrong invocation (no
        ``--connect-address``, ``api_url`` not at the new address, an unsupported
        shape) fails with nothing changed.

        Args:
            env_name: Active environment name.
            resources: ``interface_assignments`` ``ResourceConfig`` entries.
            add_only: If ``True``, suppress deletes.
            managed_resources: Rows InfraFoundry applied before (ADR-0018).
            provider_name: Provider identifier (defaults to ``opnsense``).

        Returns:
            The ``(live, want)`` pair of the management update, or ``None``.

        Raises:
            RuntimeError: If the management address change is not supported or not
                set up correctly.
        """
        return self.plan(
            env_name,
            resources,
            add_only=add_only,
            managed_resources=managed_resources,
            provider_name=provider_name,
        ).cutover

    def apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        add_only: bool = False,
        managed_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
        deletes_only: bool = False,
    ) -> dict[str, Any]:
        """Apply the diff: add/update/delete assignments via the gist controller.

        Pre-flight order:

        1. Compute the diff against live state (``service.list()`` needs
           no controller; without it, assignments on an absent device are
           not visible, #1499). With ``deletes_only`` the adds and updates are
           dropped.
        2. Lockout pre-flight refuses application if a planned ``add``
           would collide with an already-bound device.
        3. Only when the diff is non-empty: SSH credential pre-flight
           (raises ``RuntimeError`` with an actionable message if
           credentials are absent), then ``installer.ensure_installed()``
           SCPs the PHP controller if needed. Idempotent.
        4. Dispatch the diff via ``service.apply_diff``. First HTTP
           400 stops further ops; the caller-visible ``message``
           names what succeeded so manual continuation is possible.

        Args:
            env_name: Active environment name.
            resources: ``interface_assignments`` ``ResourceConfig`` entries.
            auto_approve: Currently a no-op; the diff engine itself
                is the gate.
            add_only: If ``True``, suppress deletes.
            managed_resources: Rows InfraFoundry applied before (ADR-0018). When given,
                only live assignments matching them may be deleted, and ``lan`` and
                ``wan`` never are; ``None`` deletes every live assignment missing
                from YAML.
            provider_name: Provider identifier (defaults to
                ``opnsense``).
            deletes_only: If ``True``, apply only the deletes. The runner's delete
                phase (``SPLIT_DELETE_PHASE``) sets it so an assignment goes before
                the VLAN it uses (#1271).

        Returns:
            Dict with ``success``, ``resources_created``,
            ``resources_updated``, ``resources_deleted``,
            ``resource_outcomes``, and an optional ``message`` field.

        Raises:
            RuntimeError: If SSH credentials needed for the controller
                install are missing, or the installer / lockout
                pre-flight fail.
        """
        del auto_approve  # diff engine is the gate; flag accepted for protocol shape

        service = InterfaceAssignmentService.from_environment(
            env_name, provider_name, self.config_dir
        )
        desired = interface_assignment_configs_from_resources(resources)
        live = service.list()
        unresolved_managed: set[str] = set()
        diff = service.compute_diff(
            desired,
            live,
            add_only=add_only,
            managed_keys=derive_managed_keys(
                managed_resources,
                interface_assignment_configs_from_resources,
                type_name="interfaces.assignments",
                unresolved=unresolved_managed,
            ),
        )

        if deletes_only:
            diff.adds = []
            diff.updates = []

        # The management address change waits for apply_cutover; without
        # --connect-address _check_cutover raises before anything is written.
        cutover_pending = False
        self._check_disable_lockout(diff, env_name, provider_name)
        self._check_connection_lockout(diff, env_name, provider_name)
        checked = self._check_cutover(diff, env_name, provider_name)
        if checked is not None:
            cutover_pending = True
            diff.updates = self._without_management_address(
                diff.updates, (checked[0], checked[1]), checked[2]
            )

        # Pre-flight 1: lockout check before mutating.
        conflicts = find_lockout_conflicts(diff, live)
        if conflicts:
            joined = "; ".join(conflicts)
            raise RuntimeError(f"interface_assignments lockout conflicts: {joined}")

        # Pre-flight 2: only a write needs SSH credentials and the PHP
        # controller. Listing falls back to the core interfaces endpoint, so an empty
        # (filtered) diff never installs and the runner's two passes do not
        # repeat the install.
        if not diff.is_empty:
            installer.ensure_installed(self._resolve_ssh_target(env_name, provider_name))

        outcomes = self._build_outcomes(diff)
        apply_result = service.apply_diff(diff)

        result: dict[str, Any] = {
            "success": apply_result.succeeded,
            "resources_created": apply_result.created,
            "resources_updated": apply_result.updated,
            "resources_deleted": apply_result.deleted,
            "resource_outcomes": outcomes,
            "unresolved_managed": sorted(unresolved_managed),
        }
        if apply_result.warnings:
            result["warnings"] = list(apply_result.warnings)
        if cutover_pending:
            result["cutover_pending"] = True
        if apply_result.failure_message is not None:
            # Surface partial-success counts in the operator-facing
            # message so manual continuation is possible.
            result["message"] = (
                f"{apply_result.failure_message}; partial success — "
                f"created={apply_result.created} updated={apply_result.updated} "
                f"deleted={apply_result.deleted}"
            )
        return result

    def destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        auto_approve: bool = True,
        provider_name: str = "opnsense",
    ) -> dict[str, Any]:
        """Delete every assignment named in ``resources`` from the live OPNsense box.

        Locked entries are honored: ``lock: true`` resources are
        skipped and counted in the response under ``locked_skipped``.

        Args:
            env_name: Active environment name.
            resources: ``interface_assignments`` ``ResourceConfig``
                entries to destroy.
            auto_approve: Currently a no-op.
            provider_name: Provider identifier (defaults to
                ``opnsense``).

        Returns:
            Dict with ``resources_destroyed`` and ``locked_skipped``
            counts.

        Raises:
            RuntimeError: If SSH credentials needed for the controller
                install are missing, or installer setup fails.
        """
        del auto_approve

        # Pre-flight (matches apply()): the controller must be present
        # before we can dispatch delItem. Idempotent fast-path on
        # repeat destroys.
        installer.ensure_installed(self._resolve_ssh_target(env_name, provider_name))

        service = InterfaceAssignmentService.from_environment(
            env_name, provider_name, self.config_dir
        )
        desired = interface_assignment_configs_from_resources(resources)
        live = service.list()
        live_by_key: dict[str, LiveInterfaceAssignment] = {v.diff_key: v for v in live}

        deleted = 0
        locked_skipped = 0
        for cfg in desired:
            if cfg.lock:
                locked_skipped += 1
                continue
            existing = live_by_key.get(cfg.diff_key)
            if existing is None:
                continue
            service.delete(existing.identifier)
            deleted += 1

        return {
            "success": True,
            "resources_destroyed": deleted,
            "locked_skipped": locked_skipped,
        }

    # ------------------------------------------------------------------
    # State / migration helpers
    # ------------------------------------------------------------------

    def get_resource_ids(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        provider_name: str = "opnsense",
    ) -> dict[str, str]:
        """Return ``{resource_name: identifier}`` for live entries matching ``resources``.

        For interface assignments the live ``identifier`` doubles as
        the resource ID — there's no UUID layer, the logical name is
        the primary key on the box.

        Args:
            env_name: Active environment name.
            resources: ``interface_assignments`` ``ResourceConfig``
                entries.
            provider_name: Provider identifier (defaults to
                ``opnsense``).

        Returns:
            Mapping of resource name to live identifier. Resources
            without a matching live record are omitted.
        """
        configs = interface_assignment_configs_from_resources(resources)
        if not configs:
            return {}
        service = InterfaceAssignmentService.from_environment(
            env_name, provider_name, self.config_dir
        )
        live_by_id = {entry.identifier: entry for entry in service.list()}
        return {
            cfg.name: live_by_id[cfg.name].identifier for cfg in configs if cfg.name in live_by_id
        }

    def migrate(self, env_name: str, *, provider_name: str = "opnsense") -> str:
        """Export the current interface assignments to InfraFoundry YAML.

        Args:
            env_name: Active environment name.
            provider_name: Provider identifier (defaults to ``opnsense``).

        Returns:
            YAML string containing the live assignments in
            resource-centric form.
        """
        service = InterfaceAssignmentService.from_environment(
            env_name, provider_name, self.config_dir
        )
        return service.export_to_yaml()

    # ------------------------------------------------------------------
    # Internal helpers (defined before ``list`` so list[...] annotations
    # below resolve to the builtin)
    # ------------------------------------------------------------------

    def apply_cutover(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: list[ResourceConfig] | None = None,
        provider_name: str = "opnsense",
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> dict[str, Any]:
        """Change the management address, release the override and wait for the new one.

        Order: install the controller at the connect address, ``setAddress`` detached
        at the old address (a lost reply is expected), release ``--connect-address``,
        then poll through a fresh client at the configured ``api_url`` until the
        interface shows the new address.

        Args:
            env_name: Active environment name.
            resources: ``interface_assignments`` ``ResourceConfig`` entries.
            add_only: If ``True``, suppress deletes (as in the plan).
            managed_resources: Rows InfraFoundry applied before (ADR-0018).
            provider_name: Provider identifier (defaults to ``opnsense``).
            sleep: Sleep function; a test seam.
            monotonic: Clock; a test seam.

        Returns:
            The apply result dict; zero counts when no cutover is pending.

        Raises:
            RuntimeError: If ``setAddress`` fails (the address did not change and the
                override stays), or the new address does not answer in time.
        """
        pair = self.find_cutover(
            env_name,
            resources,
            add_only=add_only,
            managed_resources=managed_resources,
            provider_name=provider_name,
        )
        if pair is None:
            return {
                "success": True,
                "resources_created": 0,
                "resources_updated": 0,
                "resources_deleted": 0,
                "resource_outcomes": [],
            }
        live, want = pair
        family = management_family(live, want, self._connect_addresses(env_name, provider_name))
        if family is None:
            raise RuntimeError(f"interface '{want.name}': no management address to change")
        old_address, _, new_address, new_subnet = _cutover_addresses(live, want, family)

        installer.ensure_installed(self._resolve_ssh_target(env_name, provider_name))
        service = InterfaceAssignmentService.from_environment(
            env_name, provider_name, self.config_dir
        )
        try:
            response = service.set_address(live.identifier, new_address, new_subnet, detach=True)
        except httpx.TransportError as exc:
            logger.warning(
                "%s: no reply to setAddress for '%s' (%s); the address may already have moved",
                provider_name,
                want.name,
                exc,
            )
        except APIError as exc:
            raise RuntimeError(
                f"setAddress {want.name}: {exc}; the address did not change"
            ) from exc
        else:
            if not _is_success(response):
                raise RuntimeError(
                    f"{_describe_failure(response, f'setAddress {want.name}')}; "
                    "the address did not change"
                )

        release_connect_address(provider_name)
        poll_service = InterfaceAssignmentService(
            InterfaceAssignmentService.client_from_environment(
                env_name,
                provider_name,
                self.config_dir,
                timeout=_CUTOVER_POLL_REQUEST_TIMEOUT_S,
            )
        )

        def shows_new_address(row: LiveInterfaceAssignment) -> bool:
            if family == "ipv6":
                return _project_live_ipv6(row) == ("static", new_address, new_subnet, None)
            return _project_live_ipv4(row) == ("static", new_address, new_subnet)

        def answers_at_new_address() -> bool:
            return any(
                row.identifier == want.name and shows_new_address(row)
                for row in poll_service.list()
            )

        if not poll_until(
            answers_at_new_address,
            timeout=_CUTOVER_TIMEOUT_S,
            interval=_CUTOVER_POLL_S,
            retry_on=(APIError, httpx.TransportError, OSError),
            label=provider_name,
            sleep=sleep,
            monotonic=monotonic,
        ):
            raise RuntimeError(
                _CUTOVER_RECOVERY_HINT.format(
                    name=want.name,
                    new=new_address,
                    old=old_address,
                    timeout=_CUTOVER_TIMEOUT_S,
                    provider=provider_name,
                )
            )

        return {
            "success": True,
            "resources_created": 0,
            "resources_updated": 1,
            "resources_deleted": 0,
            "resource_outcomes": [
                ResourceOutcome(
                    address=f"opnsense_interface_assignment.{want.name}",
                    action="update",
                    resource_name=want.name,
                )
            ],
        }

    def _connect_addresses(self, env_name: str, provider_name: str) -> set[str]:
        """Return the addresses this run reaches the firewall at.

        With ``--connect-address`` that is the override; otherwise the ``api_url`` host
        (an IP literal, or a hostname resolved best effort).
        """
        override = connect_address_for(provider_name)
        if override:
            return {override}
        return self._api_url_addresses(env_name, provider_name)

    def _api_url_addresses(self, env_name: str, provider_name: str) -> set[str]:
        """Return the addresses the configured ``api_url`` host is, or resolves to."""
        settings = self._load_provider_settings(env_name, provider_name)
        if not settings:
            return set()
        api_url = resolve_credentials(
            settings, allow_env_override=allows_env_override(provider_name)
        )[0]
        host = urlsplit(api_url).hostname
        return _host_addresses(host) if host else set()

    def _check_disable_lockout(self, diff: Diff, env_name: str, provider_name: str) -> None:
        """Refuse a plan that disables the interface this run connects through.

        Raises:
            RuntimeError: If an update sets ``enabled: false`` on an interface whose
                live static address is one this run reaches the firewall at.
        """
        if not any(not want.enabled for _, want in diff.updates):
            return
        try:
            conflicts = find_disable_lockouts(
                diff, self._connect_addresses(env_name, provider_name)
            )
        except ValueError as exc:
            raise RuntimeError(f"interfaces.assignments: {exc}") from exc
        if conflicts:
            raise RuntimeError(f"interface_assignments lockout conflicts: {'; '.join(conflicts)}")

    def _check_connection_lockout(self, diff: Diff, env_name: str, provider_name: str) -> None:
        """Refuse a plan that moves or re-modes the interface this run connects through.

        It runs before the cutover check, so a device change is refused with or without
        ``--connect-address`` and never reaches the forward writes (#2147).

        Raises:
            RuntimeError: If an update changes the device of an interface that carries
                an address this run reaches the firewall at, or changes the mode of a
                runtime address of such an interface so that the address goes away.
        """
        if not diff.updates:
            return
        conflicts = find_connection_lockouts(diff, self._connect_addresses(env_name, provider_name))
        if conflicts:
            raise RuntimeError(f"interface_assignments lockout conflicts: {'; '.join(conflicts)}")

    def _check_cutover(
        self, diff: Diff, env_name: str, provider_name: str
    ) -> tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig, Literal["ipv4", "ipv6"]] | None:
        """Find the management update and check the run is set up for it.

        Returns:
            The ``(live, want, family)`` triple when the cutover is supported and
            ready, or ``None`` when no update touches the address this run connects through.

        Raises:
            RuntimeError: If the update is unsupported, ``--connect-address`` is
                missing, or ``api_url`` does not point at the new address.
        """
        if not diff.updates:
            return None
        try:
            connect = self._connect_addresses(env_name, provider_name)
            pair = management_update(diff, connect)
            family = management_family(*pair, connect) if pair is not None else None
        except ValueError as exc:
            raise RuntimeError(f"interfaces.assignments: {exc}") from exc
        if pair is None or family is None:
            return None
        live, want = pair
        old_address, _, new_address, _ = _cutover_addresses(live, want, family)
        if connect_address_for(provider_name) is None:
            raise RuntimeError(
                _CUTOVER_MISSING_OPTION.format(
                    name=want.name, old=old_address, provider=provider_name
                )
            )
        targets = self._api_url_addresses(env_name, provider_name)
        if new_address not in targets:
            raise RuntimeError(
                _CUTOVER_API_URL_MISMATCH.format(
                    current=", ".join(sorted(targets)) or "an address that does not resolve",
                    new=new_address,
                    name=want.name,
                )
            )
        return (live, want, family)

    @staticmethod
    def _without_management_address(
        updates: list[tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig]],
        pair: tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig],
        family: Literal["ipv4", "ipv6"] = "ipv4",
    ) -> list[tuple[LiveInterfaceAssignment, InterfaceAssignmentConfig]]:
        """Drop the management address from the forward writes.

        The interface keeps its other changes, sent with ``ipv4: keep`` (or
        ``ipv6: keep`` for an IPv6 cutover); when nothing else differs its update
        is dropped.
        """
        live, want = pair
        if family == "ipv6":
            kept = dataclasses.replace(
                want, ipv6_type=None, ipv6_address=None, ipv6_subnet=None, ipv6_track=None
            )
        else:
            kept = dataclasses.replace(want, ipv4_type=None, ipv4_address=None, ipv4_subnet=None)
        result = [item for item in updates if item[1] is not want]
        if _needs_update(live, kept):
            result.append((live, kept))
        return result

    def _load_provider_settings(self, env_name: str, provider_name: str) -> dict[str, Any]:
        """Load the env's ``provider_settings`` entry for ``provider_name``.

        Args:
            env_name: Active environment name.
            provider_name: Provider identifier.

        Returns:
            The provider's settings dict (empty when none are configured).
        """
        config_manager = ConfigManager(self.config_dir)
        env_config = config_manager.load_environment(env_name)
        from infrafoundry.secrets.environment import resolve_secret_settings

        return (
            resolve_secret_settings(env_config, firewall_settings(env_config, provider_name)) or {}
        )

    def _resolve_ssh_target(self, env_name: str, provider_name: str) -> SshTarget:
        """Resolve the installer's SSH target from the env's provider settings.

        Raises ``RuntimeError`` with an actionable message when no host
        resolves, so the operator gets a coherent failure mode instead of a
        deep ssh traceback at SCP time.

        Args:
            env_name: Active environment name.
            provider_name: Provider identifier.

        Returns:
            The ``SshTarget`` to pass to ``installer.ensure_installed``.

        Raises:
            RuntimeError: If no SSH host resolves, or the port / key is invalid.
        """
        ssh = resolve_ssh_settings(
            self._load_provider_settings(env_name, provider_name),
            allow_env_override=allows_env_override(provider_name),
        )
        # During a renumbering the device is only reachable at its current address (#1900).
        host = connect_address_for(provider_name) or ssh.host
        if not host:
            raise RuntimeError(_SSH_PREFLIGHT_MESSAGE)
        return build_ssh_target(host, user=ssh.user, port=ssh.port, key=ssh.key)

    @staticmethod
    def _build_outcomes(diff: Diff) -> list[ResourceOutcome]:
        """Build ``ResourceOutcome`` entries for every operation in ``diff``.

        Mirrors ``VlanManager._build_outcomes``: address shape is
        ``opnsense_interface_assignment.{name}``; the deleted-by-IaC
        path uses the live record's identifier (which doubles as
        ``name`` for this component).
        """
        outcomes: list[ResourceOutcome] = []

        for cfg in diff.adds:
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_interface_assignment.{cfg.name}",
                    action="add",
                    resource_name=cfg.name,
                )
            )

        for _live, want in diff.updates:
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_interface_assignment.{want.name}",
                    action="update",
                    resource_name=want.name,
                )
            )

        for live in diff.deletes:
            outcomes.append(
                ResourceOutcome(
                    address=f"opnsense_interface_assignment.{live.identifier}",
                    action="delete",
                    resource_name=live.identifier,
                )
            )

        return outcomes

    # ------------------------------------------------------------------
    # Read paths (defined last so ``list`` does not shadow the builtin
    # in earlier annotations)
    # ------------------------------------------------------------------

    def list(
        self, env_name: str, *, provider_name: str = "opnsense"
    ) -> list[LiveInterfaceAssignment]:
        """Return the live interface assignments on the OPNsense box.

        Args:
            env_name: Active environment name.
            provider_name: Provider identifier (defaults to ``opnsense``).
        """
        service = InterfaceAssignmentService.from_environment(
            env_name, provider_name, self.config_dir
        )
        return service.list()
