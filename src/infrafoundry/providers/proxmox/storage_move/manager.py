"""Move and remove mounted storages around Terraform (#2189).

Before Terraform, :meth:`StorageMoveManager.release` checks the guests and every node, disables
the old entry and unmounts it; a failure enables again what this run disabled. After Terraform,
:meth:`StorageMoveManager.verify` checks the new mounts. Nothing is ever force- or
lazy-unmounted.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError, NodeSsh
from infrafoundry.providers.proxmox.storage_move.guests import (
    GuestUse,
    StorageUsers,
    read_storage_users,
)
from infrafoundry.providers.proxmox.storage_move.mounts import (
    TRIAL_CLEANUP_EXIT,
    Mount,
    NodeMounts,
    same_source,
)
from infrafoundry.providers.proxmox.storage_move.plan import (
    MOUNTED_BACKENDS,
    REPLACEMENT_FIELDS,
    Change,
    Managed,
    StorageMove,
    StorageMovePlan,
    detect_changes,
    differing_fields,
    lost_settings,
    needs_live,
    source_of,
    storage_name,
    unverified,
)

logger = logging.getLogger(__name__)

SETTLE_SECONDS = 10
"""One ``pvestatd`` cycle, in which a mount could come back."""


class StorageMoveError(RuntimeError):
    """A storage step that cannot go on."""


@dataclass
class StorageMoveResult:
    """What a step did."""

    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    moved: list[StorageMove] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """True when nothing was refused and no step failed."""
        return not self.refusals and self.error is None


def _enable_hint(name: str) -> str:
    return f"pvesm set {name} --disable 0"


def _node_list(value: Any) -> list[str]:
    """Return the nodes sorted: the API returns them in a changing order."""
    items = value.split(",") if isinstance(value, str) else list(value or [])
    return sorted(str(item).strip() for item in items if str(item).strip())


def _is_disabled(entry: Mapping[str, Any]) -> bool:
    return str(entry.get("disable") or "0").lower() not in ("0", "false")


def _path_of(name: str, entry: Mapping[str, Any]) -> str:
    return str(entry.get("path") or f"/mnt/pve/{name}").rstrip("/")


class StorageMoveManager:
    """Reads through the API and unmounts over SSH."""

    def __init__(
        self,
        client: ProxmoxClient,
        ssh: NodeSsh,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        timeout: float = 60,
        interval: float = 3,
    ) -> None:
        """Wire the API client, the SSH runner and the (injectable) clock."""
        self._client = client
        self._mounts = NodeMounts(ssh)
        self._sleep = sleep
        self._clock = clock
        self._timeout = timeout
        self._interval = interval

    # -- live reads ---------------------------------------------------------

    def _list(self, endpoint: str) -> list[dict[str, Any]]:
        data = self._client.get_json(endpoint).get("data")
        if not isinstance(data, list):
            raise StorageMoveError(f"unexpected answer from {endpoint}")
        return data

    def _storages(self) -> dict[str, dict[str, Any]]:
        return {str(e["storage"]): e for e in self._list("storage")}

    def _nodes(self) -> dict[str, bool]:
        """Return every cluster node and whether it is online."""
        nodes = {str(n["node"]): n.get("status") == "online" for n in self._list("nodes")}
        if not nodes:
            raise StorageMoveError("the cluster reports no nodes")
        return dict(sorted(nodes.items()))

    @staticmethod
    def _offline(name: str, scope: list[str], nodes: Mapping[str, bool]) -> list[str]:
        return [
            f"storage '{name}': node '{node}' is not online, so its mount would stay"
            for node in scope
            if not nodes.get(node)
        ]

    def _leftover_images(
        self, name: str, node: str, warnings: list[str], allowed: set[str]
    ) -> list[str]:
        """Return the guest IDs that still have disk images on an enabled storage."""
        try:
            volumes = self._list(f"nodes/{node}/storage/{name}/content")
        except (APIError, StorageMoveError) as exc:
            warnings.append(
                f"storage '{name}': its volumes could not be listed ({exc}); "
                "only the guest configs were checked"
            )
            return []
        return sorted(
            {
                str(v.get("vmid"))
                for v in volumes
                if v.get("content") in ("images", "rootdir") and str(v.get("vmid")) not in allowed
            }
        )

    def _check_guests(
        self,
        entries: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, bool],
        refusals: list[str],
        warnings: list[str],
        allowed: Callable[[GuestUse], bool] = lambda _: False,
        allowed_ids: set[str] | None = None,
    ) -> StorageUsers:
        paths = {name: _path_of(name, entry) for name, entry in entries.items()}
        users = read_storage_users(self._client, paths)
        refusals += [f"could not check {guest} for storage use" for guest in users.unreadable]
        for name, entry in entries.items():
            used = [u for u in users.references.get(name, []) if not allowed(u)]
            if used:
                refusals.append(f"storage '{name}' is used by " + "; ".join(u.label for u in used))
            online = [n for n in _node_list(entry.get("nodes")) or list(nodes) if nodes.get(n)]
            if online and not _is_disabled(entry):
                ids = {str(u.vmid) for u in users.references.get(name, []) if allowed(u)}
                images = self._leftover_images(
                    name, online[0], warnings, ids | (allowed_ids or set())
                )
                if images:
                    refusals.append(
                        f"storage '{name}' holds disk images of guest(s) {', '.join(images)}"
                    )
            warnings += [
                f"{u.label} bind-mounts a path below storage '{name}': it keeps the old mount "
                "until it is stopped and started"
                for u in users.binds.get(name, [])
            ]
        return users

    # -- plan ---------------------------------------------------------------

    def plan(
        self,
        resources: list[ResourceConfig],
        targets: list[str] | None,
        managed: Managed | None,
    ) -> StorageMovePlan:
        """Plan the moves and removals; reads the API only."""
        plan = StorageMovePlan()
        if not needs_live(resources, targets, managed):
            return plan
        changes, plan.refusals = detect_changes(resources, targets, managed, self._storages())
        if not changes:
            return plan
        nodes = self._nodes()
        for change in changes:
            move = self._move(change, list(nodes))
            plan.moves.append(move)
            plan.refusals += self._offline(move.name, list(move.nodes), nodes)
            plan.refusals += [
                f"storage '{move.name}': node '{node}' is not online, so the new address "
                "cannot be used there"
                for node in move.new_nodes
                if node not in move.nodes and not nodes.get(node)
            ]
            if change.wanted and (lost := lost_settings(change.live, change.wanted.config)):
                plan.warnings.append(
                    f"storage '{move.name}' is added again without these settings of the live "
                    f"entry: {', '.join(lost)}. Set them again after the apply"
                )
        self._check_guests({c.name: c.live for c in changes}, nodes, plan.refusals, plan.warnings)
        return plan

    @staticmethod
    def _move(change: Change, cluster: list[str]) -> StorageMove:
        backend = str(change.live.get("type"))
        config = change.wanted.config if change.wanted else None
        return StorageMove(
            name=change.name,
            backend=backend,
            old_source=source_of(backend, change.live),
            new_source=None if config is None else source_of(backend, config),
            nodes=tuple(_node_list(change.live.get("nodes")) or cluster),
            path=_path_of(change.name, change.live),
            disabled=_is_disabled(change.live),
            new_values=()
            if config is None
            else tuple(str(config.get(key)) for key in REPLACEMENT_FIELDS[backend]),
            new_nodes=() if config is None else tuple(_node_list(config.get("nodes")) or cluster),
            new_options=str((config or {}).get("options") or ""),
        )

    # -- release (before Terraform) -----------------------------------------

    def _at_path(self, node: str, path: str, source: str) -> list[Mount]:
        """Return the mounts at *path*, all of which must be of *source*.

        Raises:
            StorageMoveError: If something else is mounted there.
        """
        found = [m for m in self._mounts.read(node) if m.target == path]
        for mount in found:
            if not same_source(mount.source, source):
                raise StorageMoveError(
                    f"node '{node}' has '{mount.source}' mounted at {path}, not '{source}'; "
                    "it is not unmounted"
                )
        return found

    def _unmount(self, node: str, path: str, source: str) -> None:
        for _ in self._at_path(node, path, source):
            try:
                self._mounts.unmount(node, path)
            except CorosyncSshError as exc:
                raise StorageMoveError(
                    f"{exc}. Processes using {path} on '{node}':\n"
                    f"{self._mounts.holders(node, path)}\n"
                    f"Stop them on '{node}' and apply again"
                ) from None

    def _try_new_sources(self, moves: list[StorageMove]) -> str | None:
        """Mount every new NFS source on every node that will use it; return the failure.

        A new server that does not answer would otherwise show only after Terraform has
        deleted the old entry. CIFS needs the password, so it is not tried.
        """
        for move in moves:
            if move.backend != "nfs" or move.new_source is None:
                continue
            for node in move.new_nodes:
                try:
                    self._mounts.trial(node, move.new_source, move.new_options)
                except CorosyncSshError as exc:
                    if exc.returncode == TRIAL_CLEANUP_EXIT:
                        return f"node '{node}': {exc.detail}"
                    return f"node '{node}' cannot mount '{move.new_source}': {exc.detail or exc}"
        return None

    def release(
        self,
        resources: list[ResourceConfig],
        targets: list[str] | None,
        managed: Managed | None,
    ) -> StorageMoveResult:
        """Disable and unmount every storage that Terraform is about to replace or remove."""
        plan = self.plan(resources, targets, managed)
        result = StorageMoveResult(refusals=plan.refusals, warnings=plan.warnings)
        if result.refusals or not plan.moves:
            return result
        try:
            # Every node of every storage first: nothing is written unless all can be reached.
            for move in plan.moves:
                for node in move.nodes:
                    self._at_path(node, move.path, move.old_source)
        except (CorosyncSshError, StorageMoveError) as exc:
            result.error = f"nothing was changed: {exc}"
            return result
        if failure := self._try_new_sources(plan.moves):
            result.error = f"nothing was changed: {failure}"
            return result

        disabled: list[str] = []
        released = False
        try:
            for move in plan.moves:
                if not move.disabled:
                    # Listed first: a failed request may still have disabled it.
                    disabled.append(move.name)
                    self._client.put_json(f"storage/{move.name}", {"disable": 1})
            for move in plan.moves:
                for node in move.nodes:
                    self._unmount(node, move.path, move.old_source)
            self._sleep(SETTLE_SECONDS)
            for move in plan.moves:
                for node in move.nodes:
                    self._unmount(node, move.path, move.old_source)
                    if self._at_path(node, move.path, move.old_source):
                        raise StorageMoveError(
                            f"{move.path} on '{node}' was mounted again after the unmount"
                        )
            released = True
        except (APIError, CorosyncSshError, StorageMoveError) as exc:
            result.error = str(exc)
        finally:
            if not released:
                failed = self._enable(disabled)
                if failed:
                    logger.error("could not enable storage(s) again: %s", "; ".join(failed))
                    result.error = "\n".join([result.error or "interrupted", *failed])
        if not released:
            left = [m.name for m in plan.moves if m.disabled]
            if left:
                result.error = "\n".join(
                    [
                        result.error or "",
                        *(
                            f"storage '{name}' was already disabled and stays disabled; to "
                            f"enable it: {_enable_hint(name)}"
                            for name in left
                        ),
                    ]
                )
            return result
        result.moved = plan.moves
        result.warnings += [
            f"storage '{m.name}' is disabled until Terraform has replaced or removed it; if "
            f"that fails, apply again, or undo with: {_enable_hint(m.name)}"
            for m in plan.moves
        ]
        return result

    def _enable(self, names: list[str]) -> list[str]:
        """Enable the storages again; return one line per failure."""
        failed: list[str] = []
        for name in names:
            try:
                self._client.put_json(f"storage/{name}", {"disable": 0})
            except APIError as exc:
                failed.append(
                    f"storage '{name}' could not be enabled again ({exc.message}); run: "
                    f"{_enable_hint(name)}"
                )
        return failed

    # -- verify (after Terraform) -------------------------------------------

    def verify(
        self,
        resources: list[ResourceConfig],
        targets: list[str] | None,
        managed: Managed | None,
        moved: list[StorageMove],
    ) -> StorageMoveResult:
        """Check that every node mounts each moved storage once, from the declared server."""
        result = StorageMoveResult()
        repeated = {storage_name(r): r for r in unverified(resources, targets, managed)}
        if not moved and not repeated:
            return result
        declared = {storage_name(r): r for r in resources if r.type == "storage"}
        live = self._storages()
        problems: list[str] = []
        wanted: dict[str, ResourceConfig] = {}
        for move in moved:
            if move.new_source is None:
                if move.name in live:
                    problems.append(
                        f"storage '{move.name}' should be removed but still exists, disabled; "
                        f"to enable it: {_enable_hint(move.name)}"
                    )
                continue
            resource = declared[move.name]
            entry = live.get(move.name)
            if entry is None or differing_fields(
                str(resource.config.get("backend")), resource.config, entry
            ):
                problems.append(
                    f"storage '{move.name}' was not replaced; it may still be disabled: apply "
                    f"again, or enable it with {_enable_hint(move.name)}"
                )
                continue
            wanted[move.name] = resource
        moved_names = {m.name for m in moved}
        for name, resource in repeated.items():
            entry = live.get(name)
            backend = str(resource.config.get("backend"))
            if (
                name not in moved_names
                and entry is not None
                and not differing_fields(backend, resource.config, entry)
            ):
                wanted[name] = resource
        wanted = {n: r for n, r in wanted.items() if not _is_disabled(live[n])}
        if wanted:
            problems += self._wait_mounted(wanted, live)
        if problems:
            result.error = "\n".join(problems)
        return result

    def _wait_mounted(
        self, wanted: Mapping[str, ResourceConfig], live: Mapping[str, Mapping[str, Any]]
    ) -> list[str]:
        start = self._clock()
        while True:
            problems: list[str] = []
            stale: list[tuple[str, str, str]] = []
            try:
                nodes = self._nodes()
                for name, resource in wanted.items():
                    for node in _node_list(resource.config.get("nodes")) or list(nodes):
                        problem = self._check_node(name, resource, node, nodes, live[name], stale)
                        if problem:
                            problems.append(problem)
            except (APIError, CorosyncSshError, StorageMoveError) as exc:
                problems.append(f"the mounts could not be checked: {exc}")
            if not problems:
                return []
            if self._clock() - start >= self._timeout:
                return problems + self._stale_help(stale, live)
            self._sleep(self._interval)

    def _check_node(
        self,
        name: str,
        resource: ResourceConfig,
        node: str,
        nodes: Mapping[str, bool],
        entry: Mapping[str, Any],
        stale: list[tuple[str, str, str]],
    ) -> str | None:
        if not nodes.get(node):
            return f"storage '{name}': node '{node}' is not online"
        backend = str(resource.config.get("backend"))
        path = _path_of(name, entry)
        source = source_of(backend, resource.config)
        try:
            found = [m for m in self._mounts.read(node) if m.target == path]
            if len(found) != 1:
                return f"storage '{name}': {len(found)} mounts at {path} on '{node}'"
            address = found[0].address
            reached = address in self._mounts.resolve(node, str(resource.config.get("server")))
            if address and not reached:
                # NFSv4 can share the old connection; the kernel then also shows the old source.
                stale.append((name, node, address))
            if not same_source(found[0].source, source):
                return f"storage '{name}': '{node}' mounts '{found[0].source}', not '{source}'"
            if not reached:
                return (
                    f"storage '{name}': '{node}' still talks to {address}, not to "
                    f"{resource.config.get('server')}"
                )
        except CorosyncSshError as exc:
            return f"storage '{name}': {exc}"
        return None

    def _stale_help(
        self, stale: list[tuple[str, str, str]], live: Mapping[str, Mapping[str, Any]]
    ) -> list[str]:
        """Say what keeps an old NFS connection alive, and how to end it."""
        if not stale:
            return []
        paths = {name: _path_of(name, live[name]) for name, _, _ in stale}
        lines: list[str] = []
        try:
            binds = read_storage_users(self._client, paths).binds
        except APIError as exc:
            binds = {}
            lines.append(f"the containers could not be listed ({exc.message})")
        for name, node, address in stale:
            containers = [u.label for u in binds.get(name, []) if u.node == node]
            try:
                others = [
                    m.target
                    for m in self._mounts.read(node)
                    if m.address == address and m.target != paths[name]
                ]
            except CorosyncSshError as exc:
                others = [f"unknown ({exc})"]
            lines.append(
                f"'{node}' keeps the connection to {address}. Containers bind-mounting "
                f"'{name}': {'; '.join(containers) or 'none found'}. Other mounts using it: "
                f"{', '.join(others) or 'none found'}. Stop those containers, end the other "
                f"mounts, run 'umount {paths[name]}' on '{node}', wait for the storage to be "
                "mounted again, start the containers and apply again"
            )
        return lines

    # -- destroy ------------------------------------------------------------

    @staticmethod
    def _destroyed_storages(
        resources: list[ResourceConfig], targets: list[str] | None
    ) -> dict[str, ResourceConfig]:
        return {
            storage_name(r): r
            for r in resources
            if r.type == "storage"
            and r.config.get("backend") in MOUNTED_BACKENDS
            and (not targets or r.name in targets)
        }

    def check_destroy(
        self, resources: list[ResourceConfig], targets: list[str] | None
    ) -> StorageMoveResult:
        """Refuse a destroy of storages used by guests it keeps, or with a node offline."""
        result = StorageMoveResult()
        storages = self._destroyed_storages(resources, targets)
        if not storages:
            return result
        live = self._storages()
        entries = {name: live[name] for name in storages if name in live}
        if not entries:
            return result
        nodes = self._nodes()
        for name, entry in entries.items():
            scope = _node_list(entry.get("nodes")) or list(nodes)
            result.refusals += self._offline(name, scope, nodes)
        guests = [
            r
            for r in resources
            if r.type in ("vm", "container", "template") and (not targets or r.name in targets)
        ]
        vmids = {str(r.config["vmid"]) for r in guests if r.config.get("vmid") is not None}
        names = {r.name for r in guests if r.config.get("vmid") is None}
        self._check_guests(
            entries,
            nodes,
            result.refusals,
            result.warnings,
            allowed=lambda u: str(u.vmid) in vmids or u.name in names,
            allowed_ids=vmids,
        )
        return result

    def unmount_destroyed(
        self, resources: list[ResourceConfig], targets: list[str] | None
    ) -> StorageMoveResult:
        """Unmount the destroyed storages; the entry must be gone and the source must match."""
        result = StorageMoveResult()
        storages = self._destroyed_storages(resources, targets)
        if not storages:
            return result
        live = self._storages()
        nodes = self._nodes()
        errors: list[str] = []
        for name, resource in storages.items():
            if name in live:
                result.warnings.append(f"storage '{name}' still exists, so it was not unmounted")
                continue
            source = source_of(str(resource.config.get("backend")), resource.config)
            path = f"/mnt/pve/{name}"
            for node in _node_list(resource.config.get("nodes")) or list(nodes):
                if not nodes.get(node):
                    errors.append(f"node '{node}' is not online; {path} was not unmounted")
                    continue
                try:
                    self._unmount(node, path, source)
                except (CorosyncSshError, StorageMoveError) as exc:
                    errors.append(str(exc))
        if errors:
            result.error = "\n".join(errors)
        return result
