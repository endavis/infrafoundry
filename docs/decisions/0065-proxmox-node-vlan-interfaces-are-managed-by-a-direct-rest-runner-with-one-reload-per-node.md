---
title: "ADR-0065: Proxmox node VLAN interfaces are managed by a direct REST runner with one reload per node"
description: A direct runner manages Proxmox node VLAN interfaces, stages each node's changes, reloads once and refuses changes that could cut the node off.
date: 2027-01-02
audience:
  - contributors
tags:
  - adr
---

# ADR-0065: Proxmox node VLAN interfaces are managed by a direct REST runner with one reload per node

## Status

Accepted

## Context

The `proxmox` provider could not manage the VLAN interfaces of a node; its `network` type has no effect. A wrong change to a node's network can cut the node off. The Proxmox API stages network writes per node and applies them with one reload, reports staged changes of others, and refuses a second default gateway (measured on Proxmox VE 9.3.1, issue #2186).

In the source of `bpg/proxmox` v0.118.0, each create, update and delete of `proxmox_network_linux_vlan` is its own write and reload, without a check for changes staged by others.

## Decision

A direct runner, `ProxmoxNodeNetworkRunner` (tool `proxmox_node_network`, priority -20), manages the resource type `node_vlan` over the Proxmox API, as the other direct-API providers do ([ADR-0018](0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md), [ADR-0049](0049-proxmox-corosync-links-are-managed-additively-by-a-direct-runner-that-edits-corosyncconf-over-ssh.md)).

- For each node, in name order, the runner stages every change, reloads once, verifies, and only then goes to the next node.
- An apply is refused before the first write while any node in scope has staged changes, also when the diff is empty.
- Refused for all nodes before any write: deleting or re-addressing an interface that holds the node's own address, a corosync ring address or the address of the API URL; deleting an interface another one uses; an address another interface has; a node left with two default gateways, or with none where it has one.
- A staging error reverts the staged changes. Nothing is rolled back after a reload.
- An update sends the interface's static IPv6 address along, because the API drops it when it is omitted (measured on Proxmox VE 9.3.1).
- A matching interface is adopted with an empty plan, so there is no `import_id`. Only managed interfaces are deleted, and a changed identity deletes the old one as in [ADR-0064](0064-openmediavault-nfs-access-entries-are-managed-by-a-direct-json-rpc-runner.md).
- The runner is registered after the other Proxmox runners and Terraform, so that destroy removes the interfaces after their users.

## Rationale

A Terraform resource cannot reload once per node, and it cannot order the release of a default gateway before its new owner in every direction. An automatic rollback would need to reach the node, which is what a failed reload may have taken away.

## Consequences

- A failed reload is repaired on the node's console. The next plan compares with the node's network file, not with its running network, so it can show no difference.
- The API token needs `SDN.Audit` besides `Sys.Audit` and `Sys.Modify`, or the API hides the bridges.
- A change staged by someone between the check and the reload is applied too.
- A new address and a corosync link on it need two applies, and so does moving an address between nodes.
- Removing the provider's last resource needs `infra destroy`.

## Related Issues

- Issue #2186: manage vlan interfaces on proxmox nodes

## Related Documentation

- [Proxmox provider: Node VLAN interfaces](../providers/proxmox.md#node-vlan-interfaces)
- [Pluggable runners](../architecture/pluggable-runners.md)
