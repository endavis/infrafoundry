---
title: "ADR-0064: OpenMediaVault NFS access entries are managed by a direct JSON-RPC runner"
description: A direct JSON-RPC runner manages OpenMediaVault NFS access entries, updates them in place and deploys only from a clean state.
date: 2027-01-02
audience:
  - contributors
tags:
  - adr
---

# ADR-0064: OpenMediaVault NFS access entries are managed by a direct JSON-RPC runner

## Status

Accepted

## Context

The `omv` provider only installed certificates ([ADR-0040](0040-per-device-lets-encrypt-certificates-are-issued-by-infrafoundry-over-acme-with-cloudflare-dns-01-and-installed-through-an-optional-provider-hook.md)). The NFS access entries of an OpenMediaVault NAS, one per shared folder and client, were edited by hand. OpenMediaVault stores changes as pending until `Config.applyChanges` deploys them, exports each entry with `fsid=<entry uuid>`, and rewrites `/etc/exports` and restarts the NFS server when it deploys the `nfs` module (issue #2190).

## Decision

A direct runner, `OmvRpcRunner` (tool `omv_rpc`, priority -10), manages the resource type `nfs_share` over JSON-RPC, as the other direct-API providers do ([ADR-0018](0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)).

- The identity is (shared folder name, client). Declared clients are IPv4 or IPv6 networks or addresses in canonical text; live entries of any other form are listed and never changed.
- An existing entry is updated in place, so its uuid and `fsid` stay.
- A changed `client` or `shared_folder` creates the new entry and then deletes the old managed one, also in a targeted or add-only run, unless another resource declares the old identity. The state row is overwritten after the apply, so a skipped delete would leave the old access open and unmanaged. Only managed entries are ever deleted.
- An apply is refused before the first write while the NAS holds pending changes, and also without writes when `nfs`, `avahi` or `fstab` is pending. A plan only warns.
- The run deploys once with `modules: []`: the first entry of a folder also marks `fstab`, `monit`, `quota` and `collectd` (OpenMediaVault 8.11), and a missed module would block the next run. The clean check in the same session is what keeps other changes out.
- `Config.revertChanges` is never called, because it reverts everything, including changes made by others.

## Rationale

Terraform has no maintained resource for these entries. Deleting and creating an entry on every change would give it a new `fsid` and break mounts. Deploying with pending changes of others would apply work they had not finished.

## Consequences

- Every deploy of the `nfs` module restarts the NFS server.
- A change someone else stores between the clean check and the deploy is deployed too.
- After a failed run the stored writes stay pending until they are applied or reverted in the web UI.
- The NAS reports no connected clients, so a removal only warns.
- Verified on a test NAS with OpenMediaVault 8.11: adoption, create, in-place update, changed client, removal, destroy, the refusals, IPv6, and clients writing during a deploy.

## Related Issues

- Issue #2190: manage nfs share access on openmediavault

## Related Documentation

- [OpenMediaVault provider: NFS access](../providers/omv.md#nfs-access)
- [Pluggable runners](../architecture/pluggable-runners.md)
