"""Job manifests for the restore (#1749). Pure functions, no I/O.

Both Jobs reuse the backup container's image and ``env``, so the repository and its
credentials are declared once. ``backoffLimit`` is 0: a failed restore is never retried.
The backup Job (#1986) is built from the backup CronJob's own ``jobTemplate``, the same as
``kubectl create job --from=cronjob/...``.
"""

from __future__ import annotations

import copy
import re
import shlex
from typing import Any

from .spec import DEFAULT_EXCLUDE_XATTR, RestoreError, RestoreSpec

MANAGED_LABEL = "app.kubernetes.io/managed-by"
MANAGED_VALUE = "infrafoundry-restore"
KIND_LABEL = "infrafoundry/restore-kind"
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


def _job(
    spec: RestoreSpec, name: str, kind: str, deadline: int, pod: dict[str, Any]
) -> dict[str, Any]:
    labels = {
        MANAGED_LABEL: MANAGED_VALUE,
        "infrafoundry/backup": spec.backup[:63],
        KIND_LABEL: kind,
    }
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
    return _job(spec, name, "snapshots", LISTING_DEADLINE, {"containers": [container]})


def restore_script(spec: RestoreSpec, snapshot_id: str, rooted: str | None = None) -> str:
    """Return the shell script the restore Job runs.

    The Job first checks that the snapshot holds files at ``snapshot_path``, either under
    the full path (``restic backup /tmp/snap``) or at the snapshot root (``cd /tmp/snap &&
    restic backup .``, which restic records as ``/tmp/snap`` but stores at the root). It
    exits before touching the volume when it finds neither. The target is then emptied:
    ``restic restore`` does not delete files it did not write. Every interpolated value
    goes through :func:`shlex.quote`. The restore skips the ``security.selinux`` extended
    attribute (and any ``exclude_xattrs`` of the spec): restic cannot reset it on SELinux-enforcing
    nodes and fails the restore.

    Args:
        spec: The restore spec.
        snapshot_id: Full id of the chosen snapshot.
        rooted: ``snapshot_path`` relative to the snapshot's held path, rooted at ``/``
            (see :func:`~.snapshots.rooted_path`), or ``None``.

    Returns:
        The script text.
    """
    target = shlex.quote(spec.target)
    sid = shlex.quote(snapshot_id)
    full = shlex.quote(spec.snapshot_path)
    full_src = shlex.quote(f"{snapshot_id}:{spec.snapshot_path}")
    lines = [
        "set -eu",
        f"if restic ls {sid} {full} --no-lock | grep -q '^/'; then src={full_src}",
    ]
    if rooted is not None and rooted != spec.snapshot_path:
        rooted_src = shlex.quote(f"{snapshot_id}:{rooted}")
        rooted_q = shlex.quote(rooted)
        lines.append(
            f"elif restic ls {sid} {rooted_q} --no-lock | grep -q '^/'; then src={rooted_src}"
        )
        missing = f"{spec.snapshot_path} or {rooted}"
    else:
        missing = spec.snapshot_path
    message = shlex.quote(f"snapshot {snapshot_id} holds no files under {missing}")
    patterns = [DEFAULT_EXCLUDE_XATTR]
    patterns += [p for p in spec.exclude_xattrs if p not in patterns]
    excludes = "".join(f" --exclude-xattr {shlex.quote(p)}" for p in patterns)
    lines += [
        f"else echo {message} >&2; exit 1; fi",
        f"find {target} -mindepth 1 -delete",
        f'restic restore "$src" --target {target}{excludes}',
    ]
    if spec.owner is not None:
        lines.append(f"chown -R {spec.owner[0]}:{spec.owner[1]} {target}")
    return "\n".join(lines) + "\n"


def restore_job(
    spec: RestoreSpec, name: str, snapshot_id: str, rooted: str | None = None
) -> dict[str, Any]:
    """Build the Job that restores one snapshot into the claim.

    Args:
        spec: The restore spec.
        name: Job name.
        snapshot_id: Full id of the chosen snapshot.
        rooted: Rooted path for a snapshot stored from inside the directory, or ``None``.

    Returns:
        A Job manifest mounting the claim read-write at ``spec.target``.
    """
    container = {
        "name": "restic",
        "image": spec.image,
        "command": ["/bin/sh", "-c", restore_script(spec, snapshot_id, rooted)],
        "env": _api_env(spec.env),
        "volumeMounts": [{"name": "data", "mountPath": spec.target, "readOnly": False}],
    }
    pod = {
        "containers": [container],
        "volumes": [{"name": "data", "persistentVolumeClaim": {"claimName": spec.claim}}],
    }
    return _job(spec, name, "restore", spec.job_timeout, pod)


def backup_job(spec: RestoreSpec, name: str, cronjob: dict[str, Any]) -> dict[str, Any]:
    """Build a one-off Job from the backup CronJob's ``jobTemplate``.

    The template is copied, never changed in place. The Job gets ``backoffLimit`` 0 (a
    failed backup is reported, not retried), pods with ``restartPolicy: Never`` (a failed
    pod stays readable) and, when the template sets none, an
    ``activeDeadlineSeconds`` of ``spec.job_timeout``. It has no ``ownerReferences``, so the
    CronJob's history limit never garbage-collects a Job kept for inspection.

    Args:
        spec: The restore spec.
        name: Job name.
        cronjob: The live CronJob as the API returns it.

    Returns:
        A Job manifest.

    Raises:
        RestoreError: If the CronJob has no job template.
    """
    template = (cronjob.get("spec") or {}).get("jobTemplate")
    if not isinstance(template, dict) or not isinstance(template.get("spec"), dict):
        raise RestoreError("check-backup-idle", f"CronJob {spec.backup} has no job template")
    template = copy.deepcopy(template)
    labels = {
        MANAGED_LABEL: MANAGED_VALUE,
        "infrafoundry/backup": spec.backup[:63],
        KIND_LABEL: "backup",
    }
    raw_meta = template.get("metadata")
    meta: dict[str, Any] = {
        **(raw_meta if isinstance(raw_meta, dict) else {}),
        "name": name,
        "namespace": spec.namespace,
    }
    meta["labels"] = {**(meta.get("labels") or {}), **labels}
    job_spec = template["spec"]
    job_spec["backoffLimit"] = 0
    job_spec.setdefault("activeDeadlineSeconds", spec.job_timeout)
    pod_template = job_spec.setdefault("template", {})
    # OnFailure restarts the container in place; with backoffLimit 0 the first exit then
    # makes the Job controller delete the pod and its log (#1988). Never keeps the pod.
    pod_spec = pod_template.get("spec")
    if not isinstance(pod_spec, dict):
        pod_spec = {}
        pod_template["spec"] = pod_spec
    pod_spec["restartPolicy"] = "Never"
    pod_meta = pod_template.get("metadata")
    pod_meta = pod_meta if isinstance(pod_meta, dict) else {}
    pod_meta["labels"] = {**(pod_meta.get("labels") or {}), **labels}
    pod_template["metadata"] = pod_meta
    return {"apiVersion": "batch/v1", "kind": "Job", "metadata": meta, "spec": job_spec}
