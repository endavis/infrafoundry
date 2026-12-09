"""The health check engine and its check registry (#1755).

The engine is read-only: it never acquires or releases a deployment lock, and its only
write is one batch insert into its own results table. A check that declares
``needs_lock`` is skipped, with a note, while another process holds a live lock.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from infrafoundry.core.health.connectivity import ConnectivityCheck
from infrafoundry.core.health.store import HealthStore
from infrafoundry.core.health.types import (
    CheckResult,
    HealthCheck,
    HealthContext,
    HealthStatus,
    HealthTarget,
    scrub_message,
)
from infrafoundry.core.state.lock_repository import LockRepository

_REGISTRY: dict[str, HealthCheck] = {}


def register_check(check: HealthCheck) -> None:
    """Register ``check`` under its name, replacing any earlier one."""
    _REGISTRY[check.name] = check


def available_checks() -> list[str]:
    """Return the registered check names, sorted."""
    return sorted(_REGISTRY)


def lock_held(locks: LockRepository, environment: str, now: datetime | None = None) -> bool:
    """Return whether ``environment`` has a live (unexpired) deployment lock."""
    lock = locks.get(environment)
    if lock is None:
        return False
    expires = lock.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return expires > (now or datetime.now(UTC))


@dataclass(frozen=True)
class RunOutcome:
    """What one run produced."""

    run_id: str
    results: list[CheckResult]

    @property
    def failed(self) -> bool:
        """Whether any result is a failure."""
        return any(r.is_failure for r in self.results)


class HealthEngine:
    """Runs health checks and records their results."""

    def __init__(
        self,
        store: HealthStore,
        lock_lookup: Callable[[str], bool],
        *,
        checks: Sequence[HealthCheck] | None = None,
        clock: Callable[[], datetime] | None = None,
        run_id: Callable[[], str] | None = None,
    ) -> None:
        """Create the engine.

        Args:
            store: Where results are recorded.
            lock_lookup: Tells whether an environment holds a live deployment lock.
            checks: Checks to choose from; defaults to the registry.
            clock: Time source, replaceable in tests.
            run_id: Run id factory, replaceable in tests.
        """
        self._store = store
        self._lock_lookup = lock_lookup
        self._checks = {c.name: c for c in (checks if checks is not None else _REGISTRY.values())}
        self._clock = clock or (lambda: datetime.now(UTC))
        self._new_run_id = run_id or (lambda: uuid.uuid4().hex)

    def run(self, ctx: HealthContext, names: Sequence[str] | None = None) -> RunOutcome:
        """Run the named checks (all when ``names`` is empty) and record the results.

        Raises:
            ValueError: If a name is not a known check.
        """
        selected = list(dict.fromkeys(names)) if names else sorted(self._checks)
        unknown = [n for n in selected if n not in self._checks]
        if unknown:
            raise ValueError(
                f"unknown health check(s): {', '.join(unknown)} "
                f"(available: {', '.join(sorted(self._checks))})"
            )
        locked = self._lock_lookup(ctx.env_name)
        results: list[CheckResult] = []
        for name in selected:
            check = self._checks[name]
            results.extend(self._run_check(check, ctx, locked=locked))
        run_id = self._new_run_id()
        self._store.record(run_id, ctx.env_name, results, self._clock())
        return RunOutcome(run_id=run_id, results=results)

    def _run_check(
        self, check: HealthCheck, ctx: HealthContext, *, locked: bool
    ) -> list[CheckResult]:
        try:
            targets = check.targets(ctx)
        except Exception as exc:
            return [self._crash(check.name, HealthTarget(provider="*"), exc)]
        out: list[CheckResult] = []
        for target in targets:
            if locked and check.needs_lock:
                out.append(
                    CheckResult(
                        check.name,
                        target.provider,
                        HealthStatus.SKIPPED,
                        "skipped: the environment holds a deployment lock",
                        target.resource,
                    )
                )
                continue
            try:
                out.append(check.run(ctx, target))
            except Exception as exc:
                out.append(self._crash(check.name, target, exc))
        return out

    @staticmethod
    def _crash(name: str, target: HealthTarget, exc: Exception) -> CheckResult:
        message = scrub_message(f"check crashed: {type(exc).__name__}: {exc}")
        return CheckResult(name, target.provider, HealthStatus.ERROR, message, target.resource)


register_check(ConnectivityCheck())
