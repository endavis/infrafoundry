"""Pure diff of declared NFS export-policy rules against the live rules (#1931).

A live rule that is declared is updated in place (only the declared fields that differ). A
declared rule that is not live is created, which needs its export policy to exist: a missing
policy is a refusal. An undeclared live rule is deleted only when InfraFoundry applied it
before (ADR-0018) and the run is not add-only; otherwise it is reported as kept, but only
inside the (svm, policy) pairs the YAML mentions.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from ..export_rule_schema import (
    RULE_FIELDS,
    DesiredExportRule,
    ExportRuleKey,
    export_rule_label,
    live_rules,
    rule_body,
)
from .interface import CREATE, DELETE, UPDATE


@dataclass(frozen=True)
class ExportRuleChange:
    """One planned create, update or delete of one export-policy rule."""

    kind: str
    key: ExportRuleKey
    resource_name: str
    policy_id: int | None = None
    index: int | None = None
    fields: dict[str, Any] = field(default_factory=dict)
    """The POST body (create) or the changed fields (update); empty for a delete."""
    before: dict[str, Any] = field(default_factory=dict)
    """The live view (empty for a create)."""


@dataclass
class ExportRuleDiff:
    """The export-rule changes, plus what was left alone."""

    changes: list[ExportRuleChange] = field(default_factory=list)
    unmanaged: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """True when there is nothing to change."""
        return not self.changes

    def count(self, kind: str) -> int:
        """Number of changes of a kind."""
        return sum(1 for c in self.changes if c.kind == kind)


def _key_of(view: dict[str, Any]) -> ExportRuleKey:
    return (view["svm"], view["policy"], ",".join(view["clients"]))


def compute_export_rule_diff(
    desired: list[DesiredExportRule],
    live_policies: list[dict[str, Any]],
    *,
    add_only: bool,
    managed_keys: Collection[ExportRuleKey] | None,
    report_scopes: Collection[tuple[str, str]],
) -> ExportRuleDiff:
    """Diff the declared export-policy rules against the live ones.

    Args:
        desired: Declared rules.
        live_policies: Live ``protocols/nfs/export-policies`` records with their rules.
        add_only: Suppress every delete.
        managed_keys: Keys InfraFoundry applied before (ADR-0018), or ``None`` when the
            caller gave no managed set. Only these are deleted when undeclared.
        report_scopes: ``(svm, policy)`` pairs inside which undeclared rules are reported.

    Returns:
        The changes and the undeclared rules kept.
    """
    diff = ExportRuleDiff()
    rows: dict[ExportRuleKey, dict[str, Any]] = {}
    for view in sorted(live_rules(live_policies), key=lambda v: v["index"] or 0):
        rows.setdefault(_key_of(view), view)
    policy_ids = {
        ((p.get("svm") or {}).get("name"), p.get("name")): p.get("id") for p in live_policies
    }

    declared: set[ExportRuleKey] = set()
    for obj in desired:
        declared.add(obj.key)
        current = rows.get(obj.key)
        label = export_rule_label(obj.key)
        if obj.absent:
            if current is None:
                continue
            if add_only:
                diff.unmanaged.append(f"{label} (absent: true, skipped: add-only)")
            else:
                diff.changes.append(_delete(obj.key, obj.resource_name, current))
        elif current is None:
            policy_id = policy_ids.get((obj.svm, obj.policy))
            if policy_id is None:
                diff.refusals.append(
                    f"{obj.resource_name}: export policy '{obj.policy}' on svm '{obj.svm}' "
                    "is not on the cluster; create it first"
                )
                continue
            diff.changes.append(
                ExportRuleChange(
                    CREATE, obj.key, obj.resource_name, policy_id, None, rule_body(obj)
                )
            )
        else:
            changed = {n: v for n, v in obj.fields.items() if current[n] != v}
            if changed:
                diff.changes.append(
                    ExportRuleChange(
                        UPDATE,
                        obj.key,
                        obj.resource_name,
                        current["policy_id"],
                        current["index"],
                        changed,
                        {n: current[n] for n in RULE_FIELDS},
                    )
                )

    for key, view in rows.items():
        if key in declared:
            continue
        label = export_rule_label(key)
        if managed_keys is not None and not add_only and key in managed_keys:
            diff.changes.append(_delete(key, label, view))
        elif (view["svm"], view["policy"]) in report_scopes:
            diff.unmanaged.append(label)
    return diff


def _delete(key: ExportRuleKey, name: str, view: dict[str, Any]) -> ExportRuleChange:
    return ExportRuleChange(DELETE, key, name, view["policy_id"], view["index"], {}, view)
