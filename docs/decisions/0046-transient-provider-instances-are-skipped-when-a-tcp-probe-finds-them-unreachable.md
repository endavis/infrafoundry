---
title: "ADR-0046: Transient provider instances are skipped when a TCP probe finds them unreachable"
description: An opt-in transient instance whose SSH endpoint fails a TCP connect probe is skipped and reported as not checked, and --strict turns the skip into an error
date: 2026-12-05
audience:
  - contributors
tags:
  - adr
---

# ADR-0046: Transient provider instances are skipped when a TCP probe finds them unreachable

## Status
Accepted

## Context
An OpenWrt device such as a travel router is often off or away. One unreachable device made `infra plan`, `infra apply` and `infra drift detect` fail, which blocks the rest of the environment (issue #1753).

## Decision
A provider instance is marked `transient: true` in its own entry (OpenWrt only for now; a provider joins by implementing a `reachability_endpoint` hook and being listed in `TRANSIENT_PROVIDERS`). Before any runner work on a transient instance, a TCP connect to its SSH endpoint decides whether it is offline. A name that does not resolve, a refused connection, a timeout and a missing route count as offline. The instance is then skipped with a warning and a summary line, and the run carries on. A skipped instance has no state rows written and drift reports it as "not checked", never in sync. `--strict` on plan, apply, drift detect and `provider openwrt upgrade` raises an error instead. A dry run does not probe. A non-transient instance never takes this path.

## Rationale
- **A probe, not parsing Ansible output.** Ansible reports host-key and authentication failures as `unreachable` too, so classifying its error text would hide failures that must stay loud. The TCP connect succeeds before the SSH layer, so those failures still fail the run.
- **One probe in front of every command.** It also covers the web-RPC firmware upgrade, which does not go through Ansible.
- **Skipped means not checked.** Writing rows or reporting "in sync" for a device nobody looked at would be wrong.
- **Limitation:** a device that passes the probe and then drops mid-run fails the run as before.

## Related Issues
- Issue #1753: skip unreachable transient devices instead of aborting the run

## Related Documentation
- [OpenWrt provider: Transient devices](../providers/openwrt.md#transient-devices)
- [ADR-0035: OpenWrt devices are provider instances](0035-openwrt-devices-are-provider-instances-several-per-environment.md)
