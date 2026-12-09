"""Per-provider remote Terraform state locations (#1464).

Every provider of an environment renders its own ``backend.tf`` in its own
directory, but the backend settings are one per environment. Without help, all of
them would point at one remote state. This module derives a distinct location for
each provider when two or more of them render a backend:

* One provider renders a backend: the configured location is used as written.
* Two or more render one: each gets the provider id inserted into the location,
  except the one named by ``backend.bare_key_provider``, which keeps it bare.
* A ``{provider}`` placeholder in the location field overrides the automatic rule.

The orchestrator computes the set of peers once per environment and injects it into
every provider (``assign_backend_peers``), so the result does not depend on ``-P``.
Nothing moves existing state. ``migration_warning`` (bare to derived) and
``bare_location_warning`` (derived to bare, when the peer set shrinks to one provider or
the provider becomes pinned) tell the operator how.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from infrafoundry.core.config.backend_config import BackendConfig, BackendType
from infrafoundry.core.exceptions import InvalidConfigurationError

PROVIDER_PLACEHOLDER = "{provider}"

_REMOTE_SLUG_RE = re.compile(r"[^A-Za-z0-9_-]")
_POSTGRES_SLUG_RE = re.compile(r"[^a-z0-9_]")


@dataclass(frozen=True)
class BackendLocation:
    """The resolved state location of one provider.

    Attributes:
        provider_id: Provider id the location belongs to.
        field: Backend setting that holds the location (``key``, ``prefix``, ...), or
            ``None`` for a backend without one.
        config: Backend settings to render, with the location applied.
        old: Location as configured, or ``None``.
        new: Location to render, or ``None``.
        auto_moved: True when the automatic rule changed the location.
    """

    provider_id: str
    field: str | None
    config: dict[str, Any]
    old: str | None
    new: str | None
    auto_moved: bool


def _slug(provider_id: str, backend_type: BackendType) -> str:
    if backend_type == BackendType.POSTGRES:
        return _POSTGRES_SLUG_RE.sub("_", provider_id.lower())
    return _REMOTE_SLUG_RE.sub("-", provider_id)


def _location_field(backend_type: BackendType, config: dict[str, Any]) -> str | None:
    """Return the config field holding the location, ``workspaces.name`` style for remote."""
    if backend_type in {BackendType.S3, BackendType.AZURERM}:
        return "key"
    if backend_type == BackendType.GCS:
        return "prefix"
    if backend_type == BackendType.POSTGRES:
        return "schema_name"
    if backend_type == BackendType.TERRAFORM_CLOUD:
        workspaces = config.get("workspaces") or {}
        if "name" in workspaces:
            return "workspaces.name"
        if "prefix" in workspaces:
            return "workspaces.prefix"
    return None


def _get(config: dict[str, Any], field: str) -> str | None:
    if field.startswith("workspaces."):
        value = (config.get("workspaces") or {}).get(field.split(".", 1)[1])
    else:
        value = config.get(field)
    return value if isinstance(value, str) else None


def _set(config: dict[str, Any], field: str, value: str) -> None:
    if field.startswith("workspaces."):
        config["workspaces"][field.split(".", 1)[1]] = value
    else:
        config[field] = value


def _placeholder_value(backend_type: BackendType, provider_id: str) -> str:
    if backend_type in {BackendType.TERRAFORM_CLOUD, BackendType.POSTGRES}:
        return _slug(provider_id, backend_type)
    return provider_id


def _apply_segment(field: str, value: str, segment: str) -> str:
    """Insert a provider segment (an id, a slug or the placeholder) into a location."""
    if field == "key":
        head, sep, last = value.rpartition("/")
        return f"{head}/{segment}/{last}" if sep else f"{segment}/{value}"
    if field == "prefix":
        return f"{value.rstrip('/')}/{segment}"
    if field == "workspaces.name":
        return f"{value}-{segment}"
    if field == "workspaces.prefix":
        return f"{value}{segment}-"
    return f"{value}_{segment}"  # postgres schema_name


def _auto_value(backend_type: BackendType, field: str, value: str, provider_id: str) -> str:
    segment = provider_id if field in {"key", "prefix"} else _slug(provider_id, backend_type)
    return _apply_segment(field, value, segment)


def _derived_value(backend_type: BackendType, field: str, old: str, provider_id: str) -> str:
    """Return the location the automatic rule gives a provider among several peers."""
    return _auto_value(backend_type, field, old, provider_id)


def _placeholder_hint(field: str, old: str) -> str:
    """Return the location, with ``{provider}``, that resolves to the derived one."""
    return _apply_segment(field, old, PROVIDER_PLACEHOLDER)


def resolve_backend_location(
    backend: BackendConfig, provider_id: str, peer_ids: frozenset[str]
) -> BackendLocation:
    """Resolve the backend settings one provider renders.

    Args:
        backend: The environment's backend configuration.
        provider_id: Provider id, for example ``opnsense@fw-b``.
        peer_ids: Ids of every provider of the environment that renders a backend.

    Returns:
        The location, with a copy of the backend settings carrying it.
    """
    config = copy.deepcopy(backend.get_backend_config())
    field = _location_field(backend.type, config)
    old = _get(config, field) if field else None
    if field is None or old is None:
        return BackendLocation(provider_id, field, config, old, old, False)

    if PROVIDER_PLACEHOLDER in old:
        new = old.replace(PROVIDER_PLACEHOLDER, _placeholder_value(backend.type, provider_id))
        _set(config, field, new)
        return BackendLocation(provider_id, field, config, old, new, False)

    peers = peer_ids | {provider_id}
    if len(peers) < 2 or backend.bare_key_provider == provider_id:
        return BackendLocation(provider_id, field, config, old, old, False)

    new = _auto_value(backend.type, field, old, provider_id)
    _set(config, field, new)
    return BackendLocation(provider_id, field, config, old, new, True)


def backend_provider_ids(
    providers: Mapping[str, Any], resource_provider_ids: Iterable[str]
) -> frozenset[str]:
    """Return the provider ids that have resources and render a Terraform backend."""
    return frozenset(
        pid
        for pid in resource_provider_ids
        if pid in providers and getattr(providers[pid], "renders_terraform_backend", None) is True
    )


def read_recorded_backend(working_dir: Path) -> dict[str, Any] | None:
    """Return the ``backend`` block Terraform recorded for a working directory.

    Args:
        working_dir: Terraform working directory.

    Returns:
        ``backend`` from ``.terraform/terraform.tfstate``, or ``None`` when the file is
        missing, unreadable, not a JSON object or records no backend.
    """
    recorded = working_dir / ".terraform" / "terraform.tfstate"
    try:
        data = json.loads(recorded.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    backend = data.get("backend")
    return backend if isinstance(backend, dict) else None


def _recorded_location(field: str, config: Mapping[str, Any]) -> str | None:
    if not field.startswith("workspaces."):
        return _get(dict(config), field)
    workspaces = config.get("workspaces")
    # The shape Terraform records for the remote backend is unverified: accept a mapping
    # or a one-element list of mappings.
    if isinstance(workspaces, list) and len(workspaces) == 1:
        workspaces = workspaces[0]
    if not isinstance(workspaces, dict):
        return None
    return _get({"workspaces": workspaces}, field)


def holds_bare_remote_state(
    location: BackendLocation,
    backend_type: BackendType,
    recorded: Mapping[str, Any] | None,
) -> bool:
    """Return True when a provider's recorded remote state sits at the bare location.

    Args:
        location: The provider's resolved location.
        backend_type: The environment's configured backend type.
        recorded: The backend Terraform recorded for the provider, or ``None``.

    Returns:
        True only when the recorded backend is the configured remote type and its
        location equals ``location.old``, which the derived location would leave behind.
    """
    if recorded is None or location.field is None or location.old is None:
        return False
    if backend_type == BackendType.LOCAL or recorded.get("type") != backend_type.value:
        return False
    config = recorded.get("config")
    if not isinstance(config, dict):
        return False
    return _recorded_location(location.field, config) == location.old


def migration_warning(location: BackendLocation, *, env_name: str) -> str:
    """Return the warning telling an operator a provider's remote state is left behind."""
    return (
        f"Provider '{location.provider_id}' now renders its remote state at "
        f"'{location.new}', but its existing remote state is at '{location.old}': "
        f"several providers of this environment render a backend, so each gets its own "
        f"location. To keep using the existing state, pin this provider with "
        f"`backend.bare_key_provider: {location.provider_id}`, or set the location with "
        f"'{PROVIDER_PLACEHOLDER}', or move the state with `terraform init -migrate-state` "
        f"in generated/{env_name}/terraform/{location.provider_id}/ after `plan`."
    )


def holds_derived_remote_state(
    location: BackendLocation,
    backend_type: BackendType,
    recorded: Mapping[str, Any] | None,
) -> bool:
    """Return True when a provider's recorded remote state sits at its derived location.

    This is the reverse of ``holds_bare_remote_state``: the provider now renders the
    configured location as written (it is the only peer, or it is pinned), but its
    state was initialised while several providers shared the backend.

    Args:
        location: The provider's resolved location.
        backend_type: The environment's configured backend type.
        recorded: The backend Terraform recorded for the provider, or ``None``.

    Returns:
        True only when the recorded backend is the configured remote type and its
        location equals what the automatic rule would derive for this provider.
    """
    if recorded is None or location.field is None or location.old is None:
        return False
    if location.new != location.old or PROVIDER_PLACEHOLDER in location.old:
        return False
    if backend_type == BackendType.LOCAL or recorded.get("type") != backend_type.value:
        return False
    config = recorded.get("config")
    if not isinstance(config, dict):
        return False
    derived = _derived_value(backend_type, location.field, location.old, location.provider_id)
    return _recorded_location(location.field, config) == derived


def bare_location_warning(
    location: BackendLocation, backend_type: BackendType, *, env_name: str, pinned: bool
) -> str:
    """Return the warning telling an operator a provider's derived remote state is left behind.

    Args:
        location: The provider's resolved location.
        backend_type: The environment's configured backend type.
        env_name: Environment name.
        pinned: True when ``backend.bare_key_provider`` names the provider.
    """
    field = location.field or ""
    old = location.old or ""
    derived = _derived_value(backend_type, field, old, location.provider_id)
    hint = _placeholder_hint(field, old)
    cause = (
        "it is named by `backend.bare_key_provider`"
        if pinned
        else "it is the only provider of this environment that renders a backend"
    )
    fix = f"set the location to '{hint}'"
    if pinned:
        fix += " and drop `backend.bare_key_provider`"
    return (
        f"Provider '{location.provider_id}' now renders its remote state at '{old}' because "
        f"{cause}, but its existing remote state is at '{derived}'. To keep using the "
        f"existing state, {fix}, or move the state with `terraform init -migrate-state` "
        f"in generated/{env_name}/terraform/{location.provider_id}/ after `plan`."
    )


def left_behind_warning(
    location: BackendLocation,
    backend: BackendConfig,
    recorded: Mapping[str, Any] | None,
    *,
    env_name: str,
) -> str | None:
    """Return the warning for a provider whose recorded remote state the location leaves behind.

    Args:
        location: The provider's resolved location.
        backend: The environment's backend configuration.
        recorded: The backend Terraform recorded for the provider, or ``None``.
        env_name: Environment name.

    Returns:
        The warning for either direction, or ``None`` when nothing is left behind.
    """
    if location.auto_moved and holds_bare_remote_state(location, backend.type, recorded):
        return migration_warning(location, env_name=env_name)
    if holds_derived_remote_state(location, backend.type, recorded):
        return bare_location_warning(
            location,
            backend.type,
            env_name=env_name,
            pinned=backend.bare_key_provider == location.provider_id,
        )
    return None


def assign_backend_peers(
    providers: Mapping[str, Any],
    resource_provider_ids: Iterable[str],
    backend: BackendConfig | None,
) -> list[BackendLocation]:
    """Inject the peer set into every backend-rendering provider.

    Args:
        providers: Registered providers by id.
        resource_provider_ids: Provider ids of the environment's unfiltered resources.
        backend: The environment's backend configuration, or ``None``.

    Returns:
        The resolved location of every provider that renders a backend, sorted by
        provider id. ``auto_moved`` marks the ones the automatic rule moved.

    Raises:
        InvalidConfigurationError: ``bare_key_provider`` names no provider that renders
            a backend in this environment.
    """
    peers = backend_provider_ids(providers, resource_provider_ids)
    for provider in providers.values():
        if getattr(provider, "renders_terraform_backend", None) is True:
            provider.backend_peer_ids = peers

    if backend is None or backend.type == BackendType.LOCAL:
        return []
    pin = backend.bare_key_provider
    if pin is not None and peers and pin not in peers:
        raise InvalidConfigurationError(
            f"backend.bare_key_provider '{pin}' is not a provider of this environment "
            f"(expected one of: {', '.join(sorted(peers))})"
        )
    return [resolve_backend_location(backend, pid, peers) for pid in sorted(peers)]
