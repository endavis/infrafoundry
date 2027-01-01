---
title: "OPNsense Provider"
description: "Manage an OPNsense firewall through the direct API: credentials, YAML schema, resource types, apply order, deletes, migration and validation"
audience:
  - users
tags:
  - providers
---

# OPNsense Provider

The OPNsense provider manages a firewall through the OPNsense API. You describe VLANs, interface assignments, firewall rules, DNS, DHCP, certificates, VPN, monitoring and more in YAML, and `foundry infra plan` and `foundry infra apply` reconcile the box against it.

This page is the user entry point. Per-type field detail lives in [OPNsense Resource Coverage](../development/opnsense-resource-coverage.md).

## Overview

Every resource type runs through the direct-API runner, `OPNsenseDirectRunner` ([ADR-0014](../decisions/0014-opnsense-direct-api-apply-mechanism.md), [ADR-0015](../decisions/0015-opnsense-firewall-rules-direct-api-via-mvc-controller.md)). There is no second, Terraform-based way to manage a resource. The provider's Terraform output is only scaffolding: the backend, provider and variables files and an outputs block, with no resource blocks (`OPNsenseProvider.generate_terraform`, and `get_terraform_resource_types()` returns an empty mapping).

The runner reads your YAML at run time, compares it with the live box and issues the API calls for the difference.

## Audience and Prerequisites

- **Audience:** Operators who manage an OPNsense firewall as code.
- **Prerequisites:** An OPNsense API key and secret, network access to the API, an environment set up with `foundry config create <name>` and, for `interfaces.assignments`, SSH key access to the firewall.

## When to Use This

- Declaring the firewall configuration in a config repo instead of in the GUI.
- Bringing an existing firewall under management in steps with `config migrate` and `--add-only`.
- Moving a configuration from one firewall to another.

## Quick Start

1. Add the provider settings to the environment's `settings.yaml` (see [Provider Settings and Credentials](#provider-settings-and-credentials)).
2. Write resources under `envs/<env>/opnsense/` or `envs/<env>/resources/` (see [YAML Schema](#yaml-schema)).
3. Check, plan and apply:

```bash
foundry infra doctor --env <env> -P opnsense
foundry infra plan --env <env> -P opnsense
foundry infra apply --env <env> -P opnsense
```

## Provider Settings and Credentials

The provider reads its settings from `provider_settings.opnsense` in the environment's `settings.yaml`:

```yaml
name: test

providers:
  - opnsense

provider_settings:
  opnsense:
    api_url: https://fw-test.example.com
    api_key: secret://sops/opnsense/api_key
    api_secret: secret://sops/opnsense/api_secret
    verify_ssl: true
```

With a `secret_backends.bitwarden` block in `settings.yaml`, `secret://bitwarden/<item>/<field>` works wherever `secret://sops/...` does. See [Bitwarden / Vaultwarden secret backend](../configuration/secrets-vaultwarden.md). These values resolve for the API client and for `infra doctor`. Values under `firewalls.<name>` resolve per firewall, and the gated `OPNSENSE_*` environment override still applies first.

| Key | Default | Meaning |
|-----|---------|---------|
| `api_url` | empty | Base URL of the firewall |
| `api_key` | empty | API key |
| `api_secret` | empty | API secret |
| `verify_ssl` | `true` | Verify the TLS certificate |
| `proxy` | unset | Proxy for API calls, for example a SOCKS proxy |
| `ssh_host` | host of `api_url` | SSH host for the interface-assignments controller install, the Kea lease subnet ID check and the software watchdog |
| `ssh_user` | `root` | SSH user for those (the watchdog needs `root`) |
| `ssh_port` | `22` | SSH port for those |
| `ssh_key` | ssh-agent or `~/.ssh/config` | Private key path for those |
| `ha_sync_after_apply` | `true` | Sync the config to the HA backup after an apply: `true` (only when the apply changed something), `"always"`, or `false` |
| `ha_sync_timeout` | `300` | Seconds to wait for each HA sync call, an integer above 0 |

Keep the key and secret in the environment's SOPS-encrypted `secrets.yaml` and reference them with `secret://` URIs.

### SSH is needed for interface assignments, the Kea lease check and the watchdog

`interfaces.assignments` writes need a one-time controller install on the firewall over SSH. Only a run that has an assignment to write does this. A run with no assignment changes needs the API alone, plan included, and so does every other type except `system.watchdog`, which needs SSH for plan too (see [Software watchdog](#software-watchdog)). Before the controller is installed, plan reads `interfacesInfo` only, so an assignment whose device is absent (for example a stopped tunnel) is not visible until the first assignment write installs it (#1499). The SSH login uses key authentication only (an ssh-agent or `~/.ssh/config`); there is no password support. If no SSH host resolves, the run stops with a message naming `ssh_host` and `api_url`.

A run with Kea DHCPv4 subnets or reservations in scope also makes one SSH connection to read and correct the subnet IDs of the DHCP leases (see [Kea DHCP lease subnet IDs](#kea-dhcp-lease-subnet-ids)). That check never stops the run: with no SSH host, no `ssh`, a failed login or a timeout it warns once and goes on. Host-key checking stays on (`StrictHostKeyChecking=accept-new`: a new host is trusted on first use, a changed key is refused).

### Environment variable overrides

Each credential can be overridden by an `OPNSENSE_*` environment variable (`OPNSENSE_API_URL`, `OPNSENSE_API_KEY`, `OPNSENSE_API_SECRET`, `OPNSENSE_VERIFY_SSL`, `OPNSENSE_PROXY`). They apply **only** when `INFRAFOUNDRY_ALLOW_ENV_OVERRIDE` is set to a truthy value; otherwise they are ignored, so a forgotten exported variable cannot redirect a run. When an override changes the URL, the run logs a one-time warning that names the resolved URL. `OPNSENSE_SSH_USER`, `OPNSENSE_SSH_PORT` and `OPNSENSE_SSH_KEY` are always read, while `OPNSENSE_SSH_HOST` follows the same gate. See [Per-Environment Credentials](../configuration/per-environment-credentials.md) and [Settings File Structure](../configuration/settings-file-structure.md).

## YAML Schema

The schema is nested under a top-level `opnsense:` key and mirrors the OPNsense API path tree ([ADR-0016](../decisions/0016-direct-opnsense-nested-yaml-schema.md)). The dotted path to a leaf is the resource type, for example `firewall.aliases`.

```yaml
# envs/<env>/opnsense/<file>.yaml
opnsense:
  firewall:
    aliases:                       # a list: a YAML sequence of entries
      - name: trusted-hosts
        config:
          name: trusted-hosts
          type: host
          content:
            - 192.0.2.10
            - 192.0.2.11
          description: Hosts allowed to reach the admin network
  unbound:
    settings:                      # a singleton: a mapping
      general:
        enabled: true
        regdhcp: true
      advanced:
        hideidentity: true
        prefetch: true
```

The rules the loader applies (`PackageLoader._parse_nested_provider_format`):

- **Where files go.** Under `envs/<env>/opnsense/` (provider-centric) or `envs/<env>/resources/` (resource-centric). Both loaders accept the nested form.
- **One format per file.** A file with a top-level `opnsense:` mapping cannot have any other top-level key. Mixing raises `InvalidConfigurationError`.
- **Lists.** A list type is a sequence of entries, and each entry needs a `name:`.
- **Singletons.** A singleton type is a mapping. Its resource name is its dotted path (`unbound.settings`), so several singletons can coexist and each can be targeted with `-r`.
- **Mistakes are errors.** A mapping where a list belongs (or the reverse) and an unknown dotted path both raise an error that names the path.

### Cross-references

A field that refers to another resource accepts three forms (`providers/opnsense/validators/_xref.py`, [ADR-0016](../decisions/0016-direct-opnsense-nested-yaml-schema.md#cross-reference-syntax)):

| Form | Meaning |
|------|---------|
| `<name>` | A bare name, looked up in the type the field expects |
| `<sub>.<name>` | Relative to the current plugin, for example `accounts.my-account` |
| `<plugin>.<sub>.<name>` | An absolute path across plugins, for example `cron.jobs.my-job` |

### Interface assignment addresses

For `interfaces.assignments` (#1902, [ADR-0056](../decisions/0056-deployed-management-addresses-change-in-place-through-a-connect-address-cutover.md)):

- An absent or empty `ipv4`/`ipv6` block, or one with no value, is not managed. The interface keeps its live mode and address on every update, and an add gives it none.
- `type: none` clears the stack.
- `ipv6: {type: dhcp}` is stored as `dhcp6` in `ipaddrv6` (#2148). Earlier versions stored `dhcp`, and the plan then fails with `unsupported IPv6 mode 'dhcp'` while the YAML manages that `ipv6` block. A plan or apply cannot repair it: in the web interface, open the interface, set its IPv6 configuration type to DHCPv6, save and apply. An interface whose device does not exist is read through the controller, which accepts both values, so its plan shows no difference. The corrected controller is installed by the next apply that writes an interface change, not by an apply with nothing to change. On a test firewall, applying `type: none` and then `type: dhcp` stored `dhcp6`, the interface got a DHCPv6 address again, and the next plan showed no change. The repair of an old `dhcp` value has not been verified on a live firewall.
- A `spoof_mac` left out keeps the live value.
- An update keeps the fields InfraFoundry does not model (gateway, MTU, DHCP client options, the track6 prefix id), because the controller changes the interface's node in place.
- Live addresses are read from each interface's `config.xml` node, so a declared static address is compared with the real one.
- IPv6 addresses are compared in compressed form, so `2001:db8:0:0::1` and `2001:db8::1` are the same address (#1908).
- A managed stack whose live mode is not supported (for example `pppoe`, `idassoc6`) fails the plan. An unmanaged one does not.
- `enabled` (default `true`) is compared with the interface's `enable` element in `config.xml`: an interface without it is disabled, so one disabled by hand plans an update. When the firewall returns no `config` node and no `enable` flag for an interface, the live value is unknown: the plan prints a warning and shows no `enabled` difference.
- `plan` and `apply` refuse `enabled: false` on an interface whose live static address is the one the run connects through, because disabling it would cut the connection.
- The device of `lan` and `wan` can change like any other interface (#2147). Deleting `lan` or `wan` is still refused.
- A device change uses OPNsense's own "relink" apply. It resets the interface on the old device, then configures the new one, and only then saves. A plain reconfigure left the address and the CARP virtual IPs on the old device (measured on a 26.7 test firewall). If the apply fails, nothing is saved and the old settings are restored.
- The change is refused while OPNsense holds other pending interface changes. Apply or discard them in the GUI (Interfaces: Assignments), then run again.
- A change of the address mode of the IPv4 or IPv6 stack (for example DHCP to static) uses the same relink apply (#2154). Saving the static mode first hid the old DHCP client from OPNsense, which took its lease back about 10 seconds later. A stack left out of the YAML never changes mode. A static address changed to another static address keeps the plain path.
- After an update that switches a stack to a static address on an enabled interface, the apply reads the interface again for up to 15 seconds. It fails when the interface does not hold the declared address, and names the interface, that address and the addresses it holds. A firewall that reports no addresses for the interface is not checked.
- Older firmware without the relink apply keeps the old behaviour: the controller saves and reconfigures once. The old device can keep its address until it is cleared or the firewall reboots. The same holds for a mode change: the apply prints a warning, and the address check is skipped.
- `plan` and `apply` refuse a device change on the interface the run connects through, and a mode change (for example DHCP to static at another address) that would drop the address it connects through. The refusal also holds with `--connect-address`, even when the same update changes the address. A static-to-static address change alone is still a [cutover](#changing-the-management-address).
- An interface matches when a connect address is its configured static address or any address it holds now, a DHCP lease or a CARP virtual IP included. A DHCP address changing to static at the same address is allowed.
- To make the change, connect through another interface: set `api_url` to an address there, or pass `--connect-address <provider-id>=<that address>`.
- The check only knows the addresses on the interfaces. If the `api_url` host does not resolve, or its address is on no interface (NAT, a tunnel), nothing is refused.

```yaml
opnsense:
  interfaces:
    assignments:
      - name: opt1
        config:
          device: vtnet1
          description: lab
          ipv4: {type: static, address: 192.0.2.1, subnet: 24}
          ipv6: {type: static, address: "2001:db8::1", subnet: 64}
      - name: opt2
        config:
          device: vtnet2
          description: keeps its live addresses
```

### Kea DHCPv4 subnet options

A subnet write through the API does not run OPNsense's auto-collect, so a `kea.dhcp4.subnets` entry with `auto_collect: true` would be added with empty router and DNS options (#2001). InfraFoundry fills them instead:

- With `auto_collect: true`, a `routers` or `dns_servers` the entry leaves out is set to the static IPv4 address of the subnet's interface. An option the entry sets is kept.
- The interface is the one named by `interface:` (see below), or else the one whose static network contains the subnet CIDR.
- The address comes from `interfaces.assignments` when it declares a static `ipv4`, so a renumbered interface gets its new address. When the assignment is not declared or leaves `ipv4` unmanaged, it is read from the live interface.
- When the address is not static or not known, the options stay empty and the plan warns. Set `routers` and `dns_servers` explicitly.
- The first plan after upgrading shows an update for a subnet an earlier API add left with empty options.

```yaml
opnsense:
  kea:
    dhcp4:
      subnets:
        - name: lab
          config:
            subnet: 192.0.2.0/24
            interface: opt1
            auto_collect: true   # routers and DNS servers become 192.0.2.1 (opt1's static address)
```

In a `kea.dhcp4.subnets` entry, `interface` names an interface Kea listens on and the interface `auto_collect` takes the address from. It is not sent to OPNsense in a subnet add or update (#2134), because on OPNsense 26.7 the per-subnet `interface` field binds the subnet to a shared network and is rejected without a `match_code`. A shared-network binding set in the GUI is kept, and a different live value is not drift. DHCPv6 subnets are unchanged. Verified live on a 26.7 test firewall: one apply added a subnet and changed another, both with `interface` set, and the next plan was empty.

A subnet whose `subnet` CIDR changes is a delete plus an add. Keep the entry's `name`: the new CIDR is matched to the old subnet by name. A renamed entry is matched only by the same declared `interface`, when it is unambiguous (#2133). The plan then lists the live leases and reservations on the old subnet (#2000), when a host holds a lease or `restart_guests_on_renumber` is set. Two more keys and one check belong to it:

| Key | Default | Meaning |
|-----|---------|---------|
| `valid_lifetime` | Kea default, 4000 s | The old subnet's value is the time its clients keep the old address. A subnet whose live value is empty gets the configured one on the next apply. |
| `restart_guests_on_renumber` | `false` | On the new subnet entry: reboot the Proxmox guests that held a lease on the old subnet and whose MAC a YAML reservation declares (pool-only clients are not restarted), and wait up to 300 s for their reservations. Not sent to the box. The plan warns when the entry could not be matched with the subnet it replaces. |

After an apply that changed Kea DHCPv4 subnets or reservations, the active leases are compared with the reservations and a mismatch is reported in the warnings panel. See [DHCP hosts on a renumbered subnet](../guides/renumbering.md#dhcp-hosts-on-a-renumbered-subnet).

### Kea DHCP lease subnet IDs

Older OPNsense firmware numbers Kea subnets by their position, so adding or deleting a DHCPv4 subnet shifts the IDs of the others. A lease still carries the old `subnet-id`, so a host on a subnet that did not change can stop matching its reservation (#2105). OPNsense 26.7.2 stores the subnet IDs in the model and no longer shifts them (opnsense/core#10659, PR #10664); 26.1.x and 26.7.0 to 26.7.1 still number by position. On firmware that has the fix the check finds nothing.

With Kea DHCPv4 subnets or reservations in scope, InfraFoundry compares each active lease with the running Kea config. The subnet that holds the lease's address decides the right ID, so leases left by any earlier apply are fixed too:

- **`infra plan`** lists every active lease whose `subnet-id` does not match. It is read-only and changes nothing in the plan result.
- **`infra apply`** runs it after Kea is reconfigured. A mismatched lease gets a `lease4-update` with the right `subnet-id`, and a lease whose address is in no subnet gets a `lease4-del`. Both are reported.
- The commands go to Kea's control socket on the firewall over SSH, because the OPNsense API has no endpoint for them. It needs the `lease_cmds` hook library, which OPNsense loads by default.
- Only active leases are touched. DHCPv4 only. On an HA pair, each firewall in the run is checked on its own.
- A failure only warns, once per run and firewall.

### Kea subnet fields left out of YAML

A write to an existing subnet changes only the fields it sends, so what an entry leaves out needs a rule (#2048). It is one of two things, per field:

| Field | Left out means |
|-------|----------------|
| `pools`, `valid_lifetime`, `description` (DHCPv4 and DHCPv6) | Cleared: the next apply sends an empty value and the plan then shows no change. |
| DHCPv6 `dns_servers`, `dns_search_list` | Cleared. |
| DHCPv4 `routers`, `dns_servers`, `ntp_servers`, `dns_search_list`, `domain_name` | Unmanaged, because auto-collect fills them and the GUI may own them (#1165). Cleared when the entry sets `auto_collect: false`. |
| DHCPv4 `match_client_id`, `auto_collect` | Unmanaged: the live value is kept and never compared. |
| DHCPv4 `interface` | Never sent: the live value is kept and never compared (#2134). |

Set `match_client_id` to `false` to match clients on the MAC only, or to `true` to match on the client ID too. When the entry sets it, the plan compares it with the live value (shown as `1` or `0`) and the apply sends it to OPNsense as `match-client-id` (#2132). A new subnet gets OPNsense's default, which is on. Verified live on a 26.7 test firewall: an apply changed it from `1` to `0`, Kea's configuration followed, and the next plan was empty.

A new subnet is added without the empty values. The first plan after upgrading shows an update for a subnet whose live pools, lifetime or description are no longer in YAML.

### Changing the management address

An update that changes only the static IPv4 or IPv6 address or prefix of an interface goes through the controller's `setAddress` action (#1903, #1908). It works on `lan`, `wan` and `optN`, writes only `ipaddr`/`subnet` or only `ipaddrv6`/`subnetv6` (one stack per call), and keeps every other field. Any other update still uses `setItem`.

When the interface carries the address the run connects through, that change is a cutover, because the API stops answering at the old address. It needs `--connect-address <provider-id>=<old address>` and `api_url` set to the new address. Without the option, `plan` and `apply` fail before any write and name the option. If `api_url` still points elsewhere, the run fails with `api_url still points at ...`.

With the option, `apply` runs in this order:

1. The deletes and every other change, at the old address. Other changes to the management interface itself are sent with `ipv4: keep` (`ipv6: keep` for an IPv6 cutover).
2. The controller is installed over SSH, still at the old address, and `setAddress` is sent with a detached reconfigure so the reply goes out before the address moves. A lost reply is expected and logged.
3. The override is released, so every later call uses `api_url`.
4. The run polls the configured address for up to 180 seconds until the interface shows the new address.
5. Virtual IPs, then OpenVPN instances, then the finalization hooks and the HA sync run last, at the new address.

If the new address does not answer in time, the run fails and says so, naming both addresses. Check from the console (option 2, "Set interface IP address") or the GUI at the old address; once the firewall answers at the new address, rerun without `--connect-address`, or with it set to the old address if the firewall never moved.

Limits:

- A device change cannot be part of a cutover: it is refused (see [Interface assignment addresses](#interface-assignment-addresses)).
- Only a static-to-static change is supported, for either family. A change of the management address to DHCP, track-interface or none fails with an error.
- Changing both management addresses of one interface in one run fails; change one per run.
- `system.firmware` is left out of a run that carries a cutover, with a printed note; a firmware update can reboot the box mid-run. It runs on the next apply.
- On an HA pair, renumber the backup first, then the primary (see [Renumbering](../guides/renumbering.md)).

```yaml
opnsense:
  interfaces:
    assignments:
      - name: lan
        config:
          device: vtnet1
          description: management
          ipv4: {type: static, address: 198.51.100.1, subnet: 24}  # was 192.0.2.1
```

```bash
foundry infra apply -e <env> --firewall fw-b --connect-address opnsense@fw-b=192.0.2.1
```

For a static IPv6 management address, set `api_url` to the new bracketed address and pass the old one:

```yaml
opnsense:
  interfaces:
    assignments:
      - name: lan
        config:
          device: vtnet1
          description: management
          ipv6: {type: static, address: "2001:db8::2", subnet: 64}  # was 2001:db8::1
```

```bash
foundry infra apply -e <env> --firewall fw-b --connect-address opnsense@fw-b=2001:db8::1
```

with `api_url: https://[2001:db8::2]`. Whether `configd interface reconfigure` applies a changed static IPv6 address in place is not yet verified on a live firewall.

## Resource Type Catalog

These are the types the provider accepts, in the dotted form you use under `opnsense:`. The groups link to the section of [OPNsense Resource Coverage](../development/opnsense-resource-coverage.md) that holds the field detail. The [coverage matrix](../development/opnsense-resource-coverage.md#coverage-matrix) lists every type with its status.

| Group | Types | Detail |
|-------|-------|--------|
| System | `system.firmware`, `system.tuning`, `system.users`, `system.groups`, `system.watchdog` | [Coverage matrix](../development/opnsense-resource-coverage.md#coverage-matrix) |
| Interfaces | `interfaces.settings`, `interfaces.vlans`, `interfaces.assignments`, `interfaces.virtual_ips` | [Interface settings](../development/opnsense-resource-coverage.md#interface-settings-1092), [VLANs](../development/opnsense-resource-coverage.md#vlans-2129) |
| High availability | `hasync.settings` | [HA sync settings](../development/opnsense-resource-coverage.md#ha-sync-settings-1389) |
| Syslog | `syslog.settings` | [Syslog settings](../development/opnsense-resource-coverage.md#syslog-settings-804) |
| Firewall | `firewall.aliases`, `firewall.source_nat`, `firewall.nat`, `firewall.rules`, `firewall.categories` | [Outbound NAT mode](../development/opnsense-resource-coverage.md#outbound-nat-mode-1333), [Firewall categories](../development/opnsense-resource-coverage.md#firewall-categories-1286) |
| Routing | `routing.gateways`, `routing.static` | [Coverage matrix](../development/opnsense-resource-coverage.md#coverage-matrix) |
| Unbound DNS | `unbound.host_overrides`, `unbound.host_aliases`, `unbound.forwards`, `unbound.advanced`, `unbound.settings` | [Unbound advanced settings](../development/opnsense-resource-coverage.md#unbound-advanced-settings-1254), [Unbound general and advanced settings](../development/opnsense-resource-coverage.md#unbound-general-and-advanced-settings-1091) |
| Kea DHCP | `kea.dhcp4.subnets`, `kea.dhcp4.reservations`, `kea.dhcp4.ha`, `kea.dhcp4.ha_peers`, `kea.dhcp6.ha`, `kea.dhcp6.ha_peers`, `kea.dhcp6.subnets`, `kea.dhcp6.reservations` | [ISC to Kea migration](../guides/isc-to-kea-migration.md), [Kea DHCPv4 high availability](../development/opnsense-resource-coverage.md#kea-dhcpv4-high-availability-1392), [Kea DHCPv6 high availability](../development/opnsense-resource-coverage.md#kea-dhcpv6-high-availability-2176) |
| Router advertisements | `radvd` | [Coverage matrix](../development/opnsense-resource-coverage.md#coverage-matrix) |
| Cron | `cron.jobs` | [Coverage matrix](../development/opnsense-resource-coverage.md#coverage-matrix) |
| Trust store | `trust.cas`, `trust.certs` | [Trust CAs and certificates](../development/opnsense-resource-coverage.md#trust-cas-and-certificates-807) |
| OpenVPN | `openvpn.static_keys`, `openvpn.instances` | [OpenVPN client instances](../development/opnsense-resource-coverage.md#openvpn-client-instances-808), [OpenVPN static keys](../development/opnsense-resource-coverage.md#openvpn-static-keys-1319) |
| Host discovery | `hostdiscovery` | [Host discovery](../development/opnsense-resource-coverage.md#host-discovery-792) |
| ACME client | `acmeclient.settings`, `acmeclient.accounts`, `acmeclient.validations`, `acmeclient.actions`, `acmeclient.certs` | [ACME client](../development/opnsense-resource-coverage.md#acme-client-790) |
| Tailscale (node side) | `tailscale.settings`, `tailscale.auth`, `tailscale.subnets` | [Tailscale](../development/opnsense-resource-coverage.md#tailscale-787) |
| Monit | `monit.settings`, `monit.alerts`, `monit.tests`, `monit.services` | [Monit](../development/opnsense-resource-coverage.md#monit-791) |

The `tailscale.*` types configure the `os-tailscale` plugin on the firewall. The [Tailscale provider](tailscale.md) manages the tailnet control plane, which is a separate provider.

### Unsupported types

These types are accepted by the YAML loader, but `infra plan` and `infra apply` reject them with a reason (`OPNsenseProvider.UNSUPPORTED_RESOURCE_TYPES`, checked by `Orchestrator.validate_resources`), because their endpoints do not exist on OPNsense 26.1:

| Type | Where to configure it instead |
|------|-------------------------------|
| `system.hostname` | System > Settings > General in the GUI |
| `system.dns` | System > Settings > General in the GUI |
| `system.ssh` | System > Settings > Administration in the GUI |
| `system.webgui` | System > Settings > Administration in the GUI |
| `system.remotebackup` | System > Configuration > Backups in the GUI |

`firewall.log` is also accepted by the loader but is not a supported type. Do not use it.

## Software watchdog

`system.watchdog` restarts a firewall that has hung so that its kernel keeps running while every program that touches the disk is stuck. Such a firewall still answers ping and forwards traffic, but DHCP, DNS, SSH, the web GUI and the VPN daemons stop. OPNsense has no GUI or API setting for FreeBSD's `watchdogd`, so InfraFoundry installs it over SSH. It is opt-in: a firewall without the block is not touched. See [ADR-0061](../decisions/0061-opnsense-runs-the-freebsd-software-watchdog-installed-over-ssh.md).

```yaml
opnsense:
  system:
    watchdog:
      enabled: true    # default true
      timeout: 120     # seconds without a successful check before the reboot, default 120
      interval: 10     # seconds between two checks, default 10
```

Unknown keys are errors. `enabled` must be a boolean, `timeout` and `interval` integers (a boolean is rejected). `timeout` must be 60 to 900, `interval` 1 to 60, and `timeout` at least 4 times `interval`. The kernel rounds the timeout up to a power of two nanoseconds, so 120 behaves as about 137 seconds and 60 as about 69 seconds.

**What is installed.** Two files owned by `root:wheel`, each starting with a "Managed by InfraFoundry (system.watchdog)" line:

- `/usr/local/sbin/infrafoundry-watchdog-check` (0755). It overwrites a probe file, `/var/db/infrafoundry-watchdog.probe`, in place and then runs `fsync` on it, so a stalled disk makes it hang and a failing drive makes it exit 1. A full disk, an exceeded quota and a read-only filesystem count as healthy, because a reboot does not fix them.
- `/etc/rc.conf.d/watchdogd` (0644). It enables the service and sets `watchdogd_flags` to `--softtimeout --softtimeout-action log,printf,panic --pretimeout-action log,printf,panic -s <interval> -t <timeout> -e <check script>`. Both actions are set because FreeBSD ignores `--softtimeout-action` and runs the pre-timeout action when the soft timer expires. If the check script is missing, a guard in the file turns the service off, so a firewall does not reboot in a loop after an update removed the script.

If no check succeeds within the timeout the kernel panics with `watchdog soft-timeout, WD_SOFT_PANIC set` and the firewall reboots.

**SSH is required.** Plan, apply, drift and destroy of this type all use SSH as `root` (`ssh_host`, `ssh_user`, `ssh_key`; see [Provider Settings](#provider-settings-and-credentials)). There is no API fallback. If SSH is not configured, unreachable, times out, logs in as another user or returns unreadable output, the plan fails; it never reports "no changes". During a renumbering run the connect address is used.

**Plan and drift.** One read-only SSH call reads the two files and the arguments of the running `watchdogd`. The plan lists `enabled`, `timeout` and `interval` with old and new values, and `check_script`, `rc_config` and `service` as words such as `missing` or `differs`, never file content. A wrong mode or owner, an edited file, a symlink, a stopped service and a service running with other flags are each a change. Extra arguments that the rc script adds, such as a pid file, are not. Installing over an existing `/etc/rc.conf.d/watchdogd` without the marker shows a warning that it will be replaced.

**Apply.** It writes the check script, runs it once and requires exit 0, and only then writes the rc file, stops and starts the service and reads the state again, failing if it does not match. A check that fails stops the apply before the rc file is written or the service is touched. A firewall that is in sync is not written to and the service is not restarted. The type is applied last, so the timer is armed after the other changes of the run.

**Disabling and removing.** `enabled: false`, removing the block and `infra destroy` all stop the service, confirm that no `watchdogd` is running, then delete the rc file, the check script and the probe file. Only files that carry the marker are deleted; an unmarked file is kept with a warning, and if neither file is ours a running `watchdogd` is left alone. Removing the block in a filtered or `--add-only` run deletes nothing; `enabled: false` is an update and still works there.

**HA pairs.** HA sync carries `config.xml`, not these files. Declare one block per node through the `firewall:` selector (see [Several firewalls per environment](#several-firewalls-per-environment)); each `opnsense@<name>` uses its own SSH settings.

**Limits.**

- It does not help when the kernel itself hangs, because the timer is serviced by the kernel.
- The panic path depends on the crash dump not blocking the reboot. In the feasibility test, with the dump device frozen too, the dump gave up after 30 seconds and the reboot went on.
- A disk that stalls for longer than the timeout reboots a firewall that would have recovered. On an HA pair that shares storage, both nodes can reboot together.
- Full disk: the check treats "no space left", an exceeded quota and a read-only filesystem as healthy. It overwrites the probe in place and then syncs it, so a stalled disk still makes the sync hang. Where the write itself fails for lack of space (a copy-on-write filesystem such as ZFS can do this), that failure is reported as healthy and a stall at the same time is not detected. This combination has not been tested.
- A UFS root over an ATA disk panics by itself after about 150 seconds of a frozen disk (`UFS: root fs would be forcibly unmounted`). That is not this watchdog; the message `WD_SOFT_PANIC` identifies it.
- Pausing a virtual machine for longer than the timeout did not fire the timer in the live test. A snapshot was not tested.

**Recovery from a reboot loop.** At the console, in single-user mode, delete `/etc/rc.conf.d/watchdogd`.

**Verified live (#2123)** on a test firewall VM with a UFS root (OPNsense 26.7, FreeBSD 15.1), with `timeout: 60` and `interval: 5`: an apply changed only this type and the next plan was empty; 30 minutes of normal running, a normal reboot, a full root filesystem and a 100-second pause of the VM did not fire the timer; with the disk frozen from the hypervisor the console showed `WD_SOFT_PANIC` after 59 seconds, the firewall rebooted and the watchdog was running again afterwards; `enabled: false` and removing the block each stopped the service and deleted the files, and the timer did not fire later.

**Not yet verified:** whether both files survive an OPNsense update (if they are removed, the next plan shows it), a ZFS root, real NVMe hardware, and an apply of this type on an HA backup.

## Apply Order and Deletes

Types are applied in the order of the provider's dispatch table (`OPNsenseProvider.get_direct_api_resource_types`), which follows dependencies: system types first, then interfaces, aliases, NAT, gateways and routes, rules, DNS, DHCP, trust, OpenVPN, host discovery, ACME, Tailscale and monit. Gateways and static routes are applied before the firewall rules that name them, aliases before the rules and NAT entries that use them, and a Kea subnet before its reservations.

Deletes are split into their own phase for every type that depends on another: the runner deletes children before parents, in reverse table order, and then applies adds and updates in table order. The phase exists because OPNsense refuses to delete, for example, a VLAN that is still assigned ([ADR-0018](../decisions/0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)).

Deletes are limited to the **managed set**: the runner deletes only objects InfraFoundry itself applied, never an object that was on the box before. See [How deletes work](../development/opnsense-resource-coverage.md#how-deletes-work-the-managed-set-1256) for the rules per type.

## Adding Without Deleting with `--add-only`

`foundry infra plan` and `foundry infra apply` take `--add-only`. It suppresses deletes for live resources that are not in your YAML, which suits a partial migration where the YAML does not yet describe everything on the box. Only OPNsense direct-API resources honour it; other runners accept the flag and ignore it. It is implied for OPNsense resources when `-r` or `-p` filters the run.

## Reading the Plan

Below each type's count line, `infra plan` lists every OPNsense resource it adds (`+`), updates (`~`) or deletes (`-`). An update also lists the fields that change, old value first (#2080):

```
opnsense_direct: kea.dhcp4.subnets: 0 to add, 1 to update, 0 to delete, 0 locked.
    ~ guest-dhcp
        option_data.ntp_servers: 192.0.2.123 -> (empty)
        option_data.routers: 192.0.2.1 -> (empty)
```

- Field names are the names the type compares: the OPNsense wire names for most list types (`descr`, `source_net`), the YAML names for the Kea types and the singletons, `section.field` for `unbound.settings`. A list shows both sides when each has at most five items, otherwise `+added, -removed`; the same items in another order show `order changed`.
- **Secret values never print.** A value shows only when its field is on the per-type allow-list in `providers/opnsense/plan_details.py` (`SAFE_FIELDS`), its name does not look like a secret (`password`, `token`, `key` and similar) and the value itself passes a check (no certificate or key block, no `tskey-` key, no URL with credentials, query or path, no long base64-like string, one line). Anything else prints as `field: (changed)`. Passwords, keys, certificates, tokens and similar fields are never on the list, and neither is a field whose value can carry a credential (a command line, a free-form condition or match expression, a mail format, a client allow list, an option string, a remote or URL). Text that assigns a credential keyword (`password`, `username`, `authorization`, `token` followed by a value) prints as `(changed)` even in a listed field.
- Resource names and values come from the YAML and the box, so control characters and bidirectional marks are dropped, a newline becomes a space, text is cut at 200 characters and nothing is read as markup. A name that looks like secret material prints as `<type> #<n>` instead.
- At most 20 resources per action are listed; the rest are named on one line (`+ and 3 more: a, b, c`), and an update lists at most 20 fields. `--verbose` lifts both caps.
- A resource of a type that cannot say what changes is listed by name only. The count line, the plan summary and the counts [drift detection](../guides/drift-detection.md#opnsense-and-the-other-direct-api-providers) reads are the same as before.
- `infra apply` plans first, prints this plan, and only then asks `Do you want to continue?`; just before the apply of this provider the plan is made again, read-only, and compared with the one you approved. A different plan stops the run before the first write, or asks again when an earlier provider was applied (a changed secret counts, and is never shown). A device change in the moments between that check and the write is not caught, and the types that wait for the firmware update are not covered. `--auto-approve` asks nothing and checks nothing. See [`infra apply`](../usage/cli-reference.md#infra-apply).

### A router that an update would clear

A write to a Kea DHCPv4 subnet that sets `auto_collect: false` clears the options the entry leaves out, so an entry that lists only `dns_servers` takes the live `routers` option away and clients get no default gateway (#2048). The plan now says so: when such an update clears a live `routers`, a warning names the subnet and says to set `routers` on the entry, or `auto_collect: true` to have it filled with the interface address. An entry that leaves `auto_collect` out is not touched (its options stay unmanaged), and an entry with `auto_collect: true` keeps the filled values, so neither warns. The `infra plan` details above show the cleared `option_data.*` fields. `infra doctor` gives the same warning offline for an entry with `auto_collect: false` and no `routers`; `routers: []` says the clearing is deliberate and silences it.

## Migrating an Existing Firewall

`foundry config migrate` reads the live configuration through the API and writes InfraFoundry YAML:

```bash
foundry config migrate --env <env> --provider opnsense --component firewall.aliases --dry-run
foundry config migrate --env <env> --provider opnsense --component firewall.aliases
```

| Flag | Meaning |
|------|---------|
| `-e`, `--env` | Environment name (required) |
| `-p`, `--provider` | Provider name (required) |
| `-c`, `--component` | Component to migrate (required) |
| `-i`, `--interfaces` | Specific interfaces to migrate, repeatable |
| `-o`, `--output` | Output file; defaults to `envs/{env}/resources/migrated-{component}.yaml` |
| `--dry-run` | Show what would be generated without writing files |
| `--include-legacy` | `firewall.rules` only: also export the legacy `<filter><rule>` rules (read-only; downloads the configuration backup, needs the backup-download privilege) |
| `--allow-partial` | Write the YAML even when some elements could not be exported; they are listed in a header comment. Without it the command exits 1 and writes nothing |

The component is the extractor key the provider registers, not always the same as a resource type. The keys are `acmeclient.accounts`, `acmeclient.actions`, `acmeclient.certs`, `acmeclient.settings`, `acmeclient.validations`, `cron.jobs`, `firewall.aliases`, `firewall.categories`, `firewall.nat`, `firewall.rules`, `firewall.source_nat`, `hasync.settings`, `hostdiscovery`, `interfaces.assignments`, `interfaces.settings`, `interfaces.virtual_ips`, `interfaces.vlans`, `isc_to_kea`, `kea.dhcp4.ha`, `kea.dhcp4.ha_peers`, `kea.dhcp6.ha`, `kea.dhcp6.ha_peers`, `kea_dhcp`, `monit.alerts`, `monit.services`, `monit.settings`, `monit.tests`, `radvd`, `routing.gateways`, `routing.static`, `syslog.settings`, `system.firmware`, `system.tuning`, `tailscale.auth`, `tailscale.settings`, `tailscale.subnets`, `unbound.forwards`, `unbound.host_aliases`, `unbound.host_overrides` and `unbound.settings`. An unknown component is refused with this list.

!!! note "The command's own help example"
    The `--help` text of `config migrate` shows `--component vlans`. The registered key is `interfaces.vlans`, and `vlans` is refused as an unsupported component.

After a migration, plan and apply with `--add-only` until the YAML describes the whole box. For the ISC DHCP to Kea conversion see [ISC to Kea Migration](../guides/isc-to-kea-migration.md). For legacy filter rules see [Legacy Firewall Rule Migration](../guides/legacy-firewall-rule-migration.md). For moving a configuration to a new firewall see the [box-to-box runbook](../development/opnsense-resource-coverage.md#box-to-box-migration-runbook-template).

## Finalization Hooks

After an apply, the runner makes one reconfigure call per service whose components changed, however many of its types changed. The hook keys (`OPNsenseProvider.get_finalization_hooks`) are `kea_reconfigure`, `unbound_reconfigure`, `radvd_reconfigure`, `cron_reconfigure`, `openvpn_reconfigure`, `tunables_reconfigure`, `interfaces_settings_reconfigure`, `syslog_reconfigure`, `hasync_reconfigure`, `source_nat_apply`, `hostdiscovery_reconfigure`, `acmeclient_reconfigure`, `tailscale_reconfigure` and `monit_reconfigure`. A hook that fails fails the apply. Kea is reconfigured once per apply, after the last Kea write, so it keeps serving its old configuration until then (#2000).

### When an apply fails (#2033)

A component that fails does not cost the components already written their reloads. The runner still runs their hooks, then fails the apply with the original error first; a reload that fails adds its own line to the error and does not stop the other reloads. Reloads that could activate half-written configuration are held back until an apply succeeds: the failed component's own reload, also when a written component shares it, and any reload still owed from an earlier apply. A failed firewall rule, NAT rule or alias holds back `source_nat_apply`, which reloads the whole packet filter. The result still reports the applied components, so their resources are recorded as applied and the objects released before the failure are recorded as released.

The reloads stay out of the run when they cannot work: if the firewall stopped answering (a transport error or timeout) or the management address cutover failed, no hook is tried, and a hook that finds the box unreachable ends the run of hooks, so a dead firewall costs one timeout, not one per hook. The HA sync does not run after a failure either, since the failed component may be half written; it stays owed.

Every reload that did not run or failed is recorded in the state database as a `reload_pending` row in `deployment_events` (no schema change), per provider instance, and `reload_done` clears it. The next apply runs the owed reloads and the HA sync (with `changed` true) even though the plan shows no change, and prints which ones it is retrying. An apply with no change and nothing owed runs no reload. A `destroy` that fails partway leaves the HA sync owed the same way (#2034): the next apply or destroy runs it with `changed` true. The direct-API runner reports no per-resource outcomes, so a failed destroy records all its resources as failed; re-run it.

## HA Sync After Apply

When the firewall is the primary of an HA pair, an apply also has to push the config to the backup. After every component has applied and the finalization hooks have run, the provider reads `synchronize_to_ip` from the live `core/hasync/get`. If a backup is set, it calls `core/hasync_status/version` as a preflight and then `core/hasync_status/restartAll`, the action behind the GUI's "Synchronize and reconfigure all". `restartAll` does not start a service that this sync enables on the backup for the first time, so the provider also does that (see [Newly enabled services](#newly-enabled-services)). It runs after a successful `apply` and after a successful `destroy` (#1442), where `changed` is true when something was deleted, so the backup loses the removed resources too. It does not run on `plan` or after a failed component; after a failed apply that wrote something it stays owed and runs on the next apply (see [When an apply fails](#when-an-apply-fails-2033)). It runs after the `hasync.settings` reconfigure, so an apply that sets `synchronize_to_ip` for the first time syncs to the new target.

`ha_sync_after_apply` controls it:

| Value | Meaning |
|-------|---------|
| `true` (default) | Sync only when the apply created, updated or deleted something. A no-op apply restarts nothing on the backup, unless the node sets `ha_backup` and the backup lacks one of its CARP VIPs (see below). |
| `"always"` | Sync even when nothing changed. |
| `false` | Never sync. |

`ha_sync_timeout` (default `300` seconds) applies to every one of these calls. An unreachable backup makes the preflight answer only after about 60 seconds, so the 30 second client default would hide the endpoint's message. With `true`, a no-op apply on a node that sets `ha_backup` (see the firewalls table below) makes one more check. It reads the CARP VIPs of this node and of the `ha_backup` firewall, using `ha_sync_timeout` for both reads, and matches them on `(vhid, subnet)`. If the backup lacks any VIP the primary has, for example because the backup was rebuilt, the apply syncs as if something had changed. A VIP only the backup has does not trigger a sync. Without `ha_backup` the check does not run, and `"always"`, `false` and an apply that changed something behave as before. A bad value for either key fails `infra plan` and `infra apply` before anything is written.

The apply prints one status line, or one of these skips:

- `HA sync after apply disabled (ha_sync_after_apply: false)`
- `HA sync skipped: nothing changed`
- `HA sync skipped: no synchronize_to_ip on this node`
- `HA sync skipped: nothing changed, backup <name> has all N CARP VIP(s)`
- `HA sync skipped: nothing changed, no CARP VIPs on this node to compare with backup <name>`
- `HA sync skipped: nothing changed, could not read CARP state of ha_backup firewall '<name>': <error>`

When the check finds missing VIPs, the status line reads `HA sync to backup <ip>: backup <name> missing M of N CARP VIP(s), synchronized and reconfigured K service(s)`.

### Newly enabled services

The provider reads the backup's services with `core/hasync_status/services` before and after `restartAll`, and restarts each service that is only in the second list (`core/hasync_status/restart/{name}` or `.../{name}/{id}`). The status line names them, for example `..., synchronized and reconfigured 15 service(s), started kea-dhcp`.

- OPNsense caches the list for 5 seconds, so the provider waits between two reads when less time than that has passed. While a restarted service is not running yet, it reads the list again for about 30 seconds.
- A newly enabled service that still does not run fails the apply with an error that names it. Check that service on the backup: the next sync sees it as already enabled and does not check it again.
- `openvpn` does not fail the apply. A client instance that depends on a CARP address stays stopped on the backup, so the status line ends with `; not running on the backup: openvpn (<id>)`.
- A service that the sync disables keeps running on the backup until the backup restarts or the service is stopped there. OPNsense offers no remote action for it.
- If the list cannot be read, the sync still counts. The provider logs a warning and the status line ends with `; newly enabled services were not checked`.

### Sync failures

When the preflight or the sync fails, the apply fails with an error that names the backup address and the endpoint and quotes the endpoint's message, for example `HA sync to backup 192.0.2.2 failed at core/hasync_status/version: <message>`. A timeout or connection error names the backup, the endpoint and `ha_sync_timeout`.

**State after a failure.** The primary has already been written, so the next apply sees no difference on the primary. With the default `true`, it syncs only when the node sets `ha_backup` and the backup still lacks a CARP VIP of the primary, so a failed sync to a rebuilt backup retries on the next apply. Without `ha_backup`, or when the backup already has every VIP, apply once with `ha_sync_after_apply: "always"` to retry, then set it back.

!!! warning "Errors while pushing the config are not reported"
    OPNsense's `exec_sync` always answers `{"status": "done"}`, so a failure while pushing the config to the backup is not visible to InfraFoundry. A successful apply means the endpoints answered `ok`, not that the backup holds the config. Check the backup after the first sync.

## Several firewalls per environment

One environment can manage more than one firewall, for example an HA pair or two independent firewalls. List them under `firewalls:` and name the primary:

```yaml
provider_settings:
  opnsense:
    verify_ssl: true            # shared default; an entry may override it
    primary: fw-a
    firewalls:
      fw-a:
        api_url: https://fw-a.example.com
        api_key: secret://sops/opnsense/fw_a_key
        api_secret: secret://sops/opnsense/fw_a_secret
        ha_backup: fw-b         # compare CARP state with fw-b in `infra doctor`; also re-sync it when it lacks a CARP VIP
      fw-b:
        api_url: https://fw-b.example.com
        api_key: secret://sops/opnsense/fw_b_key
        api_secret: secret://sops/opnsense/fw_b_secret
        ha_sync_after_apply: false
```

| Key | Meaning |
|-----|---------|
| `firewalls` | Map of firewall name to its settings: `api_url`, `api_key`, `api_secret`, `ssh_*`, `verify_ssl`, `proxy`, `ha_sync_after_apply`, `ha_sync_timeout` and `ha_backup` (the firewall whose CARP state `infra doctor` compares, and whose missing CARP VIPs trigger an HA sync after a no-op apply) |
| `primary` | Name of the primary firewall. Required with more than one entry |
| `ha_backup` | On an entry: the firewall that is its HA backup. Enables the CARP pair check in `infra doctor`, and leaves the types its config sync owns to this firewall (see below) |

Top-level `verify_ssl`, `proxy`, `ssh_user`, `ssh_port`, `ssh_key`, `ha_sync_after_apply` and `ha_sync_timeout` are shared defaults; an entry overrides them. Combining `firewalls:` with a top-level `api_url`, `api_key`, `api_secret` or `ssh_host` is an error, and so is a `primary` or `ha_backup` that names no entry. Firewall names are lowercase letters, digits and `-`, 1 to 32 characters. The flat shape above is unchanged and means one unnamed firewall.

**Which firewall a resource goes to.** The most specific selection wins:

1. a `firewall:` key on the entry (in a list entry, or on a resource-centric item);
2. a top-level `firewall:` beside `opnsense:` in the file;
3. `firewall:` in the package's `infrafoundry.yml`;
4. the primary.

```yaml
# envs/<env>/opnsense/fw-b-settings.yaml
firewall: fw-b
opnsense:
  hasync:
    settings:
      pfsync_peer_ip: 192.0.2.1
```

Settings that exist once per node (`hasync.settings`, `system.watchdog`, `interfaces.assignments`, interface addresses) go in a file or package with `firewall: fw-b` and, for the primary, in a default one. Resources that OPNsense carries to the backup through HA sync default to the primary. To switch HA sync off on a node, declare `reset: true` in its `hasync.settings`; removing the block does not reset it. See [HA sync settings](../development/opnsense-resource-coverage.md#ha-sync-settings-1389).

**Each firewall is its own provider.** The primary keeps the provider id `opnsense`; every other firewall is `opnsense@<name>`. So a resource name can repeat on two firewalls (`lan` on both), but twice on one firewall is still a duplicate. The managed set and deletes are per firewall, the HA sync runs once per firewall, and checks such as CARP `vhid` reuse see only that firewall's resources. Firewalls apply one after another: the primary first, then the others (the reverse on destroy). Turning a flat configuration into a `firewalls:` map keeps its state: the primary's rows stay under `opnsense`. The rows of another firewall are under `opnsense@<name>`, so `state list --provider opnsense` lists the primary only. Each firewall also gets its own generated directory (`generated/<env>/terraform/opnsense@<name>/`; the primary keeps `opnsense/`) and its own local Terraform state, and all firewalls render from the same OPNsense templates.

**Selecting firewalls on the command line.** `infra plan`, `apply`, `destroy` and `doctor` take a repeatable `--firewall <name>`. `-P opnsense` selects every firewall that has resources. `--firewall` cannot be combined with `-p` or `-r`.

```bash
foundry infra apply --env <env> --firewall fw-b
```

**Output.** With `firewalls:` declared, runner lines read `opnsense_direct[fw-b]: ...` and `plan` and `doctor` messages start with `[fw-b] `. A flat configuration prints as before.

**Environment overrides apply to the primary only.** `OPNSENSE_*` variables do not redirect the other firewalls; with `INFRAFOUNDRY_ALLOW_ENV_OVERRIDE` set, a warning says they are ignored for them.

**Types the primary's config sync owns.** With `ha_backup: fw-b` on `fw-a`, the items in `fw-a`'s `hasync.settings` `sync_items` are pushed to `fw-b` and overwrite its copy. The types those items cover belong to `fw-a`. InfraFoundry reads `sync_items` from the primary's YAML, so a plan of `fw-b` needs no other box.

| Sync item | Types it covers |
|-----------|-----------------|
| `users` | `system.users`, `system.groups` |
| `certs` | `trust.cas`, `trust.certs` |
| `virtualip` | `interfaces.virtual_ips` |
| `staticroutes` | `routing.gateways`, `routing.static` |
| `syslog-ng` | `syslog.settings` |
| `cron` | `cron.jobs` |
| `sysctl` | `system.tuning` |
| `hostwatch` | `hostdiscovery` |
| `kea` | all `kea.*` types |
| `monit` | all `monit.*` types |
| `openvpn` | `openvpn.static_keys`, `openvpn.instances` |
| `rules` | `firewall.rules` |
| `categories` | `firewall.categories` |
| `aliases` | `firewall.aliases` |
| `nat` | `firewall.nat`, `firewall.source_nat` |
| `radvd` | `radvd` |
| `dnsresolver` | all `unbound.*` types |

The other items the box offers (`authservers`, `webgui`, `dhcrelay`, `dnsforwarder`, `shaper`, `captiveportal`, `ipsec`, `syslog`, `ntpd`, `opendns`, `ssh`, `ifgroups`, `schedules`, `lvtemplate`, `suricata`, `wireguard`) cover no InfraFoundry type. `syslog` is NetFlow, not syslog. Never synced, so always owned by each firewall: `system.firmware`, `system.watchdog`, `interfaces.settings`, `interfaces.vlans`, `interfaces.assignments`, `hasync.settings`, `acmeclient.*` and `tailscale.*`.

- **Plan, apply and drift** skip the synced types on `fw-b` and print one line, for example `opnsense_direct[fw-b]: skipped, config sync from fw-a owns: firewall.aliases, firewall.rules`. Nothing of them is read, written or deleted there.
- **Validation** (`infra plan` offline and `infra doctor`) fails a synced type declared for `fw-b`. The next sync would overwrite it. Declare it on `fw-a`, or take the item out of `fw-a`'s `sync_items`. This includes the Kea peers and settings and the Unbound settings when `kea` or `dnsresolver` is synced. Adding the item on `fw-a` and removing the block from `fw-b` in one change is valid.
- **State.** A full apply of `fw-b` marks the rows it holds for synced types as deleted. It does not touch the box. A filtered or `--add-only` apply releases nothing.
- **Destroy** of `fw-b` leaves the synced objects on the box. They go away when `fw-a` is destroyed and syncs.
- **Sync off** (`reset: true`, `synchronize_to_ip: ""` or `sync_items: []` on `fw-a`) means `fw-b` owns everything again. An undeclared `synchronize_to_ip` counts as synced, because only declared keys are written.
- **Unknown.** Without `hasync.settings` or `sync_items` on `fw-a` (or with an item this table does not know), InfraFoundry cannot tell which types are synced. Those types can still be declared, added and updated on `fw-b`, but nothing of them is deleted and their rows stay. The plan says to declare `sync_items` on `fw-a`, with `[]` if nothing is synced.
- **Marker types.** `firewall.rules`, `firewall.nat` and `cron.jobs` on an HA backup delete only the names `fw-b` applied itself and extra copies of a name its YAML declares. Other tagged objects show as `unmanaged (kept)`. If `fw-b` once held synced copies, remove the leftovers by hand.

Order matters. To turn a sync item on, apply `fw-a` first, then `fw-b`. To take an item out, apply `fw-a` first as well. The objects the sync already copied to `fw-b` stay there until you remove them by hand. `--firewall fw-b` alone can delete only objects its own state rows list.

A `synchronize_to_ip` on a firewall without `ha_backup` is a warning when the environment declares more than one firewall. Its target may be a firewall InfraFoundry does not manage, so it is not an error.

**CARP pair check.** With `ha_backup: fw-b` on `fw-a`, `infra doctor` also reads the CARP state on `fw-b` through its own credentials and compares every VIP by `vhid` and subnet. MASTER on `fw-a` and BACKUP on `fw-b` passes. A VIP missing on `fw-b`, MASTER on both nodes, or any other state is an error. If `fw-b` cannot be read the result is a warning. The per-node CARP health check still runs for each firewall. A firewall that another entry names as its `ha_backup` is checked as a backup: every VIP is expected BACKUP, a MASTER VIP is an error, and there is no role warning or split check. See [ADR-0024](../decisions/0024-opnsense-firewalls-are-provider-instances-several-per-environment.md).

### OpenVPN client on a failover pair

An OpenVPN client must run on one node only. Declare the instance on both firewalls with [`carp_depend_on`](../development/opnsense-resource-coverage.md#openvpn-carp-dependency-2182). This example is for a pair where `fw-a` syncs `virtualip`, but not `openvpn` or `certs`. The virtual IP is declared on `fw-a` only, and `fw-b` gets it from the sync. If `openvpn` is synced, declare the instance on `fw-a` only.

```yaml
# envs/<env>/opnsense/fw-a-vpn.yaml
opnsense:
  trust:
    cas:
      - name: vpn-ca
        config:
          crt: |
            <PEM certificate>
  openvpn:
    instances:
      - name: office-vpn
        config:
          remote:
            - vpn.example.com
          ca_ref: vpn-ca
          carp_depend_on:
            interface: opt1
            vhid: "30"
```

The file for `fw-b` is the same, with `firewall: fw-b` at the top. Apply the primary first, so that the sync has put the virtual IP on the backup:

```bash
foundry infra apply --env <env> --firewall fw-a
foundry infra apply --env <env> --firewall fw-b
```

## Firmware Updates

`system.firmware` can update the box to the latest minor release before it installs plugins. Set `update: true`; `update_timeout` (seconds, default `1800`) covers the update job and the reboot wait. Without `update`, nothing changes and no update endpoint is called.

```yaml
opnsense:
  system:
    firmware:
      update: true
      plugins:
        - os-acme-client
```

`infra plan` runs a firmware check and lists a pending update as a change. **An update can reboot the firewall**; the plan warns when OPNsense expects one. `infra apply` starts the update, waits for the job and the reboot, confirms the new version, then installs plugins and writes settings. A major release upgrade is never part of apply; see [Major release upgrade](#major-release-upgrade). Settings such as `mirror`, `type` and `reboot` written in the same apply take effect from the next update. Details: [System firmware update (#1452)](../development/opnsense-resource-coverage.md#system-firmware-update-1452).

**Fresh box in one apply (#1458).** A box built from a base-release image can lack the endpoints a type needs, such as `firewall.source_nat` before OPNsense 26.1. Without `update: true`, such a type fails the plan with its usual error and nothing is applied. With `update: true` in the same run, the type is deferred instead: the plan lists it as "deferred until the firmware update". `infra apply` then runs the gateway step first (`interfaces.vlans`, `interfaces.assignments`, `routing.gateways`, whichever are in the run), so the box has a route to fetch the update. Next it applies `system.firmware`, then every other type in table order. It then re-checks the deferred types against the updated box and applies them. A type that the updated box still cannot serve fails with the normal error. `system.firmware` itself is never deferred. Without `update: true` the apply order and behavior are unchanged. The delete pass keeps its order (reverse table order).


### Major release upgrade

`foundry provider opnsense upgrade --env <env> --series <X.Y>` upgrades the environment's firewalls to a new major release (for example from 26.1 to 26.7). It is an operator command, not part of `infra apply`: it reinstalls the base system and reboots each firewall, possibly more than once, and traffic through the firewall is interrupted. Run it from a path that does not cross the firewall. Decision: [ADR-0059](../decisions/0059-opnsense-major-release-upgrades-are-an-operator-command-that-snapshots-first.md).

```bash
foundry provider opnsense upgrade --env lab --series 26.7 --dry-run
foundry provider opnsense upgrade --env lab --series 26.7
foundry provider opnsense upgrade --env lab --series 26.7 --firewall fw-b --yes
```

The command holds the environment lock for the whole run and checks every firewall read-only first. `--dry-run` stops there and exits 1 when anything is refused. A firewall is refused when:

- the firmware check reports an error;
- it is not on its latest minor release (run the minor update first);
- it does not offer the requested series, or offers none;
- it needs a reboot now (`needs_reboot`); the reboot the upgrade itself needs does not count;
- it does not support snapshots and `--no-snapshot` was not given;
- with `--firewall`, it is an HA primary whose backup is not on the target series yet.

Every reason is listed, and one refusal blocks the whole run. After one confirmation (skipped with `--yes`) it upgrades one firewall at a time and stops at the first failure. An HA backup is upgraded completely before its primary; unpaired firewalls follow. For each firewall:

1. A snapshot named `infrafoundry-pre-<X_Y>-<UTC timestamp>` is created and confirmed through the snapshot list. `--no-snapshot` skips it.
2. The upgrade starts and the command waits, within `--timeout` (default 3600 seconds), until the box reports the target series.
3. The version is verified, and the endpoints of this firewall's configured resource types are checked against the new release. An endpoint error after a successful upgrade exits non-zero with "the upgrade succeeded, but ...".
4. The command prints `Next: foundry infra plan --env <env> -P <provider-id>`.

A failure names the step, the version the box reports now, the snapshot and the firewalls that were not touched. To roll back, activate the snapshot (System > Snapshots) and reboot. Taking a snapshot is verified live; activating one and rolling back are not tested. See [Major upgrade (#2107)](../development/opnsense-resource-coverage.md#major-upgrade-2107).

## Drift Detection

`foundry infra drift detect` reads each OPNsense firewall through the API: it runs the same plan as `infra plan --add-only`, read-only, and counts the changes. A declared object that is missing from the firewall or differs from the YAML is drift. With `system.firmware` `update: true` the check reads the cached firmware status and never starts a firmware check; a firewall with no usable cached status is reported as not checked (run `infra plan` once). `infra drift remediate` never updates firmware: it skips the update, says so, and applies the rest. See the [drift detection guide](../guides/drift-detection.md#opnsense-and-the-other-direct-api-providers) for what is and is not reported.

## Endpoint and Version Check

During `infra plan` (and so `infra apply`) and `infra doctor`, the box's OPNsense version is read and each type's endpoints are checked against it (`check_endpoint_support`). A type whose endpoints that version lacks is reported as an error, and an unreadable setting or unknown version is reported as a warning. See [Endpoint registry and version check](../development/opnsense-resource-coverage.md#endpoint-registry-and-version-check-1239).

## Validation and Checks

```bash
foundry infra doctor --env <env> -P opnsense
```

After an apply that changed Kea DHCPv4 subnets or reservations, the active leases (`kea/leases4/search`) are compared with the reservations, and a client that holds an address other than its reservation is reported as a warning (#2000).

The check tests connectivity to the API (`validate_connectivity`), that referenced OPNsense resources exist, and the endpoint support described above (`validate_references`).

`source_net`, `destination_net` and `target` in firewall and NAT rules accept `<iface>` and `<iface>ip` for every managed or live interface assignment, such as `opt1` and `opt1ip`. `infra doctor` also reads the box's rule network options (`firewall/filter/listNetworkSelectOptions`) to accept the keywords the installed version offers, such as `lo0`, and falls back to the built-in set when that read fails. A keyword for an interface that is not assigned still warns.

`infra doctor` also warns when a `kea.dhcp4.subnets` entry sets `auto_collect: false` and no `routers`: applying it clears the router the box has (see [Reading the plan](#reading-the-plan)). It also warns when an entry sets `auto_collect: true` together with `routers`, `dns_servers` or `ntp_servers`. Saving the Kea DHCPv4 settings re-runs auto-collect and overwrites those values; set `auto_collect: false` to keep them. A subnet with `auto_collect: true` and no `routers` or `dns_servers` gets the interface address, see [Kea DHCPv4 subnet options](#kea-dhcpv4-subnet-options). See [Kea DHCPv4 high availability](../development/opnsense-resource-coverage.md#kea-dhcpv4-high-availability-1392).

`infra plan`, `infra apply` and `infra doctor` warn when a CARP `vhid` is reused on more than one interface. They fail when two `mode: carp` entries on one interface share a `vhid`, which OPNsense rejects during the apply, and when a CARP virtual IP lies outside the static subnet of its interface in config (or outside the subnet of an `ipalias` virtual IP on that interface). The subnet check is skipped when the interface address is not static in config, and for `ipalias` and `proxyarp` virtual IPs.

`infra plan`, `infra apply` and `infra doctor` check the [`carp_depend_on`](../development/opnsense-resource-coverage.md#openvpn-carp-dependency-2182) of an OpenVPN instance. It needs `interface` and `vhid`. When CARP virtual IPs are declared for the firewall, or synced from its HA primary, the pair must match one of them.

An `ipalias` virtual IP may set `vhid` to bind the alias to a CARP VHID, so on an HA pair it is active only on the CARP master. To share an IPv4 and an IPv6 address on one interface, declare one as `mode: carp` and the other as `mode: ipalias` with the same `vhid`. `infra plan`, `infra apply` and `infra doctor` fail when that `vhid` is not an integer from 1 to 255 or names no CARP virtual IP on the same interface in config. Changing or removing it updates the alias in place. `vhid` on a `proxyarp` virtual IP warns.

```yaml
interfaces:
  virtual_ips:
    lan-carp:
      mode: carp
      interface: lan
      address: 192.0.2.254
      network: "24"
      vhid: 1
      password: secret://sops/opnsense/carp_passwords/lan
    lan-old-gateway:
      mode: ipalias
      interface: lan
      address: 192.0.2.1
      network: "24"
      vhid: 1
```

`infra doctor` also reports CARP pair health. It reads the CARP VIP state and, when `synchronize_to_ip` is set, asks the peer for its version through `core/hasync_status/version`. A node with `synchronize_to_ip` set is the sync source and is expected to be MASTER on every VIP. The report is an error when a VIP is not MASTER on the sync source, when a VIP is in INIT or DISABLED, when MASTER and BACKUP VIPs are mixed on a node with no sync target, when CARP is disabled (`allow` is 0), or when the peer does not answer. It is a warning when maintenance mode is on, the demotion counter is above 0, there are CARP VIPs but no `synchronize_to_ip` (the role is unknown), or the peer answers without a version. A single node, with no CARP VIPs and no sync target, produces no output. The per-VIP lines appear with `--verbose`. An unreachable peer takes about 60 seconds to report, and never longer than `ha_sync_timeout`. A both-MASTER split cannot be seen from the primary alone; an unreachable peer is reported as "cannot be ruled out". See [CARP pair health](../development/opnsense-resource-coverage.md#carp-pair-health-1393).

That warning also appears on `infra plan` and `infra apply`, which run the OPNsense checks that need no API access. The checks that compare against the live box (aliases, interfaces, gateways, Unbound overrides) remain doctor-only. See [Validation during plan and apply](../usage/validation.md#validation-during-plan-and-apply).

## Examples

A plan that touches only OPNsense, without deleting anything the YAML omits:

```bash
foundry infra plan --env <env> -P opnsense --add-only
```

A plan for one resource by name:

```bash
foundry infra plan --env <env> -r trusted-hosts
```

## Related Documentation

- [OPNsense Resource Coverage](../development/opnsense-resource-coverage.md)
- [Dependency and Execution Ordering](../configuration/dependency-ordering.md)
- [ADR-0014: Direct-API Apply](../decisions/0014-opnsense-direct-api-apply-mechanism.md)
- [ADR-0016: Nested YAML Schema](../decisions/0016-direct-opnsense-nested-yaml-schema.md)
- [ADR-0018: Managed-Set Deletes](../decisions/0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)
- [Tailscale Provider](tailscale.md)

## Troubleshooting

- **A plugin-backed type fails because the plugin is missing.** See the "Plugin not installed" subsections of [ACME client](../development/opnsense-resource-coverage.md#acme-client-790) and [Tailscale](../development/opnsense-resource-coverage.md#tailscale-787) in the coverage document. `system.firmware` installs the plugins.
- **A firmware update fails or times out.** The error carries the tail of the firmware log. Raise `update_timeout` if the box was still rebooting, and check the box before re-applying; a second apply continues from the current version.
- **Connection or authentication errors.** See [IF-API-002](../reference/errors.md#if-api-002-connection-failed) and [IF-API-003](../reference/errors.md#if-api-003-authentication-failed), and run `foundry infra doctor --env <env> -P opnsense`.
- **Unsupported resource type.** See [Unsupported types](#unsupported-types).
- **Anything else.** See [Troubleshooting Common Errors](../guides/troubleshooting.md).
