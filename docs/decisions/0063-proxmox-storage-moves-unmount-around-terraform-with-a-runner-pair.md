---
title: "ADR-0063: Proxmox storage moves unmount around Terraform with a runner pair"
description: A runner pair disables and unmounts NFS and CIFS storages before Terraform replaces them and checks the mounts afterwards.
date: 2027-01-02
audience:
  - contributors
tags:
  - adr
---

# ADR-0063: Proxmox storage moves unmount around Terraform with a runner pair

## Status

Accepted

## Context

Proxmox fixes the server and export or share of an NFS or CIFS storage at creation, so a change is a delete and a create. Deleting the entry leaves the mount on every node: on a Proxmox VE 9.3.1 cluster, adding the same name with another address then stacked a second mount (NFSv3) or kept the old one (NFSv4). `pvestatd` mounts an enabled storage by itself, so an unmount only holds while the storage is disabled (issue #2189).

## Decision

Terraform keeps creating, replacing and deleting the storage entry. Two runners surround it.

- `ProxmoxStorageRunner` (tool `proxmox_storage`, priority -10) refuses a storage that guests use or a node in scope that is offline, then disables the old entry through the API and unmounts it over SSH (the helper of [ADR-0049](0049-proxmox-corosync-links-are-managed-additively-by-a-direct-runner-that-edits-corosyncconf-over-ssh.md)). A failure enables again what the run disabled. It never forces or lazily unmounts.
- Before the first write it mounts each new NFS source read-only on a temporary directory of every node that will use it. Terraform deletes the old entry before it creates the new one, and a create against a server that does not answer failed on a live cluster, leaving no storage. A real mount is used instead of `GET nodes/<node>/scan/nfs`, whose list (`showmount`) also shows exports the node may not mount. CIFS is not tried, because it needs the password. With NFSv4 and the old mount active, the kernel may reuse the old connection, so the trial can miss a missing permission.
- `ProxmoxStorageVerifyRunner` (tool `proxmox_storage_verify`, priority 20) checks that every node mounts the declared source exactly once at the declared server's address. On destroy it does the unmount, after Terraform removed the entry.
- Changes and removals are found from the state rows and the live entries, and only for the fields that make Terraform replace the storage.

Two runners are needed because plan and apply sort by priority while destroy walks the registration order.

## Rationale

The change is one Terraform cannot express: a write outside Terraform that Terraform must complete. A `terraform_data` destroy provisioner was rejected: it would run between delete and create, but Terraform does not run it once the block is removed from the config, so removals would not be covered.

## Consequences

- If Terraform fails after the unmount, the storage stays disabled until the next apply or `pvesm set <storage> --disable 0`.
- An address removed by hand with `terraform state rm` is not covered; the second runner reports a storage that should be gone but still exists.
- The apply and destroy of these storages need SSH to every node.
- NFS moves, removals, destroy and the recoveries were verified on a live 3-node test cluster with NFSv3 and NFSv4; CIFS was not.

## Related Issues

- Issue #2189: adopt existing proxmox storages and move them to another server address

## Related Documentation

- [Proxmox provider: Storage](../providers/proxmox.md#storage)
- [Pluggable runners](../architecture/pluggable-runners.md)
