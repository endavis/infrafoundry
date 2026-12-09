"""The built-in ``connectivity`` health check (#1755).

Two read-only steps per provider instance:

1. A provider with a ``reachability_endpoint`` hook (#1753) is probed with a TCP connect. An
   unreachable endpoint is ``offline``; for a ``transient: true`` instance that is expected,
   not a failure. Nothing more is tried on an offline instance.
2. The provider's existing ``infra doctor`` connectivity hook runs into a fresh report, and
   the failed results are classified (see :func:`classify_report`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from infrafoundry.core.health.types import (
    CheckResult,
    HealthContext,
    HealthStatus,
    HealthTarget,
    scrub_message,
)
from infrafoundry.core.protocols import ValidatesConnectivityForResources
from infrafoundry.core.ssh_options import host_key_hint
from infrafoundry.core.transient import Endpoint, is_transient, probe_endpoint
from infrafoundry.core.validation import ValidationLevel, ValidationReport, ValidationResult

CHECK_NAME = "connectivity"

#: Worst first: when several results fail, the first status listed here wins.
_PRECEDENCE: tuple[HealthStatus, ...] = (
    HealthStatus.HOST_KEY_CHANGED,
    HealthStatus.AUTH_FAILED,
    HealthStatus.OFFLINE,
    HealthStatus.ERROR,
)
_AUTH_MARKERS = (
    "401",
    "403",
    "unauthorized",
    "forbidden",
    "authentication",
    "permission denied",
    "credentials invalid",
    "invalid credentials",
    "access denied",
)
_OFFLINE_MARKERS = (
    "timeout",
    "timed out",
    "connection refused",
    "connection failed",
    "connection error",
    "name or service not known",
    "could not resolve",
    "no route to host",
    "unreachable",
)


def _classify_result(result: ValidationResult) -> HealthStatus:
    hint = (result.details or {}).get("health_status")
    if isinstance(hint, str):
        try:
            return HealthStatus(hint)
        except ValueError:
            pass
    if host_key_hint(result.message) is not None:
        return HealthStatus.HOST_KEY_CHANGED
    lowered = result.message.lower()
    if any(marker in lowered for marker in _AUTH_MARKERS):
        return HealthStatus.AUTH_FAILED
    if any(marker in lowered for marker in _OFFLINE_MARKERS):
        return HealthStatus.OFFLINE
    return HealthStatus.ERROR


def classify_report(report: ValidationReport) -> tuple[HealthStatus, str]:
    """Turn a connectivity ``ValidationReport`` into one status and message.

    Failed ERROR results decide. Each is classified by, in order: a structured
    ``details["health_status"]`` hint, an ssh host-key failure, authentication markers,
    offline markers; anything else is ``error``. The worst status wins (host key, then
    auth, then offline, then error). A report without results is ``skipped``; one with
    only passes and warnings is ``ok``.

    Args:
        report: The report a provider's connectivity hook filled.

    Returns:
        The status and a scrubbed message.
    """
    if not report.results:
        return HealthStatus.SKIPPED, "provider reported no connectivity results"
    failed = [r for r in report.results if not r.passed and r.level == ValidationLevel.ERROR]
    if not failed:
        return HealthStatus.OK, "reachable"
    classified = [(_classify_result(r), r) for r in failed]
    for status in _PRECEDENCE:
        for found, result in classified:
            if found == status:
                return status, scrub_message(result.message)
    return HealthStatus.ERROR, scrub_message(failed[0].message)


class ConnectivityCheck:
    """Check that each provider instance is reachable and accepts the credentials."""

    name = CHECK_NAME
    needs_lock = False

    def __init__(
        self,
        probe: Callable[[Endpoint], str | None] = probe_endpoint,
        transient: Callable[[Any, str], bool] = is_transient,
    ) -> None:
        """Create the check.

        Args:
            probe: TCP probe returning why an endpoint is offline, or ``None``.
            transient: Tells whether a provider instance is marked ``transient``.
        """
        self._probe = probe
        self._transient = transient

    def targets(self, ctx: HealthContext) -> list[HealthTarget]:
        """Return one target per provider instance, sorted by id."""
        return [HealthTarget(provider=pid) for pid in sorted(ctx.providers)]

    def run(self, ctx: HealthContext, target: HealthTarget) -> CheckResult:
        """Probe and validate one provider instance."""
        pid = target.provider

        def result(status: HealthStatus, message: str, *, expected: bool = False) -> CheckResult:
            return CheckResult(CHECK_NAME, pid, status, scrub_message(message), None, expected)

        entry = ctx.providers.get(pid)
        if entry is None:
            return result(HealthStatus.ERROR, f"provider '{pid}' is not loaded")
        provider, resources = entry

        try:
            hook = getattr(provider, "reachability_endpoint", None)
            if callable(hook):
                reason = self._probe(hook(ctx.env_name))
                if reason is not None:
                    expected = self._transient(ctx.env_config, pid)
                    note = " (transient, expected)" if expected else ""
                    return result(
                        HealthStatus.OFFLINE, f"offline: {reason}{note}", expected=expected
                    )

            report = ValidationReport()
            if isinstance(provider, ValidatesConnectivityForResources):
                provider.validate_connectivity_for_resources(resources, ctx.env_config, report)
            elif callable(getattr(provider, "validate_connectivity", None)):
                provider.validate_connectivity(ctx.env_config, report)
            else:
                return result(HealthStatus.SKIPPED, "provider has no connectivity check")
        except Exception as exc:
            return result(HealthStatus.ERROR, f"{type(exc).__name__}: {exc}")

        status, message = classify_report(report)
        return CheckResult(CHECK_NAME, pid, status, message)
