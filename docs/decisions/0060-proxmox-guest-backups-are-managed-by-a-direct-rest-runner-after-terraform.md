---
title: "ADR-0060: Proxmox guest backups are managed by a direct REST runner after Terraform"
description: Proxmox guest backups are managed through the cluster backup API by a direct runner that runs after Terraform, owning one job per guest and only adding or removing a guest in the exclude list of hand-made jobs.
date: 2026-12-24
audience:
  - contributors
tags:
  - adr
---

# ADR-0060: Proxmox guest backups are managed by a direct REST runner after Terraform

## Status

Accepted

## Context

A VM or container needs a backup job of its own, or an exclusion from the hand-made "all guests" jobs. Proxmox keeps both in cluster-wide objects that InfraFoundry does not own: a job lists its guests, and a job that covers all guests lists the ones it skips. When Proxmox destroys a guest during a rebuild it removes the guest's ID from the jobs, so a setting that survives only in Terraform is lost until the next apply (issue #2103).

## Decision

Add a `backup` key to `vm` and `container` resources and a third native Proxmox runner, `ProxmoxBackupRunner` (tool `proxmox_backup`), that works through the Proxmox API and never through Terraform.

- `backup` absent or `null` leaves the guest alone. `backup: false` adds the guest's ID to the `exclude` list of hand-made jobs that cover all guests. A mapping with `storage` and `schedule` (and optionally `mode` and `retention`) gives the guest one job of its own, named `infrafoundry-<vmid>` and marked by a comment that names the environment and the guest. The guest ID is required whenever `backup` is set.
- Only `exclude` (or `delete=exclude`) is sent to a hand-made job. The job is read again just before each write, and entries that belong to others are kept. Jobs that name the guest in their `vmid` list, or cover it through a pool, are not edited: the plan and apply warn instead.
- The runner has priority 10 and is registered after Terraform and OpenTofu. Plan and apply sort by priority, destroy walks the registry in registration order, so both are needed. Apply computes its changes from live state after Terraform, never from the plan, so a rebuilt guest gets its exclusion or job back in the same apply.
- Removing the key deletes the guest's own job. An exclusion is removed only when the last applied state row had `backup: false`. Destroy deletes the own job and removes leftover exclusions once the ID is gone from the cluster. The runner never lists or deletes backup volumes.
- The API is called only when a guest in scope, or a recorded guest, has a `backup` key. Missing credentials or a failed read is an error, not a warning. A filtered run touches only the named guests and skips the sweep of orphaned own jobs. `add_only` (drift and remediation) suppresses deletes and exclusion removals.
- The runner is `DriftDetectable`. The drift detector merges the results of all direct runners of a provider instead of taking the first one, which for Proxmox was the corosync runner ([ADR-0057](0057-ova-vm-power-state-is-reconciled-by-a-direct-rest-runner-before-terraform.md)). The `ontap-cluster` blueprint defaults `backup` to `false`.

## Rationale

The native API is the only place a guest can be kept out of a hand-made job by editing its `exclude` list, and the only way to repair a job in the same apply that rebuilt its guest. A Terraform backup job resource would not fix a job that Proxmox changed after Terraform refreshed, and the drift detector never plans Terraform for Proxmox. An own job per guest, with an ID built from the unique guest ID, cannot collide between environments, and the environment in the comment stops one environment from deleting another's jobs.

## Consequences

- The API token needs permission to change backup jobs. The exact privilege has not been verified on a live cluster.
- The runner sees every Proxmox provider, but makes no API call for an environment where no guest uses `backup`.
- The effect of a rebuild cannot be shown in `infra plan`, because the entry still exists at plan time; the apply restores it.
- Reading the jobs, `prune-backups` and `included_volumes` was checked against a live Proxmox VE 9.2 cluster. Writing jobs, the job ID format and the behaviour of a container purge are covered by fakes only.
- Terraform drift of Proxmox is still not checked: the direct runners replace the Terraform plan in drift detection. This is an existing gap, not changed here.

## Related Issues

- Issue #2103: manage proxmox backups per VM and LXC container

## Related Documentation

- [Proxmox provider: Guest backups](../providers/proxmox.md#guest-backups)
- [Pluggable runners](../architecture/pluggable-runners.md)
- [Drift detection](../guides/drift-detection.md)
