---
title: "ADR-0061: OPNsense runs the FreeBSD software watchdog, installed over SSH"
description: OPNsense firewalls can run the FreeBSD software watchdog, configured as the opt-in system.watchdog singleton and installed as two files over SSH.
date: 2026-12-25
audience:
  - contributors
tags:
  - adr
---

# ADR-0061: OPNsense runs the FreeBSD software watchdog, installed over SSH

## Status

Accepted

## Context

An OPNsense firewall can hang so that its kernel keeps running while every program that touches the disk is stuck. It still answers ping and forwards traffic, but DHCP, DNS, SSH, the web GUI and VPN daemons stop until someone power-cycles it (issue #2123). FreeBSD ships `watchdogd`, which can arm a kernel software timer that panics the machine, so it reboots. OPNsense leaves it off and has no GUI or API setting for it.

A feasibility test on a test firewall VM (OPNsense 26.7, FreeBSD 15.1, disk frozen from the hypervisor) found:

- `--softtimeout-action` is accepted but ignored. The soft timer runs the pre-timeout action, which defaults to `log`, so the timer only logged. Setting `--pretimeout-action` as well makes the timer panic.
- With both actions set to `log,printf,panic`, `-t 30 -s 5` and a check that writes and syncs a file, the frozen disk produced `panic: watchdog soft-timeout, WD_SOFT_PANIC set` and the firewall rebooted. A healthy disk did not fire it, and stopping `watchdogd` disarmed it.
- The crash dump did not block the reboot: with the dump device frozen too, the dump gave up after 30 seconds and the reset ran.
- On a UFS root over an ATA disk the filesystem panics by itself after about 150 seconds, which looks like a working watchdog but is not.

The finished resource was then run on the same test firewall: with the disk frozen it rebooted the firewall after 59 seconds (timeout 60), and it did not fire during normal running, a normal reboot, a full disk or a pause of the VM.

Not tested: a ZFS root, real NVMe hardware, and a hang of the kernel itself.

## Decision

Add an opt-in singleton resource type, `system.watchdog`, to the OPNsense provider. It is the first OPNsense resource whose whole state is files outside `config.xml`, managed over SSH, and the first singleton that is removed together with its YAML.

- **Software timer, not a hardware driver.** Hardware watchdog drivers do not cover every chipset. The software timer is portable. A hardware mode may be added later.
- **Both timer actions are always set** (`--softtimeout-action` and `--pretimeout-action`, both `log,printf,panic`), because FreeBSD ignores the first one. A unit test pins the generated flags.
- **Two root-owned files**, each starting with a "Managed by InfraFoundry (system.watchdog)" marker: `/usr/local/sbin/infrafoundry-watchdog-check` (0755) and `/etc/rc.conf.d/watchdogd` (0644). The rc file sets only `watchdogd_*` variables, empties `watchdogd_timeout` and `watchdogd_shutdown_timeout`, and turns the service off when the check script is missing, so an update that removes the script cannot cause a boot loop.
- **The check does real I/O.** It overwrites a probe file in place and syncs it with `/usr/bin/fsync`, so a stalled disk makes it hang and a failing drive makes it exit 1. A full disk, an exceeded quota and a read-only filesystem count as healthy, because a reboot does not fix them. Any other failure fires the timer.
- **Apply proves the check first.** It writes the script, runs it once and requires exit 0 before the rc file is written or the service touched. A check that fails would otherwise reboot the firewall in a loop.
- **Every SSH failure raises.** Plan and apply never report "no changes" for a firewall that could not be read; `OSError` and timeouts are turned into `RuntimeError` so the runner does not treat a failed login as a firewall that is down.
- **Removal needs an opt-in.** The manager declares `DELETE_SCOPE = "managed_set"`, so removing the block, `enabled: false` or `infra destroy` stops the service, confirms no `watchdogd` runs, then deletes the files that carry the marker. Unmarked files are kept with a warning.
- **Per node.** HA sync carries `config.xml`, not these files, so each firewall declares its own block through the existing `firewall:` selector.

## Rationale

The software timer is the only mode that works on every machine, and the feasibility test showed it reboots a firewall whose disk is stalled even when the crash dump cannot be written. Setting both actions is a workaround for a FreeBSD behaviour that the test measured. Requiring the marker before a delete means a file an operator wrote is never removed. Ordering the type last in the dispatch table arms the timer only after the rest of the run succeeded.

## Consequences

- The firewall needs SSH key access as root (`ssh_host`, `ssh_user`, `ssh_key`), which every other type except interface assignments and the Kea lease check did not need.
- A disk stalled for longer than the timeout reboots a firewall that might have recovered. On an HA pair with shared storage both nodes can reboot together.
- It does not help when the kernel itself hangs.
- Whether the files survive an OPNsense update, and the behaviour on a ZFS root and on real NVMe hardware, are not yet verified.

## Related Documentation

- [OPNsense provider: Software watchdog](../providers/opnsense.md#software-watchdog)
- [OPNsense resource coverage](../development/opnsense-resource-coverage.md)
- [ADR-0014: OPNsense Direct-API Apply Mechanism](0014-opnsense-direct-api-apply-mechanism.md)
- Issue [#2123](https://github.com/endavis/infrafoundry/issues/2123)
