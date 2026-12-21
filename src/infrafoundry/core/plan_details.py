"""Plan details: which resources a plan changes and which fields change (#2080).

A runner that can say what a plan changes builds :class:`ResourceChange` entries and prints
them with :func:`render_changes`. Everything printed is device text, so this module owns the
rules that keep it safe to print:

* Output is built as :class:`rich.text.Text`, never as a markup string, so ``[bold]`` in a
  resource name or a value prints as written.
* :func:`clean_text` turns newlines and tabs into spaces, drops every Unicode control, format
  (bidirectional overrides), surrogate, private-use and unassigned character, and truncates.
* :func:`looks_secret_text` flags text that looks like secret material. A caller that would
  print such text prints a neutral label instead.

The runner-specific part (which fields may be shown) stays with the provider, see
``infrafoundry.providers.opnsense.plan_details``.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from rich.text import Text

logger = logging.getLogger(__name__)

Action = Literal["add", "update", "delete"]

# Text a plan prints for a type that has to wait until earlier changes are applied.
DEFERRED_NOTE = "deferred until the firmware update"

MAX_TEXT = 200
MAX_PER_ACTION = 20
MAX_FIELDS = 20
UNNAMED = "(unnamed)"
HIDDEN_NAME = "(name hidden)"

_MARKERS: dict[str, str] = {"add": "+", "update": "~", "delete": "-"}
_ACTIONS: tuple[Action, ...] = ("add", "update", "delete")

# A field whose name matches never shows a value, even when someone adds it to a provider's
# SAFE_FIELDS; ``core.stored_config`` also uses it to find fields that hold secrets.
SECRET_NAME = re.compile(
    r"password|passwd|secret|token|psk|hmac|private_?key|credential|seed|api_?keys?"
    r"|auth_?key|authorizedkeys|(^|_)(key|prv|crt|csr)$",
    re.IGNORECASE,
)

_BASE64_RUN = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")


@dataclass(frozen=True)
class FieldChange:
    """One changed field of an updated resource.

    Attributes:
        name: Field name as the operator writes it in YAML.
        old: Old value, already safe to print; ``""`` prints as ``(empty)``.
        new: New value, already safe to print; ``""`` prints as ``(empty)``.
        hidden: True when the value must not be shown; only ``(changed)`` prints.
        text: A ready-made description of the change (for a list: ``+a, -b``); replaces the
            ``old -> new`` form when set.
    """

    name: str
    old: str = ""
    new: str = ""
    hidden: bool = False
    text: str | None = None


@dataclass(frozen=True)
class ResourceChange:
    """One resource a plan adds, updates or deletes.

    Attributes:
        action: ``add``, ``update`` or ``delete``.
        name: Resource name, already safe to print.
        fields: The changed fields of an update; empty for an add, a delete, or an update the
            component cannot break down.
    """

    action: Action
    name: str
    fields: tuple[FieldChange, ...] = ()


def clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    """Make device text safe to print on one line.

    Newlines and tabs become spaces; every character of a Unicode ``C*`` category (controls
    such as ESC, bidirectional overrides, surrogates, private use, unassigned) is dropped; a
    longer result is cut and marked with an ellipsis.

    Args:
        value: Any value; ``str()`` of it is cleaned.
        limit: Maximum length of the result, including the ellipsis.

    Returns:
        The cleaned text.
    """
    text = str(value).replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("C"))
    if len(text) > limit:
        return text[: max(limit - 1, 0)] + "…"
    return text


def clean_multiline(value: Any) -> str:
    """Make a multi-line message safe to print: drop control characters but keep newlines.

    Args:
        value: Any value; ``str()`` of it is cleaned.

    Returns:
        The text without ``C*`` characters other than ``\\n``.
    """
    text = str(value).replace("\r", "").replace("\t", " ")
    return "".join(ch for ch in text if ch == "\n" or not unicodedata.category(ch).startswith("C"))


_CREDENTIAL_ASSIGNMENT = re.compile(
    r"\b(?:password|passwd|username|authorization|bearer|token|secret)\b\s*(?:[:=]|[\"'])"
    r"|\bbearer\s+\S{8,}",
    re.IGNORECASE,
)
_CREDENTIAL_WORDS = re.compile(r"\b(?:password|passwd|username)\b")


def looks_secret_text(value: str) -> bool:
    """Whether text looks like secret material and must not be printed.

    Flags a multi-line value, PEM armor, a Tailscale key, a URL carrying credentials, a query,
    a fragment or a path (webhook tokens live there), and a 32+ character run of base64-like
    characters that is either mixed-case with a digit or has no ``-``/``_`` word separators.
    Text that assigns a credential keyword (password, passwd, username, authorization,
    bearer, token, secret followed by ``:``, ``=`` or a quote) or that holds both a user name
    and a password keyword is flagged too. Hyphenated lower-case names, UUIDs and plain
    words such as "password server" are not flagged.

    Args:
        value: The raw text.

    Returns:
        True when the text must not be printed.
    """
    if "\n" in value or "\r" in value:
        return True
    lowered = value.lower()
    if "-----begin" in lowered or "tskey-" in lowered:
        return True
    if _CREDENTIAL_ASSIGNMENT.search(value) or len(set(_CREDENTIAL_WORDS.findall(lowered))) >= 2:
        return True
    if _SCHEME.search(value):
        try:
            parts = urlsplit(value.strip())
            has_secret_part = bool(
                parts.username or parts.password or parts.query or parts.fragment
            ) or parts.path not in ("", "/")
        except ValueError:
            return True
        if has_secret_part:
            return True
    for match in _BASE64_RUN.finditer(value):
        run = match.group(0)
        mixed = (
            any(c.isupper() for c in run)
            and any(c.islower() for c in run)
            and any(c.isdigit() for c in run)
        )
        if mixed or not ("-" in run or "_" in run):
            return True
    return False


def safe_name(value: Any, fallback: str) -> str:
    """Make a resource name printable, or return ``fallback`` when it looks secret.

    Args:
        value: The raw name or identity.
        fallback: Neutral label to print instead of a name that looks secret or is not text.

    Returns:
        The cleaned name, or ``fallback``.
    """
    if not isinstance(value, str) or not value.strip():
        return fallback
    cleaned = clean_text(value)
    if not cleaned or looks_secret_text(cleaned):
        return fallback
    return cleaned


def _name_of(item: Any) -> Any:
    """The name of a plan entry: a config, a live record, or an ``(live, desired)`` pair."""
    if isinstance(item, tuple) and item:
        for part in reversed(item):
            name = getattr(part, "name", None) or getattr(part, "managed_name", None)
            if isinstance(name, str) and name:
                return name
        return None
    for attr in ("name", "managed_name"):
        name = getattr(item, attr, None)
        if isinstance(name, str) and name:
            return name
    if isinstance(item, dict):
        name = item.get("name")
        if isinstance(name, str) and name:
            return name
    return None


def fallback_changes(diff: Any, type_name: str) -> list[ResourceChange]:
    """List the resources of a diff by name only, for a component that cannot say more.

    Never prints ``repr`` of an entry: an entry whose name is missing, not text, or looks
    secret prints as ``(unnamed)``.

    Args:
        diff: A ``Diff``-like object with ``adds``/``updates``/``deletes`` lists.
        type_name: Resource type, for the neutral label of a hidden name.

    Returns:
        One :class:`ResourceChange` per entry, without fields.
    """
    changes: list[ResourceChange] = []
    for action, attr in (("add", "adds"), ("update", "updates"), ("delete", "deletes")):
        items = getattr(diff, attr, None)
        if not isinstance(items, list | tuple):
            continue
        for index, item in enumerate(items, start=1):
            name = safe_name(_name_of(item), UNNAMED)
            if name == UNNAMED and _name_of(item) is not None:
                name = f"{type_name} #{index}"
            changes.append(ResourceChange(action=action, name=name))  # type: ignore[arg-type]
    return changes


def describe(diff: Any, type_name: str) -> list[ResourceChange]:
    """Ask a diff for its changes, falling back to names only.

    The diff's ``describe_changes(type_name)`` is duck-typed. A diff without it, one whose
    method raises, or one that returns anything but a list of :class:`ResourceChange` falls
    back to :func:`fallback_changes`. A failure logs only the exception class: the exception
    text can carry device values.

    Args:
        diff: The component's diff.
        type_name: Resource type name.

    Returns:
        The changes to print.
    """
    method = getattr(diff, "describe_changes", None)
    if callable(method):
        try:
            result = method(type_name)
        except Exception as exc:
            logger.debug("describe_changes failed for %s: %s", type_name, type(exc).__name__)
        else:
            if isinstance(result, list) and all(isinstance(c, ResourceChange) for c in result):
                return result
    return fallback_changes(diff, type_name)


def _field_line(change: FieldChange) -> str:
    """One printable line for a field change."""
    name = clean_text(change.name)
    if change.hidden:
        return f"{name}: (changed)"
    if change.text is not None:
        return f"{name}: {clean_text(change.text, MAX_TEXT * 2)}"
    old = clean_text(change.old) or "(empty)"
    new = clean_text(change.new) or "(empty)"
    return f"{name}: {old} -> {new}"


def render_changes(
    changes: Iterable[ResourceChange],
    *,
    verbose: bool = False,
    max_per_action: int = MAX_PER_ACTION,
) -> list[Text]:
    """Render changes as printable lines.

    Without ``verbose``, at most ``max_per_action`` resources per action print with their
    fields (and at most 20 fields each); the rest are named on one line. ``verbose`` lifts the
    caps. Lines are :class:`rich.text.Text`, so nothing in a name or value is read as markup.

    Args:
        changes: Changes from :func:`describe`.
        verbose: Lift the caps.
        max_per_action: Resources per action printed in full without ``verbose``.

    Returns:
        The lines, with their indentation.
    """
    lines: list[Text] = []
    by_action: dict[str, list[ResourceChange]] = {a: [] for a in _ACTIONS}
    for change in changes:
        by_action.setdefault(change.action, []).append(change)
    for action in _ACTIONS:
        entries = by_action.get(action, [])
        shown = entries if verbose else entries[:max_per_action]
        marker = _MARKERS[action]
        for entry in shown:
            name = safe_name(entry.name, HIDDEN_NAME)
            lines.append(Text(f"    {marker} {name}"))
            fields = entry.fields if verbose else entry.fields[:MAX_FIELDS]
            lines.extend(Text(f"        {_field_line(f)}") for f in fields)
            if len(fields) < len(entry.fields):
                more = len(entry.fields) - len(fields)
                lines.append(Text(f"        ... and {more} more field(s); --verbose lists all"))
        rest = entries[len(shown) :]
        if rest:
            names = ", ".join(safe_name(e.name, HIDDEN_NAME) for e in rest)
            lines.append(Text(f"    {marker} and {len(rest)} more: {names}"))
    return lines


def has_deferred(results: Any) -> bool:
    """Whether any plan result in ``results`` says a type waits for earlier changes.

    Args:
        results: The per-provider plan results of an orchestrator plan.

    Returns:
        True when a result's ``changes_summary`` carries the deferral note.
    """
    if not isinstance(results, dict):
        return False
    for provider_result in results.values():
        if not isinstance(provider_result, dict):
            continue
        for value in provider_result.values():
            summary = value.get("changes_summary") if isinstance(value, dict) else None
            if isinstance(summary, str) and DEFERRED_NOTE in summary:
                return True
    return False
