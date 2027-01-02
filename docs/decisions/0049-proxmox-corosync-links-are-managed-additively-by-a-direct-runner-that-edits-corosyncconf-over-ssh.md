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
- Node join and leave stay manual. So did removing and re-addressing a link until #2187.
- The automated tests use fakes of the API and SSH. Re-address, removal and their failures were also tested on a throwaway three-node cluster (#2187).

## Update (#2187)

The default stays additive. Two opt-ins allow more, one link per run: `allow_readdress: true`
on a link, and `remove_links` (never link 0).

- **Remove and add, not an in-place change.** On a throwaway three-node cluster (corosync
  3.2.0), corosync ignored an address changed in place. Restarting corosync node by node
  applied it, but each node left the cluster for a moment. Removing the link and adding it
  again, in two writes, needed no restart and all nodes stayed members. Copying the backup
  back is an in-place change too, so it does not repair a wrong address. After an ignored
  change the nodes also keep the old `config_version`, which is how the guard notices it.
- **Guard.** Before each write, every node must run the file's `config_version`, have every
  other link connected and running the file's address, and the cluster must be quorate. The
  link must be gone everywhere before it is added again. Between the writes the guard is
  polled; on a timeout the second write does not happen. Output that cannot be read counts as
  not ready.
- **Offline nodes** refuse any run with changes, plain additions included: such a node cannot
  rejoin after a version change.
- **HA** gives a warning, not a refusal: the guard requires another working link.

## Related Issues

- Issue #1830: manage proxmox corosync links declaratively
- Issue #2187: change the addresses of a proxmox corosync link
- Issue #2189: adopt existing proxmox storages and move them to another server address (reuses the SSH helper)

## Related Documentation

- [Proxmox provider: Corosync links](../providers/proxmox.md#corosync-links)
- [Pluggable runners](../architecture/pluggable-runners.md)
