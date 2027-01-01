"""Read-only checks of a Helm chart workload's live objects (#2161, ADR-0045).

A ``restore:`` block with ``helm_release`` may name a workload, claim and Secret that only
the chart creates, so they cannot be checked offline. :func:`reference_problems` reads the
live objects instead and changes nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from .client import KubeApiError, KubeOps
from .spec import RestoreSpec


def _read[T](action: Callable[[], T]) -> T | None:
    """Return what ``action`` reads, or ``None`` on HTTP 404; other API errors are raised."""
    try:
        return action()
    except KubeApiError as exc:
        if exc.status != 404:
            raise
        return None


def _template_names(workload: dict[str, Any]) -> list[str]:
    templates = (workload.get("spec") or {}).get("volumeClaimTemplates") or []
    names = [str((t.get("metadata") or {}).get("name") or "") for t in templates]
    return [n for n in names if n]


def _claim_ordinals(spec: RestoreSpec, workload: dict[str, Any]) -> list[int]:
    """Return the ordinals for which the claim is named like a claim of a template."""
    ordinals: list[int] = []
    for template in _template_names(workload):
        prefix = f"{template}-{spec.workload_name}-"
        suffix = spec.claim.removeprefix(prefix)
        if suffix == spec.claim or not (suffix.isascii() and suffix.isdigit()):
            continue
        if str(int(suffix)) == suffix:
            ordinals.append(int(suffix))
    return ordinals


def _mounts_claim(spec: RestoreSpec, workload: dict[str, Any], replicas: int | None) -> bool:
    """Whether the workload mounts the claim; ``replicas`` bounds a StatefulSet's ordinals."""
    wspec = workload.get("spec") or {}
    volumes = (((wspec.get("template") or {}).get("spec")) or {}).get("volumes") or []
    if any((v.get("persistentVolumeClaim") or {}).get("claimName") == spec.claim for v in volumes):
        return True
    if spec.workload_kind != "StatefulSet":
        return False
    start = int((wspec.get("ordinals") or {}).get("start", 0))
    return any(
        not replicas or start <= ordinal < start + replicas
        for ordinal in _claim_ordinals(spec, workload)
    )


def _workload_problems(kube: KubeOps, spec: RestoreSpec, restoring: bool) -> list[str]:
    ns = spec.namespace
    what = f"{spec.workload_kind} '{spec.workload_name}'"
    problems: list[str] = []
    workload = _read(lambda: kube.get_workload(spec.workload_kind, ns, spec.workload_name))
    if workload is None:
        problems.append(f"{what} does not exist in namespace '{ns}'")
    claim = _read(lambda: kube.get_claim(ns, spec.claim))
    if claim is None:
        problems.append(f"claim '{spec.claim}' does not exist in namespace '{ns}'")
    if workload is None:
        return problems
    wspec = workload.get("spec") or {}
    live = int(wspec.get("replicas", 1))
    if claim is not None and not _mounts_claim(spec, workload, live or spec.declared_replicas):
        problems.append(f"{what} does not mount claim '{spec.claim}'")
    if not restoring:
        return problems
    retention = wspec.get("persistentVolumeClaimRetentionPolicy") or {}
    if retention.get("whenScaled") == "Delete" and _claim_ordinals(spec, workload):
        problems.append(
            f"{what} has persistentVolumeClaimRetentionPolicy.whenScaled 'Delete', so scaling "
            f"it to 0 would delete claim '{spec.claim}'"
        )
    if live == 0 and spec.declared_replicas is None:
        problems.append(
            f"{what} is at 0 replicas and the restore block sets no replicas; set "
            "restore.replicas to the count the chart runs (0 leaves it stopped)"
        )
    return problems


def _secret_problems(kube: KubeOps, spec: RestoreSpec) -> list[str]:
    """Report each Secret or key the backup env reads that is missing; no value is read out."""
    problems: list[str] = []
    found: dict[str, list[str] | None] = {}
    for entry in spec.env:
        ref = (entry.get("value_from") or {}).get("secret_key_ref")
        if not isinstance(ref, dict):
            continue
        name, key = str(ref.get("name")), str(ref.get("key"))
        if name not in found:
            found[name] = _read(partial(kube.get_secret_keys, spec.namespace, name))
            if found[name] is None:
                problems.append(f"Secret '{name}' does not exist in namespace '{spec.namespace}'")
        keys = found[name]
        if keys is not None and key not in keys:
            problems.append(f"Secret '{name}' has no key '{key}'")
    return problems


def reference_problems(kube: KubeOps, spec: RestoreSpec, *, restoring: bool) -> list[str]:
    """Check the live objects a chart workload's restore block names.

    Args:
        kube: Cluster operations; only reads are made.
        spec: The restore spec. Without ``helm_release`` nothing is read.
        restoring: Also report what makes scaling the workload down and up again unsafe.

    Returns:
        Every problem found; empty when there is none.

    Raises:
        KubeApiError: If a read fails for a reason other than the object not existing.
    """
    if spec.helm_release is None:
        return []
    return _workload_problems(kube, spec, restoring) + _secret_problems(kube, spec)
