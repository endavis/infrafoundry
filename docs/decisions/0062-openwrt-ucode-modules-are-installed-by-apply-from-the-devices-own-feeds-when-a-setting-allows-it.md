---
title: "ADR-0062: OpenWrt ucode modules are installed by apply from the device's own feeds when a setting allows it"
description: Apply can install the missing ucode-mod-fs, ucode-mod-uci and ucode-mod-ubus packages with opkg, only when install_ucode_modules is on, and asks again after the install.
date: 2026-12-30
audience:
  - contributors
tags:
  - adr
---

# ADR-0062: OpenWrt ucode modules are installed by apply from the device's own feeds when a setting allows it

## Status

Accepted

## Context

The `community.openwrt` modules and InfraFoundry's handover script import the ucode modules `fs`, `uci` and `ubus`. A router that has `ucode` but not these modules fails at the first task (issue #2143). Which file needs which module: `fs` for every collection module and the file helpers, `uci` for the collection's `uci` module and the handover script, `ubus` for the handover script only. A check pass needs `fs` and `uci`, a real run needs all three.

Measured on a real router: `ucode -e "0;"` exits 0, importing `math` exits 0, and importing `fs`, `uci` or `ubus` exits 255 while the packages are absent. `opkg` supports `--nodeps`. `opkg install --nodeps` installed exactly the three packages on that router.

## Decision

- **One read-only probe.** `providers/openwrt/ucode_modules.py` holds a shell fragment that checks which of the three modules load and whether `opkg` exists. `infra doctor`, plan, apply, drift and destroy use it. A device without `ucode`, a failing probe or an unreachable device report nothing, so the run goes on as before. It runs only when the rendered run has the generic UCI block.
- **A setting, off by default.** `provider_settings.openwrt.install_ucode_modules` (a strict boolean, a shared default that a device entry overrides) lets apply install the missing packages. Installing vendor-feed packages is a trust decision like ADR-0044 and ADR-0061, so it is opt-in.
- **A fixed, minimal install.** Only `ucode-mod-fs`, `ucode-mod-uci` and `ucode-mod-ubus`, only the missing ones: `opkg list-installed`, `opkg update`, `opkg install --nodeps`, then the probe again. An installed package whose module does not load stops the run, because an install could upgrade it. Nothing is upgraded, removed or forced. A device without `opkg` fails with an error naming the packages.
- **Install after the first yes, then ask again, in the same run.** Plan succeeds with `has_changes`, lists `install package: ...` and says the UCI changes cannot be previewed yet; the packages are in the plan fingerprint. After the executor verified the approved plan it installs exactly the approved packages, plans again, shows the real plan and asks a second time. A no leaves the packages and changes nothing else. With `--auto-approve`, apply installs, runs the check pass and its refusals, then writes. Stopping after the install was rejected because it breaks the same-run goal; the second question gives the same protection.
- **Drift and destroy never install.** Drift returns a failed check naming the packages. Destroy fails before any write.
- **A runner contract.** `PlanResult.prerequisites` and the runner method `install_prerequisites` carry this; a runner that returns no `prerequisites` behaves as before.

## Rationale

The probe reads the device the same way the run will use the modules, so doctor and apply agree. Keeping the install behind a setting and to three fixed names means no run changes a device's software unless the operator said so. Asking again is cheap and shows the diff that could not be shown before.

## Consequences

- A firmware upgrade can remove the packages; the next run notices and installs them again, or reports them with the setting off.
- An answered apply on a device missing the modules asks twice.
- Not tested on a device: `--auto-approve` with an install, a failed install, and a firmware upgrade that removes the packages.

## Related Issues

- Issue #2143: install the ucode modules openwrt resources need

## Related Documentation

- [OpenWrt provider: ucode modules](../providers/openwrt.md#ucode-modules)
- [CLI reference: What was approved is applied](../usage/cli-reference.md#what-was-approved-is-applied)
- [Implementing runners: Prerequisites](../development/implementing-runners.md#prerequisites)
- [ADR-0023](0023-infra-plan-runs-providers-offline-validation-live-checks-stay-in-infra-doctor.md)
- [ADR-0028](0028-openwrt-devices-are-managed-through-generated-communityopenwrt-playbooks-with-ubus-apply-rollback.md)
- [ADR-0044](0044-glinet-tailscale-is-pinned-to-a-version-and-installed-by-apply-from-a-checksum-verified-build.md)
- [ADR-0061](0061-opnsense-runs-the-freebsd-software-watchdog-installed-over-ssh.md)
