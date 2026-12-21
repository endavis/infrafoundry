"""The resource configuration that goes into a state database row.

A row keeps what later runs read: the key of a managed object, the fields ``infra deployed``
shows, and the names that tie it to its live object. Values that came from a package's
``secrets.yaml`` are not part of that, so :func:`stored_config` replaces every leaf that holds
one with :data:`PACKAGE_SECRET_MARKER`. Generation and the runners still get the real values,
because the helper builds a new config and never touches the live ``ResourceConfig``.

The rule, in short:

* The values are the scalar leaves of the resource's ``package_secrets`` (reserved keys
  excluded) and of the same keys in ``package_variables``, so a secret that references another
  variable matches in its resolved form.
* A leaf that equals a value or contains one is replaced as a whole.
* Fields in :data:`KEPT_FIELDS` are stored as they are: later runs read or strictly parse them.
  Only a secret-named field nested in one is replaced.
* Inside a secret-named field every value counts. Elsewhere only values of at least
  :data:`MIN_VALUE_LENGTH` characters count, and addresses and bare URLs never do.

The helpers here are pure: no I/O, and no logging of values.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, quote_plus

from infrafoundry.core.config.package_loader import RESERVED_SECRETS
from infrafoundry.core.plan_details import SECRET_NAME
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.secrets.resolver import is_secret_uri

PACKAGE_SECRET_MARKER = "<package-secret>"  # nosec B105  # placeholder text, not a secret
"""Stored in place of a leaf that holds a package secret value."""

MIN_VALUE_LENGTH = 8
"""Shortest value that is matched outside a secret-named field."""

KEPT_FIELDS = frozenset(
    {
        # Identity: later runs derive the key of a managed object from these.
        "name",
        "description",
        "display_name",
        "common_name",
        "service_name",
        "test_name",
        "recipient",
        "identifier",
        "id",
        "group",
        "subnet",
        "subnet_ref",
        "hw_address",
        "duid",
        "mac",
        "ip_address",
        "device",
        "tag",
        "interface",
        "address",
        "vhid",
        "mode",
        "type",
        "kind",
        "domain",
        "server",
        "port",
        "rr",
        "host",
        "hostname",
        "network",
        "gateway",
        "bridge",
        "vlan-ids",
        "dst-address",
        "routing-table",
        "svm",
        "policy",
        "clients",
        "destination",
        "hosts",
        # Shown by ``infra deployed``.
        "ip",
        "target_node",
        "node",
        # Strictly parsed when a row is read back.
        "role",
        "protocol",
        "proto",
        "scope",
        "ca",
        "key_length",
        "method",
        "http_service",
        "action",
        "events",
        "dev_type",
        "leasetime",
    }
)
"""Top-level fields stored as they are, except for secret-named fields nested in them."""

_EXTRA_SECRET_NAME = re.compile(
    r"^(string_?data|username|passphrase)$|_pass$",
    re.IGNORECASE,
)
_MAC = re.compile(r"^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.IGNORECASE)
_BARE_URL = re.compile(r"^[a-z][a-z0-9+.-]*://[^/?#\s@]+$", re.IGNORECASE)
_WHITESPACE = re.compile(r"\s+")
_BASE64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


@dataclass(frozen=True)
class _Value:
    """One secret value in the forms it can take inside a leaf."""

    forms: tuple[str, ...]
    anywhere: bool


def _squash(text: str) -> str:
    return _WHITESPACE.sub("", text)


def _is_address_like(text: str) -> bool:
    for parse in (ipaddress.ip_address, lambda t: ipaddress.ip_network(t, strict=False)):
        try:
            parse(text)
        except ValueError:
            continue
        return True
    return bool(_MAC.match(text) or _BARE_URL.match(text))


def _scalar_leaves(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [leaf for item in node.values() for leaf in _scalar_leaves(item)]
    if isinstance(node, list | tuple):
        return [leaf for item in node for leaf in _scalar_leaves(item)]
    if node is None or isinstance(node, bool):
        return []
    return [str(node)]


def _make_value(raw: str) -> _Value | None:
    squashed = _squash(raw)
    if not squashed or is_secret_uri(raw.strip()):
        return None
    encoded = (
        raw,
        json.dumps(raw)[1:-1],
        json.dumps(raw, ensure_ascii=False)[1:-1],
        quote(raw, safe=""),
        quote_plus(raw),
    )
    forms = tuple(dict.fromkeys(_squash(form) for form in encoded))
    anywhere = len(squashed) >= MIN_VALUE_LENGTH and not _is_address_like(raw.strip())
    return _Value(forms=forms, anywhere=anywhere)


def _collect_values(resource: ResourceConfig) -> list[_Value]:
    secrets = resource.package_secrets
    if not isinstance(secrets, dict):
        return []
    variables = resource.package_variables
    raws: list[str] = []
    for key, value in secrets.items():
        if key in RESERVED_SECRETS:
            continue
        raws.extend(_scalar_leaves(value))
        if isinstance(variables, dict) and key in variables:
            raws.extend(_scalar_leaves(variables[key]))
    values = [_make_value(raw) for raw in dict.fromkeys(raws)]
    return [value for value in values if value is not None]


def _decoded_texts(leaf: str, squashed: str) -> list[str]:
    texts: list[str] = []
    for token in (*_BASE64_TOKEN.findall(leaf), *_BASE64_TOKEN.findall(squashed)):
        padded = token.rstrip("=").translate(str.maketrans("-_", "+/"))
        padded += "=" * (-len(padded) % 4)
        try:
            raw = base64.b64decode(padded)
        except (binascii.Error, ValueError):
            continue
        texts.append(_squash(raw.decode("utf-8", errors="ignore")))
    return texts


def _holds_value(text: str, values: list[_Value], *, in_secret_field: bool) -> bool:
    candidates = [v for v in values if in_secret_field or v.anywhere]
    if not candidates:
        return False
    squashed = _squash(text)
    haystacks = [squashed, *_decoded_texts(text, squashed)]
    return any(form in hay for v in candidates for form in v.forms for hay in haystacks if form)


def _is_secret_name(name: object) -> bool:
    text = str(name)
    return bool(SECRET_NAME.search(text) or _EXTRA_SECRET_NAME.search(text))


def _walk(node: Any, values: list[_Value], *, in_secret_field: bool) -> Any:
    if isinstance(node, dict):
        return {
            key: _walk(item, values, in_secret_field=in_secret_field or _is_secret_name(key))
            for key, item in node.items()
        }
    if isinstance(node, list):
        return [_walk(item, values, in_secret_field=in_secret_field) for item in node]
    if isinstance(node, bool):
        return node
    if isinstance(node, str):
        return (
            PACKAGE_SECRET_MARKER
            if _holds_value(node, values, in_secret_field=in_secret_field)
            else node
        )
    if in_secret_field and isinstance(node, int | float):
        # Only a secret-named field can hold a number that is a secret.
        return (
            PACKAGE_SECRET_MARKER if _holds_value(str(node), values, in_secret_field=True) else node
        )
    return node


def _walk_kept(node: Any, values: list[_Value]) -> Any:
    """Copy a kept field, replacing only what its secret-named descendants hold."""
    if isinstance(node, dict):
        return {
            key: _walk(item, values, in_secret_field=True)
            if _is_secret_name(key)
            else _walk_kept(item, values)
            for key, item in node.items()
        }
    if isinstance(node, list):
        return [_walk_kept(item, values) for item in node]
    return node


def stored_config(resource: ResourceConfig) -> dict[str, Any]:
    """Return the configuration to store in a state row for ``resource``.

    Args:
        resource: The resource being tracked. It is never modified.

    Returns:
        ``resource.config`` itself when the resource has no package secret values, otherwise a
        new dict where each leaf that holds one is replaced by :data:`PACKAGE_SECRET_MARKER`.
    """
    values = _collect_values(resource)
    if not values:
        return resource.config
    return {
        key: _walk_kept(item, values)
        if key in KEPT_FIELDS
        else _walk(item, values, in_secret_field=_is_secret_name(key))
        for key, item in resource.config.items()
    }
