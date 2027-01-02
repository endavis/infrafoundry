"""Resource schema for the OpenMediaVault provider: ``nfs_share`` (#2190).

One ``nfs_share`` is one NFS access entry of a shared folder: ``shared_folder`` and
``client`` (its identity), ``options`` (``ro`` or ``rw``), ``extra_options``
(comma-separated ``exports(5)`` options) and optional ``comment`` (unmanaged when
omitted). A client is an IPv4 or IPv6 network or address in canonical text.
"""

from __future__ import annotations

import ipaddress
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel

TYPE_NAME = "nfs_share"
SLUG = "omv_nfs_share"

# ``name`` is accepted and ignored: the resource loader copies the resource name into ``config``.
ALLOWED = frozenset({"shared_folder", "client", "options", "extra_options", "comment", "name"})
# OpenMediaVault refuses an entry without extra options.
REQUIRED = ("shared_folder", "client", "options", "extra_options")
OPTIONS = ("ro", "rw")

# The server's own ``extraoptions`` pattern.
_EXTRA_RE = re.compile(
    r"^(([a-zA-Z_]+)(=([\w@:/]+))?,)*([a-zA-Z_]+)(=([\w@:/]+))?$",
    re.ASCII,
)
_CONTRADICTIONS = (
    ("secure", "insecure"),
    ("sync", "async"),
    ("wdelay", "no_wdelay"),
    ("hide", "nohide"),
    ("subtree_check", "no_subtree_check"),
    ("root_squash", "no_root_squash"),
    ("all_squash", "no_all_squash"),
    ("acl", "no_acl"),
    ("secure_locks", "insecure_locks"),
)
_SERVER_OPTIONS = ("ro", "rw", "fsid")

ShareKey = tuple[str, str]


@dataclass(frozen=True)
class SchemaFinding:
    """One schema problem of one resource."""

    resource: str
    level: ValidationLevel
    message: str


@dataclass(frozen=True)
class DesiredShare:
    """One declared NFS access entry."""

    resource_name: str
    shared_folder: str
    client: str
    options: str
    extra_options: tuple[str, ...] = ()
    """The declared extra options, in config order."""
    comment: str | None = None

    @property
    def key(self) -> ShareKey:
        """The identity: ``(shared folder name, client)``."""
        return (self.shared_folder, self.client)


def share_label(key: ShareKey) -> str:
    """Render an identity as ``folder [client]``."""
    return f"{key[0]} [{key[1]}]"


def _compact(address: ipaddress.IPv4Network | ipaddress.IPv6Network) -> str:
    """Render a network, as the bare address when it holds only one."""
    if address.prefixlen == address.max_prefixlen:
        return str(address.network_address)
    return str(address)


def _parse_client(text: str) -> str:
    """Return the canonical form of an address or network.

    Raises:
        ValueError: If the text is neither, or has a scope id.
    """
    if "%" in text:
        raise ValueError("a scope id is not supported")
    if "/" in text:
        return _compact(ipaddress.ip_network(text, strict=False))
    return str(ipaddress.ip_address(text))


def canonical_client(value: Any) -> str:
    """Return a declared client, which must already be canonical.

    Args:
        value: The declared client.

    Raises:
        ValueError: If the value is not an address or network in canonical text; the message
            names the canonical form where there is one.
    """
    problem = f"client '{value}' must be an IPv4 or IPv6 network or address"
    if not isinstance(value, str):
        raise ValueError(problem)
    try:
        canonical = _parse_client(value.strip())
    except ValueError:
        raise ValueError(problem) from None
    if canonical != value:
        raise ValueError(f"client '{value}' is not canonical; use '{canonical}'")
    return canonical


def live_client(value: Any) -> str:
    """Return a live client in canonical form, or its raw text when it is something else.

    Args:
        value: The client of a live entry (may be ``*``, a host name or a netgroup).
    """
    text = str(value)
    try:
        return _parse_client(text.strip())
    except ValueError:
        return text


def parse_extra(text: str) -> tuple[str, ...]:
    """Split comma-separated extra options, dropping empty items.

    Args:
        text: The ``extraoptions`` string.
    """
    return tuple(item.strip() for item in text.split(",") if item.strip())


def check_extra(text: str) -> None:
    """Check declared extra options.

    Args:
        text: The declared string.

    Raises:
        ValueError: If the server would refuse it, or it repeats, contradicts or names an
            option the server writes itself.
    """
    if not _EXTRA_RE.fullmatch(text):
        raise ValueError("'extra_options' must be comma-separated options without blanks")
    names = [item.split("=", 1)[0] for item in parse_extra(text)]
    repeated = sorted(n for n, count in Counter(names).items() if count > 1)
    if repeated:
        raise ValueError("'extra_options' repeats: " + ", ".join(repeated))
    own = [n for n in _SERVER_OPTIONS if n in names]
    if own:
        raise ValueError(
            "'extra_options' must not name " + ", ".join(own) + " (the server writes them)"
        )
    for first, second in _CONTRADICTIONS:
        if first in names and second in names:
            raise ValueError(f"'extra_options' holds both {first} and {second}")


def desired_from_resources(resources: list[ResourceConfig]) -> list[DesiredShare]:
    """Turn the provider's resources into declared entries.

    Only the identity fields are checked, so a stored row whose other fields hold a
    package-secret marker still parses; run ``check_resources`` for the full check.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: On an unreadable identity.
        KeyError: If a required field is missing.
    """
    desired: list[DesiredShare] = []
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        folder = config["shared_folder"]
        if not isinstance(folder, str) or not folder:
            raise ValueError("'shared_folder' must be a non-empty string")
        comment = config.get("comment")
        desired.append(
            DesiredShare(
                resource.name,
                folder,
                canonical_client(config["client"]),
                str(config["options"]),
                parse_extra(str(config.get("extra_options") or "")),
                None if comment is None else str(comment),
            )
        )
    return desired


def _check_config(config: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    unknown = sorted(set(config) - ALLOWED)
    if unknown:
        problems.append("unknown field(s): " + ", ".join(unknown))
    missing = [n for n in REQUIRED if config.get(n) in (None, "")]
    if missing:
        problems.append("missing required field(s): " + ", ".join(missing))
    folder = config.get("shared_folder")
    if folder not in (None, "") and not isinstance(folder, str):
        problems.append("field 'shared_folder' must be a string")
    if config.get("options") not in (None, "", *OPTIONS):
        problems.append("field 'options' must be 'ro' or 'rw'")
    for name in ("extra_options", "comment"):
        if config.get(name) is not None and not isinstance(config[name], str):
            problems.append(f"field '{name}' must be a string")
    if config.get("client") not in (None, ""):
        try:
            canonical_client(config["client"])
        except ValueError as exc:
            problems.append(str(exc))
    if config.get("extra_options") and isinstance(config["extra_options"], str):
        try:
            check_extra(config["extra_options"])
        except ValueError as exc:
            problems.append(str(exc))
    return problems


def check_resources(resources: list[ResourceConfig]) -> list[SchemaFinding]:
    """Check each ``nfs_share`` resource against the schema.

    Args:
        resources: Resources of any type; only ``nfs_share`` is checked.

    Returns:
        Findings; all at ERROR level.
    """
    findings: list[SchemaFinding] = []
    keys: Counter[ShareKey] = Counter()
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        problems = _check_config(config)
        if not problems:
            key = (config["shared_folder"], config["client"])
            keys[key] += 1
            if keys[key] == 2:
                problems.append(f"duplicate nfs_share {share_label(key)}")
        findings.extend(
            SchemaFinding(
                resource.name,
                ValidationLevel.ERROR,
                f"{resource.type} '{resource.name}': {problem}",
            )
            for problem in problems
        )
    return findings
