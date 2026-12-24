---
title: "ADR-0059: OPNsense major release upgrades are an operator command that snapshots first"
description: A major OPNsense release upgrade runs from a provider command, not apply, holds the environment lock, takes a snapshot first and upgrades an HA backup before its primary.
date: 2026-12-24
audience:
  - contributors
tags:
  - adr
---

# ADR-0059: OPNsense major release upgrades are an operator command that snapshots first

## Status

Accepted

## Context

OPNsense releases a new major series about twice a year, and a firewall on the previous series stops getting fixes. The provider already applies a pending minor update during `infra apply` when `system.firmware` sets `update: true` ([ADR-0014](0014-opnsense-direct-api-apply-mechanism.md) covers the direct API runner; #1452 added the minor update). A major upgrade is different: it reinstalls the base system, reboots the firewall (possibly more than once), can change endpoints the provider calls, and cuts the traffic the operator may be using to run the command. Issue #2107 asks for a supported way to do it. The other device upgrades (GL.iNet [ADR-0036](0036-glinet-firmware-is-upgraded-through-the-vendor-online-upgrade-by-a-provider-command.md), MikroTik [ADR-0037](0037-mikrotik-routeros-is-upgraded-to-the-latest-release-of-a-channel-by-a-provider-command.md), QNAP [ADR-0038](0038-qnap-switches-are-managed-over-the-web-uis-json-api-with-firmware-upgraded-by-a-provider-command.md)) each run from a provider command, not from apply. Several firewalls per environment, with HA pairs, are covered by [ADR-0024](0024-opnsense-firewalls-are-provider-instances-several-per-environment.md).

## Decision

1. **The upgrade is an operator command, never part of apply.** `foundry provider opnsense upgrade --env <env> --series <X.Y> [--firewall <name>] [--dry-run] [--no-snapshot] [--timeout <s>] [--lock-timeout <s>] [--yes]`. `infra apply` never starts a major upgrade.
2. **It holds the environment lock for the whole run and checks read-only first.** Every firewall is checked and every reason to refuse is collected, so `--dry-run` reports them all and exits 1 when anything is refused. Nothing is written before the single confirmation.
3. **A snapshot is required first.** The command creates a snapshot named `infrafoundry-pre-<X_Y>-<timestamp>` and confirms it through `search` before starting the upgrade. A box without snapshot support is refused unless `--no-snapshot` is given. Rolling back means activating the snapshot and rebooting, which is not tested live; the error message of a failed upgrade names the snapshot and says so.
4. **The box must already be on its latest minor release.** A pending minor update is refused with advice to run it first, so the major upgrade starts from a known state. A pending reboot, a check error and an offer of a different series are refused too.
5. **HA pairs are upgraded in a fixed order.** The backup is upgraded completely, then the primary. Unpaired firewalls follow. A failure stops the run and names the firewalls that were not touched. With `--firewall`, a primary is refused while its backup is not on the target series.
6. **Success is a reached series, then an endpoint check.** The wait loop of the minor update is reused with a series predicate and a larger idle limit, because the final version is not known beforehand and the box can reboot more than once. After the version is verified, the endpoints of the firewall's own resource types are checked against the new release; an error there exits non-zero with "the upgrade succeeded, but ...".
7. **Two shapes come from live runs, not the specs.** The bundled `opnsense-openapi` specs of 26.1 and 26.7 list `core/firmware/upgrade` and the `core/snapshots/*` controller but not the `snapshots/add` payload or the `isSupported` reply. Both were verified live: `add` takes `{"name": ...}` (on 26.1.11_10 and 26.7.7) and `isSupported` answers `{"supported": <bool>}`. The command fails closed: a snapshot only counts once `search` lists it, and a missing `supported` key means unsupported.
8. **The provider is registered as an `infrafoundry.providers` entry point.** Only the `foundry provider` command group is fed by entry points, so `register()` and `register_cli()` are added (as for QNAP); the orchestrator keeps registering `OPNsenseProvider` in `cli/main.py`.

## Rationale

- **Upgrade during apply:** rejected. A reboot cuts traffic and the operator must choose the moment, as for the other devices.
- **Trusting the snapshot reply:** rejected. The snapshot is the only rollback point, and `search` proves that it exists before the upgrade starts.
- **Upgrading the primary first:** rejected. A failed backup is recoverable without touching the active node.

## Related Issues

- [#2107](https://github.com/endavis/infrafoundry/issues/2107) upgrade OPNsense to a new major release
- [#1452](https://github.com/endavis/infrafoundry/issues/1452) OPNsense minor firmware update

## Related Documentation

- [OPNsense provider](../providers/opnsense.md)
- [OPNsense resource coverage](../development/opnsense-resource-coverage.md)
- [CLI reference](../usage/cli-reference.md#provider-opnsense-upgrade)
