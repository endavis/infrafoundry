---
title: "Renumbering Deployed Devices"
description: "Change the management address of a deployed device with --connect-address, what works today, and what each kind of guest needs"
audience:
  - users
tags:
  - guides
---

# Renumbering Deployed Devices

## Overview

Changing the address of a deployed device takes two steps that point at different addresses: the configuration holds the **new** address, but the device answers only at the **old** one until the change lands. `--connect-address` on `infra plan` and `infra apply` bridges that gap: it tells InfraFoundry where to connect for one provider instance, for one run.

```bash
foundry infra plan -e <env> --firewall fw-b --connect-address opnsense@fw-b=192.0.2.1
foundry infra apply -e <env> --firewall fw-b --connect-address opnsense@fw-b=192.0.2.1
```

The value is `<provider-id>=<ip>`: `opnsense` for the primary, `opnsense@<name>` for an instance. It must be an IP address, and an instance must be declared in the environment. The option can be repeated. It is a command-line option, not a configuration field, so it cannot be committed by accident, is not picked up by other controllers or scheduled jobs, and leaves nothing to remove afterwards. See [ADR-0056](../decisions/0056-deployed-management-addresses-change-in-place-through-a-connect-address-cutover.md).

## What works today

- **OPNsense:** the API connection and the SSH connection of the interface-assignment installer go to the address you pass, instead of the host in `api_url` or `ssh_host`.
- **OPNsense management address cutover (#1903):** a change to the static IPv4 or IPv6 address the run connects through is applied last. The run releases the override, then waits until the firewall answers at the configured `api_url`. Set `api_url` to the new address first. see [Changing the management address](../providers/opnsense.md#changing-the-management-address).
- **MikroTik (#1913):** the REST connection goes to the address you pass. The run releases the override at the first step that touches the management path, waits for the device to answer at the configured `api_url`, and runs the remaining steps there. Set `api_url` to the new address first; see [Changing the management address](../providers/mikrotik.md#changing-the-management-address). Routes (`ip.route`, #1926) fit around it: the new address and route are created at the old address, and the old route (`absent: true`) and old address are deleted at the new address, for example a default route through `198.51.100.1` replacing one through `192.0.2.1`.
- **QNAP (#2138):** the REST connection goes to the address you pass; the certificate pin still applies. The `management.address` resource is written last, once, in its own stage; the run then releases the override and waits for the switch to show the new address, gateway and DNS server at the configured `api_url`. Set `api_url` to the new address first; see [Changing the management address](../providers/qnap.md#changing-the-management-address). Keep the old gateway as a temporary IP alias on the renumbered firewall interface until the switch has moved, so it stays reachable meanwhile. A collector entry's own `api_url` for the switch also needs updating.
- **AIQUM (#1914):** the connection goes to the address you pass, for every call of the run. AIQUM's REST API has no endpoint for the appliance's own network settings, so re-addressing AIQUM is a redeploy at the new address; then set `provider_settings.aiqum.host`. The certificate is checked against the configured host name, not the override IP. The plan prints a note while the override is active; see [Changing the address](../providers/aiqum.md#changing-the-address).
- **ONTAP (#1915):** the REST connection goes to the address you pass. The cluster management LIF update (`network.ip.management_interface` with `role: cluster`) runs last; the run then releases the override and waits for the cluster to show the new address at the configured `host`. Node management LIFs run before it. Routes (`network.ip.route`, #1923) fit around it: the new routes are created after the node LIFs and before the cluster LIF, and the old ones (`absent: true`) are deleted last, at the new address, for example a default route through `198.51.100.254` replacing one through `192.0.2.254`. NTP servers (`cluster.ntp.server`, #1927) move in the same run and are created and deleted after the route deletes. Export-policy rules (`protocols.nfs.export_policy.rule`, #1931) move in the same run after the NTP steps (updates, creates, then deletes), so the new client subnet is allowed before the old one is removed. Set `host` to the new address first, for example `--connect-address ontap=192.0.2.1`; see [Changing the management address](../providers/ontap.md#changing-the-management-address).
- **Kea DHCPv4 subnets (#2000):** a subnet whose CIDR changes lists its live leases and reservations in the plan, can reboot the Proxmox guests that held them, and is checked after the apply. See [DHCP hosts on a renumbered subnet](#dhcp-hosts-on-a-renumbered-subnet) and [ADR-0058](../decisions/0058-dhcp-clients-of-a-renumbered-subnet-are-listed-in-the-plan-and-moved-by-an-opt-in-guest-restart.md).
- Any other provider id is refused with an error that names this feature; nothing is ignored silently.

What `--connect-address` does today: it connects to the device at its current address while the configuration holds the new one. Use it to apply firewall, DHCP and DNS changes to a device before its interface moves to the new address.

!!! note "Cloud-init guests are a redeploy"
    A cloud-init VM with a static address is re-addressed by redeploying it (destroying and recreating it), not by `--connect-address` ([#1916](https://github.com/endavis/infrafoundry/issues/1916)). The VM resource carries `lifecycle.ignore_changes` on `network_data_file_id` ([#1876](https://github.com/endavis/infrafoundry/issues/1876)), so a changed network-data file never reaches an existing VM. The plan warns about each such VM, see [Guests on Proxmox](#guests-on-proxmox). OPNsense, MikroTik and ONTAP are supported, and AIQUM is supported for connecting only, see above.

## Before you start

1. Make sure the controller can route to the new subnet, or that you can reach the device at both addresses.
2. Update the configuration to the new addresses, including `api_url` in `provider_settings`. When `api_url` is held in the vault as a Bitwarden login URI, update it with `foundry secrets set --env <env> secret://bitwarden/<item>/uri` before the cutover apply.
3. Run `infra plan` with `--connect-address` and read the plan before applying.

## High-availability pairs

On an HA pair, renumber the backup first (`--firewall <backup>`), then the primary. The post-apply HA sync contacts the peer's configured address, so the peer must already be there.

## Guests on Proxmox

With `ip_tags` (the default), a VM's IPv4 addresses are rendered into its Proxmox tags. Changing the configured address therefore plans as a tag edit while the guest keeps its old address. The plan prints a warning naming each VM whose configured address differs from the deployed one. What to do depends on the kind of guest:

| Guest | What to do |
| :--- | :--- |
| Cloud-init VM with a static address | Redeploy it (destroy and recreate) at the new address. `lifecycle.ignore_changes` on `network_data_file_id` ([#1876](https://github.com/endavis/infrafoundry/issues/1876)) keeps a changed network-data file from reaching an existing VM. |
| API-managed device (for example a firewall) | For OPNsense, MikroTik, ONTAP and QNAP, change the address in the configuration and use `--connect-address`. For AIQUM, use `--connect-address` to connect; re-addressing it is a redeploy. For other providers, once supported. |
| Appliance without an API path | Redeploy it at the new address. |

### Addresses set only at first boot

Some blueprint inputs are not tags: a cloud-init VM's static address, an appliance's installer answer file or a console bootstrap are read once, at first boot. A blueprint marks such an input with `guest_address` ([blueprint inputs](../configuration/blueprints.md#the-inputs-schema)), and the tag check above cannot see it. InfraFoundry records the configured value of each marked input in the VM's state row when an apply creates or re-applies the VM. A later `infra plan` or `infra apply` compares the configuration with that recorded value and warns when they differ, naming the package and the input.

- There is no warning until one apply has recorded a value, so a VM deployed before this check shows nothing, and an input that was empty when recorded is not compared.
- The warning stops after the apply that brings in the change, because that apply records the new value. The guest is not re-addressed by it.
- An input marked with a provider name (`mikrotik`, `ontap`, `opnsense`, `qnap`) is changed through that provider: use `--connect-address <provider>[@<instance>]=<old address>`. An input marked `true` needs a redeploy (destroy and recreate).

The blueprints that mark inputs are `routeros-chr` (`mgmt_ip`), `openwrt-vm` (`mgmt_ip`), `opnsense-vm` (`wan_ip`, `lan_ip`, `sync_ip`) and `ontap-cluster` (the cluster and node management and the data LIF addresses). The other blueprints rely on the tag check.

### Destroying after a re-IP

A destroy-time handler that looks something up by address would miss it after the address changed in the configuration. InfraFoundry hands such handlers the values recorded at deploy time as `deployed_inputs` ([blueprint inputs](../configuration/blueprints.md#the-inputs-schema)). The `console-connector` destroy uses it to find its NetApp Console agent at the deployed address and removes it only when it is not active; the `ontap-cluster` destroy uses it to find the agent and the cluster entry it registered.

- A deployment recorded before this change has no recorded value; one apply records it. Until then the connector destroy says so and writes a warning to remove the agent in the Console under Agents > Manage agents.
- An `infra apply` between the configuration change and the destroy records the new address, the same way the first-boot warning above stops after an apply.

## DHCP hosts on a renumbered subnet

Changing the CIDR of a `kea.dhcp4.subnets` entry deletes the old subnet and adds the new one. Keep the entry's `name` when you change its CIDR: InfraFoundry matches the new CIDR to the old subnet through the name it applied before (#2133). A renamed entry is matched only when the old and new entries declare the same `interface` and no other new entry shares it. The clients are listed when a host holds an active lease on the old subnet or `restart_guests_on_renumber` is set. If the flag is set and the entry cannot be matched, the plan warns that no guest will be rebooted. A host that held a lease on the old subnet keeps that address until it rebinds, which takes up to the old subnet's `valid_lifetime` (4000 seconds when the subnet leaves it unset). Until then it does not use its reservation in the new subnet.

- **Match on the MAC.** The new subnet is created with OPNsense's default, which matches clients on their client ID. A client that sends two different client IDs in one boot (for example an Ubuntu cloud-init VM) can then miss its reservation and get a pool address. Set `match_client_id: false` on the subnet entry, before the renumbering or in the same change, so Kea matches on the MAC only.
- **The plan lists the clients.** For each such pair, `infra plan` and `infra apply` print the active leases (`<mac> <address> <hostname>`) and the reservations on the old subnet, and the lifetime within which they rebind. Nothing is configured for this; it is always on.
- **Reboot the guests (opt-in).** Set `restart_guests_on_renumber: true` on the new subnet entry. After every provider has applied, InfraFoundry reboots the running Proxmox guests whose NIC MAC held a lease on the old subnet, then polls the leases until each one holds its reservation, for at most 300 seconds. Only MACs that a `kea.dhcp4.reservations` entry in YAML declares are rebooted, because a lease MAC is claimed by the client; pool-only clients are not restarted and rebind by lease expiry. The plan names exactly the MACs that will be rebooted. The key is not sent to OPNsense. The API token needs `VM.Audit` and `VM.PowerMgmt`, see [Proxmox provider](../providers/proxmox.md#restarting-guests-after-a-dhcp-renumber).
  Verified live on OPNsense 26.7 and Proxmox VE: the plan and the apply named one reserved container, only that container was rebooted, it came back on its new reservation, and the next plan was empty.
- **Hosts that are not Proxmox guests** (physical hosts, other hypervisors) take the new address when their lease runs out. To bound that, lower the lifetime first:
    1. Apply a change that sets the subnet's `valid_lifetime` to a short value, for example `300`.
    2. Wait one old lifetime, so every client has renewed into the short lease.
    3. Renumber the subnet, keeping the short `valid_lifetime`.
    4. Restore the lifetime in a later apply.

    A client only takes the short lease when it renews its current one, so this cannot be done in a single apply.
- **The apply checks the leases.** After an apply that changed Kea DHCPv4 subnets or reservations, the active leases are compared with the reservations. A warning in the end-of-run panel names a reserved MAC that holds only other addresses, and a MAC from a renumbered subnet that has no lease at its reservation yet. The check only warns; it never reboots a host on a subnet that did not change.
- **The apply corrects lease subnet IDs (#2105).** On OPNsense firmware that numbers Kea subnets by position (26.1.x and 26.7.0 to 26.7.1), a subnet delete moves the IDs of the other subnets and their leases stop matching their reservations. After Kea is reconfigured, the apply sets each active lease's `subnet-id` to the ID of the subnet holding its address, and the plan lists the leases it would fix. OPNsense 26.7.2 fixes the cause upstream (opnsense/core#10659, PR #10664). See [Kea DHCP lease subnet IDs](../providers/opnsense.md#kea-dhcp-lease-subnet-ids).
- **One reconfigure per apply.** Every Kea write only edits the configuration. Kea is reconfigured once, at the end of the apply, so it keeps serving its old configuration until then.

DHCPv6 is not covered.

## Re-plan after every phase

After every phase, run a full plan for the environment, with no scoping flag (`--provider`, `--firewall`, `--package` and the like), and apply anything it still shows before you start the next phase:

```bash
foundry infra plan --env <env>
foundry infra apply --env <env>
```

An address often appears in several providers: a DHCP reservation, a DNS override, a firewall alias or a monitoring target can all hold the same one. A scoped apply, such as `--firewall fw-b`, changes only that firewall and leaves the others pointing at the old address. A stale DNS override, for example, can leave a cluster unable to reach a VM by name at the new address 192.0.2.10, and that surfaces as an unrelated timeout. The full plan shows every provider that still disagrees with the configuration.

## Finish

Run the next `plan` and `apply` **without** `--connect-address`. A clean plan confirms the configuration, the tags and the device agree.
