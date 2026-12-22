"""Planner, applier and destroyer for the cluster data sources of one AIQUM.

``AiqumManager.plan`` reads AIQUM's data sources once, diffs the declared ones against them
and orders the writes: deletes first, then creates. ``apply`` runs the steps and stops at the
first error; ``destroy`` deletes the declared data sources that exist and waits until AIQUM
has finished (#1646). Create is read-first, because a POST is not idempotent.

A create whose cluster does not answer on ``address:port`` is *deferred*: it is neither a
change nor a failure and sends no write. With ``retry_deferred`` set, ``apply`` first polls the
probe for each deferred create (the executor's retry after package ``on_create``) and turns
the ones that answer into creates. In that pass a create AIQUM answers with HTTP 5xx is
retried for a bounded time, after a read-back shows it did not already take effect (#2099).
Credentials are resolved when a create is sent and live
only in that call.
"""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from infrafoundry.core.connect_address import connect_address_for
from infrafoundry.core.managed_set import ReleasedResource
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.result_types import LeftoverResource
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers._netapp.aiqum import (
    AiqumAPIError,
    AiqumError,
    AiqumService,
    connect_aiqum,
)

from ..schema import SLUG, TYPE_NAME, DesiredSource, desired_from_resources
from ..settings import PROVIDER_NAME, AiqumSettings, load_settings
from ._managed import managed_index
from .datasource import (
    CREATE,
    DELETE,
    Change,
    SourceDiff,
    compute_source_diff,
    describe,
    failed_deletion,
    is_deleting,
    is_stale,
    matches,
)

logger = logging.getLogger(__name__)

ServiceFactory = Callable[[AiqumSettings], AiqumService]
Probe = Callable[[str, int], bool]
Progress = Callable[[str], None]
PasswordResolver = Callable[[str, ResourceConfig, str], str]

PROBE_TIMEOUT = 5.0
"""Seconds a TCP probe of the cluster waits."""
DELETE_WAIT = 900.0
"""Seconds to wait for AIQUM to finish deleting a data source. AIQUM's own deletion times
out after about 10 minutes, so the wait must outlast it to see it fail."""
POLL_INTERVAL = 10.0
READBACK_ATTEMPTS = 3
"""Read-backs after a failed DELETE, ``POLL_INTERVAL`` apart."""
DEFERRED_WAIT = 300.0
"""Seconds the retry pass polls for a deferred cluster to answer."""
CREATE_RETRY_WAIT = 300.0
"""Seconds the retry pass keeps re-sending one create that AIQUM answers with HTTP 5xx."""
SERVER_ERROR = 500


UNAUTHORIZED_STATUSES = frozenset({401, 403})
"""HTTP statuses that mean the credentials or rights are wrong, not that AIQUM is stuck."""
LEFTOVER_FLAG = "--allow-aiqum-leftover"


class StuckDeletionError(AiqumError):
    """AIQUM cannot finish deleting a data source, typically because the cluster is down.

    ``destroy`` can leave such a data source in AIQUM when the user passes the leftover flag
    (#2097). Every other AIQUM error still stops the run.
    """


def default_service_factory(settings: AiqumSettings) -> AiqumService:
    """Connect to the AIQUM the settings name."""
    return connect_aiqum(settings.connection_params())


def tcp_probe(address: str, port: int) -> bool:
    """Return True when a TCP connection to ``address:port`` succeeds within five seconds."""
    try:
        with socket.create_connection((address, port), timeout=PROBE_TIMEOUT):
            return True
    except OSError:
        return False


def _readdress_note(address: str) -> str:
    """Return the plan note shown while ``--connect-address`` overrides the AIQUM host."""
    return (
        f"AIQUM: connecting at {address} instead of provider_settings.aiqum.host for this run. "
        "AIQUM's REST API cannot change the appliance's own network settings; re-addressing "
        "AIQUM is a redeploy (see docs/guides/renumbering.md)."
    )


@dataclass(frozen=True)
class Step:
    """One write to AIQUM."""

    kind: str
    resource_name: str
    key: str
    records: tuple[dict[str, Any], ...] = ()
    """The live records a delete removes, or the stale ones a create replaces."""
    desired: DesiredSource | None = None


@dataclass
class AiqumPlan:
    """The outcome of planning one environment against one AIQUM."""

    diff: SourceDiff = field(default_factory=SourceDiff)
    steps: list[Step] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    resources: list[ResourceConfig] = field(default_factory=list)
    """The YAML resources the plan was built from (apply reads passwords from them)."""
    add_only: bool = False
    managed_resources: Mapping[str, list[ResourceConfig]] | None = None
    names: dict[str, str] = field(default_factory=dict)
    """Managed row names by normalized address, for the outcomes of deletes."""
    wait_for_deletion: bool = False
    """Wait until AIQUM has finished deleting (destroy)."""
    allow_leftover: bool = False
    """Leave a data source AIQUM cannot finish deleting in AIQUM and go on (destroy, #2097)."""

    @property
    def counts(self) -> dict[str, int]:
        """Number of creates, updates (always 0) and deletes."""
        return {CREATE: self.diff.count(CREATE), "update": 0, DELETE: self.diff.count(DELETE)}

    @property
    def has_changes(self) -> bool:
        """True when there is a change; deferred creates are not changes."""
        return not self.diff.is_empty

    @property
    def deferred(self) -> list[str]:
        """Names of the creates whose cluster does not answer yet."""
        return [c.resource_name for c in self.diff.deferred]

    @property
    def unmanaged(self) -> dict[str, list[str]]:
        """Undeclared live data sources that stay."""
        return {TYPE_NAME: self.diff.unmanaged} if self.diff.unmanaged else {}

    def summary_lines(self) -> list[str]:
        """Count line, then one line per deferred create; empty when there is nothing to say."""
        lines: list[str] = []
        if not self.diff.is_empty or self.diff.unmanaged:
            text = (
                f"{TYPE_NAME}: {self.diff.count(CREATE)} to create, "
                f"{self.diff.count(DELETE)} to delete"
            )
            if self.diff.unmanaged:
                text += f", {len(self.diff.unmanaged)} unmanaged (kept)"
            lines.append(text)
        lines.extend(
            f"{TYPE_NAME} '{name}': deferred until the cluster answers (retried after on_create)"
            for name in self.deferred
        )
        return lines


@dataclass
class AiqumApplyResult:
    """The outcome of running a plan's steps."""

    completed: list[Step] = field(default_factory=list)
    failed: Step | None = None
    error: str | None = None
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    outcomes: list[ResourceOutcome] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    released: list[ReleasedResource] = field(default_factory=list)
    deferred: list[str] = field(default_factory=list)
    """Resource names whose create waits for the cluster to answer."""
    leftovers: list[LeftoverResource] = field(default_factory=list)
    """Data sources a destroy left in AIQUM because the user allowed it (#2097)."""

    @property
    def success(self) -> bool:
        """True when nothing was refused and every step ran."""
        return not self.refusals and self.failed is None and self.error is None


def _server_status(exc: AiqumAPIError) -> int:
    """Return the HTTP status of a 5xx error; re-raise any other error."""
    status = exc.status
    if status is None or status < SERVER_ERROR:
        raise exc
    return status


class AiqumManager:
    """Plans, applies and destroys cluster data source changes for one AIQUM."""

    def __init__(
        self,
        config_dir: Path,
        service_factory: ServiceFactory | None = None,
        *,
        probe: Probe | None = None,
        password_resolver: PasswordResolver | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        deferred_wait: float = DEFERRED_WAIT,
        create_retry_wait: float = CREATE_RETRY_WAIT,
        progress: Progress | None = None,
        delete_wait: float = DELETE_WAIT,
        interval: float = POLL_INTERVAL,
    ) -> None:
        """Initialize the manager.

        Args:
            config_dir: Configuration directory (for the settings).
            service_factory: Builds the service from settings; replaced in tests.
            probe: Tells whether ``address:port`` answers; replaced in tests.
            password_resolver: Resolves a password reference; replaced in tests.
            sleep: Sleeps between polls; replaced in tests.
            clock: Monotonic clock for the wait bounds; replaced in tests.
            deferred_wait: Seconds the retry pass polls for a deferred cluster.
            create_retry_wait: Seconds the retry pass keeps re-sending one create that AIQUM
                answers with HTTP 5xx.
            progress: Receives one line per wait of such a retry; defaults to the log.
            delete_wait: Seconds to wait for AIQUM to finish a deletion.
            interval: Seconds between polls.
        """
        self.config_dir = config_dir
        self._factory: ServiceFactory = service_factory or default_service_factory
        self._probe: Probe = probe or tcp_probe
        self._resolve_password = password_resolver
        self._sleep = sleep
        self._clock = clock
        self._deferred_wait = deferred_wait
        self._create_retry_wait = create_retry_wait
        self._progress: Progress = progress or logger.info
        self._delete_wait = delete_wait
        self._interval = interval
        self._services: dict[str, AiqumService] = {}

    def _service(self, env_name: str) -> AiqumService:
        """Return the one service of this manager for the environment."""
        if env_name not in self._services:
            self._services[env_name] = self._factory(load_settings(self.config_dir, env_name))
        return self._services[env_name]

    def _password(self, env_name: str, resource: ResourceConfig, ref: str) -> str:
        """Resolve a password reference; the value is used for one POST and kept nowhere."""
        if self._resolve_password is not None:
            return self._resolve_password(env_name, resource, ref)
        from infrafoundry.core.config import ConfigManager
        from infrafoundry.core.package_secret_refs import (
            is_package_ref,
            package_secret_raw,
            resolve_package_secret,
        )
        from infrafoundry.secrets.environment import SecretRefLookup
        from infrafoundry.secrets.resolver import is_secret_uri

        try:
            if is_package_ref(ref):
                raw = package_secret_raw(resource, ref)
                if not is_secret_uri(raw):
                    return raw
            env_config = ConfigManager(self.config_dir).load_environment(env_name)
            if env_config is None:
                raise AiqumError(f"environment '{env_name}' is not configured")
            with SecretRefLookup(env_config) as lookup:
                if is_package_ref(ref):
                    return resolve_package_secret(resource, ref, lookup=lookup)
                return lookup.lookup(ref)
        except KeyError as exc:
            raise AiqumError(str(exc.args[0]) if exc.args else "unresolved secret") from None

    def _reachable(self, obj: DesiredSource) -> bool:
        return self._probe(obj.address, obj.port)

    def plan(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> AiqumPlan:
        """Diff the declared data sources against AIQUM and order the writes.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
            add_only: Suppress deletes (drift runs).
            managed_resources: Managed rows by type; only these are deleted when undeclared.
            target_resources: Restrict to these resource names; implies add-only.

        Returns:
            The plan; creates whose cluster does not answer are ``deferred``, not changes.
        """
        desired = desired_from_resources(resources)
        if target_resources:
            wanted = set(target_resources)
            desired = [d for d in desired if d.resource_name in wanted]
            add_only = True
        managed = managed_resources.get(TYPE_NAME, []) if managed_resources is not None else None
        index = managed_index(managed)
        plan = AiqumPlan(
            resources=list(resources),
            add_only=add_only,
            managed_resources=managed_resources,
            names=index.names,
        )
        override = connect_address_for(PROVIDER_NAME)
        if override:
            plan.warnings.append(_readdress_note(override))
        if not desired and not (managed and index.names):
            return plan
        live = self._service(env_name).list_cluster_sources()
        plan.diff = compute_source_diff(
            desired,
            live,
            reachable=self._reachable,
            add_only=add_only,
            managed_names=index.names if managed_resources is not None else None,
        )
        return self._finish(plan)

    @staticmethod
    def _finish(plan: AiqumPlan) -> AiqumPlan:
        """Order the changes into steps: deletes first (they free the address), then creates."""
        plan.warnings.extend(plan.diff.warnings)
        plan.steps = [
            Step(c.kind, c.resource_name, c.key, c.records, c.desired)
            for kind in (DELETE, CREATE)
            for c in plan.diff.changes
            if c.kind == kind
        ]
        return plan

    def plan_destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
    ) -> AiqumPlan:
        """Plan the deletion of the declared data sources that exist in AIQUM.

        ``absent: true`` entries and undeclared data sources are never touched.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
            target_resources: Restrict to these resource names.
        """
        desired = [d for d in desired_from_resources(resources) if not d.absent]
        if target_resources:
            wanted = set(target_resources)
            desired = [d for d in desired if d.resource_name in wanted]
        plan = AiqumPlan(resources=list(resources), add_only=True, wait_for_deletion=True)
        if not desired:
            return plan
        live = self._service(env_name).list_cluster_sources()
        for obj in desired:
            found = tuple(r for r in live if matches(obj, r))
            if found:
                plan.diff.changes.append(Change(DELETE, obj.resource_name, obj.key, obj, found))
        return self._finish(plan)

    def apply(
        self, env_name: str, plan: AiqumPlan, *, retry_deferred: bool = False
    ) -> AiqumApplyResult:
        """Run a plan's steps, stopping at the first error.

        Args:
            env_name: Environment name (for the settings).
            plan: A plan built against AIQUM in this run.
            retry_deferred: The executor's retry pass: poll each deferred create's cluster
                every ``interval`` seconds up to ``deferred_wait`` and create the ones that
                answer; the rest stay deferred. A create AIQUM answers with HTTP 5xx is
                retried up to ``create_retry_wait`` seconds, and a failed create does not
                stop the creates after it.

        Returns:
            What ran, what failed, the per-resource outcomes and the released managed rows.
        """
        result = AiqumApplyResult(refusals=list(plan.refusals), warnings=list(plan.warnings))
        if plan.refusals:
            return result
        steps = list(plan.steps)
        result.deferred = self._settle_deferred(plan, steps, retry_deferred)
        for name in result.deferred:
            result.warnings.append(
                f"{TYPE_NAME} '{name}': the cluster does not answer yet; "
                + (
                    "it stays deferred, the next apply adds it"
                    if retry_deferred
                    else "deferred until after on_create"
                )
            )
        if steps:
            service = self._service(env_name)
            self._run(env_name, service, plan, steps, result, retry=retry_deferred)
        result.outcomes = _outcomes(result.completed, plan.names)
        result.counts = {
            kind: sum(1 for o in result.outcomes if o.action == kind)
            for kind in (CREATE, "update", DELETE)
        }
        if result.failed is None:
            result.released = self._released(plan)
        return result

    def _settle_deferred(self, plan: AiqumPlan, steps: list[Step], retry: bool) -> list[str]:
        """Turn deferred creates that answer into steps; return the names still deferred."""
        pending = list(plan.diff.deferred)
        if retry and pending:
            deadline = self._clock() + self._deferred_wait
            while True:
                for change in list(pending):
                    if change.desired is not None and self._reachable(change.desired):
                        steps.append(
                            Step(
                                CREATE,
                                change.resource_name,
                                change.key,
                                change.records,
                                change.desired,
                            )
                        )
                        pending.remove(change)
                if not pending or self._clock() >= deadline:
                    break
                self._sleep(self._interval)
        return [c.resource_name for c in pending]

    def _run(
        self,
        env_name: str,
        service: AiqumService,
        plan: AiqumPlan,
        steps: list[Step],
        result: AiqumApplyResult,
        *,
        retry: bool = False,
    ) -> None:
        """Send each step; record the first failure and stop.

        In the retry pass a failed create does not stop the creates after it: each one gets
        its own attempt, and ``result.error`` names every one that failed.
        """
        resources = {r.name: r for r in plan.resources}
        for step in steps:
            try:
                if step.kind == CREATE:
                    self._create(env_name, service, step, resources, result, retry=retry)
                else:
                    self._delete(service, step, wait=plan.wait_for_deletion)
            except StuckDeletionError as exc:
                if step.kind == DELETE and plan.wait_for_deletion and plan.allow_leftover:
                    try:
                        self._leave_or_finish(env_name, service, step, result)
                    except AiqumError as listing_exc:
                        self._fail(steps, step, str(listing_exc), result)
                        return
                    continue
                message = str(exc)
                if step.kind == DELETE and plan.wait_for_deletion:
                    message += (
                        f"; or re-run with {LEFTOVER_FLAG} to destroy the rest and leave "
                        "this data source in AIQUM"
                    )
                self._fail(steps, step, message, result)
                if retry and step.kind == CREATE:
                    continue
                return
            except AiqumError as exc:
                self._fail(steps, step, str(exc), result)
                if retry and step.kind == CREATE:
                    continue
                return
            result.completed.append(step)

    @staticmethod
    def _fail(steps: list[Step], step: Step, message: str, result: AiqumApplyResult) -> None:
        """Record ``step`` as the failed one; a later failure (retry pass) is appended."""
        if result.failed is None:
            result.failed = step
            result.error = _failure_message(steps, result.completed, step, message)
        else:
            result.error = (
                f"{result.error}\nalso failed: {step.kind} {TYPE_NAME} '{step.key}': {message}"
            )
        logger.error("aiqum apply failed at %s '%s'", step.kind, step.resource_name)

    @staticmethod
    def _leave_or_finish(
        env_name: str, service: AiqumService, step: Step, result: AiqumApplyResult
    ) -> None:
        """After a stuck deletion the user allowed: list again, then finish or leave it.

        A step whose data sources are all gone is completed; otherwise one leftover names
        every data source that remains and the run goes on.

        Raises:
            AiqumError: If the listing fails (the step then fails with that error).
        """
        keys = {_key_of(r) for r in step.records}
        remaining = [c for c in service.list_cluster_sources() if c.get("key") in keys]
        if not remaining:
            result.completed.append(step)
            return
        names = ", ".join(describe(c) for c in remaining)
        result.leftovers.append(
            LeftoverResource(
                name=step.resource_name,
                message=(
                    f"{TYPE_NAME} '{step.resource_name}': AIQUM did not finish deleting {names} "
                    "and it stays in AIQUM. Delete it in the AIQUM UI, then run "
                    f"`foundry infra destroy --env {env_name} --resource {step.resource_name}` "
                    "to record it gone."
                ),
            )
        )
        logger.warning("aiqum destroy left %s in AIQUM", names)

    def _create(
        self,
        env_name: str,
        service: AiqumService,
        step: Step,
        resources: dict[str, ResourceConfig],
        result: AiqumApplyResult,
        *,
        retry: bool = False,
    ) -> None:
        """Replace stale data sources (delete, wait), then add the data source."""
        obj = step.desired
        if obj is None or obj.password_ref is None:
            raise AiqumError(f"{TYPE_NAME} '{step.resource_name}' has no password reference")
        keys: list[str] = []
        for record in step.records:
            keys.append(_key_of(record))
            if not is_deleting(record):
                self._delete_one(service, record)
                result.warnings.append(f"removed stale AIQUM data source {describe(record)}")
            else:
                result.warnings.append(f"waited for AIQUM to finish deleting {describe(record)}")
        if keys:
            self._wait_gone(service, keys, rerun="re-run apply")
        resource = resources.get(step.resource_name)
        if resource is None:
            raise AiqumError(f"{TYPE_NAME} '{step.resource_name}' is not declared")
        password = self._password(env_name, resource, obj.password_ref)
        if not retry:
            service.add_cluster_source(
                address=obj.address, username=obj.username, password=password, port=obj.port
            )
            return
        self._add_with_retry(service, step.resource_name, obj, password)

    def _add_with_retry(
        self, service: AiqumService, name: str, obj: DesiredSource, password: str
    ) -> None:
        """Send the create; after an HTTP 5xx, retry it for up to ``create_retry_wait`` seconds.

        A create that returned 5xx may have taken effect, so before every re-send the data
        sources are read back (a failing read-back is retried too, and a create is never
        re-sent without a successful one). A healthy source for this cluster ends the retry:
        a duplicate is never created. A stale one (error status, deletion running) is deleted
        and waited out first, as before the first create. Any other error (4xx, connection)
        is raised at once.

        Raises:
            AiqumError: The last error, when it is not a 5xx or the wait is used up.
        """
        deadline = self._clock() + self._create_retry_wait
        attempt = 0
        while True:
            try:
                service.add_cluster_source(
                    address=obj.address, username=obj.username, password=password, port=obj.port
                )
                return
            except AiqumAPIError as exc:
                status = _server_status(exc)
                left = deadline - self._clock()
                if left <= 0:
                    raise
                attempt += 1
                self._progress(
                    f"AIQUM answered HTTP {status} for {name}; retrying in "
                    f"{self._interval:g} s (attempt {attempt}, up to {left:g} s left)"
                )
            self._sleep(self._interval)
            live = self._read_back(service, name, deadline)
            found = [r for r in live if matches(obj, r)]
            if any(not is_stale(r) for r in found):
                return
            keys = [_key_of(r) for r in found]
            for record in found:
                if not is_deleting(record):
                    self._delete_one(service, record)
            if keys:
                self._wait_gone(service, keys, rerun="re-run apply")

    def _read_back(self, service: AiqumService, name: str, deadline: float) -> list[dict[str, Any]]:
        """List the data sources; after an HTTP 5xx, retry the listing until ``deadline``.

        Raises:
            AiqumAPIError: A non-5xx error at once, or the last 5xx once the deadline passed.
        """
        while True:
            try:
                return service.list_cluster_sources()
            except AiqumAPIError as exc:
                status = _server_status(exc)
                left = deadline - self._clock()
                if left <= 0:
                    raise
                self._progress(
                    f"AIQUM answered HTTP {status} reading the data sources back for {name}; "
                    f"retrying in {self._interval:g} s (up to {left:g} s left)"
                )
            self._sleep(self._interval)

    def _delete(self, service: AiqumService, step: Step, *, wait: bool) -> None:
        """Delete the step's data sources; with ``wait``, until AIQUM has finished."""
        keys: list[str] = []
        for record in step.records:
            keys.append(_key_of(record))
            if not is_deleting(record):
                self._delete_one(service, record)
        if wait and keys:
            self._wait_gone(
                service, keys, rerun="re-run destroy, or delete the data source in the AIQUM UI"
            )

    def _delete_one(self, service: AiqumService, record: dict[str, Any]) -> None:
        """DELETE a data source; after an error, read the data sources back.

        A data source that is gone, or shows a deletion in progress, counts as removed.

        Raises:
            StuckDeletionError: If AIQUM answered the DELETE with an HTTP error other than
                401/403 and the data source is still present with no deletion running.
            AiqumError: Any other error of the DELETE while the data source is still present
                with no deletion running.
        """
        key = _key_of(record)
        try:
            service.delete_cluster_source(key)
            return
        except AiqumError as exc:
            error = exc
        for attempt in range(READBACK_ATTEMPTS):
            if attempt:
                self._sleep(self._interval)
            current = [c for c in service.list_cluster_sources() if c.get("key") == key]
            if not current or is_deleting(current[0]):
                return
        if isinstance(error, AiqumAPIError) and (
            error.status is not None and error.status not in UNAUTHORIZED_STATUSES
        ):
            raise StuckDeletionError(str(error)) from error
        raise error

    def _wait_gone(self, service: AiqumService, keys: list[str], *, rerun: str) -> None:
        """Poll until none of the data sources in ``keys`` is listed any more.

        A listed source whose deletion reports ``failed`` ends its wait early: the DELETE is
        retried once and the wait continues with a fresh deadline. A failed deletion shown on
        the first poll, or unchanged since a DELETE this wait issued, is the previous operation
        and is ignored until the source reports a different operation.

        Raises:
            StuckDeletionError: If a deletion fails again after the retry, or a source is
                still listed after ``delete_wait`` seconds.
        """
        deadline = self._clock() + self._delete_wait
        retried: set[str] = set()
        ignored: dict[str, object] = {}
        first = True
        while True:
            left = [c for c in service.list_cluster_sources() if c.get("key") in keys]
            if not left:
                return
            for record in left:
                key = str(record.get("key"))
                if not failed_deletion(record):
                    ignored.pop(key, None)
                    continue
                start = _op_start(record)
                if first or (key in ignored and ignored[key] == start):
                    ignored[key] = start
                    continue
                if key in retried:
                    raise StuckDeletionError(
                        f"AIQUM's deletion of {describe(record)} failed again after a retry; "
                        f"remove the data source in AIQUM by hand, then {rerun}"
                    )
                retried.add(key)
                self._delete_one(service, record)
                ignored[key] = start
                deadline = self._clock() + self._delete_wait
            first = False
            if self._clock() >= deadline:
                names = ", ".join(describe(c) for c in left)
                raise StuckDeletionError(
                    f"AIQUM is still deleting {names} after {self._delete_wait:g}s; {rerun} "
                    "once it finishes, or delete the data source by hand"
                )
            self._sleep(self._interval)

    @staticmethod
    def _released(plan: AiqumPlan) -> list[ReleasedResource]:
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
        return released

    def destroy(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        target_resources: list[str] | None = None,
        allow_leftover: bool = False,
    ) -> AiqumApplyResult:
        """Delete the declared data sources that exist and wait for AIQUM to finish.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
            target_resources: Restrict to these resource names.
            allow_leftover: Leave a data source AIQUM cannot finish deleting in AIQUM, report
                it in ``leftovers`` and go on (#2097).
        """
        plan = self.plan_destroy(env_name, resources, target_resources=target_resources)
        plan.allow_leftover = allow_leftover
        return self.apply(env_name, plan)

    def resource_ids(self, env_name: str, resources: list[ResourceConfig]) -> dict[str, str]:
        """Return ``{resource_name: key}`` for the declared data sources that exist live.

        Args:
            env_name: Environment name (for the settings).
            resources: The provider's resources.
        """
        desired = [d for d in desired_from_resources(resources) if not d.absent]
        if not desired:
            return {}
        live = self._service(env_name).list_cluster_sources()
        ids: dict[str, str] = {}
        for obj in desired:
            found = [r for r in live if matches(obj, r) and r.get("key")]
            if found:
                ids[obj.resource_name] = str(found[0]["key"])
        return ids


def _key_of(record: dict[str, Any]) -> str:
    key = str(record.get("key") or "")
    if not key:
        raise AiqumError(f"AIQUM data source '{record.get('name')}' has no key")
    return key


def _op_start(record: dict[str, Any]) -> object:
    op = record.get("operation")
    return op.get("start_time") if isinstance(op, dict) else None


def _failure_message(steps: list[Step], completed: list[Step], failed: Step, error: str) -> str:
    """Name the failed step, AIQUM's message and the steps that already ran."""
    number = next((i for i, s in enumerate(steps, 1) if s is failed), len(completed) + 1)
    lines = [
        f"aiqum apply failed at step {number} of {len(steps)} "
        f"({failed.kind} {TYPE_NAME} '{failed.key}'): {error}"
    ]
    if completed:
        lines.append(f"{len(completed)} step(s) completed before it:")
        lines.extend(f"- {s.kind} {TYPE_NAME} '{s.key}'" for s in completed)
    else:
        lines.append("No step completed before it.")
    return "\n".join(lines)


def _outcomes(steps: list[Step], names: dict[str, str]) -> list[ResourceOutcome]:
    """One outcome per data source; a create beats a delete (a replacement is a create)."""
    best: dict[str, Step] = {}
    for step in steps:
        current = best.get(step.key)
        if current is None or (step.kind == CREATE and current.kind != CREATE):
            best[step.key] = step
    outcomes: list[ResourceOutcome] = []
    for key, step in best.items():
        name = step.resource_name
        if step.kind == DELETE and step.desired is None:
            name = names.get(key, name)
        outcomes.append(
            ResourceOutcome(address=f"aiqum_{SLUG}.{name}", action=step.kind, resource_name=name)
        )
    return outcomes
