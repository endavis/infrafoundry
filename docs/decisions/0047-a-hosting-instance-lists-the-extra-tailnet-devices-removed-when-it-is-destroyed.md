---
title: "ADR-0047: A hosting instance lists the extra tailnet devices removed when it is destroyed"
description: An instance lists the extra tailnet devices it hosts, and destroy removes the offline ones
date: 2026-12-06
audience:
  - contributors
tags:
  - adr
---

# ADR-0047: A hosting instance lists the extra tailnet devices removed when it is destroyed

## Status

Accepted

## Context
A destroy removes the tailnet device of each instance whose `tailscale:` block uses OAuth (#1401, #1771). Devices an instance hosts but does not own, such as the Kubernetes operator and its proxies, are not in Terraform state and stay in the tailnet. Issue #1776 asks for them to be removed too.

## Decision
Add an optional `cleanup_devices` list to the instance `tailscale:` block, acted on only after a destroy deleted the instance.

- **Entry:** an exact `hostname` and a non-empty `tags` list, matched with the existing `device_matches` rule. No globs.
- **Offline only:** a matching device that is online, or whose online state is unknown, is skipped and reported. Online state is `connectedToControl`, falling back to `lastSeen` within 5 minutes. This is unverified against a live tailnet.
- **Shared plumbing:** the entries reuse the instance's OAuth credentials, the per-credential grouping, warn-only failures and the `remove_on_destroy` opt-out. An apply that replaces an instance ignores them.
- **Scope:** only instances the destroy actually deleted count, so `-r`, `-p` and `-P` scope the entries like the instance's own device.
- **Preview:** the interactive destroy confirmation lists the devices from configuration only, with no API call.
- **Blueprint:** `k3s-cluster` exposes `ts_cleanup_devices` and puts it on the control plane only.

## Rationale
The instance that hosts the devices already owns the credentials, the destroy hook and the opt-out, so a list on its block needs no new resource type, event, dependency or credential path. Exact matching and the offline-only rule keep a typo or a shared hostname from deleting a live device.

Alternatives rejected:

- **A `tailscale` device resource type.** It has no Terraform mapping and would need special cases in the executor, state and drift code.
- **A package-level setting.** Packages have no settings schema, and it would add a second credential path.
- **Glob or prefix matching.** One broad pattern could remove devices that belong to something else.

## Related Issues

- Issue #1776: remove a package's tailnet devices when it is destroyed
- Issue #1401: remove an instance's tailnet device when it is destroyed
- Issue #1771: remove the old tailnet device when apply replaces an instance

## Related Documentation

- [Tailscale provider: removing devices the instance hosts](../providers/tailscale.md#removing-devices-the-instance-hosts)
