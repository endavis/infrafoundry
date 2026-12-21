"""Read SOPS metadata and ``.sops.yaml`` rules, and swap one recipient in a rule.

``age_recipients`` reads the recipients a SOPS file is encrypted for from the file's own metadata
(YAML, JSON, dotenv and INI). ``SopsConfig`` finds the ``.sops.yaml`` that governs a file and the
first creation rule that matches it. ``replace_recipient`` edits one rule as a text span edit, so
comments, order, quoting and every other rule stay byte-identical (the same technique as
``config_edit.yaml_edit``). No file content other than public recipients is ever read out.
"""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from infrafoundry.core.exceptions import SecretError

CONFIG_NAME = ".sops.yaml"
BACKUP_DIR_NAME = ".secrets_backups"
"""Holds the originals a rotation replaced; a backup must stay readable with the old key."""
SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "__pycache__", BACKUP_DIR_NAME})
MAX_FILE_BYTES = 8 * 1024 * 1024
_MARKER = b"ENC[AES256_GCM,"

_DOTENV_MAC = re.compile(r"^sops_mac=", re.MULTILINE)
_DOTENV_RECIPIENT = re.compile(r"^sops_age__list_\d+__map_recipient=(\S+)", re.MULTILINE)
_INI_HEADER = re.compile(r"^\[sops\]\s*$", re.MULTILINE)
_INI_MAC = re.compile(r"^mac\s*=", re.MULTILINE)
_INI_RECIPIENT = re.compile(r"^age__list_\d+__map_recipient\s*=\s*(\S+)", re.MULTILINE)
_RECIPIENT_SPLIT = re.compile(r"[,\s]+")


class _TagTolerantLoader(yaml.SafeLoader):
    """A ``SafeLoader`` that reads unknown tags (``!Ref``) as plain data."""


def _plain_data(loader: yaml.SafeLoader, _suffix: str, node: yaml.Node) -> Any:
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return node.value


_TagTolerantLoader.add_multi_constructor("!", _plain_data)


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _recipients_from_metadata(meta: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for entry in meta.get("age") or []:
        if isinstance(entry, dict) and isinstance(entry.get("recipient"), str):
            found.append(entry["recipient"])
    for group in meta.get("key_groups") or []:
        if not isinstance(group, dict):
            continue
        for entry in group.get("age") or []:
            if isinstance(entry, dict) and isinstance(entry.get("recipient"), str):
                found.append(entry["recipient"])
    return _unique(found)


def age_recipients_of_text(text: str) -> list[str] | None:
    """Return the age recipients a SOPS file's text is encrypted for.

    Args:
        text: The file content.

    Returns:
        The recipients (an empty list for a SOPS file with no age recipient), or None when the
        text is not a SOPS file. A plain file that merely mentions ``sops:`` gives None.
    """
    if _DOTENV_MAC.search(text):
        return _unique(_DOTENV_RECIPIENT.findall(text))
    if _INI_HEADER.search(text) and _INI_MAC.search(text):
        return _unique(_INI_RECIPIENT.findall(text))
    documents: list[Any]
    try:
        documents = [json.loads(text)]
    except ValueError:
        try:
            # _TagTolerantLoader extends SafeLoader and builds plain data for unknown tags.
            documents = list(yaml.load_all(text, Loader=_TagTolerantLoader))
        except (yaml.YAMLError, ValueError, TypeError):
            return None
    metas = [
        meta
        for data in documents
        if isinstance(data, dict) and isinstance(meta := data.get("sops"), dict) and "mac" in meta
    ]
    if not metas:
        return None
    return _unique([key for meta in metas for key in _recipients_from_metadata(meta)])


def age_recipients(path: Path) -> list[str] | None:
    """Return the age recipients of the SOPS file at ``path``, or None if it is not one.

    Args:
        path: The file. An unreadable or non-text file gives None.

    Returns:
        See ``age_recipients_of_text``.
    """
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return age_recipients_of_text(text)


@dataclass(frozen=True)
class SopsScan:
    """What a directory search found.

    Attributes:
        files: ``(path, recipients)`` of every SOPS file, sorted by path.
        unreadable: Files that hold SOPS ciphertext, or may do, whose recipients could not be
            read: unreadable, over 8 MiB or not parseable.
    """

    files: list[tuple[Path, list[str]]]
    unreadable: list[Path]


def scan_sops_files(root: Path) -> SopsScan:
    """Search ``root`` for SOPS files, in any format.

    Plain files, ``.sops.yaml`` itself, symlinks and rotation backups are skipped.

    Args:
        root: The directory to search recursively.

    Returns:
        The SOPS files, and the files that could not be judged.
    """
    found: list[tuple[Path, list[str]]] = []
    unreadable: list[Path] = []
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            path = Path(current) / name
            if name == CONFIG_NAME or path.is_symlink() or not path.is_file():
                continue
            try:
                if not _has_ciphertext(path):
                    continue
                too_big = path.stat().st_size > MAX_FILE_BYTES
            except OSError:
                unreadable.append(path)
                continue
            recipients = None if too_big else age_recipients(path)
            if recipients is None:
                unreadable.append(path)
            else:
                found.append((path, recipients))
    return SopsScan(sorted(found, key=lambda item: item[0]), sorted(unreadable))


def _has_ciphertext(path: Path) -> bool:
    """Report whether the file holds the SOPS ciphertext marker, reading it in chunks."""
    tail = b""
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            if _MARKER in tail + chunk:
                return True
            tail = chunk[-len(_MARKER) :]
    return False


def find_sops_files(root: Path) -> list[tuple[Path, list[str]]]:
    """List the SOPS files under ``root``; see :func:`scan_sops_files`.

    Args:
        root: The directory to search recursively.

    Returns:
        ``(path, recipients)`` pairs sorted by path.
    """
    return scan_sops_files(root).files


@dataclass(frozen=True)
class Rule:
    """One ``creation_rules`` entry.

    Attributes:
        index: Position in ``creation_rules``.
        path_regex: The rule's ``path_regex``, or None when it matches every file.
        recipients: The age recipients the rule names, ``age`` and ``key_groups`` together.
    """

    index: int
    path_regex: str | None
    recipients: tuple[str, ...]


def _rule_recipients(rule: dict[str, Any]) -> list[str]:
    found: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, str):
            found.extend(part for part in _RECIPIENT_SPLIT.split(value) if part)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(rule.get("age"))
    for group in rule.get("key_groups") or []:
        if isinstance(group, dict):
            collect(group.get("age"))
    return _unique(found)


class SopsConfig:
    """A parsed ``.sops.yaml``."""

    def __init__(self, path: Path, text: str) -> None:
        """Parse ``text``.

        Args:
            path: Where the file lives; rule matching is relative to its directory.
            text: The file content.

        Raises:
            SecretError: If the content is not a mapping with a ``creation_rules`` list.
        """
        self.path = path
        self.text = text
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            raise SecretError(f"{path} is not valid YAML") from None
        raw_rules = data.get("creation_rules") if isinstance(data, dict) else None
        if not isinstance(raw_rules, list):
            raise SecretError(f"{path} has no creation_rules list")
        self.rules: list[Rule] = []
        for index, raw in enumerate(raw_rules):
            if not isinstance(raw, dict):
                raise SecretError(f"{path}: creation rule {index} is not a mapping")
            regex = raw.get("path_regex")
            self.rules.append(
                Rule(
                    index=index,
                    path_regex=regex if isinstance(regex, str) else None,
                    recipients=tuple(_rule_recipients(raw)),
                )
            )

    @classmethod
    def load(cls, path: Path) -> SopsConfig:
        """Read and parse the ``.sops.yaml`` at ``path``."""
        try:
            return cls(path, path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise SecretError(f"Cannot read {path}: {exc.__class__.__name__}") from None

    @classmethod
    def find_for(cls, file: Path) -> SopsConfig | None:
        """Find the nearest ``.sops.yaml`` above ``file``, as sops does.

        Args:
            file: A SOPS file.

        Returns:
            The parsed config, or None when no ``.sops.yaml`` exists above the file.
        """
        for parent in file.resolve().parents:
            candidate = parent / CONFIG_NAME
            if candidate.is_file():
                return cls.load(candidate)
        return None

    def rule_for(self, file: Path) -> Rule | None:
        """Return the first rule whose ``path_regex`` matches ``file``.

        The match is a regular-expression search on the path relative to the directory of the
        ``.sops.yaml``; a rule without ``path_regex`` matches every file.

        Args:
            file: A file below this config's directory.

        Returns:
            The rule, or None when none matches.

        Raises:
            SecretError: If a ``path_regex`` is not a valid regular expression.
        """
        rel = file.resolve().relative_to(self.path.resolve().parent).as_posix()
        for rule in self.rules:
            if rule.path_regex is None:
                return rule
            try:
                if re.search(rule.path_regex, rel):
                    return rule
            except re.error:
                raise SecretError(
                    f"{self.path}: creation rule {rule.index} has an invalid path_regex"
                ) from None
        return None


def find_sops_configs(root: Path) -> list[Path]:
    """List the ``.sops.yaml`` files under ``root``, sorted.

    Args:
        root: The directory to search recursively.
    """
    found: list[Path] = []
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if CONFIG_NAME in names:
            found.append(Path(current) / CONFIG_NAME)
    return sorted(found)


def _age_nodes(rule_node: yaml.Node) -> list[yaml.ScalarNode]:
    nodes: list[yaml.ScalarNode] = []

    def collect(node: yaml.Node | None) -> None:
        if isinstance(node, yaml.ScalarNode):
            nodes.append(node)
        elif isinstance(node, yaml.SequenceNode):
            for item in node.value:
                collect(item)

    if not isinstance(rule_node, yaml.MappingNode):
        return nodes
    for key, value in rule_node.value:
        if not isinstance(key, yaml.ScalarNode):
            continue
        if key.value == "age":
            collect(value)
        elif key.value == "key_groups" and isinstance(value, yaml.SequenceNode):
            for group in value.value:
                if not isinstance(group, yaml.MappingNode):
                    continue
                for gkey, gvalue in group.value:
                    if isinstance(gkey, yaml.ScalarNode) and gkey.value == "age":
                        collect(gvalue)
    return nodes


def _token(key: str) -> re.Pattern[str]:
    return re.compile(r"(?<![0-9A-Za-z])" + re.escape(key) + r"(?![0-9A-Za-z])")


def _unshare(value: Any) -> Any:
    """Copy parsed YAML so aliased nodes become independent objects."""
    if isinstance(value, dict):
        return {key: _unshare(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_unshare(item) for item in value]
    return copy.copy(value)


def _swap_in_data(data: Any, pattern: re.Pattern[str], new: str) -> Any:
    if isinstance(data, str):
        return pattern.sub(new, data)
    if isinstance(data, list):
        return [_swap_in_data(item, pattern, new) for item in data]
    return data


def _expected_rule(rule: dict[str, Any], pattern: re.Pattern[str], new: str) -> dict[str, Any]:
    updated = dict(rule)
    if "age" in updated:
        updated["age"] = _swap_in_data(updated["age"], pattern, new)
    groups = updated.get("key_groups")
    if isinstance(groups, list):
        updated["key_groups"] = [
            {**group, "age": _swap_in_data(group["age"], pattern, new)}
            if isinstance(group, dict) and "age" in group
            else group
            for group in groups
        ]
    return updated


def replace_recipient(text: str, rule_index: int, old: str, new: str) -> str:
    """Swap one age recipient for another in one creation rule of a ``.sops.yaml``.

    Only the characters of the recipient itself change. Comments, order, quoting, line endings
    and every other rule stay byte-identical. The result is re-parsed and compared with the
    original document in which only that rule's recipient was swapped; any other difference
    (anchors or aliases shared with another rule) refuses the edit.

    Args:
        text: The ``.sops.yaml`` content.
        rule_index: Index in ``creation_rules``.
        old: The recipient to replace.
        new: The replacement.

    Returns:
        The new content; ``text`` itself when the rule does not list ``old``.

    Raises:
        SecretError: If the file is not editable safely, or the rule lists both keys.
    """
    try:
        documents = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
        original = yaml.safe_load(text)
    except yaml.YAMLError:
        raise SecretError(".sops.yaml is not valid YAML") from None
    if len(documents) != 1 or not isinstance(documents[0], yaml.MappingNode):
        raise SecretError(".sops.yaml must be a single mapping document")
    rules_node: yaml.Node | None = None
    for key, value in documents[0].value:
        if isinstance(key, yaml.ScalarNode) and key.value == "creation_rules":
            rules_node = value
    if not isinstance(rules_node, yaml.SequenceNode) or rule_index >= len(rules_node.value):
        raise SecretError(f".sops.yaml has no creation rule {rule_index}")

    pattern = _token(old)
    nodes = _age_nodes(rules_node.value[rule_index])
    holders = [node for node in nodes if pattern.search(node.value)]
    if not holders:
        return text
    if any(_token(new).search(node.value) for node in nodes):
        raise SecretError(
            f".sops.yaml creation rule {rule_index} already lists the new key as well as the old "
            "one; remove one of them by hand first"
        )

    unique = {id(node): node for node in holders}.values()
    new_text = text
    for node in sorted(unique, key=lambda n: n.start_mark.index, reverse=True):
        start, end = node.start_mark.index, node.end_mark.index
        new_text = new_text[:start] + pattern.sub(new, new_text[start:end]) + new_text[end:]

    expected = _unshare(original)
    expected["creation_rules"][rule_index] = _expected_rule(
        expected["creation_rules"][rule_index], pattern, new
    )
    try:
        actual = yaml.safe_load(new_text)
    except yaml.YAMLError:
        raise SecretError("the .sops.yaml edit would produce invalid YAML") from None
    if actual != expected:
        raise SecretError(
            "the .sops.yaml edit would change more than the one rule (anchors or aliases?)"
        )
    return new_text
