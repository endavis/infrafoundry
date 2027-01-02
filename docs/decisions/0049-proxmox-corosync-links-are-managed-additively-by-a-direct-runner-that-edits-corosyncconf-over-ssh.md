---
title: "ADR-0049: Proxmox corosync links are managed additively by a direct runner that edits corosync.conf over SSH"
description: Proxmox corosync links are added by a direct runner that edits corosync.conf over SSH, additive only and gated on quorum.
date: 2026-12-08
audience:
  - contributors
tags:
  - adr
---

# ADR-0049: Proxmox corosync links are managed additively by a direct runner that edits corosync.conf over SSH

## Status

Accepted

## Context

Redundant corosync links cannot be added through the Proxmox API; the addresses live only in `/etc/pve/corosync.conf`. A wrong edit can drop quorum and fence nodes, so the change needs a careful procedure. Proxmox is served by Terraform, and no provider had both Terraform and a direct runner or edited a config file on a managed host over SSH (issue #1830).

## Decision

Add a `corosync` resource to the Proxmox provider, managed by a direct runner (`ProxmoxCorosyncRunner`, tool `proxmox_corosync`, priority -10) that runs next to Terraform, as the other direct runners do ([ADR-0039](0039-qnap-switch-vlans-and-lacp-groups-are-managed-by-the-direct-runner-with-a-full-list-membership-model-and-fail-closed-lock-out-checks.md)).

- Plan reads the API. Apply edits `corosync.conf` on one node over SSH with strict host key checking against the operator's known_hosts ([ADR-0033](0033-package-ssh-connections-check-host-keys-against-the-operators-known-hosts.md)).
- Additive only: links and node addresses are added, never removed or re-addressed. Anything else is a refusal.
- Gates: the cluster must be quorate and every new address must be on one of the node's interfaces. The remote script checks the file's sha256, writes a backup (`corosync.conf.infrafoundry-bak`), checks the sha256 of the new text it received (a cut-short SSH input must not become the cluster's configuration) and swaps the file in.
- Apply then polls until the cluster is quorate, the API shows the addresses and `corosync-cfgtool -s` reports every link up on every node.
- No automatic rollback and no corosync restart: a second rewrite during a partial reload is riskier than stopping with the backup path. Destroy never removes a link.

## Rationale

A direct runner fits a change the Terraform provider cannot express, and keeps the safety checks in code that is tested with fakes. An order-preserving parse keeps unknown keys and comments intact. Refusing instead of reconciling keeps the worst case a no-op.

## Consequences

- Proxmox is the first provider with both Terraform and a direct runner; `generate_terraform` ignores the `corosync` type and the runner ignores everything else.
- Removing or re-addressing a link, and node join and leave, stay manual.
- The quorum read, interface addresses and `corosync-cfgtool` output formats are covered by fakes, not a live cluster.

## Related Issues

- Issue #1830: manage proxmox corosync links declaratively
- Issue #2189: adopt existing proxmox storages and move them to another server address (reuses the SSH helper)

## Related Documentation

- [Proxmox provider: Corosync links](../providers/proxmox.md#corosync-links)
- [Pluggable runners](../architecture/pluggable-runners.md)
