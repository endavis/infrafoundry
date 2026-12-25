---
title: "ADR-0057: OVA VM power state is reconciled by a direct REST runner before Terraform"
description: A direct REST runner starts stopped OVA and disk-image VMs before Terraform runs, and stops one only on started false.
date: 2026-12-15
audience:
  - contributors
tags:
  - adr
---

# ADR-0057: OVA VM power state is reconciled by a direct REST runner before Terraform

## Status

Accepted

## Context

OVA and disk-image VMs are built by terraform_data resources running qm over SSH, so Terraform has no power state for them. A VM stopped by hand stayed stopped across applies (issue #1946). Every OVA blueprint starts its VM itself in an on_create role, after it has prepared the VM while stopped.

## Decision

Add a direct runner, ProxmoxOvaPowerRunner (tool proxmox_ova_power, priority -10), that reads live status through the Proxmox API and starts a VM declared running that is stopped. A VM is shut down, gracefully, only when it sets started: false. A missing VM means no action.

- It runs before Terraform, so a VM created or rebuilt in the same apply stays stopped for its blueprint bootstrap. A bootstrap-less VM is started by the next apply.
- It is not DriftDetectable: drift detection takes the first direct runner that is, and this must not displace ProxmoxCorosyncRunner ([ADR-0049](0049-proxmox-corosync-links-are-managed-additively-by-a-direct-runner-that-edits-corosyncconf-over-ssh.md)).
  Since issue #2103, drift detection merges the results of all direct runners of a provider instead of taking the first one ([ADR-0060](0060-proxmox-guest-backups-are-managed-by-a-direct-rest-runner-after-terraform.md)). The runner stays not DriftDetectable: it has no plan of its own to report.
- started is not a replace trigger, so changing it never rebuilds.

## Rationale

A Terraform data source feeding a trigger needs the external or http provider (a new dependency), plans as a replace instead of a start, and fails for a VM that does not exist yet. Writing live status into the generated files makes them non-reproducible. Plan notes cannot act, and Terraform-path providers have no post-apply hook.

## Consequences

- Plan shows 1 to start: <vm> and apply starts it with no rebuild.
- An existing OVA VM left stopped on purpose is started by the next apply unless it sets started: false or oncreate: false.
- The API token needs VM.PowerMgmt.

Documentation: [Power state](../providers/proxmox.md#power-state) and [Pluggable runners](../architecture/pluggable-runners.md). Issue #1946.
