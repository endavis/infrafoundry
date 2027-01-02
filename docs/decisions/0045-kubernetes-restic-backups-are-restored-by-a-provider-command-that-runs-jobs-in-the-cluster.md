---
title: "ADR-0045: Kubernetes restic backups are restored by a provider command that runs Jobs in the cluster"
description: A provider command restores a restic snapshot into a workload's volume with Jobs in the cluster, with the settings declared on the backup CronJob
date: 2026-12-05
audience:
  - contributors
tags:
  - adr
---

# ADR-0045: Kubernetes restic backups are restored by a provider command that runs Jobs in the cluster

## Status
Accepted

## Context
Issue #1749 asks for a way to restore a restic backup of a Kubernetes workload from InfraFoundry. After a redeploy the application's volume is empty or holds fresh state, and a restore by hand needs the repository credentials, which exist only in the cluster, plus a stopped workload. ADR-0005 decided that provider commands live under `foundry provider <name>`, and the Kubernetes provider had none. The backup is already declared as a `cronjobs` resource that holds the restic image and credentials.

## Decision
`foundry provider kubernetes restore --env <env> --backup <name>` restores a restic snapshot into a workload's PVC.

- **Settings live on the backup CronJob**, in a `restore:` block (`workload`, `claim`, `snapshot_path`, `target`, optional `owner`, `container`, `host`, `tags`, `job_timeout`, `wait_timeout`). The restore Job copies the image and `env` of one of the CronJob's containers, so credentials are declared once. The Terraform template reads named keys only, so the block does not change generated Terraform. Offline validation reports problems as `kubernetes_restore_<name>`.
- **In-cluster Jobs over the existing API access.** The command talks to the API with `requests` through the connection details the kubeconfig validator resolves: no `kubectl`, no new dependency. A short read-only Job lists the snapshots (`restic snapshots --json --no-lock`) and a second Job restores. The repository credentials never leave the cluster. Kubeconfigs with `exec` auth stay unsupported, as in validation.
- **`--dry-run` runs the listing Job and nothing else**: no replica change, no CronJob change, no restore Job, no volume access.
- **The target directory is emptied before `restic restore`**, because after a redeploy the application has already written files and `restic restore` does not delete extra ones. The confirmation prompt says the contents are deleted.
- **Sequence:** list snapshots, choose (`latest` or `--snapshot`), confirm, check that no backup runs, suspend the CronJob, scale the workload to 0, wait for the pods to stop, restore, scale back to the original replicas, wait for readiness, restore the original `suspend` value. The run holds the environment lock.
- **Failure policy:** from the suspend step on, a failure rolls nothing back. The workload stays at 0 replicas (or as it was) and the CronJob stays suspended, because starting an application on a half-restored volume is worse. The command exits non-zero naming the step, the state left and the last 40 log lines. A failed restore Job is kept for inspection. A later `infra apply` reverts replicas and `suspend` to the declared values.
- **`foundry provider kubernetes backup --env <env> --backup <name>`** (#1986) runs the backup CronJob once, as the counterpart of the restore. It creates a Job from the CronJob's `jobTemplate` (`backoffLimit: 0`), waits for it and reports the new snapshot, found by comparing the listing Job's output before and after. It needs the same `restore:` block, holds the environment lock, never stops the workload and keeps a failed Job for inspection like the restore. `--dry-run` runs only the listing Job.
- **Helm chart workloads** (#2161): `restore.helm_release` names a `helm_releases` resource of the package. The workload, claim and Secret the chart creates need not be declared; both commands check the live objects read-only instead, before the listing Job, and `restore` again before its first change. `restore.replicas` is the count used when the workload is found at 0. A restore is refused when scaling to 0 would be expected to delete the claim (`whenScaled: Delete` on a claim template). The failure policy's last point differs here: a later `infra apply` is expected to reset the CronJob's `suspend` but not the replicas, since the release resource has no replica field. That is not verified against a live cluster.
- **Registration** follows ADR-0005: a `kubernetes` entry point with a `cli_registration` hook.

## Rationale
Putting the settings on the CronJob avoids a second place for credentials and a new resource type. Jobs keep the secrets in the cluster and need no tool on the controller. Leaving a failed restore stopped is the only state that cannot serve or back up bad data.

Alternatives rejected:

- **A separate `restores` resource type.** It would repeat the image and credentials and add a Terraform-less resource to every provider path.
- **Recording a chart workload's replicas in an annotation on the cluster object.** Terraform may treat it as drift.
- **Decoding Helm's release Secret for the replicas.** It means reading every chart value, secrets included.
- **Running `restic` on the controller.** It needs the repository credentials on the controller and a restic binary.
- **Using the `kubernetes` Python package or `kubectl`.** A new dependency or host tool for a handful of REST calls.
- **Restoring over the existing files.** Files written by the new deployment would survive next to the restored ones.

## Related Issues

- Issue #1749: restore restic backups of Kubernetes workloads
- Issue #1986: run a Kubernetes workload backup on demand
- Issue #2161: restore and backup for helm-installed workloads

## Related Documentation

- [Kubernetes provider: restoring a restic backup](../providers/kubernetes.md#restoring-a-restic-backup)
- [CLI reference: provider kubernetes restore](../usage/cli-reference.md#provider-kubernetes-restore)
- [CLI reference: provider kubernetes backup](../usage/cli-reference.md#provider-kubernetes-backup)
- [ADR-0005: Provider CLI Extensibility](0005-provider-cli-extensibility.md)
