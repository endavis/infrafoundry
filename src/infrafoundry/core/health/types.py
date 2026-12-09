"""Types shared by the health check engine (#1755).

A health check is read-only: it looks at a target and reports a :class:`HealthStatus`. The
engine records the results; a check never changes infrastructure or takes a lock.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class HealthStatus(StrEnum):
    """Outcome of one check against one target."""

    OK = "ok"
    OFFLINE = "offline"
    AUTH_FAILED = "auth_failed"
    HOST_KEY_CHANGED = "host_key_changed"
    ERROR = "error"
    SKIPPED = "skipped"


#: Statuses that count as a failure unless the result is ``expected``.
FAILURE_STATUSES: frozenset[HealthStatus] = frozenset(
    {
        HealthStatus.OFFLINE,
        HealthStatus.AUTH_FAILED,
        HealthStatus.HOST_KEY_CHANGED,
        HealthStatus.ERROR,
    }
)

MAX_MESSAGE_LENGTH = 500
MASK = "***"
_MIN_SECRET_LENGTH = 6
_SECRET_NAME_RE = re.compile(r"(SECRET|TOKEN|PASSWORD|PASSWD|PASSPHRASE|API_?KEY|PRIVATE)", re.I)
_URL_USERINFO_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s@]+@")


@dataclass(frozen=True)
class HealthTarget:
    """What a check looks at: a provider instance, optionally one of its resources."""

    provider: str
    resource: str | None = None


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one check against one target."""

    check_name: str
    provider: str
    status: HealthStatus
    message: str = ""
    resource: str | None = None
    expected: bool = False

    @property
    def is_failure(self) -> bool:
        """Whether the result is a failure (a failure status that is not expected)."""
        return self.status in FAILURE_STATUSES and not self.expected


@dataclass(frozen=True)
class HealthContext:
    """What a run of checks works on.

    Attributes:
        env_name: Environment being checked.
        env_config: The environment's loaded config.
        providers: Provider id to ``(provider, resources)``.
    """

    env_name: str
    env_config: Any
    providers: Mapping[str, tuple[Any, list[Any]]]


@runtime_checkable
class HealthCheck(Protocol):
    """A pluggable, read-only health check."""

    name: str
    #: Whether the check must not run while the environment holds a live deployment lock.
    needs_lock: bool

    def targets(self, ctx: HealthContext) -> list[HealthTarget]:
        """Return what to check in ``ctx``."""
        ...

    def run(self, ctx: HealthContext, target: HealthTarget) -> CheckResult:
        """Check one target."""
        ...


def scrub_message(message: str) -> str:
    """Return ``message`` safe to print and store.

    Strips URL userinfo, masks the values of secret-looking environment variables (6 or
    more characters) and caps the length.

    Args:
        message: Text that may carry a credential.
    """
    text = _URL_USERINFO_RE.sub(rf"\1{MASK}@", message)
    secrets = sorted(
        {
            value
            for name, value in os.environ.items()
            if _SECRET_NAME_RE.search(name) and len(value) >= _MIN_SECRET_LENGTH
        },
        key=len,
        reverse=True,
    )
    for value in secrets:
        text = text.replace(value, MASK)
    if len(text) > MAX_MESSAGE_LENGTH:
        text = text[: MAX_MESSAGE_LENGTH - 3] + "..."
    return text
