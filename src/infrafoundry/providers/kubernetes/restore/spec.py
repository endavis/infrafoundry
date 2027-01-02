"""The ``restore:`` block of a backup ``cronjobs`` resource (#1749).

With ``helm_release`` (#2161) the workload, claim and Secret may be created by the chart,
so they need not be declared; :mod:`.references` checks the live objects at run time.

Pure functions, no I/O. :func:`restore_spec_errors` reports every problem with the block
(used by offline validation); :func:`restore_spec` returns the parsed
:class:`RestoreSpec` or raises :class:`RestoreSpecError`.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.kubernetes.names import kubernetes_object_name

RESTORE_KEY = "restore"
WORKLOAD_KINDS: tuple[str, ...] = ("Deployment", "StatefulSet")
REQUIRED_ENV: tuple[str, ...] = ("RESTIC_REPOSITORY", "RESTIC_PASSWORD")
DEFAULT_JOB_TIMEOUT = 3600
DEFAULT_WAIT_TIMEOUT = 600
DEFAULT_EXCLUDE_XATTR = "security.selinux"
_SECRET_VALUE_FIELDS: tuple[str, ...] = (
    "string_data",
    "data",
    "string_data_secrets",
    "data_secrets",
)


class RestoreSpecError(InfraFoundryError):
    """The ``restore:`` block is missing or invalid."""

    def __init__(self, errors: list[str]) -> None:
        """Keep every error; the message joins them.

        Args:
            errors: One message per problem.
        """
        super().__init__("; ".join(errors))
        self.errors = errors


class RestoreError(InfraFoundryError):
    """A step of the restore failed."""

    def __init__(self, step: str, message: str, log_tail: str = "") -> None:
        """Record the failing step.

        Args:
            step: Step name, for example ``scale-down``.
            message: What went wrong.
            log_tail: The last log lines of the failing Job, when there are any.
        """
        super().__init__(f"{step}: {message}")
        self.step = step
        self.reason = message
        self.log_tail = log_tail
        self.state = ""


@dataclass(frozen=True)
class RestoreSpec:
    """A validated restore configuration.

    Attributes:
        backup: Name of the ``cronjobs`` resource (also the CronJob suspended during a restore).
        namespace: Namespace of the CronJob, the workload and the claim.
        workload_kind: ``Deployment`` or ``StatefulSet``.
        workload_name: Name of the workload to stop.
        claim: PersistentVolumeClaim the restore Job mounts read-write.
        snapshot_path: Path the backup staged its files under.
        target: Mount path of the claim in the restore Job.
        owner: ``(uid, gid)`` for ``chown -R``, or ``None``.
        image: Image of the backup container, reused for the Jobs.
        env: Environment entries of the backup container, copied verbatim.
        host: Snapshot host filter.
        tags: Snapshot tag filter.
        job_timeout: Seconds the restore Job may run.
        wait_timeout: Seconds to wait for each cluster state change.
        exclude_xattrs: Extra extended-attribute patterns ``restic restore`` skips, on top of
            ``security.selinux`` (always skipped).
        declared_replicas: Replicas the workload declares (default 1), or ``None`` when the
            declaration is not an integer. A rerun after a failed restore scales back to it.
            With ``helm_release`` it is the block's ``replicas``, else the package's
            declaration, else ``None``.
        declared_suspend: ``suspend`` the backup CronJob declares (default ``False``), or
            ``None`` when the declaration is not a boolean.
        helm_release: ``helm_releases`` resource whose chart creates the workload, or ``None``.
    """

    backup: str
    namespace: str
    workload_kind: str
    workload_name: str
    claim: str
    snapshot_path: str
    target: str
    owner: tuple[int, int] | None
    image: str
    env: tuple[dict[str, Any], ...]
    host: str | None = None
    tags: tuple[str, ...] = ()
    job_timeout: int = DEFAULT_JOB_TIMEOUT
    wait_timeout: int = DEFAULT_WAIT_TIMEOUT
    exclude_xattrs: tuple[str, ...] = ()
    declared_replicas: int | None = None
    declared_suspend: bool | None = None
    helm_release: str | None = None


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _path_problem(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return "must be an absolute path"
    path = PurePosixPath(value)
    if not path.is_absolute() or str(path) == "/" or ".." in path.parts:
        return "must be an absolute path other than '/' without '..'"
    return None


def _owner(raw: Any) -> tuple[int, int] | None:
    if not isinstance(raw, dict):
        return None
    uid, gid = raw.get("uid"), raw.get("gid")
    if not (isinstance(uid, int) and isinstance(gid, int)):
        return None
    if isinstance(uid, bool) or isinstance(gid, bool) or uid < 0 or gid < 0:
        return None
    return (uid, gid)


def _namespace(resource: ResourceConfig) -> str:
    return str(resource.config.get("namespace", "default"))


def _siblings(resource: ResourceConfig, resources: list[ResourceConfig]) -> list[ResourceConfig]:
    return [
        r
        for r in resources
        if r.package_path == resource.package_path and r.provider == resource.provider
    ]


def _secret_keys(secret: ResourceConfig) -> set[str]:
    keys: set[str] = set()
    for name in _SECRET_VALUE_FIELDS:
        value = secret.config.get(name)
        if isinstance(value, dict):
            keys.update(str(k) for k in value)
    return keys


def _helm_errors(
    block: dict[str, Any], namespace: str, siblings: list[ResourceConfig], prefix: str
) -> list[str]:
    """Check ``helm_release`` and ``replicas``; the block has ``helm_release``."""
    errors: list[str] = []
    release = block["helm_release"]
    if not isinstance(release, str) or not release:
        errors.append(f"{prefix}helm_release must be the name of a helm_releases resource")
    else:
        found = [r for r in siblings if r.type == "helm_releases" and r.name == release]
        if not found:
            errors.append(f"{prefix}helm_release '{release}' is not declared in the package")
        elif _namespace(found[0]) != namespace:
            errors.append(
                f"{prefix}helm_release '{release}' is in another namespace than the cronjob"
            )
    replicas = block.get("replicas")
    if replicas is not None and (not _is_int(replicas) or replicas < 0):
        errors.append(f"{prefix}replicas must be an integer of 0 or more")
    return errors


def _env_errors(
    env: list[Any], siblings: list[ResourceConfig], prefix: str, *, chart: bool = False
) -> list[str]:
    errors: list[str] = []
    names = {e.get("name") for e in env if isinstance(e, dict)}
    errors.extend(f"{prefix}container env lacks {n}" for n in REQUIRED_ENV if n not in names)
    secrets = {kubernetes_object_name(r): r for r in siblings if r.type == "secrets"}
    for entry in env:
        if not isinstance(entry, dict):
            errors.append(f"{prefix}container env entries must be mappings")
            continue
        ref = (entry.get("value_from") or {}).get("secret_key_ref")
        if not isinstance(ref, dict):
            continue
        secret = secrets.get(str(ref.get("name")))
        if secret is None:
            if chart:
                continue
            errors.append(
                f"{prefix}env {entry.get('name')} reads unknown secret '{ref.get('name')}' "
                "(declare it in the same package)"
            )
        elif str(ref.get("key")) not in _secret_keys(secret):
            errors.append(
                f"{prefix}env {entry.get('name')} reads key '{ref.get('key')}' "
                f"that secret '{ref.get('name')}' does not declare"
            )
    return errors


def _workload_errors(
    kind: str,
    name: str,
    claim: str,
    namespace: str,
    siblings: list[ResourceConfig],
    prefix: str,
    *,
    chart: bool = False,
) -> list[str]:
    if kind == "Deployment":
        found = [
            r for r in siblings if r.type == "deployments" and kubernetes_object_name(r) == name
        ]
        if not found:
            if chart:
                return []
            return [f"{prefix}workload Deployment '{name}' is not declared in the package"]
        deployment = found[0]
        if _namespace(deployment) != namespace:
            return [f"{prefix}Deployment '{name}' is in another namespace than the cronjob"]
        volumes = deployment.config.get("volumes") or []
        claims = {
            (v.get("persistent_volume_claim") or {}).get("claim_name")
            for v in volumes
            if isinstance(v, dict)
        }
        if claim not in claims:
            return [f"{prefix}Deployment '{name}' does not mount claim '{claim}'"]
        return []
    for r in siblings:
        manifest = r.config.get("manifest")
        if r.type != "manifests" or not isinstance(manifest, dict):
            continue
        meta = manifest.get("metadata") or {}
        if manifest.get("kind") == "StatefulSet" and meta.get("name") == name:
            if str(meta.get("namespace", "default")) != namespace:
                return [f"{prefix}StatefulSet '{name}' is in another namespace than the cronjob"]
            return []
    if chart:
        return []
    return [f"{prefix}workload StatefulSet '{name}' is not declared in a manifests resource"]


def _declared_replicas(
    kind: str, name: str, siblings: list[ResourceConfig], *, chart: bool = False
) -> int | None:
    """Return the replicas the package declares for the workload (default 1).

    With ``chart``, a workload the package does not declare gives ``None``.
    """
    raw: Any = None if chart else 1
    if kind == "Deployment":
        for r in siblings:
            if r.type == "deployments" and kubernetes_object_name(r) == name:
                raw = r.config.get("replicas", 1)
                break
    else:
        for r in siblings:
            manifest = r.config.get("manifest")
            if r.type != "manifests" or not isinstance(manifest, dict):
                continue
            meta = manifest.get("metadata") or {}
            if manifest.get("kind") == "StatefulSet" and meta.get("name") == name:
                raw = (manifest.get("spec") or {}).get("replicas", 1)
                break
    return raw if _is_int(raw) else None


def _build(
    resource: ResourceConfig, resources: list[ResourceConfig]
) -> tuple[RestoreSpec | None, list[str]]:
    block = resource.config.get(RESTORE_KEY)
    prefix = f"CronJob '{resource.name}' restore: "
    if block is None:
        return None, []
    if not isinstance(block, dict):
        return None, [f"{prefix}must be a mapping"]
    errors: list[str] = []
    siblings = _siblings(resource, resources)
    namespace = _namespace(resource)
    chart = "helm_release" in block
    if chart:
        errors.extend(_helm_errors(block, namespace, siblings, prefix))

    workload = block.get("workload")
    kind, wname = "Deployment", ""
    if not isinstance(workload, dict) or not isinstance(workload.get("name"), str):
        errors.append(f"{prefix}workload needs a name")
    else:
        wname = workload["name"]
        kind = str(workload.get("kind", "Deployment"))
        if kind not in WORKLOAD_KINDS:
            errors.append(f"{prefix}workload kind must be one of {', '.join(WORKLOAD_KINDS)}")
    claim = block.get("claim")
    if not isinstance(claim, str) or not claim:
        errors.append(f"{prefix}claim is required")
        claim = ""
    for key in ("snapshot_path", "target"):
        problem = _path_problem(block.get(key))
        if problem:
            errors.append(f"{prefix}{key} {problem}")

    owner: tuple[int, int] | None = None
    raw_owner = block.get("owner")
    if raw_owner is not None:
        owner = _owner(raw_owner)
        if owner is None:
            errors.append(f"{prefix}owner needs integer uid and gid (0 or more)")
    host = block.get("host")
    if host is not None and not isinstance(host, str):
        errors.append(f"{prefix}host must be a string")
        host = None
    tags = block.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) and t for t in tags):
        errors.append(f"{prefix}tags must be a list of strings")
        tags = []
    xattrs = block.get("exclude_xattrs", [])
    if not isinstance(xattrs, list) or not all(isinstance(x, str) and x for x in xattrs):
        errors.append(f"{prefix}exclude_xattrs must be a list of non-empty strings")
        xattrs = []
    timeouts: dict[str, int] = {}
    for key, default in (
        ("job_timeout", DEFAULT_JOB_TIMEOUT),
        ("wait_timeout", DEFAULT_WAIT_TIMEOUT),
    ):
        value = block.get(key, default)
        if not _is_int(value) or value <= 0:
            errors.append(f"{prefix}{key} must be a positive number of seconds")
            value = default
        timeouts[key] = value

    containers = [c for c in resource.config.get("containers") or [] if isinstance(c, dict)]
    chosen: dict[str, Any] | None = None
    wanted = block.get("container")
    if wanted is not None and not isinstance(wanted, str):
        errors.append(f"{prefix}container must be a container name")
    elif not containers:
        errors.append(f"{prefix}the cronjob declares no containers")
    elif wanted is None:
        chosen = containers[0]
    else:
        chosen = next((c for c in containers if c.get("name") == wanted), None)
        if chosen is None:
            errors.append(f"{prefix}container '{wanted}' is not a container of the cronjob")
    env: list[Any] = []
    if chosen is not None:
        env = list(chosen.get("env") or [])
        if not isinstance(chosen.get("image"), str):
            errors.append(f"{prefix}the container needs an image")
        errors.extend(_env_errors(env, siblings, prefix, chart=chart))

    if claim:
        pvcs = [r for r in siblings if r.type == "persistentvolumeclaims" and r.name == claim]
        if not pvcs:
            if not chart:
                errors.append(f"{prefix}claim '{claim}' is not declared in the package")
        elif _namespace(pvcs[0]) != namespace:
            errors.append(f"{prefix}claim '{claim}' is in another namespace than the cronjob")
        if wname and kind in WORKLOAD_KINDS:
            errors.extend(
                _workload_errors(kind, wname, claim, namespace, siblings, prefix, chart=chart)
            )
    if errors or chosen is None:
        return None, errors
    suspend = resource.config.get("suspend", False)
    replicas = block.get("replicas") if chart else None
    if replicas is None:
        replicas = _declared_replicas(kind, wname, siblings, chart=chart)
    spec = RestoreSpec(
        backup=resource.name,
        namespace=namespace,
        workload_kind=kind,
        workload_name=wname,
        claim=claim,
        snapshot_path=str(block["snapshot_path"]),
        target=str(block["target"]),
        owner=owner,
        image=str(chosen["image"]),
        env=tuple(copy.deepcopy(e) for e in env),
        host=host,
        tags=tuple(tags),
        job_timeout=timeouts["job_timeout"],
        wait_timeout=timeouts["wait_timeout"],
        exclude_xattrs=tuple(xattrs),
        declared_replicas=replicas,
        declared_suspend=suspend if isinstance(suspend, bool) else None,
        helm_release=str(block["helm_release"]) if chart else None,
    )
    return spec, []


def restore_spec_errors(resource: ResourceConfig, resources: list[ResourceConfig]) -> list[str]:
    """Return every problem with a cronjob's ``restore:`` block.

    Args:
        resource: A ``cronjobs`` resource.
        resources: Resources to resolve references against; only those of the same package
            and provider count.

    Returns:
        One message per problem; empty when the block is valid or absent.
    """
    return _build(resource, resources)[1]


def restore_spec(resource: ResourceConfig, resources: list[ResourceConfig]) -> RestoreSpec:
    """Parse a cronjob's ``restore:`` block.

    Args:
        resource: A ``cronjobs`` resource.
        resources: Resources to resolve references against (same package and provider only).

    Returns:
        The validated spec.

    Raises:
        RestoreSpecError: If the block is absent or invalid.
    """
    spec, errors = _build(resource, resources)
    if spec is None:
        raise RestoreSpecError(errors or [f"CronJob '{resource.name}' has no restore block"])
    return spec
