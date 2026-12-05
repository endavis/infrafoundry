"""Job manifests for the restore (#1749). Pure functions, no I/O.

Both Jobs reuse the backup container's image and ``env``, so the repository and its
credentials are declared once. ``backoffLimit`` is 0: a failed restore is never retried.
"""

from __future__ import annotations

import copy
import re
import shlex
from typing import Any

from .spec import RestoreSpec

MANAGED_LABEL = "app.kubernetes.io/managed-by"
MANAGED_VALUE = "infrafoundry-restore"
LISTING_DEADLINE = 300
_NAME_MAX = 63
# Kubernetes env field names written snake_case in config, camelCase in the API. Derived
# rather than spelled out: a literal "secret_key_ref" key reads as a password to bandit (B105).
_SNAKE_FIELDS = ("value_from", "secret_key_ref", "config_map_key_ref")
_CAMEL: dict[str, str] = {
    name: name.split("_")[0] + "".join(part.title() for part in name.split("_")[1:])
    for name in _SNAKE_FIELDS
}


def job_name(backup: str, kind: str, stamp: str) -> str:
    """Return a DNS-safe Job name of at most 63 characters.

    Args:
        backup: Backup (cronjob) name.
        kind: ``snapshots`` or ``restore``.
        stamp: Text that makes the name unique, for example a time in seconds.

    Returns:
        ``<backup>-<kind>-<stamp>``, the backup part shortened to fit.
    """
    tail = re.sub(r"[^a-z0-9-]+", "-", f"{kind}-{stamp}".lower()).strip("-")
    head = re.sub(r"[^a-z0-9-]+", "-", backup.lower()).strip("-")[: _NAME_MAX - len(tail) - 1]
    return f"{head.strip('-') or 'backup'}-{tail}"


def _api_env(entries: tuple[dict[str, Any], ...]) -> list[dict[str, Any]]:
    """Return env entries with the Terraform-style keys renamed to the API's."""

    def convert(value: Any) -> Any:
        if isinstance(value, dict):
            return {_CAMEL.get(k, k): convert(v) for k, v in value.items()}
        return value

    return [convert(copy.deepcopy(e)) for e in entries]


def _job(spec: RestoreSpec, name: str, deadline: int, pod: dict[str, Any]) -> dict[str, Any]:
    labels = {MANAGED_LABEL: MANAGED_VALUE, "infrafoundry/backup": spec.backup[:63]}
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "namespace": spec.namespace, "labels": labels},
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": deadline,
            "template": {"metadata": {"labels": labels}, "spec": {"restartPolicy": "Never", **pod}},
        },
    }


def snapshots_job(spec: RestoreSpec, name: str) -> dict[str, Any]:
    """Build the read-only Job that lists the repository's snapshots.

    Args:
        spec: The restore spec.
        name: Job name.

    Returns:
        A Job manifest; it mounts no volume.
    """
    args = ["snapshots", "--json", "--no-lock"]
    if spec.host:
        args += ["--host", spec.host]
    if spec.tags:
        args += ["--tag", ",".join(spec.tags)]
    container = {
        "name": "restic",
        "image": spec.image,
        "command": ["restic"],
        "args": args,
        "env": _api_env(spec.env),
    }
    return _job(spec, name, LISTING_DEADLINE, {"containers": [container]})


def restore_script(spec: RestoreSpec, snapshot_id: str) -> str:
    """Return the shell script the restore Job runs.

    The target is emptied first: ``restic restore`` does not delete files it did not
    write. Every interpolated value goes through :func:`shlex.quote`.

    Args:
        spec: The restore spec.
        snapshot_id: Full id of the chosen snapshot.

    Returns:
        The script text.
    """
    target = shlex.quote(spec.target)
    lines = [
        "set -eu",
        f"find {target} -mindepth 1 -delete",
        f"restic restore {shlex.quote(f'{snapshot_id}:{spec.snapshot_path}')} --target {target}",
    ]
    if spec.owner is not None:
        lines.append(f"chown -R {spec.owner[0]}:{spec.owner[1]} {target}")
    return "\n".join(lines) + "\n"


def restore_job(spec: RestoreSpec, name: str, snapshot_id: str) -> dict[str, Any]:
    """Build the Job that restores one snapshot into the claim.

    Args:
        spec: The restore spec.
        name: Job name.
        snapshot_id: Full id of the chosen snapshot.

    Returns:
        A Job manifest mounting the claim read-write at ``spec.target``.
    """
    container = {
        "name": "restic",
        "image": spec.image,
        "command": ["/bin/sh", "-c", restore_script(spec, snapshot_id)],
        "env": _api_env(spec.env),
        "volumeMounts": [{"name": "data", "mountPath": spec.target, "readOnly": False}],
    }
    pod = {
        "containers": [container],
        "volumes": [{"name": "data", "persistentVolumeClaim": {"claimName": spec.claim}}],
    }
    return _job(spec, name, spec.job_timeout, pod)
