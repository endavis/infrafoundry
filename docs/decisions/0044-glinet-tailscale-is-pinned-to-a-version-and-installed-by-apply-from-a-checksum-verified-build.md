---
title: "ADR-0044: GL.iNet Tailscale is pinned to a version and installed by apply from a checksum-verified build"
description: A glinet.tailscale resource pins the Tailscale version of a GL.iNet router, and apply installs a build verified against three checksums with a rollback
date: 2026-12-04
audience:
  - contributors
tags:
  - adr
---

# ADR-0044: GL.iNet Tailscale is pinned to a version and installed by apply from a checksum-verified build

## Status
Accepted

## Context
Issue #1742 asks that the Tailscale version of a GL.iNet router can be pinned from the YAML. The vendor firmware bundles a Tailscale build that lags the releases, and a firmware upgrade can change it. ADR-0036 decided that `apply` never changes a device's software: the firmware upgrade is a provider command. A Tailscale build is different. It is a single binary the controller can verify before any write, a swap is atomic and reversible, and a version difference is exactly what a declarative plan should show. Installing a third-party binary into a router's network daemon from `apply` is a supply-chain trust decision, so it is recorded here.

## Decision
A `glinet.tailscale` resource declares a `version` (`X.Y.Z`) and an optional `sha256`. A device may have at most one. It is not a UCI object, so it stays out of the generated playbook and plugs into `OpenWrtAnsibleRunner` through duck-typed provider hooks (`tailscale_plan`, `tailscale_apply`, `tailscale_destroy_outcomes`), like `glinet.firmware`.

- **Source: the published tiny (UPX) builds of `admonstrator/glinet-tailscale-updater`** (MIT licence). Tag `v<version>`, one combined `tailscaled-linux-<arch>` asset per architecture. It covers every GL.iNet architecture and needs no host tool such as `upx` and no new dependency.
- **Triple checksum, checked on the controller before any write.** The download's SHA-256 must equal the `checksums.txt` entry, the digest GitHub reports for the asset, and the declared `sha256` when one is set. The plan prints the checksum so it can be pinned.
- **`apply` installs, after a successful ansible pass**, one device at a time (a module-level lock, since `apply_parallel` can run several devices). It runs a read-only probe, downloads and verifies, streams the build over SSH stdin to `/tmp/infrafoundry-tailscale/`, launches an install script detached and polls a status file over fresh SSH connections, tolerating disconnects until a deadline. A detached script survives a `tailscaled` restart that cuts an SSH session running over the tailnet.
- **The script re-checks the checksum and size, checks free flash, checks that the staged build reports the declared version, keeps a backup, swaps atomically, restarts Tailscale and verifies the version and the running daemon.** On any failure it restores the backup and exits with a distinct code (30 to 36).
- **Identity is never touched.** `/etc/tailscale`, `/etc/config/tailscale` and `/etc/sysupgrade.conf` are not edited and `tailscale up` never runs, so the node keeps its state, identity and tags.
- **SSH keeps strict host-key checking** under the settings address, the same as every other SSH call of the provider.
- **State.** Apply records `update` for a managed row and `create` for an unmanaged one. A resource removed from the YAML has its row released and the device is not touched. Destroy records `delete` and leaves the binary.
- **Firmware-upgrade survival is not guaranteed.** `sysupgrade.conf` is not edited; a reverted version shows up in the next plan or drift run and `apply` restores it.

## Rationale
The controller can verify a download before the router sees a byte, and the install can roll back by itself, so this is the one piece of software `apply` can change without an unrecoverable step. The updater project's builds are the only source found that covers all GL.iNet architectures at a size that fits the router's flash.

Alternatives rejected:

- **The official static tarball.** Two binaries, about 50 MB unpacked, which does not fit a router with about 31 MB free without UPX compression on the host.
- **Compressing on the controller.** It needs `upx` on the host, a new tool.
- **Installing from the provider command like the firmware.** A version difference is a real change a plan should count, and a pin that needs a separate command would drift silently.
- **Editing `sysupgrade.conf` to keep the binary.** It changes the router's backup set and was not verified to survive an upgrade.

## Related Issues

- Issue #1742: pin the Tailscale version of GL.iNet routers
- Issue #1746: manage Tailscale SSH on GL.iNet routers. The same resource gains an optional `ssh` field; `version` becomes optional, and turning SSH off over the tailnet is refused without `confirm_management_change`.
- Issue #1655: GL.iNet firmware (ADR-0036)

## Related Documentation

- [OpenWrt provider: GL.iNet Tailscale version](../providers/openwrt.md#glinet-tailscale-version)
- [ADR-0036: GL.iNet firmware is upgraded through the vendor online upgrade by a provider command](0036-glinet-firmware-is-upgraded-through-the-vendor-online-upgrade-by-a-provider-command.md)
- [ADR-0035: OpenWrt devices are provider instances](0035-openwrt-devices-are-provider-instances-several-per-environment.md)
