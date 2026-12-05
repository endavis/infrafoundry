"""Transient provider instances: skipped, not failed, when unreachable (#1753).

A provider instance marked ``transient: true`` is a device that is often off or away
(a travel router). Before any runner work, a TCP connect to the instance's SSH endpoint
tells whether it is offline. An offline transient instance is skipped with a warning
and the run carries on with the others; ``--strict`` turns the skip into an error.

Only a failure to reach the endpoint counts as offline. A host-key or authentication
failure happens after TCP connects, so it still fails the run. A non-transient
instance never takes this path.

A provider supports the setting by being listed in :data:`TRANSIENT_PROVIDERS` and
implementing ``reachability_endpoint(env_name) -> Endpoint``.
"""

from __future__ import annotations

import errno
import socket
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.exceptions import DeploymentError
from infrafoundry.core.provider_instances import (
    instance_settings,
    instance_spec,
    split_provider_id,
)

TRANSIENT_KEY = "transient"

#: Base providers that honour ``transient``; each implements ``reachability_endpoint``.
TRANSIENT_PROVIDERS: frozenset[str] = frozenset({"openwrt"})

#: Value of the ``skipped`` key in a per-provider result for an offline transient instance.
SKIPPED_OFFLINE = "offline"

_OFFLINE_ERRNOS = frozenset({errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EHOSTDOWN})


class TransientOfflineError(DeploymentError):
    """A transient instance is unreachable and ``--strict`` was requested."""


@dataclass(frozen=True)
class Endpoint:
    """Where to probe an instance: a TCP host, port and connect timeout in seconds."""

    host: str
    port: int
    timeout: float


def is_transient(env_config: Any, provider_id: str) -> bool:
    """Return whether the instance ``provider_id`` is marked ``transient: true``.

    Args:
        env_config: An environment config (or the provider settings dict).
        provider_id: ``<base>`` or ``<base>@<name>``.
    """
    base = split_provider_id(provider_id)[0]
    if base not in TRANSIENT_PROVIDERS or instance_spec(base) is None:
        return False
    settings = instance_settings(base, env_config, provider_id)
    return isinstance(settings, dict) and settings.get(TRANSIENT_KEY) is True


def transient_problems(provider_settings: dict[str, Any] | None) -> list[str]:
    """Return the configuration errors in ``transient`` settings (empty when valid).

    Args:
        provider_settings: ``EnvironmentConfig.provider_settings`` (may be ``None``).
    """
    problems: list[str] = []
    if not isinstance(provider_settings, dict):
        return problems
    for base, settings in provider_settings.items():
        if not isinstance(settings, dict):
            continue
        spec = instance_spec(base)
        supported = base in TRANSIENT_PROVIDERS
        where: list[tuple[str, dict[str, Any]]] = [(f"provider_settings.{base}", settings)]
        has_map = False
        if spec is not None and isinstance(settings.get(spec.map_key), dict):
            has_map = True
            for name, entry in settings[spec.map_key].items():
                if isinstance(entry, dict):
                    where.append((f"provider_settings.{base}.{spec.map_key}.{name}", entry))
        for path, mapping in where:
            if TRANSIENT_KEY not in mapping:
                continue
            if not supported:
                problems.append(f"{path}.{TRANSIENT_KEY}: provider '{base}' does not support it")
            elif spec is not None and has_map and path == f"provider_settings.{base}":
                problems.append(
                    f"{path}.{TRANSIENT_KEY} cannot sit beside '{spec.map_key}' "
                    f"({spec.noun} entries carry it); move it into a {spec.noun} entry"
                )
            elif not isinstance(mapping[TRANSIENT_KEY], bool):
                problems.append(f"{path}.{TRANSIENT_KEY} must be true or false")
    return problems


def probe_endpoint(
    endpoint: Endpoint,
    *,
    connect: Callable[..., Any] = socket.create_connection,
) -> str | None:
    """Return why ``endpoint`` is offline, or ``None`` when it is not known to be offline.

    Only a name that does not resolve, a refused connection, a timeout or a missing
    route count as offline. Any other error means "not offline", so the normal run
    goes ahead and reports it.

    Args:
        endpoint: Host, port and timeout to try.
        connect: Connect function, replaceable in tests.
    """
    try:
        sock = connect((endpoint.host, endpoint.port), timeout=endpoint.timeout)
    except socket.gaierror:
        return "name does not resolve"
    except ConnectionRefusedError:
        return "connection refused"
    except TimeoutError:
        return "connection timed out"
    except OSError as exc:
        if exc.errno in _OFFLINE_ERRNOS:
            return "no route to host"
        return None
    sock.close()
    return None


def offline_reason(
    env_config: Any,
    provider_id: str,
    endpoint: Callable[[], Endpoint | None],
    *,
    strict: bool,
    probe: Callable[[Endpoint], str | None] | None = None,
) -> str | None:
    """Return why a transient instance is offline, or ``None`` to run it normally.

    Args:
        env_config: Environment config holding the ``transient`` setting.
        provider_id: Instance to check.
        endpoint: Returns the endpoint to probe; called only for a transient instance.
        strict: Raise instead of returning a reason.
        probe: Probe function (defaults to :func:`probe_endpoint`).

    Raises:
        TransientOfflineError: If the instance is offline and ``strict`` is set.
    """
    if not is_transient(env_config, provider_id):
        return None
    target = endpoint()
    if target is None:
        return None
    reason = (probe or probe_endpoint)(target)
    if reason is None:
        return None
    if strict:
        raise TransientOfflineError(
            f"Transient instance '{provider_id}' is offline ({reason}) and --strict is set"
        )
    return reason


def provider_offline_reason(
    provider: Any,
    provider_id: str,
    env_config: Any,
    env_name: str,
    *,
    strict: bool,
) -> str | None:
    """Like :func:`offline_reason`, taking the endpoint from the provider's hook.

    A provider without a ``reachability_endpoint`` hook is never skipped.
    """
    hook = getattr(provider, "reachability_endpoint", None)
    if env_config is None or not callable(hook):
        return None
    return offline_reason(env_config, provider_id, lambda: hook(env_name), strict=strict)


def skipped_offline(results: Any) -> list[str]:
    """Return the provider ids a plan result marks as skipped offline."""
    if not isinstance(results, Mapping):
        return []
    return [
        str(pid)
        for pid, value in results.items()
        if isinstance(value, Mapping) and value.get("skipped") == SKIPPED_OFFLINE
    ]


def skipped_line(provider_ids: list[str]) -> str:
    """Return the summary line naming the skipped instances."""
    return f"Skipped (offline, not checked): {', '.join(provider_ids)}"
