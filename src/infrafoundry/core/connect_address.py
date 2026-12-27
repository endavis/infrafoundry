"""Per-invocation connect-address override for devices being renumbered (#1900, ADR-0056).

When a deployed device's management address changes, the configuration already holds the
new address while the device is still reachable only at the old one. ``--connect-address
<provider-id>=<ip>`` on ``infra plan`` and ``infra apply`` tells the connection code which
address to use for one provider instance for the length of the command. The override is a
process-level registry rather than a config field, so it cannot leak into later runs or into
other controllers that read the same config repository.

The CLI sets the registry before any worker thread starts, so it is visible under
``--parallel``. Leaf connection code reads it with :func:`connect_address_for`.
"""

from __future__ import annotations

import ipaddress
import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from urllib.parse import urlsplit, urlunsplit

from infrafoundry.core.provider_instances import split_provider_id

logger = logging.getLogger(__name__)

# Provider bases whose connection code honours the override today (#1900).
SUPPORTED_BASES: frozenset[str] = frozenset({"aiqum", "mikrotik", "ontap", "opnsense", "qnap"})

_lock = threading.Lock()
_addresses: dict[str, str] = {}


def parse_connect_addresses(values: Iterable[str]) -> dict[str, str]:
    """Parse ``<provider-id>=<ip>`` values into a mapping.

    Args:
        values: Raw ``--connect-address`` values.

    Returns:
        Provider id to normalised IP literal.

    Raises:
        ValueError: On a missing ``=``, a bad address, a duplicate id or a provider whose
            connection code does not honour the override yet.
    """
    result: dict[str, str] = {}
    for raw in values:
        provider_id, sep, address = raw.partition("=")
        provider_id = provider_id.strip()
        address = address.strip()
        if not sep or not provider_id or not address:
            raise ValueError(f"expected <provider-id>=<ip>, got '{raw}'")
        base, _instance = split_provider_id(provider_id)
        if base not in SUPPORTED_BASES:
            raise ValueError(
                f"--connect-address is not supported yet for {base}; see #1900 "
                f"(supported: {', '.join(sorted(SUPPORTED_BASES))})"
            )
        try:
            normalized = str(ipaddress.ip_address(address))
        except ValueError:
            raise ValueError(f"'{address}' is not an IP address (for {provider_id})") from None
        if provider_id in result:
            raise ValueError(f"--connect-address given twice for {provider_id}")
        result[provider_id] = normalized
    return result


@contextmanager
def connect_addresses(mapping: Mapping[str, str]) -> Iterator[None]:
    """Activate ``mapping`` for the length of the ``with`` block, then restore.

    Args:
        mapping: Provider id to IP literal.
    """
    with _lock:
        previous = dict(_addresses)
        _addresses.update(mapping)
    try:
        yield
    finally:
        with _lock:
            _addresses.clear()
            _addresses.update(previous)


def connect_address_for(provider_id: str) -> str | None:
    """Return the active override for ``provider_id``, or ``None``."""
    with _lock:
        return _addresses.get(provider_id)


def release_connect_address(provider_id: str) -> None:
    """Drop the override for one provider id, so later clients use the configured address."""
    with _lock:
        _addresses.pop(provider_id, None)


def reset_for_tests() -> None:
    """Clear every override. For tests only."""
    with _lock:
        _addresses.clear()


def replace_url_host(url: str, host: str) -> str:
    """Return ``url`` with its host replaced, keeping scheme, port, credentials and path.

    Args:
        url: The configured URL.
        host: An IP literal; an IPv6 address is bracketed.

    Returns:
        The rewritten URL.
    """
    parts = urlsplit(url)
    new_host = f"[{host}]" if ":" in host else host
    userinfo = parts.netloc.rpartition("@")[0]
    netloc = f"{userinfo}@{new_host}" if userinfo else new_host
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def poll_until(
    probe: Callable[[], bool],
    *,
    timeout: float,
    interval: float,
    retry_on: tuple[type[BaseException], ...],
    label: str,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> bool:
    """Call ``probe`` until it returns true or ``timeout`` seconds pass.

    Used after a management address change, while the device comes up at its new address.
    The deadline is taken before the first probe; between probes the call sleeps
    ``interval`` seconds.

    Args:
        probe: Returns ``True`` once the device shows the new address.
        timeout: Seconds to wait.
        interval: Seconds between probes.
        retry_on: Exceptions that mean "not answering yet"; any other exception propagates.
        label: Name for the debug log (a provider name).
        sleep: Sleep function; a test seam.
        monotonic: Clock; a test seam.

    Returns:
        ``True`` when the probe succeeded, ``False`` when the deadline passed first.
    """
    deadline = monotonic() + timeout
    while True:
        try:
            if probe():
                return True
        except retry_on as exc:
            logger.debug("%s: not answering at the new address yet: %s", label, exc)
        if monotonic() >= deadline:
            return False
        sleep(interval)
