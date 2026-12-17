"""Delete the Jobs a kept backup, restore or listing run left, before a destroy (#1992).

A failed ``provider kubernetes restore`` or ``backup`` keeps its Job and pod for
inspection. The pod still mounts the claim, so its ``pvc-protection`` finalizer holds the
claim in ``Terminating`` and the Terraform destroy waits on it. Only Jobs InfraFoundry
labelled are removed; a hand-made Job still blocks the destroy, on purpose.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig

from .client import KubeOps
from .jobs import KIND_LABEL, MANAGED_LABEL, MANAGED_VALUE

_NAMESPACE_TYPES = frozenset({"namespaces", "namespace"})
_CLAIM_TYPES = frozenset({"persistentvolumeclaims", "persistentvolumeclaim"})
_SELECTOR = f"{MANAGED_LABEL}={MANAGED_VALUE},{KIND_LABEL}"


def destroyed_namespaces(resources: Iterable[ResourceConfig]) -> list[str]:
    """Return the namespaces a destroy of ``resources`` removes or empties.

    Args:
        resources: The resources the destroy covers.

    Returns:
        Sorted, de-duplicated namespace names of the namespace and claim resources.
    """
    found: set[str] = set()
    for resource in resources:
        if resource.type in _NAMESPACE_TYPES:
            found.add(str(resource.config.get("name", resource.name)))
        elif resource.type in _CLAIM_TYPES:
            found.add(str(resource.config.get("namespace", "default")))
    return sorted(found)


def delete_kept_jobs(
    kube: KubeOps, namespaces: Iterable[str], say: Callable[[str], None]
) -> list[str]:
    """Delete the labelled backup, restore and listing Jobs in ``namespaces``.

    Best effort: a namespace that cannot be listed or a Job that cannot be deleted is
    reported through ``say`` and skipped.

    Args:
        kube: Client for the cluster being destroyed.
        namespaces: Namespaces to clean.
        say: Receives one line per deleted Job and per failure.

    Returns:
        ``<namespace>/<job>`` of each deleted Job.
    """
    deleted: list[str] = []
    for namespace in namespaces:
        try:
            jobs = kube.list_jobs(namespace, _SELECTOR)
        except InfraFoundryError as exc:
            say(f"could not list Jobs in namespace {namespace}: {exc}")
            continue
        for job in jobs:
            meta = job.get("metadata") or {}
            labels = meta.get("labels") or {}
            name = str(meta.get("name") or "")
            if not name or labels.get(MANAGED_LABEL) != MANAGED_VALUE or KIND_LABEL not in labels:
                continue
            try:
                kube.delete_job(namespace, name)
            except InfraFoundryError as exc:
                say(f"could not delete Job {namespace}/{name}: {exc}")
                continue
            deleted.append(f"{namespace}/{name}")
            say(f"deleted the kept {labels[KIND_LABEL]} Job {namespace}/{name}")
    return deleted
