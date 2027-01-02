"""Builders and a fake cluster for the restore tests (#1749); documentation values only."""

from __future__ import annotations

import copy
import json
from typing import Any

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.kubernetes.restore.client import KubeApiError
from infrafoundry.providers.kubernetes.restore.snapshots import Snapshot

PACKAGE = "kubernetes/app"
REPOSITORY = "s3:https://objectstorage.example.com/backup-bucket"
SNAPSHOT_ID = "a1b2c3d4" + "0" * 56
OLDER_ID = "e5f6a7b8" + "0" * 56
NEW_ID = "c9d0e1f2" + "0" * 56


def _resource(name: str, rtype: str, config: dict[str, Any]) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type=rtype,
        provider="kubernetes",
        config=config,
        package_path=PACKAGE,
        package_name="app",
    )


def restore_block(**overrides: Any) -> dict[str, Any]:
    """Return a valid ``restore:`` block."""
    block: dict[str, Any] = {
        "workload": {"kind": "Deployment", "name": "app"},
        "claim": "app-data",
        "snapshot_path": "/tmp/snap",
        "target": "/data",
        "owner": {"uid": 1000, "gid": 1000},
        "host": "app-host",
        "tags": ["nightly"],
        "job_timeout": 120,
        "wait_timeout": 60,
    }
    block.update(overrides)
    return {k: v for k, v in block.items() if v is not None}


def backup_resources(**restore: Any) -> list[ResourceConfig]:
    """Return a package with a backup cronjob (restore block) and what it refers to."""
    cronjob = _resource(
        "app-backup",
        "cronjobs",
        {
            "namespace": "app",
            "schedule": "0 3 * * *",
            "suspend": False,
            "containers": [
                {
                    "name": "restic",
                    "image": "restic/restic:0.17.0",
                    "env": [
                        {"name": "RESTIC_REPOSITORY", "value": REPOSITORY},
                        {
                            "name": "RESTIC_PASSWORD",
                            "value_from": {
                                "secret_key_ref": {"name": "app-backup", "key": "password"}
                            },
                        },
                    ],
                }
            ],
            "restore": restore_block(**restore),
        },
    )
    secret = _resource(
        "app-backup",
        "secrets",
        {"namespace": "app", "string_data_secrets": {"password": "package.restic_password"}},
    )
    claim = _resource("app-data", "persistentvolumeclaims", {"namespace": "app"})
    deployment = _resource(
        "app",
        "deployments",
        {
            "name": "app",
            "namespace": "app",
            "volumes": [{"name": "data", "persistent_volume_claim": {"claim_name": "app-data"}}],
        },
    )
    return [cronjob, secret, claim, deployment]


def helm_resources(release_namespace: str = "app", **restore: Any) -> list[ResourceConfig]:
    """Return a backup cronjob naming a Helm release, and nothing the chart creates."""
    restore.setdefault("helm_release", "app")
    release = _resource("app", "helm_releases", {"namespace": release_namespace, "chart": "app"})
    return [backup_resources(**restore)[0], release]


def pod_volume_spec(claim: str = "app-data") -> dict[str, Any]:
    """Return workload spec members mounting the claim through a pod volume."""
    volume = {"name": "data", "persistentVolumeClaim": {"claimName": claim}}
    return {"template": {"spec": {"volumes": [volume]}}}


def snapshot_json(*ids: str) -> str:
    """Return ``restic snapshots --json`` output for the ids, oldest first."""
    return json.dumps(
        [
            {
                "id": snap_id,
                "time": f"2026-01-0{i + 1}T03:00:00Z",
                "hostname": "app-host",
                "paths": ["/tmp/snap"],
                "tags": ["nightly"],
                "summary": {"total_bytes_processed": 1000 * (i + 1)},
            }
            for i, snap_id in enumerate(ids)
        ]
    )


def make_snapshot(snap_id: str = SNAPSHOT_ID, **fields: Any) -> Snapshot:
    """Build a snapshot."""
    values: dict[str, Any] = {
        "id": snap_id,
        "time": "2026-01-02T03:00:00Z",
        "hostname": "app-host",
        "paths": ("/tmp/snap",),
        "tags": ("nightly",),
        "size": 2000,
    }
    values.update(fields)
    return Snapshot(**values)


def cronjob_template() -> dict[str, Any]:
    """Return a valid ``jobTemplate`` with one restic container."""
    return {
        "metadata": {"labels": {"tier": "backup"}},
        "spec": {
            "backoffLimit": 3,
            "template": {
                "metadata": {"labels": {"pod": "yes"}},
                "spec": {
                    "restartPolicy": "OnFailure",
                    "containers": [
                        {"name": "restic", "image": "restic/restic:0.17.0", "args": ["backup"]}
                    ],
                },
            },
        },
    }


class FakeClock:
    """Time that only moves when something sleeps."""

    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def clock(self) -> float:
        return self.now


class FakeKube:
    """An in-memory cluster implementing the restore's operations."""

    def __init__(self, replicas: int = 1, suspended: bool = False) -> None:
        self.replicas = replicas
        self.suspended = suspended
        self.active_jobs = 0
        self.ready = replicas
        self.never_ready = False
        self.pods_polls_left = 1
        self.snapshots_log = snapshot_json(OLDER_ID, SNAPSHOT_ID)
        self.restore_outcome = "succeeded"
        self.restore_log = "\n".join(f"line {i}" for i in range(100))
        self.snapshots_outcome = "succeeded"
        self.backup_outcome = "succeeded"
        self.backup_log = "\n".join(f"backup line {i}" for i in range(100))
        self.backup_makes_snapshot = True
        self.job_template: dict[str, Any] | None = cronjob_template()
        self.job_conditions: list[dict[str, Any]] = []
        self.logs_gone = False
        self.fail_on: set[str] = set()
        self.events: list[str] = []
        self.jobs: dict[str, dict[str, Any]] = {}
        self.closed = 0
        self.workload_spec: dict[str, Any] = {}
        self.claims: set[str] = {"app-data"}
        self.secrets: dict[str, list[str]] = {"app-backup": ["password"]}
        self.missing_workload = False
        self.reads: list[str] = []

    def get_claim(self, namespace: str, name: str) -> dict[str, Any]:
        self._maybe_fail("get_claim")
        self.reads.append(f"claim:{name}")
        if name not in self.claims:
            raise KubeApiError("claim not found", 404)
        return {"metadata": {"name": name}}

    def get_secret_keys(self, namespace: str, name: str) -> list[str]:
        self._maybe_fail("get_secret_keys")
        self.reads.append(f"secret:{name}")
        if name not in self.secrets:
            raise KubeApiError("secret not found", 404)
        return list(self.secrets[name])

    def _maybe_fail(self, op: str) -> None:
        if op in self.fail_on:
            raise KubeApiError(f"{op} refused", 500)

    def get_workload(self, kind: str, namespace: str, name: str) -> dict[str, Any]:
        self._maybe_fail("get_workload")
        if self.missing_workload:
            raise KubeApiError("workload not found", 404)
        return {
            "spec": {
                "replicas": self.replicas,
                "selector": {"matchLabels": {"app": name}},
                **copy.deepcopy(self.workload_spec),
            },
            "status": {"readyReplicas": 0 if self.never_ready else self.ready},
        }

    def scale_workload(self, kind: str, namespace: str, name: str, replicas: int) -> None:
        self._maybe_fail("scale_workload")
        self.events.append(f"scale:{replicas}")
        self.replicas = replicas
        self.ready = replicas

    def list_pods(self, namespace: str, selector: str) -> list[str]:
        self.events.append(f"pods:{selector}")
        if self.replicas == 0 and self.pods_polls_left > 0:
            self.pods_polls_left -= 1
            return ["app-0"]
        return [] if self.replicas == 0 else ["app-0"]

    def list_pod_objects(self, namespace: str) -> list[dict[str, Any]]:
        return []

    def get_cronjob(self, namespace: str, name: str) -> dict[str, Any]:
        self._maybe_fail("get_cronjob")
        spec: dict[str, Any] = {"suspend": self.suspended}
        if self.job_template is not None:
            spec["jobTemplate"] = copy.deepcopy(self.job_template)
        return {"spec": spec, "status": {"active": [{"name": "x"}] * self.active_jobs}}

    def suspend_cronjob(self, namespace: str, name: str, suspend: bool) -> None:
        self._maybe_fail("suspend_cronjob")
        self.events.append(f"suspend:{str(suspend).lower()}")
        self.suspended = suspend

    def create_job(self, namespace: str, manifest: dict[str, Any]) -> None:
        self._maybe_fail("create_job")
        name = manifest["metadata"]["name"]
        self.events.append("job:" + name.rsplit("-", 2)[-2])
        self.jobs[name] = copy.deepcopy(manifest)

    def get_job(self, namespace: str, name: str) -> dict[str, Any]:
        kind = name.rsplit("-", 2)[-2]
        outcomes = {
            "snapshots": self.snapshots_outcome,
            "backup": self.backup_outcome,
        }
        outcome = outcomes.get(kind, self.restore_outcome)
        if outcome == "pending":
            return {"status": {"active": 1}}
        if kind == "backup" and outcome == "succeeded" and self.backup_makes_snapshot:
            self.snapshots_log = snapshot_json(OLDER_ID, SNAPSHOT_ID, NEW_ID)
        status: dict[str, Any] = {outcome: 1}
        if outcome == "failed" and self.job_conditions:
            status["conditions"] = self.job_conditions
        return {"status": status}

    def delete_job(self, namespace: str, name: str) -> None:
        self.events.append("delete:" + name.rsplit("-", 2)[-2])
        self.jobs.pop(name, None)

    def list_jobs(self, namespace: str, selector: str) -> list[dict[str, Any]]:
        self._maybe_fail("list_jobs")
        wanted = dict(part.split("=", 1) for part in selector.split(",") if part)
        return [
            copy.deepcopy(job)
            for job in self.jobs.values()
            if all(
                (job.get("metadata") or {}).get("labels", {}).get(k) == v for k, v in wanted.items()
            )
        ]

    def job_logs(self, namespace: str, name: str, tail_lines: int | None = None) -> str:
        if self.logs_gone:
            return ""
        kind = name.rsplit("-", 2)[-2]
        text = {
            "snapshots": self.snapshots_log,
            "backup": self.backup_log,
        }.get(kind, self.restore_log)
        if tail_lines:
            return "\n".join(text.splitlines()[-tail_lines:])
        return text

    def close(self) -> None:
        self.closed += 1
