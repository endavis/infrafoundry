"""Detect an empty Terraform state that the state database says is populated (#2028).

When ``generated/`` is lost, a checkout is fresh or a remote state location moved, Terraform's
state for a provider is empty while InfraFoundry's database still records active resources for
it. A plan then proposes to create everything again. These helpers are pure: they read ``.tf``
files and already-listed state addresses and never run Terraform.
"""

import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from infrafoundry.core.provider import ResourceConfig

NO_STATE_MARKER = "No state file was found"

_RESOURCE_RE = re.compile(r'^resource\s+"([^"]+)"\s+"([^"]+)"', re.MULTILINE)
_IMPORT_BLOCK_RE = re.compile(r"^import\s*\{(.*?)^\}", re.MULTILINE | re.DOTALL)
_IMPORT_TO_RE = re.compile(r"^\s*to\s*=\s*([^\s#]+)", re.MULTILINE)
_INDEX_RE = re.compile(r"\[[^\]]*\]$")
_DATA_ADDRESS_RE = re.compile(r"^(?:module\.[^.\[]+(?:\[[^\]]*\])?\.)*data\.")
_LISTED_NAMES = 5


def holds_managed_resources(addresses: Iterable[str]) -> bool:
    """Return whether ``terraform state list`` output holds anything but data sources."""
    return any(not _DATA_ADDRESS_RE.match(address) for address in addresses)


def import_targets_in(text: str) -> set[str]:
    """Return the ``to`` addresses of the ``import`` blocks in ``text``, without an index."""
    targets: set[str] = set()
    for block in _IMPORT_BLOCK_RE.finditer(text):
        target = _IMPORT_TO_RE.search(block.group(1))
        if target:
            targets.add(_INDEX_RE.sub("", target.group(1)))
    return targets


def _read_tf(tf_dir: Path) -> str:
    texts: list[str] = []
    for tf_file in sorted(tf_dir.glob("*.tf")):
        try:
            texts.append(tf_file.read_text(encoding="utf-8"))
        except OSError:
            continue
    return "\n".join(texts)


def recorded_terraform_resources(
    tf_dir: Path,
    managed: Mapping[str, list[ResourceConfig]],
    type_map: object,
    matches: Callable[[str, str], bool],
    only_names: Iterable[str] | None = None,
) -> list[str]:
    """Return the names of managed rows a plan would create again.

    A row counts when its type maps to Terraform types, the ``.tf`` files declare a
    ``resource`` block of such a type whose label matches the row name, and no ``import``
    block points at that block. A resource removed from the YAML, or a type the provider does
    not map, is not counted: that misses a refusal, it never causes a false one.

    Args:
        tf_dir: Terraform working directory.
        managed: Managed rows by resource type (newest ``ACTIVE`` row per name).
        type_map: ``provider.get_terraform_resource_types()``; anything but a dict counts nothing.
        matches: ``(resource name, terraform label) -> bool``.
        only_names: Restrict the rows to these names (a filtered run), or ``None`` for all.

    Returns:
        Sorted, de-duplicated row names.
    """
    if not managed or not isinstance(type_map, dict):
        return []
    text = _read_tf(tf_dir)
    declared = [(m.group(1), m.group(2)) for m in _RESOURCE_RE.finditer(text)]
    imported = import_targets_in(text)
    only = set(only_names) if only_names is not None else None
    names: set[str] = set()
    for resource_type, rows in managed.items():
        tf_types = type_map.get(resource_type)
        if not isinstance(tf_types, list | tuple):
            continue
        for row in rows:
            if only is not None and row.name not in only:
                continue
            if any(
                tf_type in tf_types
                and matches(row.name, label)
                and f"{tf_type}.{label}" not in imported
                for tf_type, label in declared
            ):
                names.add(row.name)
    return sorted(names)


def matching_addresses(
    tf_dir: Path,
    resource_type_names: Iterable[tuple[str, str]],
    type_map: object,
    matches: Callable[[str, str], bool],
) -> set[str]:
    """Return the declared ``type.label`` addresses that match any ``(type, name)`` pair."""
    if not isinstance(type_map, dict):
        return set()
    declared = [(m.group(1), m.group(2)) for m in _RESOURCE_RE.finditer(_read_tf(tf_dir))]
    found: set[str] = set()
    for resource_type, name in resource_type_names:
        tf_types = type_map.get(resource_type)
        if not isinstance(tf_types, list | tuple):
            continue
        found.update(
            f"{tf_type}.{label}"
            for tf_type, label in declared
            if tf_type in tf_types and matches(name, label)
        )
    return found


def empty_state_message(provider: str, env: str, names: list[str]) -> str:
    """Build the refusal message for an empty state with recorded resources."""
    shown = ", ".join(names[:_LISTED_NAMES])
    extra = len(names) - _LISTED_NAMES
    if extra > 0:
        shown += f" and {extra} more"
    prune = f"foundry state prune --env {env} --provider {provider}"
    return (
        f"{provider}: Terraform's state is empty, but the state database lists "
        f"{len(names)} active resource(s) for it ({shown}). Planning or applying now would "
        "create them all again: resources with fixed identities fail halfway, others become "
        "duplicates.\n"
        "If the state was lost or moved, restore it (a backup of terraform.tfstate, or the "
        "previous remote state location) and run again.\n"
        "If the resources are really gone, clear their records, then run again:\n"
        f"  {prune} --dry-run\n"
        f"  {prune} --force\n"
        "'foundry state reconcile' does not help: it records resources as active."
    )


def is_missing_state_error(stderr: Any) -> bool:
    """Return whether ``terraform state list`` failed only because no state exists yet."""
    return isinstance(stderr, str) and NO_STATE_MARKER in stderr
