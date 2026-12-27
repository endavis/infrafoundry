---
title: "ADR-0058: DHCP clients of a renumbered subnet are listed in the plan and moved by an opt-in guest restart"
description: A renumbered Kea DHCPv4 subnet lists its clients in the plan, optionally reboots their Proxmox guests after the apply, and checks the leases afterwards.
date: 2026-12-17
audience:
  - contributors
tags:
  - adr
---

# ADR-0058: DHCP clients of a renumbered subnet are listed in the plan and moved by an opt-in guest restart

## Status

Accepted

## Context

Renumbering a Kea DHCPv4 subnet deletes the old subnet and adds a new one on the same interface. The hosts that held a lease on the old subnet keep their old address until they rebind, which is up to the subnet's `valid_lifetime` (Kea's default is 4000 s). Hosts that have a reservation in the new subnet therefore stay unreachable at their reserved address for that long. The findings that led here, written generically from a staged renumber of a production firewall:

1. The plan said nothing about the leases that the delete would orphan.
2. Hosts with a long lease took the new reservation only after the old lease ran out.
3. Some reservations were missing from the lease table after the apply, with a cause that is not known. Two causes are unverified: an interface reconfigure on the firewall restarting Kea in the middle of the apply, and subnet IDs being renumbered when subnets are deleted and added again. The second is now explained (#2105): OPNsense firmware before 26.7.2 numbers Kea subnets by position, so a delete shifts the IDs of the other subnets and their leases keep the old ID. OPNsense 26.7.2 stores the IDs in the model (opnsense/core#10659, PR #10664); 26.1.x and 26.7.0 to 26.7.1 still number by position.
4. A guest on the hypervisor could have been rebooted to take its new lease at once, but nothing tied the two providers together.

The Kea reconfigure itself is not the cause of a window: all six Kea apply managers declare `FINALIZATION_HOOK = "kea_reconfigure"`, and `OPNsenseDirectRunner.apply` fires that hook once, after the delete phase, the forward pass and the cutover. Until then Kea keeps serving its old configuration.

## Decision

Use three of the four options together, with the restart opt-in for each subnet:

- **List the clients (always on).** When a subnet's CIDR changes, `infra plan` and `infra apply` print the live leases and reservations on the old subnet, plus the lifetime within which they rebind. A CIDR change is a planned delete plus a planned add. The old subnet is paired with the new entry by resource name through the managed rows (the CIDR the entry was last applied with), and for a renamed entry by a shared declared `interface`, only when unambiguous (#2133, [ADR-0018](0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)). The live `interface` is not needed: a subnet written without one returns none. The listing is shown when a lease exists or the flag is set.
- **Restart the guests (opt-in).** `restart_guests_on_renumber: true` on the new `kea.dhcp4.subnets` entry makes the apply, once every provider has applied, reboot the running Proxmox guests whose NIC MAC held a lease on the old subnet and has a Kea reservation; a lease MAC is client-claimed and a spoofed one must not reboot an unrelated guest. The reservation MACs are those the YAML reservations declare, normalized like lease MACs, so the plan and the delete phase of the apply name the same set; the live reservations of the old subnet are already deleted by then (#2133). A flagged entry that cannot be paired gets a warning that the flag has no effect. It then polls the leases until each rebooted guest holds its reservation, or until 300 s pass. The key is never sent to the box.
- **Lower the lifetime first (documented, no code).** One apply that lowers `valid_lifetime`, a wait of one old lifetime, the renumber, then the old value again. It is the only bound that also covers hosts that are not Proxmox guests.
- **Check the leases after the apply.** After any apply that changed Kea DHCPv4 subnets or reservations, active leases are compared with the reservations and a warning is emitted for a reserved MAC that holds only other addresses, or a MAC from a renumbered subnet that has no lease at its reservation yet. It warns only and never reboots a host on an unchanged subnet.

The cross-provider part lives in the orchestrator layer, in `core/dhcp_clients.py`, called from `ApplyOrchestrator.apply` after the providers apply. The OPNsense managers and runner report the moved clients in `ApplyResult` (`moved_dhcp_clients`, `dhcp_lease_check`). Two optional, additive `ProviderBase` hooks connect the providers: `restart_dhcp_guests` (Proxmox) and `dhcp_lease_mismatches` (OPNsense). No provider imports another.

- **Reconcile the lease subnet IDs (#2105).** With Kea DHCPv4 subnets or reservations in scope, `infra plan` lists the active leases whose `subnet-id` is not the ID of the subnet holding their address in Kea's running config, and `infra apply` corrects them after the Kea reconfigure (`lease4-update`, or `lease4-del` for an address in no subnet). The commands go to Kea's control socket over SSH, with the host key checked, because the OPNsense API has none. `OPNsenseDirectRunner` calls the provider's `reconcile_dhcp_lease_subnets(env_name, fix)`, warn-only.

DHCPv4 only; DHCPv6 is out of scope.

## Rationale

The listing costs a read and tells the operator what the apply will leave behind, so it is always on. Rebooting guests is disruptive and reaches across providers, so it is opt-in and the plan names every MAC affected before anything runs. A lower lifetime cannot be automated inside one apply, because a client only takes the shorter lease at the renewal time of its current lease, so it is a documented procedure. The check is the mitigation for the finding whose cause is unknown. Putting the step in the orchestrator follows `_remove_tailnet_devices` and the `prepare_destroy` hook and keeps both providers free of each other.

## Consequences

- A renumber that sets the key reboots Proxmox guests; the Proxmox API token needs `VM.Audit` and `VM.PowerMgmt` on them. A guest that cannot be rebooted is reported and does not stop the others or fail the apply.
- With the restart, the configured bound is the reboot time plus at most 300 s, and it is checked. Without it, it is the subnet's `valid_lifetime`.
- A client with a lease but no reservation is never restarted; it is listed in the plan as not restarted and rebinds by lease expiry. Lease-derived text is control-stripped, length-capped and Rich-escaped before it is printed.
- Two optional hooks are added to `ProviderBase`, and two optional keys to `ApplyResult`. Both are additive.
- The shifted subnet IDs are corrected in place, so a delete no longer leaves hosts on other subnets off their reservations. On firmware with the upstream fix (26.7.2) the reconcile finds nothing. A plan and an apply with Kea DHCPv4 in scope make one SSH connection; a failure only warns.
- The other suspected cause, an interface reconfigure restarting Kea mid-apply, stays unverified; the lease check reports a missing reservation when it happens.

## Related Documentation

- [Renumbering Deployed Devices](../guides/renumbering.md#dhcp-hosts-on-a-renumbered-subnet)
- [OPNsense provider](../providers/opnsense.md#kea-dhcpv4-subnet-options)
- [Proxmox provider](../providers/proxmox.md#restarting-guests-after-a-dhcp-renumber)
- [ADR-0056](0056-deployed-management-addresses-change-in-place-through-a-connect-address-cutover.md)
- Issue [#2000](https://github.com/endavis/infrafoundry/issues/2000)
- Issue [#2133](https://github.com/endavis/infrafoundry/issues/2133)
- Issue [#2105](https://github.com/endavis/infrafoundry/issues/2105), upstream [opnsense/core#10659](https://github.com/opnsense/core/issues/10659)
- [Kea DHCP lease subnet IDs](../providers/opnsense.md#kea-dhcp-lease-subnet-ids)
