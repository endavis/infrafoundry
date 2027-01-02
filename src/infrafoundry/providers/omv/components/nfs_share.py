"""Planner, applier and destroyer for NFS access entries on one OpenMediaVault NAS (#2190).

``NfsShareManager`` reads ``NFS.getShareList`` once, diffs the declared ``nfs_share``
resources against it and orders the writes: creates, updates, deletes. ``apply`` refuses to
write while the NAS holds pending configuration changes, stops at the first failed write, and
deploys once with ``Config.applyChanges``. ``Config.revertChanges`` is never called: it would
drop other people's changes too.

An entry's identity is ``(shared folder name, client)``. An existing entry is updated in place,
because its uuid is the export's ``fsid``. Only managed entries (ADR-0018) are ever deleted.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.managed_set import ReleasedResource
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.types import ResourceOutcome

from ..client import OmvClient, OmvConnectionError, OmvRpc
from ..schema import (
    SLUG,
    TYPE_NAME,
    DesiredShare,
    ShareKey,
    desired_from_resources,
    live_client,
    parse_extra,
    share_label,
)
from ..settings import OmvSettings, load_settings
from .certificate import NEW_OBJECT_UUID

logger = logging.getLogger(__name__)

CREATE = "create"
UPDATE = "update"
DELETE = "delete"

OWN_MODULES = ("nfs", "avahi", "fstab")
"""Configuration modules an ``NFS`` write can mark dirty."""

_RESTART_NOTE = "the NFS server restarts, clients may pause"


@dataclass(frozen=True)
class LiveShare:
    """One row of ``NFS.getShareList``."""

    uuid: str
    sharedfolderref: str
    mntentref: str
    folder: str
    raw_client: str
    options: str
    extra: str
    comment: str

    @property
    def key(self) -> ShareKey:
        """The identity, with the client normalised."""
        return (self.folder, live_client(self.raw_client))

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> LiveShare:
        """Parse one list row.

        Args:
            row: A ``getShareList`` data item.
        """

        def text(name: str) -> str:
            return str(row.get(name) or "")

        return cls(
            text("uuid"),
            text("sharedfolderref"),
            text("mntentref"),
            text("sharedfoldername"),
            text("client"),
            text("options"),
            text("extraoptions"),
            text("comment"),
        )


@dataclass(frozen=True)
class Step:
    """One write."""

    kind: str
    resource_name: str
    key: ShareKey
    uuid: str
    params: dict[str, Any]
    detail: str
    replaces: bool = False
    """True for a write that belongs to a changed identity of ``resource_name``."""

    @property
    def line(self) -> str:
        """The plan line of this step."""
        return f"{self.kind} {TYPE_NAME} '{self.resource_name}' {self.detail}"


@dataclass
class NfsPlan:
    """The planned writes and what the plan noticed."""

    steps: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unmanaged: dict[str, list[str]] = field(default_factory=dict)
    pending: bool = False
    """True when the NAS holds configuration changes that are not deployed."""

    @property
    def has_changes(self) -> bool:
        """True when something would be written."""
        return bool(self.steps)

    @property
    def counts(self) -> dict[str, int]:
        """Creates, updates and deletes."""
        return _counts(self.steps)

    def summary_lines(self) -> list[str]:
        """One line per step, plus the restart note."""
        lines = [step.line for step in self.steps]
        return [*lines, _RESTART_NOTE] if lines else lines


@dataclass
class NfsApplyResult:
    """The outcome of an apply or destroy."""

    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    outcomes: list[ResourceOutcome] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    released: list[ReleasedResource] = field(default_factory=list)
    completed: list[Step] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """True when every write was stored and deployed."""
        return self.error is None


@dataclass
class _ManagedRows:
    keys: dict[str, ShareKey] = field(default_factory=dict)
    """Managed row name to identity."""
    unparsed: set[str] = field(default_factory=set)
    """Names of rows that no longer parse (never deleted or released)."""


def _managed_rows(rows: list[ResourceConfig]) -> _ManagedRows:
    managed = _ManagedRows()
    for row in rows:
        try:
            keys = [d.key for d in desired_from_resources([row])]
        except ValueError, TypeError, KeyError:
            logger.warning(
                "omv: managed row %r could not be parsed; it will not be deleted or released",
                row.name,
            )
            managed.unparsed.add(row.name)
            continue
        for key in keys:
            managed.keys[row.name] = key
    return managed


def _counts(steps: list[Step]) -> dict[str, int]:
    return {kind: sum(1 for s in steps if s.kind == kind) for kind in (CREATE, UPDATE, DELETE)}


def _settings_text(options: str, extra: str, comment: str | None) -> str:
    text = f"options={options} extra_options='{extra}'"
    return text if comment is None else f"{text} comment='{comment}'"


def _single(live: Mapping[ShareKey, list[LiveShare]], key: ShareKey) -> LiveShare | None:
    found = live.get(key, [])
    if len(found) > 1:
        uuids = ", ".join(s.uuid for s in found)
        raise InfraFoundryError(
            f"{TYPE_NAME} {share_label(key)} exists more than once on the NAS (uuids {uuids}); "
            "delete the extra entry in the web UI"
        )
    return found[0] if found else None


def _create_step(desired: DesiredShare, folder_ref: str, *, replaces: bool) -> Step:
    extra = ",".join(desired.extra_options)
    params = {
        "uuid": NEW_OBJECT_UUID,
        "sharedfolderref": folder_ref,
        "mntentref": NEW_OBJECT_UUID,
        "client": desired.client,
        "options": desired.options,
        "extraoptions": extra,
        "comment": desired.comment or "",
    }
    detail = (
        f"{share_label(desired.key)}: {_settings_text(desired.options, extra, desired.comment)}"
    )
    return Step(CREATE, desired.resource_name, desired.key, "", params, detail, replaces)


def _update_step(desired: DesiredShare, live: LiveShare) -> Step | None:
    comment_differs = desired.comment is not None and desired.comment != live.comment
    if (
        desired.options == live.options.strip()
        and set(desired.extra_options) == set(parse_extra(live.extra))
        and not comment_differs
    ):
        return None
    extra = ",".join(desired.extra_options)
    comment = live.comment if desired.comment is None else desired.comment
    params = {
        "uuid": live.uuid,
        "sharedfolderref": live.sharedfolderref,
        "mntentref": live.mntentref,
        "client": live.raw_client,
        "options": desired.options,
        "extraoptions": extra,
        "comment": comment,
    }
    shown = desired.comment is not None
    before = _settings_text(live.options, live.extra, live.comment if shown else None)
    after = _settings_text(desired.options, extra, desired.comment)
    detail = f"{share_label(desired.key)}: {before} -> {after}"
    return Step(UPDATE, desired.resource_name, desired.key, live.uuid, params, detail)


def _delete_step(name: str, live: LiveShare, *, replaces: bool) -> Step:
    detail = (
        f"{share_label(live.key)}: {_settings_text(live.options, live.extra, None)} (uuid "
        f"{live.uuid})"
    )
    return Step(DELETE, name, live.key, live.uuid, {"uuid": live.uuid}, detail, replaces)


def compute_steps(
    desired: list[DesiredShare],
    live: list[LiveShare],
    managed: Mapping[str, ShareKey],
    *,
    folder_ref: Callable[[str], str],
    add_only: bool = False,
    targets: set[str] | None = None,
) -> list[Step]:
    """Diff the declared entries against the live ones; pure apart from ``folder_ref``.

    Args:
        desired: Every declared entry, also those a targeted run does not select.
        live: The live entries.
        managed: Managed row name to identity.
        folder_ref: Returns the uuid of a shared folder by name; asked only for creates.
        add_only: Suppress the delete of entries that left the YAML.
        targets: Restrict to these resource names; implies ``add_only`` for those deletes.

    Returns:
        The steps: creates, then updates, then deletes. A changed identity of a selected
        resource deletes the old managed entry in every mode.

    Raises:
        InfraFoundryError: On a duplicate live entry that is declared or due for deletion, or
            an unusable shared folder.
    """
    by_key: dict[ShareKey, list[LiveShare]] = {}
    for share in live:
        by_key.setdefault(share.key, []).append(share)
    declared = {d.key for d in desired}
    selected = [d for d in desired if not targets or d.resource_name in targets]
    creates: list[Step] = []
    updates: list[Step] = []
    deletes: list[Step] = []
    handled: set[ShareKey] = set(declared)

    for obj in selected:
        old = managed.get(obj.resource_name)
        replaced = old is not None and old != obj.key
        found = _single(by_key, obj.key)
        if found is None:
            creates.append(_create_step(obj, folder_ref(obj.shared_folder), replaces=replaced))
        elif step := _update_step(obj, found):
            updates.append(step)
        if old is not None and old not in handled:
            handled.add(old)
            if stale := _single(by_key, old):
                deletes.append(_delete_step(obj.resource_name, stale, replaces=True))

    if not add_only and not targets:
        for name, key in managed.items():
            if key in handled:
                continue
            handled.add(key)
            if stale := _single(by_key, key):
                deletes.append(_delete_step(name, stale, replaces=False))
    return [*creates, *updates, *deletes]


class NfsShareManager:
    """Manages the NFS access entries of one NAS."""

    def __init__(
        self,
        config_dir: Path,
        client_factory: Callable[[OmvSettings], OmvRpc] = OmvClient,
    ) -> None:
        """Initialize the manager.

        Args:
            config_dir: Configuration directory, for the connection settings.
            client_factory: Builds the RPC client; replaced in tests.
        """
        self.config_dir = config_dir
        self._client_factory = client_factory

    def plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> NfsPlan:
        """Diff the declared entries against the NAS; writes nothing.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources, all of them.
            add_only: Suppress the delete of entries that left the YAML.
            managed_resources: Managed rows by type; only these are ever deleted.
            target_resources: Restrict to these resource names.

        Returns:
            The plan; pending changes on the NAS are a warning.
        """
        desired = desired_from_resources(resources)
        managed = _managed_rows(list((managed_resources or {}).get(TYPE_NAME, [])))
        targets = set(target_resources or [])
        if not self._has_work(desired, managed, add_only, targets):
            return NfsPlan()
        with _Session(self._client_factory, load_settings(self.config_dir, env_name)) as client:
            plan = self._diff(client, desired, managed, add_only, targets)
            if plan.pending:
                plan.warnings.append(
                    "the NAS has pending configuration changes; an apply is refused until they "
                    "are applied or reverted in the web UI"
                )
        return plan

    def apply(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> NfsApplyResult:
        """Plan and apply in one session.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources, all of them.
            add_only: Suppress the delete of entries that left the YAML.
            managed_resources: Managed rows by type; only these are ever deleted.
            target_resources: Restrict to these resource names.

        Returns:
            What ran or why nothing did.
        """
        desired = desired_from_resources(resources)
        rows = list((managed_resources or {}).get(TYPE_NAME, []))
        managed = _managed_rows(rows)
        targets = set(target_resources or [])
        result = NfsApplyResult(counts=_counts([]))
        if self._has_work(desired, managed, add_only, targets):
            settings = load_settings(self.config_dir, env_name)
            try:
                with _Session(self._client_factory, settings) as client:
                    plan = self._diff(client, desired, managed, add_only, targets)
                    result.warnings = plan.warnings
                    self._write(client, settings, plan, result)
            except InfraFoundryError as exc:
                result.error = str(exc)
        if result.success and not add_only and not targets:
            yaml_names = {r.name for r in resources if r.type == TYPE_NAME}
            result.released = [
                {"resource_type": TYPE_NAME, "name": name}
                for name in dict.fromkeys(r.name for r in rows)
                if name not in yaml_names and name not in managed.unparsed
            ]
        return result

    def destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> NfsApplyResult:
        """Delete the declared entries that exist on the NAS.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
            target_resources: Restrict to these resource names.
        """
        targets = set(target_resources or [])
        selected = [
            d
            for d in desired_from_resources(resources)
            if not targets or d.resource_name in targets
        ]
        result = NfsApplyResult(counts=_counts([]))
        if not selected:
            return result
        settings = load_settings(self.config_dir, env_name)
        try:
            with _Session(self._client_factory, settings) as client:
                by_key: dict[ShareKey, list[LiveShare]] = {}
                for share in _list_shares(client):
                    by_key.setdefault(share.key, []).append(share)
                plan = NfsPlan()
                for obj in selected:
                    if found := _single(by_key, obj.key):
                        plan.steps.append(_delete_step(obj.resource_name, found, replaces=False))
                plan.warnings = _removal_warnings(plan.steps)
                plan.pending = _is_dirty(client, [])
                result.warnings = plan.warnings
                self._write(client, settings, plan, result)
        except InfraFoundryError as exc:
            result.error = str(exc)
        return result

    def resource_ids(self, env_name: str, resources: list[ResourceConfig]) -> dict[str, str]:
        """Return ``{resource_name: uuid}`` for the declared entries that exist live.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
        """
        desired = desired_from_resources(resources)
        if not desired:
            return {}
        with _Session(self._client_factory, load_settings(self.config_dir, env_name)) as client:
            live = {share.key: share.uuid for share in _list_shares(client)}
        return {d.resource_name: live[d.key] for d in desired if d.key in live}

    # -- steps --------------------------------------------------------------------------

    @staticmethod
    def _has_work(
        desired: list[DesiredShare], managed: _ManagedRows, add_only: bool, targets: set[str]
    ) -> bool:
        """False when the run has nothing it could write, so the NAS is not contacted."""
        if any(not targets or d.resource_name in targets for d in desired):
            return True
        return bool(managed.keys) and not add_only and not targets

    def _diff(
        self,
        client: OmvRpc,
        desired: list[DesiredShare],
        managed: _ManagedRows,
        add_only: bool,
        targets: set[str],
    ) -> NfsPlan:
        live = _list_shares(client)
        folders: list[dict[str, Any]] = []

        def folder_ref(name: str) -> str:
            if not folders:
                folders.extend(client.call("ShareMgmt", "enumerateSharedFolders") or [])
            found = [f for f in folders if f.get("name") == name]
            if len(found) != 1:
                raise InfraFoundryError(
                    f"the NAS has {len(found)} shared folders named '{name}', expected one"
                )
            return str(found[0]["uuid"])

        steps = compute_steps(
            desired,
            live,
            managed.keys,
            folder_ref=folder_ref,
            add_only=add_only,
            targets=targets or None,
        )
        known = {d.key for d in desired} | set(managed.keys.values()) | {s.key for s in steps}
        unmanaged = [f"{s.folder} [{s.raw_client}]" for s in live if s.key not in known]
        return NfsPlan(
            steps=steps,
            warnings=_removal_warnings(steps),
            unmanaged={TYPE_NAME: sorted(unmanaged)} if unmanaged else {},
            pending=_is_dirty(client, []),
        )

    def _write(
        self, client: OmvRpc, settings: OmvSettings, plan: NfsPlan, result: NfsApplyResult
    ) -> None:
        """Refuse on pending changes, else write the steps and deploy once."""
        if plan.pending:
            own = [m for m in OWN_MODULES if _is_dirty(client, [m])]
            if plan.steps or own:
                among = f"including {', '.join(own)}" if own else "none of them nfs, avahi or fstab"
                result.error = (
                    f"the NAS has pending configuration changes ({among}); nothing was written. "
                    "Apply or revert them in the web UI, then run again"
                )
                return
            result.warnings.append("the NAS has pending configuration changes of other modules")
        if not plan.steps:
            return

        for step in plan.steps:
            method = "deleteShare" if step.kind == DELETE else "setShare"
            try:
                client.call("NFS", method, step.params)
            except InfraFoundryError as exc:
                result.error = _failure(f"{step.line}: {exc}", result.completed)
                return
            result.completed.append(step)
        try:
            client.call(
                "Config",
                "applyChanges",
                {"modules": [], "force": False},
                timeout=settings.apply_timeout,
            )
            if _is_dirty(client, []):
                raise InfraFoundryError("changes are still pending after the deploy")
        except OmvConnectionError as exc:
            result.error = _failure(
                f"the deploy lost the connection ({exc}); the NAS may still be applying, check "
                "the web UI",
                result.completed,
            )
            return
        except InfraFoundryError as exc:
            result.error = _failure(f"the deploy failed: {exc}", result.completed)
            return
        result.outcomes = _outcomes(result.completed)
        result.counts = _counts(result.completed)


class _Session:
    """A logged-in client; logs out on every path."""

    def __init__(self, factory: Callable[[OmvSettings], OmvRpc], settings: OmvSettings) -> None:
        self._client = factory(settings)

    def __enter__(self) -> OmvRpc:
        self._client.login()
        return self._client

    def __exit__(self, *_exc: object) -> None:
        self._client.logout()


def _list_shares(client: OmvRpc) -> list[LiveShare]:
    listing = client.call(
        "NFS",
        "getShareList",
        {"start": 0, "limit": -1, "sortfield": "sharedfoldername", "sortdir": "asc"},
    )
    rows = listing.get("data") if isinstance(listing, dict) else None
    if not isinstance(rows, list):
        raise InfraFoundryError("OpenMediaVault returned an unusable NFS share list")
    return [LiveShare.from_row(row) for row in rows]


def _is_dirty(client: OmvRpc, modules: list[str]) -> bool:
    return bool(client.call("Config", "isDirty", {"modules": modules}))


def _removal_warnings(steps: list[Step]) -> list[str]:
    return [
        f"removing {share_label(s.key)}: clients in {s.key[1]} lose access to {s.key[0]}"
        for s in steps
        if s.kind == DELETE
    ]


def _failure(what: str, stored: list[Step]) -> str:
    lines = [f"omv apply failed: {what}"]
    if stored:
        lines.append("These writes were stored and are still pending:")
        lines.extend(f"- {s.line}" for s in stored)
    lines.append("Apply or revert pending changes in the web UI, then run again.")
    return "\n".join(lines)


def _outcomes(steps: list[Step]) -> list[ResourceOutcome]:
    """One outcome per resource name; a changed identity is one ``update``."""
    actions: dict[str, str] = {}
    for step in steps:
        actions[step.resource_name] = UPDATE if step.replaces else step.kind
    return [ResourceOutcome(f"{SLUG}.{name}", action, name) for name, action in actions.items()]
