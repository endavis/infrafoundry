---
title: "ADR-0056: Deployed management addresses change in place through a connect-address cutover"
description: A per-invocation --connect-address option and a fixed cutover order let a deployed device change its management address, with the Proxmox guest-address change reported in the plan
date: 2026-12-11
audience:
  - contributors
tags:
  - adr
---

# ADR-0056: Deployed management addresses change in place through a connect-address cutover

## Status

Accepted

## Context

Changing the management address of a deployed device does not work end to end (#1900). Four gaps show up:

- The configuration holds the new address while the device answers only at the old one, so every call of the run fails to connect. There is no way to say where to connect for one run.
- A Proxmox VM's configured address is rendered into its tags, so a changed address plans as a tag edit and the guest keeps its address. Nothing says so.
- Changing the address of the interface or LIF the connection goes through cuts the connection the apply is using.
- An empty `ipv4: {}` on an OPNsense interface assignment is read as "no address", and live addresses are not read in a form that detects a changed static address (#1902).

## Decision

1. **`--connect-address <provider-id>=<ip>`** on `infra plan` and `infra apply` (repeatable). It is a per-invocation, process-level registry (`core/connect_address.py`), set before any worker thread starts and read by leaf connection code. It is not a configuration field: a field committed to the config repository would be read by every controller and scheduled job and would have to be removed afterwards. The existing `INFRAFOUNDRY_ALLOW_ENV_OVERRIDE` redirect is not a fit either: it is primary-only, replaces the whole URL and a forgotten shell entry silently retargets later runs. Values must be IP literals. A provider id whose connection code does not honour the option is an error that names the follow-up, never ignored. OPNsense is the first supported provider.
2. **Ordering rule for a cutover:** writes at the old address with the management-address change last, then release the override, reconnect at the configured address, verify by polling, then finish address-bound objects (virtual IPs), finalization hooks and the HA sync at the new address.
3. **Guests by kind:** cloud-init VMs with a static address are redeployed (#1916); API-managed devices use their provider and this cutover (OPNsense first, the others as follow-ups); appliances with no API path are a documented redeploy.
4. **The plan reports a guest-address change** instead of hiding it in a tag change: the Terraform runner compares the IPv4 tags declared in the `.tf` files with those in state and prints a warning.
5. **OPNsense specifics:** a narrow `setAddress` controller action changes only `ipaddr` and `subnet` of a static IPv4 node, or `ipaddrv6` and `subnetv6` of a static IPv6 node (#1908) (including `lan` and `wan`); an absent or empty `ipv4`/`ipv6` means not managed (keep live), while `type: none` still clears; on an HA pair the backup is renumbered first.

Delivered in stages: the connect-address plumbing, the OPNsense connection and the Proxmox warning with the renumbering guide (#1900); the unmanaged-address fix (#1902); OPNsense in-place addressing and the cutover (#1903), extended to static IPv6 (#1908); MikroTik, whose cutover point is the first plan step that touches the management path, not the end of the run (#1913); AIQUM, connect only, where re-addressing is a redeploy (#1914); ONTAP (#1915); cloud-init VMs as a redeploy (#1916); QNAP, whose address write is its own last stage, sent once and confirmed at the configured `api_url` (#2138); the DHCP hosts of a renumbered subnet (#2000, see [ADR-0058](0058-dhcp-clients-of-a-renumbered-subnet-are-listed-in-the-plan-and-moved-by-an-opt-in-guest-restart.md)).

## Rationale

A command-line option cannot leak into later runs or other controllers, and unattended runs never need it because a renumber is an operator action. A registry avoids threading a parameter through the orchestrator, executor, runner, manager and service signatures, which are plugin contracts that may only change additively. Reporting the guest-address change costs one read-only `terraform show` and removes a silent failure mode.

## Consequences

- OPNsense releases the override mid-run and cuts over ([#1903](https://github.com/endavis/infrafoundry/issues/1903), see [OPNsense provider](../providers/opnsense.md#changing-the-management-address)). Cloud-init VMs have no cutover: re-addressing one is a redeploy, because `lifecycle.ignore_changes` on `network_data_file_id` ([#1876](https://github.com/endavis/infrafoundry/issues/1876)) keeps a changed network-data file from reaching an existing VM, and the plan warns about it ([#1916](https://github.com/endavis/infrafoundry/issues/1916)). A reboot through the Proxmox API was rejected: it would not regenerate the network data and would also need handling for the SSH host keys pinned by `secrets host-keys`.
- MikroTik splits the apply at the first step that touches the management path: steps before it run at the old address, then the override is released and the rest run at the configured `api_url` once `ip/address` shows the new address ([#1913](https://github.com/endavis/infrafoundry/issues/1913), see [MikroTik provider](../providers/mikrotik.md#changing-the-management-address)). Running every step at the old address would lose the connection on the delete of the old address. Routes (`ip.route`, [#1926](https://github.com/endavis/infrafoundry/issues/1926)) are created after the new address, and the deletion of an old route whose gateway lies in the old management subnet is the split point, so the old route and the old address go at the new address.
- ONTAP sends the cluster management LIF update as the last step and tolerates a lost response, since the address moves under the connection. The run then releases the override and polls the cluster-scope LIF listing at the configured `host` ([#1915](https://github.com/endavis/infrafoundry/issues/1915), see [ONTAP provider](../providers/ontap.md#changing-the-management-address)). While connecting by IP, the certificate is checked against the configured host name. Routes ([#1923](https://github.com/endavis/infrafoundry/issues/1923)) are created before the cluster LIF moves, after the node LIFs, and the old routes are deleted after the poll, at the new address.
- QNAP writes the management address in its own stage after every other step was written and read back, sends it once, treats a lost reply as possibly applied and polls the configured `api_url` until address, gateway and DNS server match ([#2138](https://github.com/endavis/infrafoundry/issues/2138), see [QNAP provider](../providers/qnap.md#changing-the-management-address)). A change it could not confirm is refused before the write.
- A new core module and an option on two commands are public surface; the option is additive.
- The Proxmox warning does not appear with `ip_tags: false`.
- AIQUM connects at the override for the whole run. It has no cutover because its REST API cannot change the appliance's own address; re-addressing is a redeploy, and the plan says so ([#1914](https://github.com/endavis/infrafoundry/issues/1914), see [AIQUM provider](../providers/aiqum.md#changing-the-address)).
- A blueprint input marked `guest_address` is recorded in the VM's state row at create time, and a later plan or apply warns when the configured value differs, since an address read only at first boot never reaches the existing guest ([#1928](https://github.com/endavis/infrafoundry/issues/1928), see [Renumbering Deployed Devices](../guides/renumbering.md#addresses-set-only-at-first-boot)). The warning needs one recorded apply first and stops after the apply that brings in the change.

- A device change on the interface the run connects through is refused, never cut over, with or without `--connect-address`; connect through another interface to make it ([#2147](https://github.com/endavis/infrafoundry/issues/2147), see [OPNsense provider](../providers/opnsense.md#interface-assignment-addresses)).

- Values recorded this way (`guest_address` and `recorded` inputs) are also handed to destroy-time handlers as `deployed_inputs`, so a handler can find what a package created under an address that has since changed ([#1954](https://github.com/endavis/infrafoundry/issues/1954), see [Renumbering Deployed Devices](../guides/renumbering.md#destroying-after-a-re-ip)).

## Related

- Issues #2147, #2138, #1900, #1902, #1903, #1904, #1908, #1913, #1914, #1915, #1916, #1923, #1926, #1928, #1954
- ADR-0014 (OPNsense direct API apply), ADR-0018, ADR-0024 (provider instances), ADR-0046
- Documentation: [Renumbering Deployed Devices](../guides/renumbering.md), [Proxmox Provider](../providers/proxmox.md), [CLI Reference](../usage/cli-reference.md)
