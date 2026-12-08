---
title: "ADR-0050: OpenWrt device SSH host keys are recorded in the config repo with explicit trust on first use"
description: foundry secrets host-keys records each OpenWrt device's SSH host key in the config repo, and every connection to the device checks it strictly.
date: 2026-12-08
audience:
  - contributors
tags:
  - adr
---

# ADR-0050: OpenWrt device SSH host keys are recorded in the config repo with explicit trust on first use

## Status
Accepted

## Context
The openwrt provider checks a device's SSH host key strictly against the controller's own known_hosts (ADR-0033). A device key reaches it only when an operator connects interactively once, so a second controller fails every plan with host key verification failed. Blueprint VMs avoid this because `foundry secrets host-keys` records their keys in the config repo (ADR-0032). Devices managed by the openwrt provider, several per environment (ADR-0035), had no such path (#1849).

## Decision
`foundry secrets host-keys` also records the ed25519 host key of every declared OpenWrt device in the environment's SOPS `secrets.yaml` under `ssh_host_keys.openwrt.<device>.ed25519_public` (`openwrt` for a flat configuration).

- **Narrow, explicit trust on first use:** the key is scanned with ssh-keyscan from the controller that runs the command, once, and only on an explicit invocation. This is the one exception to ADR-0033's no-trust-on-first-use rule; it is limited to this command, and nothing else accepts an unknown key. A recorded key is never replaced unless the device is named in `--regenerate`.
- **Pinned use:** with a recorded key every SSH connection to the device (the ansible runs, the doctor probe, the glinet.tailscale transport, the firmware host-key probe and the certificate install) uses StrictHostKeyChecking=yes, a pinned UserKnownHostsFile, GlobalKnownHostsFile=/dev/null and HostKeyAlias set to the settings address. Every controller with the config repo verifies the same key.
- **No recorded key:** behavior is unchanged and the controller's own known_hosts is used, so nothing breaks before the keys are recorded.
- **Mismatch:** the connection is refused and the message names the secrets path and the re-pin command, never the key.

## Rationale
The config repo is already the shared, encrypted place where VM host keys live, so a second controller needs no per-machine step. Trust on first use is accepted here because the operator runs the command deliberately from a controller that reaches the device, and the fingerprint is printed for checking. Falling back to the controller's known_hosts keeps existing setups working.

## Related Issues
- Issue #1849: record openwrt device ssh host keys in the config repo
- Issue #1588: check ssh host keys for package connections (ADR-0033)
- Issue #1581: pin pre-generated ssh host keys for VMs (ADR-0032)

## Related Documentation
- [OpenWrt Provider: SSH host keys](../providers/openwrt.md#ssh-host-keys)
- [Running InfraFoundry from More Than One Controller](../guides/multiple-controllers.md)
- [SSH Host Key Checking](../guides/ssh-host-key-checking.md)
- [ADR-0032: Blueprint VMs get pre-generated SSH host keys that scripts pin](0032-blueprint-vms-get-pre-generated-ssh-host-keys-that-scripts-pin.md)
- [ADR-0033: Package SSH connections check host keys against the operator's known_hosts](0033-package-ssh-connections-check-host-keys-against-the-operators-known-hosts.md)
- [ADR-0035: OpenWrt devices are provider instances, several per environment](0035-openwrt-devices-are-provider-instances-several-per-environment.md)
