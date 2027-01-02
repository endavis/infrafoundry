---
title: "ADR-0066: Proxmox node addresses are managed by a direct runner that restarts cluster services over SSH"
description: A direct runner manages the address a Proxmox node uses for itself, one node at a time, restarting the cluster services over SSH and verifying each node.
date: 2027-01-02
audience:
  - contributors
tags:
  - adr
---

# ADR-0066: Proxmox node addresses are managed by a direct runner that restarts cluster services over SSH

## Status

Accepted

## Context

A Proxmox node finds its own address by looking up its host name, normally in `/etc/hosts`, and the cluster publishes that address to the other nodes. InfraFoundry did not manage this entry, so after a node moved to another network the cluster kept the old address.

Done by hand on a throwaway three-node cluster (Proxmox VE 9.3.1, issue #2188): the edit alone has no effect; restarting `pve-cluster` makes the cluster publish the new address; the node's certificate keeps naming the old address until `pvecm updatecerts --force` and a `pveproxy` restart.

## Decision

A direct runner, `ProxmoxNodeAddressRunner` (tool `proxmox_node_address`, priority -5), manages the resource type `node_address`.

- Three resumable steps per node (`hosts`, `publish`, `certificate`); only what is missing is planned.
- The hosts file is written over the API with its digest. Only the address on the node's own line changes.
- SSH is used only to restart the services.
- One node at a time. Everything that cannot be read is a refusal before the first write, and the next node starts only after the current one is verified.
- Nothing is rolled back. The next apply does what is missing.
- A run that reissued a certificate ends only when the other nodes no longer use their cached copy of the old one. Each `pveproxy` worker refreshes its cache at most once a minute (read in `PVE/CertCache.pm`), and the runners that follow would otherwise get HTTP 596.
- Removal and destroy change nothing on the node.
- The runner has its own place in the order and shares its base class with the node VLAN runner ([ADR-0065](0065-proxmox-node-vlan-interfaces-are-managed-by-a-direct-rest-runner-with-one-reload-per-node.md)).

## Rationale

The change needs service restarts in a fixed order with checks in between, which Terraform does not do. The `proxmox_virtual_environment_hosts` resource of `bpg/proxmox` v0.118.0 was rejected: its schema (read with `terraform providers schema`) has only `entry` blocks with `address` and `hostnames`, with no field for comments, a restart or the certificate. That it rewrites the whole file is inferred from that schema.

A shared runner with `node_vlan` was rejected: that one runs before the corosync runner, and a refusal of one type would block the other.

## Consequences

- An apply restarts `pve-cluster` and `pveproxy` on the changed nodes and needs SSH to all of them and to a second node.
- If `pveproxy` fails to restart after the certificate was reissued, the next plan is empty; the error says what to run.
- IPv4 and clusters only.
- A separate `pveproxy-ssl.pem` is not touched.

## Related Issues

- Issue #2188: manage the address a proxmox node uses for itself

## Related Documentation

- [Proxmox provider: Node address](../providers/proxmox.md#node-address)
- [Pluggable runners](../architecture/pluggable-runners.md)
