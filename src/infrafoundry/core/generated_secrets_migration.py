"""Move generated secrets from SOPS files into the configured secret backend (#1869).

``foundry secrets migrate`` uses this module. It reads the encrypted ``secrets.yaml`` files
directly, because the loader overlays the vault onto them and a loaded resource cannot tell the
two apart. For each certificate, ACME account, VM host key and OpenWrt device key still in SOPS
it writes the vault item with the same layout the writers use (ADR-0051), reads the item back,
and only then removes the SOPS entry. Nothing is reissued or regenerated.

Values are never part of a report, a repr or an exception text.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from infrafoundry.core.certs.models import CERTS_VARIABLE, CertificateStoreError
from infrafoundry.core.certs.store import SecretsWriter
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.generated_secrets import (
    CERT_HIDDEN_FIELDS,
    HOST_KEY_HIDDEN_FIELDS,
    SECRETS_FILENAME,
    BackendGeneratedStore,
    entry_to_fields,
)
from infrafoundry.core.ssh_host_keys import HOST_KEYS_VARIABLE

logger = logging.getLogger(__name__)

MANIFEST_FILENAME = "infrafoundry.yml"
#: Directories that are never packages (``PackageLoader.EXCLUDED_DIRS`` and the env-root ones).
_EXCLUDED_DIRS = frozenset(
    {
        "roles",
        "tasks",
        "handlers",
        "defaults",
        "vars",
        "meta",
        "files",
        "templates",
        "scripts",
    }
)
_ENV_ROOT_EXCLUDED_DIRS = frozenset({"resources", "secrets"})

Loader = Callable[[Path], dict[str, Any]]


class MigrationAction(StrEnum):
    """What the migration does for one SOPS entry."""

    MOVE = "move"
    REMOVE = "remove"
    CONFLICT = "conflict"
    REFUSE = "refuse"
    SKIP = "skip"


_OUTCOMES = {
    MigrationAction.SKIP: "skipped",
    MigrationAction.REFUSE: "refused",
    MigrationAction.CONFLICT: "conflict",
}


@dataclass(frozen=True)
class SopsEntry:
    """One generated secret found in a SOPS file.

    Attributes:
        kind: ``certificate``, ``account``, ``host key`` or ``device host key``.
        name: Entry name.
        file: The ``secrets.yaml`` that holds it.
        keys: The key path inside that file.
        item: The vault item it moves to; empty when ``problem`` is set.
        fields: The vault custom fields (not shown in the repr).
        hidden: The fields stored hidden.
        problem: Why the entry cannot move, empty when it can.
        refused: Whether ``problem`` is a refusal (an invalid name) and not a skip.
    """

    kind: str
    name: str
    file: Path
    keys: tuple[str, ...]
    item: str = ""
    fields: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    hidden: tuple[str, ...] = ()
    problem: str = ""
    refused: bool = False


@dataclass(frozen=True)
class PlannedMigration:
    """The action chosen for one entry."""

    entry: SopsEntry
    action: MigrationAction
    reason: str = ""


@dataclass(frozen=True)
class Report:
    """One output line: what happened to an entry. It holds no value."""

    label: str
    outcome: str
    reason: str = ""


@dataclass
class Collected:
    """The entries found in an environment, and the files that could not be read."""

    entries: list[SopsEntry] = field(default_factory=list)
    reports: list[Report] = field(default_factory=list)


def package_secret_files(env_dir: Path) -> list[Path]:
    """Return the ``secrets.yaml`` of every package directory of an environment.

    A package is a directory holding ``infrafoundry.yml``, directly under the environment or one
    level below (the provider layout). The directories package discovery excludes are skipped.
    """
    found: list[Path] = []
    if not env_dir.is_dir():
        return found
    for top in sorted(env_dir.iterdir()):
        if not top.is_dir() or top.name in _EXCLUDED_DIRS | _ENV_ROOT_EXCLUDED_DIRS:
            continue
        candidates = [top]
        candidates += sorted(
            sub for sub in top.iterdir() if sub.is_dir() and sub.name not in _EXCLUDED_DIRS
        )
        for directory in candidates:
            secrets = directory / SECRETS_FILENAME
            if (directory / MANIFEST_FILENAME).is_file() and secrets.is_file():
                found.append(secrets)
    return found


def _section(data: Mapping[str, Any], *path: str) -> dict[str, Any]:
    node: Any = data
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else {}


def _entry(
    store: BackendGeneratedStore,
    kind: str,
    name: str,
    file: Path,
    keys: tuple[str, ...],
    value: Any,
) -> SopsEntry:
    """Build the entry for one SOPS value, with the vault layout the writers use."""

    def bad(problem: str, *, refused: bool = False) -> SopsEntry:
        return SopsEntry(
            kind=kind, name=name, file=file, keys=keys, problem=problem, refused=refused
        )

    if not isinstance(value, dict) or not value:
        return bad("not a mapping, or empty")
    try:
        if kind == "certificate":
            item = store.certificate_item(name)
            fields, hidden = entry_to_fields(value), CERT_HIDDEN_FIELDS
        elif kind == "account":
            item = store.account_item(name)
            if not value.get("key_pem"):
                return bad("has no key_pem")
            fields = {"key_pem": str(value["key_pem"]), "uri": str(value.get("uri") or "")}
            hidden = CERT_HIDDEN_FIELDS
        else:
            item = (
                store.device_host_key_item(name)
                if kind == "device host key"
                else store.host_key_item(name)
            )
            if not value.get("ed25519_public"):
                return bad("has no ed25519_public")
            fields, hidden = entry_to_fields(value), HOST_KEY_HIDDEN_FIELDS
    except InfraFoundryError as exc:
        return bad(str(exc), refused=True)
    return SopsEntry(
        kind=kind,
        name=name,
        file=file,
        keys=keys,
        item=item,
        fields=fields,
        hidden=hidden,
    )


def _read_file(path: Path, load: Loader, out: Collected, label: str) -> dict[str, Any] | None:
    try:
        data = load(path)
    except InfraFoundryError as exc:
        out.reports.append(Report(label, "failed", f"could not read the file: {exc}"))
    except Exception as exc:
        out.reports.append(
            Report(label, "failed", f"could not read the file: {type(exc).__name__}")
        )
    else:
        return data if isinstance(data, dict) else {}
    return None


def collect_entries(
    env_dir: Path, store: BackendGeneratedStore, load: Loader, *, rel_to: Path
) -> Collected:
    """Find the generated secrets still in the SOPS files of an environment.

    Args:
        env_dir: ``envs/<env>``.
        store: The vault store; it names the items and checks the names.
        load: Decrypts a ``secrets.yaml`` into a mapping.
        rel_to: Directory the reported file paths are relative to.

    Returns:
        The entries, and a report for each file that could not be read.
    """
    out = Collected()
    env_file = env_dir / SECRETS_FILENAME
    files: list[tuple[Path, bool]] = [(f, False) for f in package_secret_files(env_dir)]
    if env_file.is_file():
        files.append((env_file, True))
    for path, is_env in files:
        try:
            shown = path.relative_to(rel_to).as_posix()
        except ValueError:
            shown = path.as_posix()
        data = _read_file(path, load, out, f"file ({shown})")
        if data is None:
            continue
        groups: list[tuple[str, tuple[str, ...]]]
        if is_env:
            groups = [
                ("account", ("acme", "accounts")),
                ("device host key", ("ssh_host_keys", "openwrt")),
            ]
        else:
            groups = [
                ("certificate", ("variables", CERTS_VARIABLE)),
                ("host key", ("variables", HOST_KEYS_VARIABLE)),
            ]
        for kind, section_keys in groups:
            for name, value in _section(data, *section_keys).items():
                out.entries.append(
                    _entry(store, kind, str(name), path, (*section_keys, str(name)), value)
                )
    return out


def _same(wanted: Mapping[str, str], actual: Mapping[str, str | None]) -> bool:
    """The equality rule of the bitwarden backend: every wanted field, and no extra one."""
    if any((actual.get(k) or "") != v for k, v in wanted.items()):
        return False
    return all(k in wanted for k in actual)


def plan_migration(
    entries: list[SopsEntry], vault: Mapping[str, Mapping[str, str | None]]
) -> list[PlannedMigration]:
    """Choose the action for each entry. Pure: nothing is read or written.

    An entry with a problem is skipped (malformed) or refused (invalid name). An item name
    several entries map to is refused for all of them, because vault items are keyed per
    environment and SOPS entries per package. An entry whose vault item equals it is only
    removed from SOPS; a different item is a conflict and SOPS is left alone.
    """
    counts: dict[str, int] = {}
    for entry in entries:
        if entry.item:
            counts[entry.item] = counts.get(entry.item, 0) + 1
    planned: list[PlannedMigration] = []
    for entry in entries:
        if entry.problem:
            action = MigrationAction.REFUSE if entry.refused else MigrationAction.SKIP
            planned.append(PlannedMigration(entry, action, entry.problem))
        elif counts[entry.item] > 1:
            planned.append(
                PlannedMigration(
                    entry,
                    MigrationAction.REFUSE,
                    f"another package declares '{entry.name}'; "
                    "secret store items are keyed by name",
                )
            )
        elif entry.item not in vault:
            planned.append(PlannedMigration(entry, MigrationAction.MOVE))
        elif _same(entry.fields, vault[entry.item]):
            planned.append(PlannedMigration(entry, MigrationAction.REMOVE, "already in the vault"))
        else:
            planned.append(
                PlannedMigration(
                    entry,
                    MigrationAction.CONFLICT,
                    "the vault item differs from the SOPS entry; compare them and remove one",
                )
            )
    return planned


def _label(entry: SopsEntry, rel_to: Path) -> str:
    try:
        shown = entry.file.relative_to(rel_to).as_posix()
    except ValueError:
        shown = entry.file.as_posix()
    return f"{entry.kind} {entry.name} ({shown})"


def run_migration(
    planned: list[PlannedMigration],
    store: BackendGeneratedStore,
    writer: SecretsWriter,
    *,
    dry_run: bool,
    rel_to: Path,
) -> list[Report]:
    """Carry out the plan, or describe it when ``dry_run``.

    Per entry the order is write, read back and compare, then ``sops unset``. A failure at any
    step reports ``failed`` and leaves the SOPS entry in place; the vault item that was written
    stays, so a rerun finds it equal and only removes the SOPS entry.

    Args:
        planned: The result of ``plan_migration``.
        store: The vault store.
        writer: Removes the SOPS entries.
        dry_run: Report only; nothing is written or removed.
        rel_to: Directory the reported file paths are relative to.

    Returns:
        One report per entry, in order.
    """
    reports: list[Report] = []
    for item in planned:
        entry = item.entry
        label = _label(entry, rel_to)
        if item.action in (MigrationAction.SKIP, MigrationAction.REFUSE, MigrationAction.CONFLICT):
            reports.append(Report(label, _OUTCOMES[item.action], item.reason))
        elif dry_run:
            verb = (
                "would move"
                if item.action is MigrationAction.MOVE
                else "would remove (already in vault)"
            )
            reports.append(Report(label, verb))
        else:
            reports.append(_apply(item, label, store, writer))
    return reports


def _apply(
    item: PlannedMigration, label: str, store: BackendGeneratedStore, writer: SecretsWriter
) -> Report:
    entry = item.entry
    if item.action is MigrationAction.MOVE:
        try:
            store.write_fields(entry.item, entry.fields, hidden=entry.hidden)
            stored = store.read_item(entry.item)
        except InfraFoundryError as exc:
            return Report(label, "failed", f"vault write failed: {exc}")
        except Exception as exc:
            return Report(label, "failed", f"vault write failed: {type(exc).__name__}")
        if stored is None or not _same(entry.fields, stored):
            return Report(label, "failed", "the vault item differs after writing; SOPS is kept")
    try:
        writer.unset_value(entry.file, entry.keys)
    except CertificateStoreError as exc:
        return Report(
            label,
            "failed",
            f"in the vault, but not removed from SOPS ({exc}); run it again",
        )
    return Report(label, "moved" if item.action is MigrationAction.MOVE else "removed")
