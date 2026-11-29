"""Find the host name a provider's device now serves a production certificate for.

A provider that installs through its own API (MikroTik) switches its client to full
certificate validation once the device holds an installed Let's Encrypt production
certificate. This module reads that from the declared ``certificate`` resources and their
encrypted entries; it makes no network call and never touches key material.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from infrafoundry.core.certs.install import CertificateTarget, parse_target
from infrafoundry.core.certs.models import (
    CERTIFICATE_TYPE,
    CERTS_VARIABLE,
    LETSENCRYPT_PRODUCTION,
    CertificateSchemaError,
)
from infrafoundry.core.provider import ResourceConfig

TargetMatch = Callable[[dict[str, Any]], bool]
"""Tells whether a raw ``config.target`` mapping belongs to the device being asked about."""


@dataclass(frozen=True)
class InstalledCertificate:
    """A certificate whose stored entry is installed on a provider's device."""

    name: str
    target: CertificateTarget
    sha256: str


def installed_certificates(
    resources: Iterable[ResourceConfig],
    provider: str,
    *,
    match: TargetMatch | None = None,
) -> list[InstalledCertificate]:
    """List the certificates installed on ``provider`` (``installed_sha256 == sha256``).

    Args:
        resources: Every resource of the environment.
        provider: The target provider's name.
        match: When set, only a raw target this accepts counts.

    Returns:
        One entry per declared ``certificate`` resource that targets ``provider`` and whose
        stored entry is installed. Expiry and directory do not matter. No network call.
    """
    found: list[InstalledCertificate] = []
    for resource in resources:
        raw = _provider_target(resource, provider)
        if raw is None or (match is not None and not match(raw)):
            continue
        sha = _installed_sha(resource)
        if sha is None:
            continue
        try:
            parsed = parse_target(raw, (resource.config or {}).get("names") or ())
        except CertificateSchemaError:
            continue
        found.append(InstalledCertificate(resource.name, parsed, sha))
    return found


def _provider_target(resource: ResourceConfig, provider: str) -> dict[str, Any] | None:
    if resource.provider != "acme" or resource.type != CERTIFICATE_TYPE:
        return None
    target = (resource.config or {}).get("target")
    if not isinstance(target, dict) or target.get("provider") != provider:
        return None
    return target


def _installed_sha(resource: ResourceConfig) -> str | None:
    certs = (resource.package_secrets or {}).get(CERTS_VARIABLE)
    entry: Any = certs.get(resource.name) if isinstance(certs, dict) else None
    if not isinstance(entry, dict):
        return None
    sha = entry.get("sha256")
    if not sha or entry.get("installed_sha256") != sha:
        return None
    return str(sha)


def installed_server_name(
    resources: Iterable[ResourceConfig],
    provider: str,
    now: datetime | None = None,
    *,
    kind: str | None = None,
    match: TargetMatch | None = None,
) -> str | None:
    """Return the host name of an installed, unexpired production certificate for ``provider``.

    Args:
        resources: Every resource of the environment.
        provider: The target provider's name.
        now: The current time; defaults to the wall clock.
        kind: When set, only a target of this ``target.kind`` counts (an ONTAP SVM certificate
            must not switch the cluster client).
        match: When set, only a raw target this accepts counts (one GL.iNet device's
            certificate must not switch another device's client).

    Returns:
        The ``verify.server_name`` (or first plain name) of the first ``certificate`` resource
        that targets ``provider`` whose stored entry is installed, issued by the Let's Encrypt
        production directory and not expired; ``None`` when there is none.
    """
    moment = now or datetime.now(UTC)
    for resource in resources:
        if resource.provider != "acme" or resource.type != CERTIFICATE_TYPE:
            continue
        config = resource.config or {}
        target = config.get("target")
        if not isinstance(target, dict) or target.get("provider") != provider:
            continue
        if match is not None and not match(target):
            continue
        try:
            parsed = parse_target(target, config.get("names") or ())
        except CertificateSchemaError:
            continue
        if not _entry_in_service(resource, moment, parsed.verify_server_name):
            continue
        if kind is not None and parsed.kind != kind:
            continue
        if parsed.verify_server_name:
            return parsed.verify_server_name
    return None


def _entry_in_service(resource: ResourceConfig, now: datetime, server_name: str | None) -> bool:
    """Tell whether the device serves a production certificate that is still valid.

    While the stored certificate waits to be installed (a renewal), the device still serves the
    previous one, so the install record decides: ``installed_directory``, ``installed_not_after``
    and ``installed_names``. Such a window counts only when the new entry is production too and
    the previous certificate covers ``server_name``.
    """
    certs = (resource.package_secrets or {}).get(CERTS_VARIABLE)
    entry: Any = certs.get(resource.name) if isinstance(certs, dict) else None
    if not isinstance(entry, dict):
        return False
    sha = entry.get("sha256")
    installed = entry.get("installed_sha256")
    if not sha or not installed:
        return False
    if entry.get("directory") != LETSENCRYPT_PRODUCTION:
        return False
    if installed == sha:
        return _unexpired(entry.get("not_after"), now)
    if entry.get("installed_directory") != LETSENCRYPT_PRODUCTION:
        return False
    names = entry.get("installed_names")
    if not server_name or not isinstance(names, list):
        return False
    if not any(_covers(str(name), server_name) for name in names):
        return False
    return _unexpired(entry.get("installed_not_after"), now)


def _unexpired(value: Any, now: datetime) -> bool:
    try:
        not_after = datetime.fromisoformat(str(value))
    except ValueError:
        return False
    if not_after.tzinfo is None:
        not_after = not_after.replace(tzinfo=UTC)
    return not_after > now


def _covers(name: str, server_name: str) -> bool:
    """Match ``server_name`` against a certificate name; ``*.zone`` covers one leading label."""
    name = name.lower().rstrip(".")
    host = server_name.lower().rstrip(".")
    if name == host:
        return True
    if not name.startswith("*."):
        return False
    label, _, rest = host.partition(".")
    return bool(label) and rest == name[2:]
