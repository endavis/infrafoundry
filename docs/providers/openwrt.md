---
title: "OpenWrt Provider"
description: "Manage an OpenWrt device over SSH with generated community.openwrt playbooks, a check-mode plan and ubus apply with automatic rollback"
audience:
  - users
tags:
  - providers
---

# OpenWrt Provider

The OpenWrt provider manages one or more OpenWrt devices (stock OpenWrt or a vendor build such as GL.iNet) through UCI. It generates an Ansible playbook for the [`community.openwrt`](https://galaxy.ansible.com/ui/repo/published/community/openwrt/) collection and runs it with `ansible-playbook`. It does not generate Terraform. The decision and the rejected alternatives are in [ADR-0028](../decisions/0028-openwrt-devices-are-managed-through-generated-communityopenwrt-playbooks-with-ubus-apply-rollback.md).

For a read-only backup of a device InfraFoundry does not manage, see [Device config collectors](../guides/device-config-collectors.md) (`openwrt-ssh`).

!!! note "Live verification"
    Verified on stock OpenWrt 25.12.6 (a test VM), with `infra apply`:

    - a check-mode plan detected a pool change, a new lease and a new port forward, and left a converged interface clean;
    - an apply made those changes, confirmed them, and they outlasted the rollback timeout; the re-plan was clean;
    - an apply deleted the lease and the port forward (`absent: true`) and restored the pool; the re-plan was clean;
    - a confirmed management-address change to an address the controller cannot reach failed with `INFRAFOUNDRY_ROLLBACK_PENDING`, and the device reverted to its old address by itself, with nothing left staged. The rpcd session's save directory stays until the session expires (the rollback timeout plus 300 seconds), then rpcd removes it.

    Verified on a GL.iNet device running OpenWrt 23.05, with the replay: an apply that changed a DHCP pool and was confirmed, a restore, and a clean re-plan after each, with nothing left staged. Over a slow SSH path each task costs one SSH round trip per module transfer; on that device an apply took about 6 minutes.

    - a confirmed management-address change to another reachable address reconnected to the new address, confirmed, and held past the rollback timeout; a second change moved it back, and the re-plan was clean.

    Which services reload after an apply was not measured. Keep console or power access for the first apply on new hardware.

## Requirements

- `ansible-playbook` on the controller (the `ansible` dependency of InfraFoundry provides it).
- The `community.openwrt` collection, version 1.11.0 or later. The provider declares it, so `foundry deps check --env <env>` reports it and `foundry deps sync --env <env>` installs it.
- Key-based SSH to the device as a user that can run `uci` and `ubus` (normally `root`). Host-key checking is always on, even when `ANSIBLE_HOST_KEY_CHECKING=False` is set in the environment. Every connection checks the key under the settings `address` (ssh `HostKeyAlias`), whatever address it reaches the device at, so the reconnect after a management-address change is checked against the key you already trust. Add the key under the plain `address`, without a port, even when `ssh_port` is not 22; for example, `ssh -o HostKeyAlias=<address> -p <port> <user>@<address>` once. After you change `address` in the settings, add the key under the new address the same way. Or record the key in the config repo once with `foundry secrets host-keys`, so every controller verifies the same key: see [SSH host keys](#ssh-host-keys).
- No Python on the device. The collection's modules run in `ucode`, which `infra doctor` checks for at `/usr/bin/ucode`. The modules and the handover script also need the ucode modules `fs`, `uci` and `ubus` (packages `ucode-mod-fs`, `ucode-mod-uci`, `ucode-mod-ubus`); `infra doctor` checks that they load. See [ucode modules](#ucode-modules).
- On the device, `ubus call uci apply` must accept `rollback` and `uci confirm` must exist. `infra doctor` checks both.
- Both apply to every UCI type except `glinet.host_allowlist`, which uses the plain `uci` CLI. `infra doctor` checks them only when a declared resource needs them (it reports them as not needed for a device that declares only an allowlist) and, when an allowlist is declared, checks that `oui-httpd.main` exists.

## Settings

One device, under `provider_settings.openwrt` in `envs/<env>/settings.yaml`:

```yaml
providers:
  - openwrt

provider_settings:
  openwrt:
    address: 192.0.2.2
    ssh_user: root                    # default
    ssh_port: 22                      # default
    ssh_private_key_file: ~/.ssh/example_key
    rollback_timeout: 90              # seconds, 30-600, default 90
    connect_timeout: 10               # seconds, default 10
    install_ucode_modules: false      # default; true lets apply install missing ucode modules
```

`secret://sops/...` references resolve from the environment's SOPS secrets. Over SSH the provider stores no password; the one exception is the web password of a [`glinet.firmware`](#glinet-firmware) resource. With a `secret_backends.bitwarden` block in `settings.yaml`, `secret://bitwarden/<item>/<field>` works wherever `secret://sops/...` does ([Bitwarden / Vaultwarden secret backend](../configuration/secrets-vaultwarden.md)).

To manage several devices from one environment, see [Several devices per environment](#several-devices-per-environment).

## SSH host keys

By default a device's host key is checked against the controller's own `known_hosts`, so each controller needs it recorded once by hand. To record it once for every controller, pin it in the config repo:

```bash
foundry secrets host-keys --env dev
```

The command scans the ed25519 key of every declared device from the controller, with `ssh-keyscan`, and writes it into the environment's SOPS file `envs/<env>/secrets.yaml`. This is trust on first use, so check the printed fingerprint against the device before you rely on it.

```yaml
ssh_host_keys:
  openwrt:
    office:   # the device name under devices:, or "openwrt" for a flat configuration
      ed25519_public: "ssh-ed25519 AAAA..."
```

- A device with a recorded key is skipped. `--regenerate <device>` scans it again and replaces the key; use it after the device was reset or reinstalled.
- `--dry-run` prints `would pin` and scans nothing. `--package` limits the run to packages and skips devices.
- A device that cannot be reached prints `failed` and the command exits 1; the other devices are still recorded.
- With a recorded key, every SSH connection to the device (the apply and plan runs, `infra doctor`, `glinet.tailscale`, the firmware upgrade's host-key check and the certificate install) uses `StrictHostKeyChecking=yes` against a pinned `known_hosts` file that holds only that key, with `HostKeyAlias` set to `address`. A different key is refused, and the error names the `ssh_host_keys.openwrt.<device>.ed25519_public` path and the `--regenerate` fix, never the key.
- With `secret_store: bitwarden` the key is stored in the vault item `<item_prefix><env>/ssh-host-key/openwrt/<device>` instead, and read from there when the device settings load; the SOPS entry is the fallback. A vault failure fails the settings load, and `infra doctor` reports it as a failed `openwrt_host_key` check, never with the key. See [Storing generated secrets](../configuration/secrets-vaultwarden.md#storing-generated-secrets).
- Without a recorded key nothing changes.
- A `ProxyJump` in your ssh configuration is not supported for a pinned device: the key is checked for the device you connect to directly.
- `infra doctor` reports `openwrt_host_key` when the recorded value is not an ed25519 public key.

The decision is in [ADR-0050](../decisions/0050-openwrt-device-ssh-host-keys-are-recorded-in-the-config-repo-with-explicit-trust-on-first-use.md).

## Several devices per environment

Declare a `devices:` map instead of a flat `address`. Shared defaults (`ssh_user`, `ssh_port`, `ssh_private_key_file`, `rollback_timeout`, `connect_timeout`, `install_ucode_modules`) sit beside the map and an entry overrides them:

```yaml
provider_settings:
  openwrt:
    ssh_user: root
    primary: gateway
    devices:
      gateway:
        address: 192.0.2.2
      office:
        address: 198.51.100.2
        ssh_port: 2222
```

- The flat shape is unchanged. Combining `devices:` with a top-level `address` is an error, `primary` is required once more than one device is declared, and device names are 1-32 characters of lowercase letters, digits and `-`.
- The primary keeps the provider id `openwrt`; every other device is `openwrt@<name>`. Converting a flat configuration to `devices:` with the same device as `primary` keeps its state rows and its `generated/<env>/ansible/openwrt/` directory. Other devices get `ansible/openwrt@<name>/`, so each has its own inventory and its own `HostKeyAlias` (that device's address).
- A resource picks its device with `device:`, most specific first: the entry's own `device:`, a file-level `device:` beside `resources:`, the package manifest's `device:`, then the primary. Use the resource-centric format:

```yaml
device: office
resources:
  - name: printer
    type: dhcp.host
    provider: openwrt
    config: {mac: "02:00:00:00:00:0a", ip: 192.0.2.50}
  - name: lan
    type: network.interface
    provider: openwrt
    device: gateway
    config: {ipaddr: 192.0.2.1, netmask: 255.255.255.0}
```

  The same resource name may exist on two devices. `device:` on a resource of another provider is an ordinary field and is not read as a selection.
- `-P openwrt` runs the primary and every declared device that has resources. `--device <name>` (repeatable) selects single devices: `openwrt` for the primary, `openwrt@<name>` for the others. It works on `infra plan`, `apply`, `destroy` and `doctor`, and on `infra drift detect`, and is mutually exclusive with `-p` and `-r`. `-P openwrt --device <name>` narrows to the named devices; an undeclared name fails with the declared ones listed.
  Example: `foundry infra plan --env dev --device office`.
- `infra doctor` prefixes each device's results with `[<name>] `, and the runner prints `openwrt_ansible[<name>]`. OpenWrt reads no environment overrides, so ADR-0024's primary-only rule has nothing to apply to.

### Transient devices

A device that is often off or away (a travel router) is marked `transient: true` in its own entry, or at the top level of a flat single-device configuration. `transient` beside a `devices:` map, a value other than `true` or `false`, and the setting on a provider other than `openwrt` are configuration errors.

```yaml
provider_settings:
  openwrt:
    primary: gateway
    devices:
      gateway:
        address: 192.0.2.2
      travel-router:
        address: 198.51.100.2
        transient: true
```

Before any work on a transient device, `infra plan`, `infra apply`, `infra drift detect` and `provider openwrt upgrade` open a TCP connection to its `address` and `ssh_port`, waiting up to `connect_timeout` seconds. The device counts as unreachable when the connection times out, is refused, the name does not resolve or there is no route. It is then skipped with a warning (`openwrt@travel-router: offline, skipped (connection timed out)`) and the run carries on with the other devices. The run ends with `Skipped (offline, not checked): openwrt@travel-router`.

- A skipped device gets no state rows: no planned, active or deleted resources, and the previous rows stay as they were. `infra drift detect` reports it as "offline, not checked", never as in sync.
- Anything that fails after the connection is made still fails the run: a changed host key, a refused login, a validation error, a failed change, and a device that drops after the probe.
- `--strict` on those four commands fails the run when a transient device is unreachable instead of skipping it.
- A dry run does not probe. A device without `transient: true` is never probed, so an unreachable one fails the run as before.

`foundry health check` reports an unreachable transient device as `offline` with the outcome marked expected, so it does not fail the run; see [Health Checks](../usage/health-checks.md#transient-devices). The decision is in [ADR-0046](../decisions/0046-transient-provider-instances-are-skipped-when-a-tcp-probe-finds-them-unreachable.md).

The decision is in [ADR-0035](../decisions/0035-openwrt-devices-are-provider-instances-several-per-environment.md), which builds on [ADR-0024](../decisions/0024-opnsense-firewalls-are-provider-instances-several-per-environment.md).

## Supported Resources

Declare resources in the resource-centric format. Field names are the UCI option names, with the exceptions noted below. Resource names must be unique within the provider, so two resources for the same interface need different names and an explicit `interface`.

| Type | UCI section | Identity key | Deletable |
|------|-------------|--------------|-----------|
| `network.interface` | `network.<interface>` (a named section) | `interface`, default the resource name | no |
| `dhcp.pool` | `dhcp` section of type `dhcp` | `interface`, default the resource name | no |
| `dhcp.host` | `dhcp` section of type `host` (a static lease) | `mac` | yes |
| `firewall.redirect` | `firewall` section of type `redirect` (a port forward) | `name`, default the resource name | yes |
| `glinet.host_allowlist` | `oui-httpd.main`, option `allowed_host` (a list; [GL.iNet admin host allowlist](#glinet-admin-host-allowlist)) | none; one per device | no |
| `glinet.firmware` | none; keeps a GL.iNet router's firmware at the vendor's latest release ([GL.iNet firmware](#glinet-firmware)) | the resource name | no |
| `glinet.tailscale` | none; pins a GL.iNet router's Tailscale version and Tailscale SSH ([GL.iNet Tailscale version](#glinet-tailscale-version)) | none; one per device | no |

```yaml
# envs/travel/resources/router.yaml
resources:
  - name: lan-interface
    provider: openwrt
    type: network.interface
    config:
      interface: lan
      ipaddr: 192.0.2.1
      netmask: 255.255.255.0

  - name: lan-dhcp
    provider: openwrt
    type: dhcp.pool
    config:
      interface: lan
      start: 100
      limit: 150
      leasetime: 12h

  - name: printer
    provider: openwrt
    type: dhcp.host
    config:
      mac: 02:00:00:00:00:0a
      ip: 192.0.2.50
      hostname: printer-1      # the UCI option "name"
      leasetime: 12h

  - name: web
    provider: openwrt
    type: firewall.redirect
    config:
      src_dport: 8080
      dest_ip: 192.0.2.50
      dest_port: 80            # src: wan, dest: lan, proto: tcp udp, target: DNAT by default
```

Notes on the fields:

- `network.interface`: `ipaddr` must be a plain IPv4 address with a separate dotted `netmask`; CIDR is rejected. `proto` is optional and left alone when absent.
- `dhcp.host`: `hostname` sets the UCI option `name`, because the resource loaders copy the resource name into `config.name`. `absent: true` deletes the lease.
- `firewall.redirect`: `absent: true` deletes the forward. `enabled` is a boolean.
- Values compare as UCI stores them: integers as `"100"`, booleans as `"1"` and `"0"`, `proto` as a space-joined string. A converged device plans clean.
- Text values may not contain control characters or Jinja markers (`{{`, `{%`, `{#`), because they end up in a generated playbook.

## GL.iNet firmware

A `glinet.firmware` resource keeps one GL.iNet router's firmware at the vendor's latest release ([ADR-0036](../decisions/0036-glinet-firmware-is-upgraded-through-the-vendor-online-upgrade-by-a-provider-command.md), issue #1655). It takes no fields, and a device may have at most one. Like any resource it addresses a device with `device:` (see [Several devices per environment](#several-devices-per-environment)).

```yaml
# envs/dev/resources/router.yaml
device: office
resources:
  - name: firmware
    type: glinet.firmware
```

The upgrade uses the router's web JSON-RPC API (the vendor's online upgrade), so it needs web settings beside the SSH ones:

| Key | Default | Notes |
|-----|---------|-------|
| `web_username` | `root` | Shared default; a device entry overrides it. |
| `web_password` | none | Required. Normally a `secret://` reference. Shared default; a device entry overrides it. One secret per device is recommended. |
| `web_port` | 443 | 1-65535. |
| `upgrade_timeout` | 1200 | Seconds, 300-3600. Bounds the wait from the upgrade request until the router answers again. |
| `tls_fingerprint` | none | SHA-256 of the router's certificate, 64 hex characters, with or without `:`. Per-device only. |
| `verify_ssl` | `true` | `false` skips the certificate check. Unsafe, per-device only. |

Either `tls_fingerprint` or `verify_ssl: false` is required. Get the pin with:

```bash
openssl s_client -connect 192.0.2.2:443 </dev/null | openssl x509 -noout -fingerprint -sha256
```

```yaml
provider_settings:
  openwrt:
    primary: office
    devices:
      office:
        address: 192.0.2.2
        web_password: secret://sops/openwrt/office_web
        tls_fingerprint: "AB:CD:EF:00:11:22:33:44:55:66:77:88:99:AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99:AA:BB:CC"
```

The pin is checked during the TLS handshake, before any request is sent. `verify_ssl: false` logs a warning on every connection. Once InfraFoundry has installed a Let's Encrypt production certificate on the router, the client checks the CA chain and the certificate's host name instead of the pin, see [Install target for certificates](#install-target-for-certificates).

### Plan and upgrade

`foundry infra plan` logs in once per device, asks the router whether the vendor offers a newer release and prints one line, for example `glinet.firmware 'firmware': up to date (4.8.7)` or `glinet.firmware 'firmware': 4.8.7 → 4.8.8 available (run foundry provider openwrt upgrade --env dev)`. The line never makes the plan "have changes", and `infra apply` never upgrades. A failed check (router unreachable, pin mismatch, login refused) prints a warning and does not fail the plan. Drift runs and runs that exclude the resource do not log in. An unreachable [transient](#transient-devices) device is skipped before the check.

```bash
foundry provider openwrt upgrade --env dev [--device office] [--yes] [--lock-timeout 60]
```

The command holds the environment lock, checks every selected device read-only, prints a table, asks once (unless `--yes`), then upgrades the devices one at a time in declaration order, keeping the configuration and packages. It waits for the router to reboot, verifies the SSH host key (retrying until the upgrade timeout, since the router's SSH may be served by another daemon until boot finishes, and passing only when the pinned key is presented) and that the router reports the confirmed version, then re-plans the upgraded devices. The first failure stops the run, and the error lists the devices upgraded, failed and not attempted. `--device` is an error for an undeclared device, a device without a `glinet.firmware` resource, or a flat configuration.

While a device upgrades, the command prints one timestamped line (local time with its UTC offset) per stage boundary, prefixed with the device label. The last line printed before a failure is the last stage that completed. For example (timestamps are illustrative):

```text
[2026-01-15 10:00:00 +0000] 'router-a': upgrading to 4.8.8 ...
[2026-01-15 10:00:03 +0000] 'router-a': upgrade to 4.8.8 requested
[2026-01-15 10:03:10 +0000] 'router-a': router down
[2026-01-15 10:04:30 +0000] 'router-a': router back up
[2026-01-15 10:04:35 +0000] 'router-a': SSH host key verified
[2026-01-15 10:04:36 +0000] 'router-a': router running 4.8.8
[2026-01-15 10:04:36 +0000] 'router-a': now on 4.8.8.
[2026-01-15 10:04:36 +0000] re-plan started
```

### Risks

- A flash cannot be rolled back automatically.
- The router locks out after repeated failed logins, so a failed login is never retried. Fix `web_password` before running again.
- `verify_ssl: false` lets anyone on the path read the password. Pin the certificate instead.
- A new certificate after an upgrade fails the pin ("re-pin `tls_fingerprint`"). A router that serves an installed production certificate is not affected: the client validates it instead of pinning, but a firmware upgrade may replace that certificate, see [Install target for certificates](#install-target-for-certificates).
- A device whose only resource is `glinet.firmware` needs no SSH for apply, but the upgrade still needs SSH for the post-reboot host-key check, which uses no credential, so password-only SSH is enough.

### Choices and unverified details

- A run with nothing to stage, delete or forget (a firmware-only device, in apply and in destroy) skips the ansible pass.
- The login hash is `sha256(user:cipher:nonce)`. If the challenge carries a `hash-method` (`md5`, `sha256` or `sha512`) that method is used instead; an unknown one stops before `login` is sent.
- **Unverified against a real router:** the `hash-method` field, the shape of the `logout` request (`{"method": "logout", "params": {"sid": ...}}`; logout errors are ignored), and the exact reply of `check_firmware_online` when an update is offered (read from the web UI's code, `version_new`).

## GL.iNet Tailscale version

A `glinet.tailscale` resource pins the Tailscale version and the Tailscale SSH setting of one GL.iNet router ([ADR-0044](../decisions/0044-glinet-tailscale-is-pinned-to-a-version-and-installed-by-apply-from-a-checksum-verified-build.md), issues #1742 and #1746). The firmware bundles a Tailscale build that lags the releases. A device may have at most one, addressed with `device:` like any resource.

```yaml
# envs/dev/resources/router.yaml
- name: tailscale
  provider: openwrt
  type: glinet.tailscale
  device: router-a
  version: "1.106.3"
  sha256: "<64 hex characters>"   # optional; the plan prints the value to pin
```

`version` must be `X.Y.Z`. `sha256` is optional and requires `version`. `ssh` is a boolean (Tailscale SSH on or off) and `confirm_management_change` a boolean. At least one of `version` and `ssh` is required, so a resource with only `ssh` turns Tailscale SSH on without swapping the router's vendor build. Unknown fields, a malformed value or a second resource on a device are validation errors.

### Tailscale SSH

`ssh: true|false` is read from `tailscale debug prefs` (`RunSSH`) and set with `tailscale set --ssh=<bool>`. `infra plan` prints `glinet.tailscale 'tailscale': ssh off → on` (or `ssh up to date (on)`) in addition to any version line; a difference counts as a change. With no `version`, plan and apply make no release lookup, download or install. When both are declared, apply installs the version first, then sets `ssh`. Apply reads the setting back; a non-zero exit or a setting that did not change fails the apply.

Turning SSH off on a router whose settings `address` is a tailnet address is refused at plan and apply, before any write, unless the resource sets `confirm_management_change: true`. An address counts as a tailnet address when it ends in `.ts.net`, is in `100.64.0.0/10` or `fd7a:115c:a1e0::/48`, resolves into `100.64.0.0/10`, or does not resolve. `100.64.0.0/10` is shared address space, so a router on an unrelated network in that range is refused too; the flag overrides it. With the flag over the tailnet, the change cuts the session it runs over, so it is launched detached and is not read back. Check the router over its LAN address afterwards.

### Plan

`infra plan` reads the installed version over SSH and prints one line: `glinet.tailscale 'tailscale': 1.102.3 → 1.106.3 (sha256 <hex>)` or `glinet.tailscale 'tailscale': up to date (1.106.3)`. A difference counts as a change (unlike the firmware offer), and drift runs probe too, so a firmware upgrade that restores the bundled Tailscale shows up as drift. Only the leading `X.Y.Z` of `tailscale version` is compared, so a `-tiny...` suffix is ignored. GitHub is queried only when a change is pending. The plan fails, with a message, when there is no release for the version, no build for the router's architecture, too little free flash, Tailscale is not installed in the `/usr/sbin/tailscaled` and `/usr/sbin/tailscale` layout, the declared `sha256` differs from the release's, or the SSH probe fails.

### Apply and rollback

After the ansible pass, one device at a time:

1. A read-only probe. If the version already matches, nothing is downloaded or written.
2. The build is downloaded on the controller and verified: its SHA-256 must equal the `checksums.txt` entry, the digest GitHub reports for the asset, and the declared `sha256`.
3. The build is streamed over SSH stdin to `/tmp/infrafoundry-tailscale/` on the router.
4. An install script runs detached, so it survives a Tailscale restart that cuts an SSH session running over the tailnet.
5. The controller polls a status file over fresh SSH connections until `ok` or `fail:<code>`, tolerating disconnects until a deadline.

The script re-checks the checksum (or the size where `sha256sum` is missing), checks free flash (the build plus 1 MB), checks that the staged build reports the declared version, backs up the current binary and the `tailscale` link, swaps atomically, restarts Tailscale, and verifies that `tailscale version` reports the declared version and the daemon is running. On any failure it restores the backup and restarts. The exit codes are 30 (staged build missing), 31 (checksum), 32 (flash), 33 (staged version), 34 (swap failed, previous kept), 35 (verification failed, previous restored) and 36 (restore failed; the backup stays at `/usr/sbin/tailscaled.infrafoundry-prev`).

SSH uses the provider settings and keeps strict host-key checking under the settings address. `/etc/tailscale`, `/etc/config/tailscale` and `/etc/sysupgrade.conf` are never touched and `tailscale up` never runs, so the node keeps its state, identity and tags.

### Removal and destroy

A resource removed from the YAML has its state row released on a full `infra apply` (not under `--add-only` or `-r`), and the device is not touched. `infra destroy` records a delete and leaves the installed binary.

### Build source, licence and trust

The builds are the published tiny (UPX) releases of [admonstrator/glinet-tailscale-updater](https://github.com/admonstrator/glinet-tailscale-updater) (MIT licence): tag `v<version>`, one `tailscaled-linux-<arch>` asset per architecture and a `checksums.txt`. They need no host tool and no extra dependency. The official static tarball is about 50 MB unpacked and does not fit a router with about 31 MB free.

### Risks

- A third-party build of a network daemon runs on the router. Pin `sha256` to review the exact build.
- A UPX binary unpacks into RAM when it starts.
- The build needs free flash of its size plus 1 MB.
- The unauthenticated GitHub API has a rate limit; one call is made per pending change and process.
- A firmware upgrade can replace the binary; `sysupgrade.conf` is not edited, so a revert shows up in the next plan or drift run and `apply` restores it. `foundry provider openwrt upgrade` only re-plans afterwards.
- A device that declares only a `glinet.tailscale` resource runs no `ansible-playbook`, and `infra doctor` reports the ucode and ubus rollback checks as not needed.

### Live verification

**Live-verified (#1742)** on an aarch64 GL.iNet router running firmware 4.8.5, reached over Tailscale SSH, with about 31 MB of free flash. The router ran a 1.102.3 tiny build over the vendor's packaged Tailscale.

| Step | Result |
| :--- | :--- |
| `infra plan` | `1.102.3 → 1.106.3 (sha256 …)` |
| `infra apply` | Installed 1.106.3 in under a minute and removed the staging directory. The node ID, node key and tags were unchanged. |
| A second `infra plan` | `up to date` |
| Reboot | The router came back on 1.106.3, with `tailscaled` running |

The router has `sha256sum` (the on-router checksum check runs) and `/usr/bin/gl_tailscale` (the restart goes through it). It has no `nohup`, which is why the script is detached with a subshell that ignores SIGHUP. The first live run, with `nohup`, failed: the script never started, and the router was left unchanged.

**Firmware upgrade (#1744):** a second aarch64 GL.iNet router, running firmware 4.11.0 with a 1.106.3 tiny build that `glinet.tailscale` had installed, was upgraded to 4.11.3 with `foundry provider openwrt upgrade`. Afterwards it still ran 1.106.3, and the next `infra plan` showed `up to date`. This was one upgrade on one model, so it is not a guarantee. A firmware upgrade that restores the bundled build still shows up as a change on the next plan and in drift.

The same upgrade changed the router's SSH host key, so the next SSH connection failed host-key verification until the new key was confirmed on the device. After a firmware upgrade, expect this and confirm the new key before the next plan or apply; never accept it blindly.

Not checked live: the byte-order probe on MIPS.

**Tailscale SSH (#1746):** a firmware upgrade was observed to keep Tailscale SSH enabled once (one router, 4.11.0 to 4.11.3); that is one upgrade on one model, not a guarantee.

**Tailscale SSH and GL's restart (#1746), checked live on a router running firmware 4.8.x:** the stock firmware does not keep Tailscale SSH on by itself.

- GL's interface hotplug hook runs `/usr/bin/gl_tailscale restart` on every `ifup`: a reboot, a WAN reconnect or a LAN change. That script runs `tailscale up --reset` without `--ssh`, so it turns Tailscale SSH off. Running it on its own turned `RunSSH` from true to false.
- The third-party [gl-tailscale-fix](https://github.com/RemoteToHome-io/gl-tailscale-fix) add-on ("Tailscale enhancements") installs a second hotplug hook that runs after GL's and re-applies its settings. With its Tailscale SSH toggle on (`ts-fix.settings.tailscale_ssh='1'`), it turns SSH back on. Replaying both hooks in order, as an `ifup` runs them, `RunSSH` was true again within 10 seconds and still true a minute later.
- Without the add-on, expect the next plan after any interface event to show `ssh off → on`. A router managed by its tailnet name is then unreachable until something turns SSH back on over another path. Install the add-on and enable its toggle on such a router; declare `ssh: true` as well, so a plan reports when the add-on is missing or its toggle is off.
- The version install restarts Tailscale through `gl_tailscale`, which also turns SSH off. Apply sets SSH after the install, so declare `ssh` together with `version` on a router that needs it.

Not checked live: the detached turn-off path over the tailnet.

## GL.iNet admin host allowlist

A `glinet.host_allowlist` resource declares the whole `oui-httpd.main.allowed_host` list of one GL.iNet device: the host names the admin page answers to (issue #1724). It takes one field, `hosts`, and a device may have at most one.

```yaml
- name: router-admin-names
  provider: openwrt
  type: glinet.host_allowlist
  device: router-a
  config:
    hosts: [router-a, router-a.example.com, 192.0.2.1]
```

- `hosts` is a non-empty list. Each entry is a DNS name (labels of letters, digits and `-`, an optional trailing dot) or a dotted IPv4 address. Schemes, ports, paths, whitespace, `_` and IPv6 are rejected, and so are duplicates, compared case-insensitively.
- The list is replaced as a whole, in the declared order. UCI compares lists in order, so a reorder is a change. `uci get` prints a single-value option and a one-item list the same way, so a single value equal to a one-item declaration plans clean.
- It runs over the plain `uci` CLI (`ansible.builtin.raw`), not the `community.openwrt` modules, so it works on GL.iNet firmware without `ucode` (on 21.02-based firmware the modules fail with `ucode: not found`). A run with only an allowlist calls no `community.openwrt` module.
- There is no ubus rollback: `allowed_host` only changes which names the web admin page answers to and cannot cut the SSH management connection. The edit is committed with `uci commit oui-httpd`, and a failure before the commit reverts it.
- The allowlist tasks form their own block, ahead of the generic preflight, with their own preflight: `uci -q changes oui-httpd` must be empty, or the run stops.
- The playbook never creates the section. A `uci -q get oui-httpd.main` guard runs at plan time too and stops the run with "device has no oui-httpd.main section (not a GL.iNet firmware)" when the section is missing, or with "could not run uci on the device (rc N)" for any other failure.
- `infra plan` lists the names that would be added and removed, for example `glinet.host_allowlist|router-admin-names: add router-a.example.com`.
- The admin service needs no reload: the web server reads the list on each request. The playbook can run `/etc/init.d/<service> reload` after the commit for a type that needs one; this type does not.
- **Live-verified (#1724)** on a GL.iNet router running firmware 4.11 on an OpenWrt 21.02 base, without `ucode`:
  - `infra doctor` passed, with the `ucode` and ubus rollback checks reported as not needed.
  - `infra plan` listed the two names to add, and `infra apply` committed them.
  - A second plan was clean.
  - The admin page then answered both new names with 200, and a name not on the list still got 403.

  Not run live: a router with `ucode` running the allowlist together with another UCI type in one run.
- Destroy only forgets the resource; the list stays on the device.

## Install target for certificates

A `certificate` resource of the [ACME provider](acme.md) can target a GL.iNet router, so the admin page and the RPC API serve a Let's Encrypt certificate instead of the self-signed one (issue #1687). GL.iNet firmware serves both from nginx, which reads `/etc/nginx/nginx.cer` (the leaf and the intermediates) and `/etc/nginx/nginx.key`.

```yaml
# envs/dev/acme/router/certificate.yaml
certificate:
  - name: router-a-cert
    names: [router-a.example.com]
    target:
      provider: openwrt
      device: router-a                              # optional; the primary device when omitted
      verify: {server_name: router-a.example.com}   # optional; port defaults to web_port
```

The target takes only `provider`, `device` and `verify` (`port`, `server_name`). The paths, owner, modes and reload are fixed, so `resource`, `fullchain_path`, `key_path`, `owner`, `sudo` and `reload` are rejected. `device` is a key of `provider_settings.openwrt.devices` and is refused when no `devices:` map exists. `server_name` is required when every name is a wildcard. The check connects to the device's `address` and sends this name.

The files go in over SSH with the settings the playbooks already use (`address`, `ssh_user`, `ssh_port`, `ssh_private_key_file`), strict about host keys and never prompting. The key travels on stdin, never on a command line. The install needs neither `ucode` nor `openssl` on the router, only busybox `sh`. Order:

1. Refuse a device without `/etc/nginx/conf.d/gl.conf` (stock OpenWrt, or a firmware that is not GL.iNet) and copy both files to `*.infrafoundry-prev`.
2. Write both files as `*.infrafoundry-new` under `umask 077`, set `root:root` and the modes `0644` (certificate) and `0600` (key), move them in and run `nginx -t && nginx -s reload`. A failed move or reload restores the previous pair. The reload signals the running nginx master directly: the GL.iNet init script has no reload action, so `/etc/init.d/nginx reload` leaves the old pair loaded.
3. Check that the router serves the new certificate. For a production chain, also complete one TLS handshake with the validating RPC client.
4. A failed check moves the `*.infrafoundry-prev` files back and reloads nginx. The error says the previous certificate was restored, or, when that failed too, names the `*.infrafoundry-prev` files left on the router. Otherwise the `*.infrafoundry-prev` files are removed.

Error messages never carry PEM text.

### From the pin to CA validation

Once the router holds an installed Let's Encrypt production certificate that InfraFoundry put there, and it has not expired, the web client validates the CA chain (the system trust store) and the certificate's host name (`verify.server_name`, or the first plain name), whatever `tls_fingerprint` or `verify_ssl` say. The router is still reached at its `address`, which may be an IP literal. This applies to the device the certificate names, not to other devices of the environment. `tls_fingerprint` stays required: it is the fallback while no such certificate is installed. A certificate from the staging directory or a custom directory cannot pass CA validation, so the pin stays in use and a router that serves one fails the pin check until you re-pin or install a production certificate. After the device is rebuilt, see [Rebuilt target](acme.md#rebuilt-target).

A failed validation says so and points at `foundry certs renew`.

### Replaced certificates

A firmware upgrade, or a factory reset, can replace `/etc/nginx/nginx.cer` and `/etc/nginx/nginx.key`. Whether a normal upgrade keeps the pair (through a `keep.d/nginx-ssl` list) is not verified against a real router yet, so InfraFoundry does not rely on it:

- `foundry infra plan` makes one TLS handshake per certificate installed on the device and prints a warning when the router serves another certificate than the installed one, naming `foundry certs renew --env <env>`. A failed check is a warning too, and never fails the plan. Drift runs and targeted runs do not contact the router.
- `foundry certs renew` and `foundry certs issue` do the same check before they plan, and install the stored certificate again, without a new order, when the router serves another one.
- `foundry certs status` and `foundry certs renew --dry-run` stay offline: they report what the encrypted store says and never contact the router.

A router that cannot be reached is logged and skipped by that check; it does not fail the run.

### Out of scope

The WebDAV/Samba PEM that some firmware builds keep elsewhere is not touched.

## ucode modules

The collection's modules and InfraFoundry's handover script import the ucode modules `fs`, `uci` and `ubus`. A router that has `ucode` but not these modules fails at the first task. A GL.iNet firmware that ships `ucode` can lack them. A check pass needs `fs` and `uci`; a real run needs all three, so InfraFoundry always requires all three.

One read-only SSH probe asks the device which of them load (`ucode -e "import * as m from 'fs';"`, and the same for `uci` and `ubus`) and whether `opkg` exists. `infra doctor`, `infra plan`, `infra apply`, drift detection and `infra destroy` all use it. It runs only when the run uses the generic UCI block (not for a device with only `glinet.*` resources). A device without `ucode`, a probe that cannot run and an unreachable device report nothing here, and the run goes on exactly as before.

| Command | Modules missing, `install_ucode_modules` off (default) | Modules missing, `install_ucode_modules: true` |
| :--- | :--- | :--- |
| `infra doctor` | `openwrt_ucode` fails and names the missing packages | fails too, and says apply installs them |
| `infra plan` | fails, names the packages and the setting | succeeds with changes: `install package: ucode-mod-...`, and says the device's UCI changes cannot be previewed yet |
| `infra apply` | fails before any write | installs, shows the real plan, asks again, applies |
| drift detection | failed check naming the packages (drift is unknown) | the same; drift never installs |
| `infra destroy` | fails before any write | fails before any write; run `infra apply` first or install them by hand |

### Install

With `install_ucode_modules: true` (under `provider_settings.openwrt`, or in a `devices:` entry that overrides the shared value), apply installs only the missing packages of the fixed list `ucode-mod-fs`, `ucode-mod-uci`, `ucode-mod-ubus`:

1. `opkg list-installed`. If a needed package is already installed but its module does not load, the run stops: an install could upgrade it.
2. `opkg update`.
3. `opkg install --nodeps <missing packages>`. `--nodeps` guarantees nothing outside the list is pulled in.
4. The probe again. A module that still does not load is an error.

Nothing is upgraded, removed or forced. Each failing step stops the run with the tail of opkg's error. A device without `opkg` (an apk-based firmware) fails plan and apply with an error naming the packages; install them by hand.

### The second question

The packages are installed after you approve the plan, in the same run. Because the device's real UCI changes cannot be previewed before the modules exist, the run then plans again, shows that plan and asks again. Answering no leaves the packages installed and changes nothing else. With `--auto-approve`, apply installs, runs the check pass and its management-change refusals on the real diff, then writes. See [What was approved is applied](../usage/cli-reference.md#what-was-approved-is-applied).

### Firmware upgrades

A firmware upgrade can replace the packages. The probe runs on every plan, apply and doctor, so the next run notices and installs them again (or reports them with the setting off).

### Verification notes

Measured on a real router: `ucode -e "0;"` exits 0, `ucode -e "import * as m from 'math';"` exits 0, and the same import of `fs`, `uci` or `ubus` exits 255 while the packages are absent. `opkg` supports `--nodeps`. `opkg install --nodeps` was verified live on that router: an answered apply installed exactly the three packages, showed the real plan, asked again, changed a DHCP pool and left an empty next plan. Not tested on a device: `--auto-approve` with an install, a failed install, drift or destroy with modules missing, and a firmware upgrade that removes the packages.

## Matching and adoption

Every write uses `community.openwrt.uci` with `command: section` and `replace: false`, so options you set in the vendor UI and do not declare survive. The exception is `glinet.host_allowlist`, which replaces the whole `allowed_host` option over the plain `uci` CLI.

- `network.interface` is a named section (`network.lan`).
- A lease is matched by `mac` and created anonymous. A lease made in the vendor UI is adopted, never renamed.
- A port forward is matched by its `name` option, the same way.

Before each lease, the playbook fails the run when more than one `host` section has the MAC, or when a section has the MAC in the other letter case (`uci` compares strings exactly, so it would create a second lease). Fix the device, or use one spelling.

## Plan and diff

`infra plan` runs the playbook with `--check --diff`. Nothing is written to the device. The plan reports, per resource, whether it would change.

An unchanged resource that InfraFoundry does not manage yet is adopted into state on the next apply. This produces no device change and no plan change.

`infra drift detect` runs the same check pass, add-only, with the same managed set as `infra plan`. A value changed on the device out of band shows as drift, and a resource an earlier apply adopted is labelled `update`, not `create`.

## Apply and rollback

`infra apply` runs the check pass first and refuses a plan that could cut the management connection (see below). Then it runs the playbook for real. A `glinet.host_allowlist` resource is the exception: its own block runs first with the plain `uci` CLI and has no ubus rollback (see above). The steps below cover every other type:

1. A preflight fails the run when UCI changes are already pending on the device, so InfraFoundry never commits someone else's staged edits.
2. The `uci` tasks stage the changes without committing.
3. The playbook creates an rpcd session, grants it the `uci` scope, copies a small ucode helper to the device and runs it. The helper replays the staged changes into the session through the ubus `uci` API (`add`, `set`, `delete`, and a full-list `set` for list changes), then reverts the staging in the default cursor, and the playbook removes the helper. It stops with an error on a staged change it cannot replay (`rename`, `order`). Copying the staged files into the session's save directory is not used: on stock OpenWrt 25.12 rpcd's save directory is not named after the session id and is not exposed.
4. `ubus call uci apply` commits with `rollback` and the configured `rollback_timeout`.
5. The playbook resets the SSH connection, waits for the device (the timeout minus 15 seconds), then sends `ubus call uci confirm` and destroys the session.

If the device cannot be reached after the apply, nothing confirms, and the device reverts the change by itself when the timeout runs out. The result then says that the device did not confirm and reverts by itself (marker `INFRAFOUNDRY_ROLLBACK_PENDING` in the output). The marker appears only when the device did not confirm. Once `uci confirm` succeeded the device keeps the change: a lost connection while the session is destroyed afterwards is ignored and the run is reported as applied. If the connection is lost during the confirm itself, the result is unknown and the run fails without the marker; the device reverts the change by itself unless the confirm reached it, so check the device. If the run fails before the apply was reached, a rescue reverts the staged changes (in the default cursor and in the session) and destroys the session.

## Management-change refusal

A change to a `network.interface` is a management change when the settings `address` is in the interface's subnet before or after the change, when the address does not resolve to an IPv4 address, or when the change cannot be read from the check output. It is refused at plan time unless the resource sets `confirm_management_change: true`.

With the flag, and the settings `address` equal to the interface's current `ipaddr`, the run reconnects to the new `ipaddr` before it confirms. If it cannot, the device rolls back.

A `firewall.redirect` whose `src_dport` covers the settings `ssh_port` on the `wan` zone is refused offline in the same way, because it can take over SSH. Set `confirm_management_change: true` to allow it.

## Destroy and the managed set

`infra destroy` deletes the declared `dhcp.host` and `firewall.redirect` objects and only forgets `network.interface`, `dhcp.pool` and `glinet.host_allowlist` (the sections stay on the device).

InfraFoundry deletes an undeclared object only when it applied that object before ([ADR-0018](../decisions/0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)). A managed lease or port forward that is no longer in the YAML is deleted; a managed interface or pool is only forgotten. Both are skipped under `--add-only` and when `-r` narrows the run. Objects you made on the device stay untouched.

## Out of scope

- Wireless, system, and any config other than `network`, `dhcp`, `firewall` and the `oui-httpd` allowlist.
- Pinning a firmware version and flashing a local image: `glinet.firmware` installs the vendor's latest release only.
- Certificates other than the nginx pair: see [Install target for certificates](#install-target-for-certificates).
- Terraform.

## Stock OpenWrt and GL.iNet

The collection targets stock OpenWrt. GL.iNet builds are OpenWrt with a vendor UI on top; the lease and port-forward adoption above is what lets the two coexist. Vendor UIs may rewrite parts of the same configs, so declare only what you manage.

## Troubleshooting

| Symptom | Cause |
|---------|-------|
| `UCI changes are already pending` | Someone staged edits on the device. Commit or `uci revert` them. |
| `more than one dhcp host section has MAC ...` | Duplicate leases on the device. Remove one. |
| `a dhcp host section already has MAC ...` | The device stores the MAC in the other letter case. Use that spelling. |
| `... refused, it could cut the management connection` | See [Management-change refusal](#management-change-refusal). |
| `the device lacks the ucode modules (ucode-mod-...)` | The router has `ucode` but not the modules. Set `install_ucode_modules: true` to let apply install them, or install them by hand. See [ucode modules](#ucode-modules). |
| `the device did not confirm the change and reverts it by itself` | The device was unreachable after the apply. Check it, then run again. |
