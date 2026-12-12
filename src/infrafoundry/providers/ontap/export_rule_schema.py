"""Resource schema for the ONTAP provider: ``protocols.nfs.export_policy.rule`` (#1931).

YAML fields: ``svm`` and ``policy`` (the export policy, which must already exist),
``clients`` (an IP address, a CIDR, a host name, a ``.domain`` match or an ``@netgroup``; one
value or a list), ``ro_rule`` and ``rw_rule`` (access-rule lists such as ``sys``),
``superuser`` and ``protocols`` (optional lists) and ``absent``.

Identity is ``(svm, policy, clients)``, the clients normalized, deduplicated and sorted. The
rule index is not part of it: ONTAP renumbers indexes when a rule is deleted. A rule that is
live is updated in place; a changed client set is a create of the new rule plus a delete of
the old one. The order of rules within a policy is not managed. The export policy itself and
the other rule fields (``anonymous_user``, ``allow_suid``, ...) are not managed.
"""

from __future__ import annotations

import ipaddress
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel

from .schema import SchemaFinding, normalize_address

TYPE_NAME = "protocols.nfs.export_policy.rule"
SLUG = "protocols_nfs_export_policy_rule"

RULE_FIELDS = ("ro_rule", "rw_rule", "superuser", "protocols")
# ``name`` is accepted and ignored: the resource loader copies the resource name into
# ``config``; a rule's identity is ``(svm, policy, clients)``.
ALLOWED = frozenset({"svm", "policy", "clients", *RULE_FIELDS, "name", "absent"})
REQUIRED = ("svm", "policy", "clients", "ro_rule", "rw_rule")
REQUIRED_ABSENT = ("svm", "policy", "clients")

ExportRuleKey = tuple[str, str, str]


@dataclass(frozen=True)
class DesiredExportRule:
    """One declared export-policy rule, normalized."""

    resource_name: str
    svm: str
    policy: str
    clients: tuple[str, ...]
    fields: dict[str, list[str]] = field(default_factory=dict)
    """The declared rule fields, each a sorted lowercase list."""
    absent: bool = False

    @property
    def key(self) -> ExportRuleKey:
        """The identity: ``(svm, policy, clients joined by a comma)``."""
        return (self.svm, self.policy, ",".join(self.clients))


def normalize_client(value: Any, *, strict: bool = True) -> str:
    """Return a client match in canonical form.

    A bare IP address is canonical text, a CIDR or netmask form becomes ``addr/prefix``, an
    ``@netgroup`` keeps its case, and anything else (host name, ``.domain``) is lowercased
    without a trailing dot.

    Args:
        value: The client match.
        strict: Reject a network with host bits set (declared values); live values pass
            ``False`` and fall back to the raw text.

    Raises:
        ValueError: If the value is empty, or a strict CIDR has host bits set.
    """
    text = str(value).strip()
    if not text:
        raise ValueError("a client match is empty")
    if text.startswith("@"):
        return text
    if "/" in text:
        try:
            return str(ipaddress.ip_network(text, strict=strict))
        except ValueError:
            if strict:
                raise ValueError(f"'{value}' is not a network address") from None
            return text.lower()
    try:
        return normalize_address(text)
    except ValueError:
        return text.lower().removesuffix(".")


def _rule_list(value: Any) -> list[str]:
    """Return a rule field as a sorted, deduplicated lowercase list.

    Raises:
        ValueError: If the value is empty or holds a non-string item.
    """
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, (list, tuple)) or not items:
        raise ValueError("must be a string or a non-empty list of strings")
    if not all(isinstance(i, str) and i.strip() for i in items):
        raise ValueError("must hold only non-empty strings")
    return sorted({i.strip().lower() for i in items})


def _clients(value: Any, *, strict: bool = True) -> tuple[str, ...]:
    """Return the clients as a sorted, deduplicated tuple of normalized matches."""
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, (list, tuple)) or not items:
        raise ValueError("'clients' must be a string or a non-empty list of strings")
    if not all(isinstance(i, str) for i in items):
        raise ValueError("'clients' must hold only strings")
    return tuple(sorted({normalize_client(i, strict=strict) for i in items}))


def export_rule_label(key: ExportRuleKey) -> str:
    """Render an identity as ``svm/policy [clients]``."""
    return f"{key[0]}/{key[1]} [{key[2].replace(',', ', ')}]"


def desired_from_resources(resources: list[ResourceConfig]) -> list[DesiredExportRule]:
    """Turn the provider's resources into declared export-policy rules.

    Args:
        resources: Resources of any type; other types are skipped.

    Raises:
        ValueError: On an unreadable value (run ``check_resources`` first).
        KeyError: If a required field is missing.
    """
    desired: list[DesiredExportRule] = []
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        desired.append(
            DesiredExportRule(
                resource.name,
                str(config["svm"]),
                str(config["policy"]),
                _clients(config["clients"]),
                {n: _rule_list(config[n]) for n in RULE_FIELDS if config.get(n) is not None},
                bool(config.get("absent", False)),
            )
        )
    return desired


def check_resources(resources: list[ResourceConfig]) -> list[SchemaFinding]:
    """Check each export-policy rule resource against the schema.

    Args:
        resources: Resources of any type; only the rule type is checked.

    Returns:
        Findings; all at ERROR level.
    """
    findings: list[SchemaFinding] = []

    def error(resource: ResourceConfig, message: str) -> None:
        findings.append(
            SchemaFinding(
                resource.name,
                ValidationLevel.ERROR,
                f"{resource.type} '{resource.name}': {message}",
            )
        )

    keys: Counter[ExportRuleKey] = Counter()
    for resource in resources:
        if resource.type != TYPE_NAME:
            continue
        config = dict(resource.config or {})
        absent = bool(config.pop("absent", False))
        unknown = sorted(set(config) - ALLOWED)
        if unknown:
            error(resource, "unknown field(s): " + ", ".join(unknown))
        required = REQUIRED_ABSENT if absent else REQUIRED
        missing = [n for n in required if config.get(n) in (None, "", [])]
        if missing:
            error(resource, "missing required field(s): " + ", ".join(missing))
        bad = bool(unknown or missing)
        for name in ("svm", "policy"):
            if name in config and not isinstance(config[name], str):
                error(resource, f"field '{name}' must be a string")
                bad = True
        if bad:
            continue
        try:
            clients = _clients(config["clients"])
            for name in RULE_FIELDS:
                if config.get(name) is None:
                    continue
                try:
                    _rule_list(config[name])
                except ValueError as exc:
                    raise ValueError(f"field '{name}' {exc}") from None
        except ValueError as exc:
            error(resource, str(exc))
            continue
        key = (config["svm"], config["policy"], ",".join(clients))
        keys[key] += 1
        if keys[key] == 2:
            error(resource, f"duplicate export rule {export_rule_label(key)}")
    return findings


def rule_body(desired: DesiredExportRule) -> dict[str, Any]:
    """Build the nested REST body for a create: ``clients`` plus the declared rule fields."""
    return {"clients": [{"match": c} for c in desired.clients], **desired.fields}


def live_rules(policies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flatten live export-policy records into one comparison view per rule.

    Args:
        policies: ``protocols/nfs/export-policies`` records with their ``rules``.

    Returns:
        Views with ``svm``, ``policy``, ``policy_id``, ``index``, ``clients`` (a normalized,
        sorted tuple) and the four rule fields (sorted lowercase lists).
    """
    views: list[dict[str, Any]] = []
    for policy in policies:
        svm = (policy.get("svm") or {}).get("name")
        name = policy.get("name")
        if not svm or not name:
            continue
        for rule in policy.get("rules") or []:
            matches = [
                normalize_client(c["match"], strict=False)
                for c in rule.get("clients") or []
                if c.get("match")
            ]
            view: dict[str, Any] = {
                "svm": str(svm),
                "policy": str(name),
                "policy_id": policy.get("id"),
                "index": rule.get("index"),
                "clients": tuple(sorted(set(matches))),
            }
            for rule_field in RULE_FIELDS:
                view[rule_field] = sorted({str(v).lower() for v in rule.get(rule_field) or []})
            views.append(view)
    return views
