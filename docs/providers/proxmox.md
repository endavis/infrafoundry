---
title: "Proxmox Provider"
description: "Manage Proxmox VMs, containers, templates, storage and node VLAN interfaces"
audience:
  - users
tags:
  - providers
---

# Proxmox Provider

The Proxmox provider manages virtual machines, containers, templates and
storage on a Proxmox Virtual Environment (PVE) cluster, mostly via the
`bpg/proxmox` Terraform provider. Node VLAN interfaces, node addresses, corosync
links and guest backups are managed over the Proxmox API.

## Supported Resources

| Type | Description |
|------|-------------|
| `vm` | QEMU VM (from template clone, cloud-init image download, OVA import, or raw disk image import) |
| `container` | LXC container with network and mount-point support |
| `template` | VM template from a remote image or clone source |
| `network` | Accepted, has no effect; validation warns |
| `node_vlan` | [VLAN interface of a node](#node-vlan-interfaces) (`vmbr0.60`) |
| `node_address` | [The address a node uses for itself](#node-address) |
| `storage` | NFS, CIFS, or directory-backed storage pool |
| `trigger` | Lightweight `terraform_data` marker for script-only packages |
| `sdn_zone` | Cluster-wide SDN zone (VXLAN) |
| `sdn_vnet` | SDN vnet in a zone; VMs and containers attach to it as a bridge |
| `corosync` | Redundant corosync links of the cluster; added over SSH, re-addressed or removed only when opted in |

## Prerequisites

### API token

Create a PVE API token in the Proxmox web UI
(`Datacenter → Permissions → API Tokens`) with the privileges your
configuration needs (typically `PVEVMAdmin`, `PVEDatastoreAdmin`, and
`PVESysAdmin` for a full `apply`).

A token has two forms:

- Split form: `USER@REALM!TOKENID` + separate secret (the form the
  Terraform provider uses).
- Joined form: `USER@REALM!TOKENID=SECRET` (a single string).

Either is supported by the provider settings.

For [guest backups](#guest-backups) the token also needs permission to create, change and
delete backup jobs, expected to be `Sys.Modify` on `/`. This has not been verified on a real
cluster.

## Configuration

### Provider settings

Add Proxmox credentials to your environment's `settings.yaml`:

```yaml
name: prod

provider_settings:
  proxmox:
    api_url: "https://pve.example.com:8006/api2/json"

    # Option A: split token
    api_token_id: "terraform@pve!tf"
    api_token_secret: "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"

    # Option B: joined token (alternative to the pair above)
    # api_token: "terraform@pve!tf=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"

    verify_ssl: true       # set to false for demolabs with self-signed certs
    timeout: 30            # seconds for the exporter; dumper uses --timeout
    node: "node1"           # optional default node for exports/migrations
```

Settings values may be `secret://` URIs; see [Bitwarden / Vaultwarden secret backend](../configuration/secrets-vaultwarden.md).

!!! warning "Encrypt with SOPS"
    In production, encrypt your settings file so the token never lands
    in git in plaintext:

    ```bash
    sops --encrypt --in-place envs/prod/settings.yaml
    ```

### Resource files

Create resource configs under `envs/{env}/proxmox/`:

```
envs/prod/proxmox/
├── networks.yaml
├── storage.yaml
├── templates.yaml
├── vms.yaml
└── containers.yaml
```

### VMs from an appliance disk image

A VM with `ova_source` or `disk_image_source` is built over SSH on its
`target_node` with `qm` commands rather than by cloning. Use it for appliances
that ship as a disk, not as a cloud image. Such VMs skip cloud-init.
The `target_node` host key must be in your `~/.ssh/known_hosts`; the ssh calls check it strictly (see [SSH Host Key Checking](../guides/ssh-host-key-checking.md)).

- **`ova_source`** is a path on the Proxmox host to an `.ova`. Its VMDKs are
  extracted and imported in order.
- **`disk_image_source`** is a raw disk image (`.img`, `.img.bz2`, `.img.gz` or `.img.zip`). It is
  either an absolute path on the Proxmox host or an `http(s)` URL.
  - A URL is downloaded into `disk_image_cache_dir` (default
    `/var/lib/vz/template/cache/infrafoundry`).
  - A `.bz2` is decompressed there. A `.gz` is decompressed there with
    `gunzip`. A `.zip` is extracted there (exactly one
    `.img` member, with python3 on the host).
  - The results are cached, so later runs reuse them.
  - If `disk_image_sha256` is set, the downloaded or given file is checked
    against it before use. For an archive it is the archive's digest.
  - The image is imported as the only disk.
  - `disk_size` (GiB, positive integer) is for disk-image VMs only. The disk
    is resized after the import and before first boot, but only when the value
    exceeds the image's own size; otherwise the step is skipped at apply time.
    The guest must grow its own filesystem. Changing it rebuilds the VM. On
    other VMs it is ignored, with a validation warning.

The two are mutually exclusive.

`onboot` is applied with `qm set <vmid> --onboot 1|0` over SSH and updates the VM
in place; every other setting in the VM's trigger map still rebuilds it. Three
`terraform_data` resources carry this for each such VM (`<name>` is the VM name with
dashes as underscores):

- `ova_vm_<name>` is the VM. It ignores changes to its own triggers and is replaced
  only when `ova_vm_spec_<name>` is.
- `ova_vm_spec_<name>` holds every replace trigger except `onboot`. It has no
  provisioners.
- `ova_vm_onboot_<name>` runs the `qm set`. It runs again after a rebuild; the
  `--onboot 1` in the boot-order step also stays, and is harmless.

The first apply after upgrading adds the two helper resources per existing VM and
replaces none. Its `qm set` needs SSH to the node, and it sets the flag to the
configured value, so an `onboot` flag set by hand outside the config is reset.

#### Power state

Terraform has no power state for these VMs, so the `proxmox_ova_power` runner
reconciles it through the Proxmox API (`VM.PowerMgmt` on the API token). `started`
is the declared state:

- `started: true` or no setting: the VM should be running. If `oncreate` is set
  and `started` is not, a truthy `oncreate` means running and `oncreate: false`
  leaves the VM alone (never started, never stopped).
- `started: false`: the VM should be stopped. This is the only way a VM is
  shut down, and it is a graceful `shutdown`, never a forced stop.

`infra plan` shows a stopped VM that should run as
`proxmox_ova_power: 1 to start: vm1`, and `infra apply` starts it. Nothing is
rebuilt; `started` is not a replace trigger. A running VM produces no change.

When you answer the question of `infra apply`, the power and corosync runners are planned again just before their provider is applied and compared with the approved plan; Terraform applies the saved plan file (see [What was approved is applied](../usage/cli-reference.md#what-was-approved-is-applied)).

The runner runs before Terraform. Blueprints start their VM in an `on_create`
role after preparing it while stopped, so a VM created or rebuilt in the same
apply is left stopped for its bootstrap. A VM with no bootstrap that was just
created stays stopped until the next apply, whose plan shows `1 to start`.

Upgrading: an existing OVA VM that was left stopped on purpose is started by the
next apply, unless it sets `started: false` or `oncreate: false`.

```yaml
vms:
  - name: fw-test
    target_node: node3
    vmid: 950
    disk_image_source: "https://pkg.opnsense.org/releases/26.1/OPNsense-26.1.6-nano-amd64.img.bz2"
    disk_image_sha256: "<sha256 of the .img.bz2>"
    disk_bus: ide
    disk_storage: local-lvm
    disk_size: 16
    serial: true
    started: true  # default; false shuts the VM down
    network:
      - { bridge: vmbr1, model: e1000 }
      - { bridge: vmbr0, model: e1000, tag: 10 }
```

The `opnsense-vm` blueprint (`blueprints/opnsense-vm/`) uses this to build a
disposable OPNsense test firewall, and the `routeros-chr` blueprint
(`blueprints/routeros-chr/`) builds a MikroTik RouterOS CHR VM from an
`.img.zip` image. The `openwrt-vm` blueprint (`blueprints/openwrt-vm/`)
builds a stock OpenWrt VM from an `.img.gz` image.

### Templates from a downloaded image

A `template` with a `download_image` block downloads a cloud image into the
Proxmox `import` content type. Proxmox only accepts `.ova`, `.ovf`, `.qcow2`,
`.raw` and `.vmdk` there, so `download_image.filename` is required and must end
in one of them (case-insensitive). Anything else, such as the `.img` name in
the URL, fails at plan time. Most cloud `.img` images are qcow2, so name the
file `*.qcow2`.

```yaml
templates:
  - name: ubuntu-2404
    vmid: 9000
    target_node: node1
    cloud_init: true
    disk:
      storage: local-lvm
    download_image:
      url: https://cloud-images.ubuntu.com/releases/noble/release/ubuntu-24.04-server-cloudimg-amd64.img
      filename: ubuntu-24.04-server-cloudimg-amd64.qcow2
```

The download resource is rendered with `overwrite = false`, so an upstream
refresh of the same URL (the image is re-published under an unchanged name) is
not picked up automatically and does not replace the template. To move to a
newer image, change `download_image.filename` (or the URL); set
`prevent_destroy: false` first, because the change replaces the template.

The cloud-init drive goes on `cloud_init_datastore` when set, otherwise on the
disk storage (`disk.storage`, then `local-lvm`).

#### Customizing the image

An optional `customize` block installs packages into the image before the disk
is imported, so every clone has them from its first boot. A common use is
`qemu-guest-agent`, which Ubuntu cloud images do not ship: without it, a clone
whose network is not ready on first boot never gets the agent from cloud-init.

```yaml
templates:
  - name: ubuntu-2404
    vmid: 9000
    target_node: node1
    prevent_destroy: false
    disk:
      storage: local-store
    download_image:
      url: https://cloud-images.example.com/release/image-amd64.img
      filename: image-amd64.qcow2
    customize:
      packages: [qemu-guest-agent]
```

The download is left untouched. InfraFoundry copies it to
`<name>-customized.<ext>` (here `image-amd64-customized.qcow2`) on the same
storage, runs `virt-customize --install` on the copy over SSH to `target_node`,
and imports the template disk from the copy. The copy is removed when the
template is destroyed.

Prerequisites:

- `libguestfs-tools` installed on the node (it provides `virt-customize`). The
  build stops with an error that names the package when it is missing.
- Internet access from the node during the build, so the package manager can
  fetch the packages.
- SSH access to the node as `proxmox_ssh_user`, with the node's host key in your
  `known_hosts` (see [SSH Host Key Checking](../guides/ssh-host-key-checking.md)).
- Storage that supports the `import` content type.

Rules:

- `download_image.filename` must end in `.qcow2`, `.raw` or `.vmdk`; an archive
  (`.ova`, `.ovf`) cannot be customized.
- Package names start with a letter or digit and contain only letters, digits
  and `. + _ : ~ -`.
- `packages` is the only supported key. `run_commands` is not supported, and an
  unknown key fails at plan time.
- Changing `customize` (or the image) replaces the template. Templates default to
  `prevent_destroy: true`, so set `prevent_destroy: false` first. Existing full
  clones are not affected. Every `download_image` template carries a
  `template_build_<name>` marker that changes with the downloaded image and the
  package list, so adding `customize` to an existing template also replaces it
  instead of updating it in place.
- The marker only triggers a replacement once it exists. A template applied before
  the marker was introduced gets it as a first-time create, which replaces
  nothing. Apply once with the template unchanged, then add `customize`: adding
  both in the same apply updates the template in place and keeps the stock image.

### Cloud-init user-data

A `tailscale:` block with `auth.oauth` must set `ephemeral`: `true` for an existing VM, whose user-data then stays unchanged, and `false` for a new one. Changing an existing VM to `false` changes its user-data and replaces it. See [Migrating existing instances](tailscale.md#migrating-existing-instances).

A VM's user-data comes from the `cloud_init_snippets` listed on it (files under
`envs/<env>/files/cloud-init-snippets/`, merged in order, with `cloud_init_vars` substituted).
`cloud_init_extra` is an inline cloud-config mapping that is deep-merged after the snippets, with
the same rules (mappings merge, lists are concatenated, scalars are overwritten). It needs no
snippets, and blueprints use it to add what a snippet cannot know, for example a key:

```yaml
vms:
  - name: proxy
    cloud_init_snippets: [users/ansible]
    cloud_init_extra:
      write_files:
        - path: /home/ansible/.ssh/authorized_keys
          content: "ssh-ed25519 AAAA... automation\n"
          append: true
          defer: true
          owner: ansible:ansible
          permissions: "0600"
```

The merged result is escaped for Terraform like the snippets.

A string value in `cloud_init_extra` that is wholly a `secret://` URI, optionally followed by a
newline, is bound through the VM's `terraform_secrets` and resolved at apply, for example
`content: "secret://bitwarden/<item>/public_key\n"`. The generated files hold only a Terraform
expression. The resolved value lands in the user-data and in Terraform state, so use it for
public material such as a public key. Only whole values match; a URI inside other text is left
alone. On the AWS and OCI providers a URI stays literal, and a literal key works on all three.

### Cloud-init network config

Proxmox builds a VM's cloud-init network config from `ipconfig` and renames NIC 0 to `eth0`. On an
image whose initramfs already brought the NIC up, for example Ubuntu 26.04, that rename fails and
the config is never applied. Set `cloud_init_network: true` on the VM to have InfraFoundry write
its own network config instead: NIC 0 is matched by MAC address and is not renamed, so it keeps its
kernel name (for example `ens18`). The file is passed as `initialization.network_data_file_id`
and Proxmox uses it in place of the config it would generate. `ip_config` and `dns` are rendered as
before. The default (key unset or `false`) is the previous behavior.

```yaml
vms:
  - name: web-01
    target_node: node1
    clone:
      vm_id: 9000
    cloud_init_network: true
    cloud_init_extra:
      packages: [curl]
    network:
      - bridge: vmbr0
        macaddr: "02:00:00:00:00:01"
    ipconfig: ip=192.0.2.10/24,gw=192.0.2.1
    cloud_init_dns:
      servers: [192.0.2.53]
      domain: example.com
```

The config is written only when all of these hold; otherwise Proxmox keeps generating it and
`foundry` warns with the reason:

- the VM is not an `iso` VM and uploads a user-data snippet (`cloud_init_snippets`,
  `cloud_init_extra` or `tailscale`); the network file goes on the same snippets storage and node;
- `network[0]` has a `macaddr`, because Proxmox assigns a missing MAC only at create time;
- the addressing is DHCP (`ipconfig` containing `dhcp`, or unset on a clone), or a static
  `ip=<ipv4>/<prefix length>[,gw=<ipv4>]` together with `cloud_init_dns.servers`.

Only NIC 0 is configured. DNS comes from DHCP or from `cloud_init_dns` (`servers` and `domain`),
never from the Proxmox host, which is why the option is opt-in: a DHCP subnet that hands out no DNS
server leaves the VM without one unless `cloud_init_dns` is set.

`network_data_file_id` forces a new VM when it changes, so the VM resource ignores changes to it.
Setting the key on an existing VM does not replace it; recreate the VM to get the config.

### Cloning a template in the same apply

A `vm` whose `clone.vm_id` equals the `vmid` of a `template` in the same
environment gets a `depends_on` on that template, so the template and the VMs
cloning it can be created in one apply. A string `vmid` is compared as a
number. Containers and OVA VMs are not affected.

### Adopting existing VMs and templates

Set `import_id: <node>/<vmid>` on a `vm` or `template` to adopt a VM that already
exists on Proxmox. The field is top-level, next to `name`, and renders a
Terraform `import` block for the VM resource:

```yaml
resources:
  - provider: proxmox
    type: vm
    name: web-01
    import_id: pve-a/100
    config:
      target_node: pve-a
      vmid: 100
```

The form is checked at plan time. When `vmid` or `target_node` is set in the
config, it must equal the matching part of `import_id`: Terraform imports by id
alone, so a mismatch would adopt a different VM into this address and the next
apply would change it to match the config. VMs built from `ova_source` or
`disk_image_source` render no importable VM resource, so `import_id` on them is
rejected.

To adopt:

1. Add `import_id`.
2. Run `foundry infra plan --env <env> -P proxmox` and check that the plan reads
   "1 to import" and that the remaining diff is acceptable.
3. Apply, then remove the field (leaving it is harmless).

Related resources are not imported: the cloud-init user-data and network-data files of a VM and
the downloaded image file of a `download_image` template. Review their diff in
the plan.

### Memory ballooning

VMs and templates take an optional `balloon` key, the minimum memory in MiB
that Proxmox may shrink the guest to (the bpg `memory.floating` attribute).

- **Unset**: the balloon device stays on with a minimum equal to `memory`
  (default 2048). The guest reports free pages to the host but is never shrunk.
- **`0`**: no balloon device.
- **A value below `memory`**: Proxmox may shrink the VM to that minimum under
  host memory pressure. Shrinking lowers the guest's MemTotal (virtio balloon),
  so a workload that checks MemTotal at start may see less than `memory`.

```yaml
vms:
  - name: app-01
    target_node: node1
    memory: 14336
    balloon: 8192   # may shrink to 8 GiB; omit for no shrinking, 0 for no device
```

!!! warning "Behavior change for existing VMs"
    Before, a VM without `balloon` rendered no `floating` value. Now it renders
    `floating = <memory>`. An existing VM created without `balloon` shows an
    in-place update `floating 0 -> <memory>` at its next apply, and the bpg
    provider reboots the VM to apply it (`reboot_after_update`). Set
    `balloon: 0` on such a VM to keep the old behavior and avoid the reboot.

### QEMU guest agent timeout

A VM with `agent: 1` renders an `agent {}` block. The bpg provider then waits
15 minutes by default for the guest agent to report IP addresses on every create
and on refreshes that read network interfaces. When the agent never starts in
the guest, each operation stalls for that long. The optional `agent_timeout`
renders as the block's `timeout` attribute (a string, confirmed in the bpg
0.118.0 schema).

```yaml
vms:
  - name: app-01
    target_node: node1
    agent: 1
    agent_timeout: 2m   # also 90s, 1h, 1m30s
```

- **Format**: a Terraform duration string, one or more `<number><s|m|h>` parts.
  A malformed value fails validation.
- **Requires `agent: 1`**: without it no `agent {}` block renders, so setting
  `agent_timeout` is a validation error.
- **Unset**: no `timeout` line is rendered and the provider default applies.

### IP address tags

Some setups run a script on the Proxmox host that tags each VM with its IP
address. Those tags are not in the configuration, so a plan reports them as
drift. InfraFoundry writes them itself instead, so the generated `tags` match
what Proxmox holds. Disable the external script on the host.

A regular VM gets every IPv4 address InfraFoundry knows for it as a tag,
merged with the VM's own `tags` without duplicates and sorted (Proxmox stores
tags sorted). The addresses come from, in order:

1. a static `ipconfig` (`ip=<address>/<length>`);
2. the optional `ip_addresses` list, for an address the VM's own network
   settings do not show, such as a DHCP reservation.

```yaml
vms:
  - name: app-01
    target_node: node1
    ipconfig: ip=192.0.2.10/24,gw=192.0.2.1
    tags: [web]          # renders ["192.0.2.10", "web"]
    ip_tags: false       # optional, opts the VM out

  - name: app-02
    target_node: node1
    ipconfig: ip=dhcp
    ip_addresses: [198.51.100.20]   # DHCP reservation, renders ["198.51.100.20"]
```

The `service-vm`, `reverse-proxy`, `aiqum`, `console-connector` and
`k3s-cluster` blueprints set `ip_addresses` to the reserved address of each VM.
`ip_addresses` must be a list of IPv4 addresses; validation errors otherwise.

- **Format**: the bare dotted address, without the prefix length.
- **Not tagged**: a VM on plain DHCP with no `ip_addresses` (the address is
  unknown until runtime), IPv6 addresses, NICs other than the one `ipconfig` describes,
  templates, LXC containers, and VMs imported from an OVA or disk image (their
  tags are part of the recreate triggers).
- **Existing VMs**: the next plan shows a one-time in-place `tags` addition.
- **Opt out**: `ip_tags: false` leaves the VM's `tags` as written.
- **Changing an address**: the tag is only a label. When the configured address differs from the one in state, `infra plan` and `infra apply` print a warning that the run changes only the tag and the guest keeps its address. Re-address the guest as described in [Renumbering Deployed Devices](../guides/renumbering.md). With `ip_tags: false` there is no tag to compare, so no warning appears. Blueprint inputs that are set only at first boot get their own warning; see [Addresses set only at first boot](../guides/renumbering.md#addresses-set-only-at-first-boot).

### SDN zones and vnets

An SDN vnet is a network shared by every node in its zone, so VMs on different
nodes can share an isolated layer-2 segment. A VXLAN zone tunnels it over the
nodes' existing network; no switch configuration is needed. The SDN packages
(`libpve-network-perl`, `ifupdown2`) must be installed on the nodes.

```yaml
sdn_zones:
  - name: demonet
    config:
      kind: vxlan            # the only kind supported so far
      peers: ["192.0.2.100", "192.0.2.101", "192.0.2.102"]
      mtu: 8950              # optional; VXLAN adds ~50 bytes, keep it below the underlay MTU
      # nodes: [node1, node3]  # optional; default is every node
sdn_vnets:
  - name: demolan
    config:
      zone: demonet          # an sdn_zone, by name or id
      tag: 9900              # the VXLAN network identifier (VNI), unique per vnet
      alias: "NetApp test LAN"
```

A VM or container attaches by using the vnet as its bridge
(`network: [{ bridge: demolan }]`), with no VLAN tag.

- **IDs.** The Proxmox ID is `config.id`, else the resource name. It must be 1–8
  lowercase letters or digits, starting with a letter.
- **Applying.** Proxmox stages SDN changes until they are applied cluster-wide.
  InfraFoundry renders two `proxmox_sdn_applier` resources: one applies after any
  zone or vnet is created or changed, the other applies the deletions after a
  destroy.
- **Ordering.** VMs and containers attached to a managed vnet depend on it, so the
  vnet is live before they are created and is removed only after they are
  destroyed.
- **Doctor.** `infra doctor` accepts a vnet as a VM's bridge once it is in the
  cluster's running SDN config. A vnet declared in the validated resources but
  not applied yet is a warning, since the apply creates it first.
- **Dry-run in plan.** On Proxmox VE 9.2 or later, `infra plan` calls the SDN dry-run
  (`GET cluster/sdn/dry-run`) once per online node when the run manages a zone or vnet, and
  prints the `interfaces-diff` and `frr-diff` the next SDN apply would push. Those diffs were
  pending before the run, and the next SDN apply from any source also pushes them. What this
  run stages is not in them; it is in the Terraform plan. Older clusters and runs without
  credentials print one `SDN dry-run skipped` line. The check never fails the plan, and
  `infra apply` does not re-run it.
- **Filtered runs.** `infra plan`/`apply` with `-p` or `-r` that select a zone or
  vnet also target both appliers, so the change reaches the nodes.
- **Removing a zone or vnet.** Delete it from the config and run `foundry infra apply`
  (with the same `-p`/`-r` if you use one). When an SDN zone or vnet is in state but no
  longer declared, the apply destroys it and replaces `proxmox_sdn_applier.apply`, so the
  removal is applied on the nodes. Terraform does not re-run the applier on its own
  when a referenced object disappears. This works for unfiltered and `-P` applies too,
  and also when the state is in a remote backend.
- **Adding a zone or vnet.** Terraform does not re-run the applier when a zone or vnet it
  references is created, so an addition to an SDN setup that is already deployed would stay
  staged. When a zone or vnet is declared but not in state, and `proxmox_sdn_applier.apply`
  is in state, `plan` and `apply` replace `proxmox_sdn_applier.apply` and, in a filtered run,
  also target both appliers, so the addition is applied on the nodes. A filtered apply of an
  unrelated VM creates pending additions through the applier's dependencies and re-runs the
  applier the same way. On the first SDN deploy nothing extra is needed: creating the applier
  applies the change.
- **Additions deployed before this change.** An addition that is already in state but was
  never applied is not detected, because Terraform state cannot tell it from an applied one.
  `foundry` cannot pass `-replace`, so run
  `terraform apply -replace=proxmox_sdn_applier.apply` in
  `generated/<env>/terraform/proxmox/`.
- **Filtered destroy is refused.** `foundry infra destroy -p`/`-r` that selects a zone or
  vnet fails before anything runs. Terraform would destroy `proxmox_sdn_applier.apply`
  along with it, and so every VM and container that depends on it. Use the
  config edit plus apply above instead. An unfiltered or `-P` destroy is unchanged.
- **No Proxmox resources left.** If a package keeps resources but none are Proxmox, a
  filtered apply never calls the Proxmox runner. Clean up with
  `foundry infra apply --env <env> -P proxmox`.
- **Empty packages.** `-p <package>` is an error when the package declares no resources
  (for plan, apply, destroy and doctor). An empty selection would otherwise mean "no
  filter" and act on the whole environment.

### Storage

A `storage` resource creates an `nfs`, `cifs` or `dir` storage of the cluster:

```yaml
resources:
  - provider: proxmox
    type: storage
    name: data-share
    config:
      name: data-share
      backend: nfs
      server: 192.0.2.10
      export: /export/data
      content_types: [images, iso]
      nodes: [pve1, pve2]   # optional; all nodes when unset
      options: vers=4.2     # optional mount options of NFS and CIFS
```

#### Adopting an existing NFS storage

Set the top-level `import_id` to the storage name; it must equal the declared name. Declare
`server`, `export`, `content_types`, `nodes`, `options` and `disable` as they are on the cluster:
the template writes only what is declared, and an undeclared `options` or a disabled entry shows
as an in-place change. Check that the plan reads "1 to import" with an acceptable diff, apply,
then remove the field. A storage with
`import_id` that does not exist in the cluster is refused, so a field left behind blocks the apply
that would create the storage again. A storage that differs in `server`, `export` or
`preallocation` is refused: import it with its current values, apply, then change it.

A CIFS storage cannot be imported: the password is not part of the imported state, so Terraform
would replace the storage.

#### Moving and removing an NFS or CIFS storage

Proxmox fixes `server` and `export` or `share` when a storage is created, so a change is a delete
and a create, and deleting the entry does not unmount it (#2189). The same applies to
`preallocation` (NFS) and `username` and `domain` (CIFS). InfraFoundry acts for storages that an
earlier apply created or imported:

1. The plan shows the move or removal and the nodes. It refuses a storage that a VM or container
   uses: a disk, unused disk, ISO, cloud-init snippet or VM state volume, in the current config,
   a template or a snapshot, and disk images of any guest listed on the storage. A node in scope
   that is offline, a guest config that cannot be read and a change of backend are refused too.
2. Apply first mounts a new NFS source read-only on a temporary directory of every node that
   will use it, and changes nothing if one of them cannot. The new address is only tested during
   apply, not by the plan. It then disables the old entry and unmounts it on each node over SSH.
   It never uses a forced or lazy unmount, and does not unmount a different source at the path.
3. Terraform replaces or removes the entry. Files on the server are not touched.
4. Apply then waits up to 60 seconds for each node to mount the path exactly once, with the
   declared source and an address the node resolves the server to.

The new entry has only the declared settings. The plan warns about settings of the live entry
that it will not have, such as `prune-backups`, `bwlimit` or undeclared `options`; set them again
after the apply.

A container that bind-mounts a path below the storage gets a warning. It keeps the old mount,
and can still use it, until it is stopped and started.

With NFSv4, a node that still holds any connection to the same server (also one held only by a
container) can reuse it for the new address. The apply then fails and names the containers and
other mounts: stop those containers, end the other mounts, `umount` the path on that node, wait
for the storage to be mounted again, start the containers and apply again.

Recovery:

- **Busy mount:** the apply enables the storages it disabled again and names the node and the
  processes. Stop them and apply again.
- **Storage left disabled** (for example Terraform failed after the unmount): apply again, or
  run `pvesm set <storage> --disable 0` on a node.
- **Storage gone** (Terraform deleted the old entry and could not create the new one): remove
  `import_id` if it is still set, fix the cause and apply again. If it was the provider's only
  resource, the apply stops with
  [IF-STATE-006](../reference/errors.md#if-state-006-terraform-state-empty); clear the record as
  described there.

`infra destroy` refuses when a guest that the destroy keeps uses the storage, or a node is
offline, and unmounts after Terraform has removed the entry. If a node is busy, run destroy
again.

Requirements: SSH to every node (the environment's `ssh` settings, with known host keys), also
for `infra destroy`, and an API token that can see all guests and change storages. A guest the
token cannot see is not checked.

Limits:

- A move while the old address still answers is the tested path. An unmount from a dead server
  can hang, and the run then stops at the SSH timeout.
- A CIFS source is not mounted on trial, because that needs the password: a new server or share
  that cannot be used shows only after Terraform has deleted the old entry.
- With NFSv4 and the old mount still active, the kernel may reuse the old connection for the trial
  mount, which can then miss a missing permission for the new address.
- A change of only the CIFS password is not checked: Terraform may replace the storage without
  these steps.
- Removing a node from `nodes` does not unmount the storage there.
- To remove a guest and the storage it uses, remove the guest first and apply.
- With a resource filter (`--package`), only the named storages are moved and removals are
  ignored.
- When the last resource of the provider is removed from the config, InfraFoundry skips the
  provider, so the storage stays. Use `infra destroy` for the last one.

Measured on a 3-node Proxmox VE 9.3.1 cluster: deleting an NFS entry leaves the mounts; adding
it again with another address stacks a second mount (NFSv3) or keeps the old one (NFSv4);
`pvestatd` mounts an enabled storage by itself; a container keeps the old mount until restart.
Verified there with InfraFoundry: import, move with NFSv3 and NFSv4, a container that holds the
old mount, removal, destroy, and the refusals and recoveries above. Not verified: CIFS storages
and the smallest set of token permissions.

See [ADR-0063](../decisions/0063-proxmox-storage-moves-unmount-around-terraform-with-a-runner-pair.md)
for the decision.

### Corosync links

A `corosync` resource gives the cluster redundant corosync links: a second network the nodes
fall back to when the first fails. The Proxmox API cannot add links, so a direct runner
(`proxmox_corosync`) edits `/etc/pve/corosync.conf` on one node over SSH, following Proxmox's
"Adding Redundant Links" procedure. Terraform is not involved: the resource emits no `.tf`.
The file is `envs/<env>/proxmox/corosync.yaml`, and an environment has at most one.

```yaml
corosync:
  - name: cluster
    edit_node: pve1            # optional; default is the first node below
    links:
      - { link: 0 }
      - { link: 1, knet_link_priority: 10 }
    nodes:
      pve1: { ring0_addr: 192.0.2.11, ring1_addr: 198.51.100.11 }
      pve2: { ring0_addr: 192.0.2.12, ring1_addr: 198.51.100.12, ssh_host: 192.0.2.12 }
      pve3: { ring0_addr: 192.0.2.13, ring1_addr: 198.51.100.13 }
```

- **Additive unless opted in.** Links and node addresses are added. A link is re-addressed or
  removed only when the config asks for it (see below). The config is the full truth for
  links: a live link the config omits, a different address or `knet_link_priority` on an
  existing link, and a node that is in the cluster but not the config (or the other way round)
  are all refused. Node join and leave are out of scope. Addresses that are hostnames are
  compared as written in the file.
- **Offline nodes.** A run with any change, additions included, is refused while a node is
  offline, because that node could not rejoin after the change. A plan with no changes is not
  refused.
- **Offline checks.** On generate, link numbers must be 0 to 7 without duplicates, every node
  needs a `ringN_addr` for every declared link and none for an undeclared one, addresses are
  IP literals or hostnames and unique per link, and `edit_node` must be a declared node.
- **Plan.** `infra plan` reads the cluster through the API and prints
  `add link 1: pve1=198.51.100.11, ...`. It refuses when the cluster is not quorate or a new
  address is not on one of the node's interfaces. A refusal fails the plan.
- **Apply.** It plans again, then reads `corosync.conf` on `edit_node`, adds the interface
  blocks and `ringN_addr` lines, raises `totem.config_version` by one and checks the new text.
  One remote script then verifies the file's sha256 is unchanged (otherwise it stops with
  "changed concurrently"), copies it to `/etc/pve/corosync.conf.infrafoundry-bak`, receives
  the new text into `corosync.conf.new`, checks its sha256 against the one computed before
  sending (otherwise it removes the `.new` file, leaves `corosync.conf` alone and fails with
  "did not arrive intact"), and swaps the new file in. A plan with no changes makes no SSH call and does not bump the version.
- **Verification.** For up to 120 seconds the run polls until the cluster is quorate, the API
  shows every new address, and `corosync-cfgtool -s` on every node reports every declared link
  as `connected` or `localhost` for every peer. An added link that runs another IP address
  than the file fails too. On a timeout the run fails and names the backup file. It does not
  roll back or restart corosync; check `pvecm status` and `corosync-cfgtool -s` first. Do not
  copy the backup back to undo an address: corosync ignores an address changed in place.
  Correct the address, set `allow_readdress: true` on the link and apply again.
- **SSH.** The user, key and port come from the environment's `ssh` settings for `proxmox`,
  the user defaulting to `$USER`. A user other than `root` needs passwordless `sudo`. Each node's
  host key must be in your `known_hosts` ([ADR-0033](../decisions/0033-package-ssh-connections-check-host-keys-against-the-operators-known-hosts.md)).
  The target is the node name, or `ssh_host` when set.
- **Destroy.** `infra destroy` prints that corosync links are never removed and changes nothing.

#### Re-address or remove a link

```yaml
    links:
      - { link: 0, allow_readdress: true }   # may get new addresses
      - { link: 1 }
    remove_links: [2]                        # may be removed; not in links, never 0
```

Without these keys both changes are refused. Left in the config after the change, they give an
empty plan; take them out afterwards. Link 0 cannot be removed, because every node needs a
`ring0_addr` and link numbers start at 0. Give it new addresses instead.

corosync ignores an address changed in place, so a re-address removes the link and adds it
again:

1. The first write takes out the link's `ringN_addr` lines and its interface block. The other
   links carry the cluster.
2. The second write adds the link with the new addresses and the same interface block. It
   happens only after every node has taken over the first one.

A removal is the first write only. Each write raises `config_version` by one, corosync is not
restarted, and the backup holds the file from before the run. A block with `bindnetaddr` or
`ringnumber` is refused, because it may tie the link to the old network.

**Checks at plan time.** One link per run: a run cannot change two links, or change one and add
another. Another link must exist. Every new address must be an IP address on one of its node's
interfaces. A node that is offline, or has no online status, refuses the run. Active HA
resources, or HA state that cannot be read, give a warning: a node that loses quorum fences
itself.

**Checks at apply, before each write**, over SSH on every node:

- the cluster is quorate;
- the running `config_version` equals the file's;
- every other link is `connected` to all peers and runs the address in the file, so the other
  links need IP addresses;
- before the link is added again, no node still runs it.

The changed link itself may be down, so a wrong address can be repaired by another run. A
failed check before the first write refuses the run. Between the two writes the run waits up
to 120 seconds, then stops without the second write.

**If the run stops between the writes**, the link is out of the file and the cluster runs on
the other links. Leave `allow_readdress: true` on the link and apply again; the plan shows
`add link 0: ...`. First restart corosync on a node that did not take over the removal; the
apply is refused until every node has. The error
prints the removed interface block: a rerun only knows the declared `knet_link_priority`, so
put other keys of the block back by hand.

**An address edited by hand in place** is not visible to `infra plan`, which reads only the
API: the file and the config can agree while corosync still runs the old address. Compare with
`corosync-cfgtool -s`. The nodes then also keep running the old `config_version`, so a
re-address or removal is refused. To repair it, put the old addresses back in
`/etc/pve/corosync.conf` and raise `config_version`; the nodes take that over. Then apply the
new addresses with `allow_readdress: true`. Do not restart corosync in that state: the
restarted node would use the new address while the others keep the old one.

To move the whole cluster, see
[Moving the cluster to another network](#moving-the-cluster-to-another-network).

This was tested on a throwaway three-node cluster with corosync 3.2.0 (issue #2187),
including a wrong address, a node that missed the first write, and a link that was down.

See [ADR-0049](../decisions/0049-proxmox-corosync-links-are-managed-additively-by-a-direct-runner-that-edits-corosyncconf-over-ssh.md) for the decision.

### Node VLAN interfaces

A `node_vlan` resource is one VLAN interface of one node. A direct runner
(`proxmox_node_network`) manages it over the Proxmox API; Terraform is not involved. It runs
before the corosync and storage runners and Terraform.

```yaml
node_vlan:
  - name: pve1-mgmt
    node: pve1
    interface: vmbr0.60        # <parent>.<tag>, tag 1-4094, at most 15 characters
    address: 192.0.2.11/24     # IPv4 host address with prefix
    gateway: 192.0.2.1         # optional
    mtu: 1500                  # optional
    comment: management        # optional
```

Only dotted VLAN interfaces are managed. Bridges, bonds, NICs and static IPv6 addresses are
not. A static IPv6 address on a managed interface stays; an interface whose IPv6 is automatic
(`auto` or `dhcp`) is not changed, because an update over the API would remove that setting.

- **Fields.** An `mtu` or `comment` that is not declared is left as it is. A `gateway` that is
  not declared is removed. `autostart` is always set.
- **Adoption.** An interface that already matches gives an empty plan and is managed after the
  apply. There is no `import_id`.
- **Gateway move.** Declare both interfaces, the new one with `gateway`, and apply both in one
  run. The node gets one reload.
- **Removal.** A managed interface that left the config is deleted by a full apply. A changed
  `node` or `interface` deletes the old one in every run, unless another resource declares it.
  Interfaces InfraFoundry never applied are never deleted.

**Refused**, for every node before anything is written:

- a missing parent, an interface of that name that is not a VLAN, the same VLAN under another
  name (such as `vlan60`), or a change of an interface configured by DHCP;
- deleting or re-addressing an interface that holds the node's address, a corosync ring
  address or the address of the API URL, or when these cannot be read or resolved (a change of
  only gateway, MTU or comment is allowed);
- deleting an interface that a bridge, bond or VLAN uses;
- an address that another interface of the cluster has;
- a node left with two default gateways, or with none where it has one;
- a node in scope that is offline, or changes while the cluster is not quorate.

An offline node outside the scope only warns that its addresses were not checked.

**Pending changes.** Staged changes on a node in scope make the plan warn and the apply refuse,
also when the diff is empty. Apply or revert them in the web UI first.

**Apply and verification.** Nodes are handled one at a time in name order: stage every change,
reload once, then wait up to 60 seconds until the node is online, the cluster quorate, nothing
is pending, and the declared interfaces are as wanted and active. A staging error or a refused
reload reverts the staged changes. Any failure stops before the next node. Nothing is rolled
back after a reload: on the node's console, check `/etc/network/interfaces` and run
`ifreload -a`. Do that before the next plan: a plan compares with that file, not with the running
network, so it can show no difference although the reload failed.

**Destroy** deletes the declared interfaces that exist, with the same refusals.

**Token.** A plan needs `Sys.Audit` and `SDN.Audit`, an apply also `Sys.Modify` (verified on
Proxmox VE 9.3.1 with a role on `/`). Without `SDN.Audit` the API leaves the bridges out, and the
plan is refused because the parent seems to be missing.

**Limits:**

- A new address and a corosync link or [node address](#node-address) on it need two applies,
  because those plans check the live addresses. See
  [Moving the cluster to another network](#moving-the-cluster-to-another-network).
- Remove an interface in a later apply than the storage that uses it: deletes run before
  storage moves.
- Moving an address from one node to another needs two applies.
- An API URL that points at a proxy or a virtual IP does not identify a node.
- A change someone stages between the check and the reload is applied too.
- Removing the provider's last resource needs `infra destroy`.
- An interface that holds an address the node is reached by cannot be removed from the config
  once managed; keep it declared.

See [ADR-0065](../decisions/0065-proxmox-node-vlan-interfaces-are-managed-by-a-direct-rest-runner-with-one-reload-per-node.md) for the decision.

### Node address

A node finds its own address by looking up its host name in `/etc/hosts`, and the cluster
publishes that address to the other nodes. A `node_address` resource declares it. A direct
runner (`proxmox_node_address`) runs after the corosync runner and before Terraform.

```yaml
node_address:
  - name: pve1
    node: pve1
    fqdn: pve1.example.com     # must already be on the node's line
    address: 192.0.2.11        # IPv4, without prefix
    ssh_host: 192.0.2.51       # optional; default: the node name
```

Only the address on the node's own line changes. Names are never added or changed, and every
other line and comment stays as it is. IPv4 and clusters only; a standalone node is refused.

**Steps.** The plan compares three things and does only what is missing, node by node in name
order. A node that matches gives an empty plan, which is how it is adopted.

| Step | Missing when | Action |
|---|---|---|
| `hosts` | the node's line has another address | write `/etc/hosts` over the API, with its digest |
| `publish` | the cluster reports another address | `systemctl restart pve-cluster` over SSH |
| `certificate` | `pve-ssl.pem` does not name the address | `pvecm updatecerts --force`, then `systemctl restart pveproxy`, over SSH |

The next node starts only after the current one is verified: the cluster publishes the address,
all nodes are online and quorate, the node answers over the API and SSH, and another node
completes a TLS handshake with `<address>:8006`.

**Duration.** A node's web server keeps the certificates of the other nodes for up to a minute.
Until then, requests for a node with a new certificate that go through another node fail with
error 596. The run waits for that, so expect about a minute, or more with several nodes.

**Refused** before anything is written:

- a node that is not in the cluster, is offline or cannot be read;
- no line, or several lines, of `/etc/hosts` naming the node or its fqdn; a line that lacks one
  of the two names, or has a loopback or non-IPv4 address.

For a node that has steps also:

- any offline node, or a cluster that is not quorate;
- an address that is not on one of the node's interfaces, or that another node publishes;
- a corosync link that uses the node's name or fqdn, because the change would move it;
- a cluster with no other node to check from.

Active HA resources, or HA state that cannot be read, give a warning. Before the first write of
each node, the apply also checks the SSH access, the TLS handshake from the other node with the
new address, and that `/etc/hosts` is as planned.

**SSH and token.** The service restarts use the SSH settings of the `proxmox` provider, as the
corosync links do: root, or a user with `sudo -n`, with the host keys already known. A token
with `Sys.Audit` and `SDN.Audit` was enough for a plan, and with `Sys.Modify` also for an apply
(Proxmox VE 9.3.1, a role on `/`).

**If a run stops**, nothing is rolled back. The error names the step; apply again to do the rest.

- If `pve-cluster` does not start, put the old address back on the node's line in `/etc/hosts`
  and run `systemctl restart pve-cluster`.
- If the certificate step fails, run `systemctl restart pveproxy` on the node. The next plan can
  be empty while `pveproxy` still serves the old certificate.

**Removal and destroy** change nothing on the node. A full apply releases a resource that left
the config.

A separate certificate (`pveproxy-ssl.pem`) is not touched.

This was tested on a throwaway three-node cluster (Proxmox VE 9.3.1, issue #2188), also with a
separate web certificate, an active HA resource and runs that had stopped halfway. Quorum was
kept, and the containers on the nodes lost no packets.

See [ADR-0066](../decisions/0066-proxmox-node-addresses-are-managed-by-a-direct-runner-that-restarts-cluster-services-over-ssh.md) for the decision.

### Moving the cluster to another network

1. **Apply 1:** create the new interfaces ([Node VLAN interfaces](#node-vlan-interfaces)). The
   next plans check live addresses, so this cannot be combined with apply 2.
2. **Apply 2:** re-address the [corosync link](#re-address-or-remove-a-link) and the
   [node addresses](#node-address). The gateway can move here or in apply 1, if InfraFoundry
   still reaches the API and SSH afterwards. Link, addresses and gateway were tested
   together in one apply.
3. Change what uses the old addresses: `api_url`, `ssh_host`, `known_hosts`, and the `peers` of
   SDN zones.
4. **Apply 3:** remove the old interfaces. An interface that holds the node's published address,
   a corosync ring address or the address of the API URL is not deleted.

### Guest backups

A `vm` or `container` can declare what happens to its backups. Terraform is not involved: a
direct runner (`proxmox_backup`) works through the Proxmox API after Terraform has applied, so
the guests exist. It adds no `.tf` and never rebuilds or restarts a guest.

```yaml
vm:
  - name: app-server
    vmid: 101
    backup:                    # a job of its own for this guest
      storage: backup-store
      schedule: "sat 02:30"
      mode: snapshot           # snapshot (default), suspend or stop
      retention:               # optional; without it the storage's own retention applies
        keep_last: 3
        keep_weekly: 4
  - name: scratch
    vmid: 102
    backup: false              # keep this guest out of hand-made "all guests" jobs
  - name: other
    vmid: 103                  # no backup key: nothing is touched
```

- **Three forms.** `backup` absent or `null` leaves the guest alone. `false` keeps it out of
  hand-made jobs that cover all guests. A mapping gives it a job of its own. `true` is an error.
- **Block keys.** `storage` and `schedule` are required. `mode` is `snapshot`, `suspend` or
  `stop`. `retention` takes `keep_last`, `keep_hourly`, `keep_daily`, `keep_weekly`,
  `keep_monthly` and `keep_yearly`, each a non-negative integer with at least one above zero.
  Unknown keys are errors. There is no default schedule: a hidden default would be a policy
  choice.
- **The guest ID is required.** `vmid` (`ctid` for a container) must be set whenever `backup`
  is set, because the job and the exclusion name the guest by ID. A guest without the key needs
  neither.
- **Schedule.** The offline check accepts the calendar-event form Proxmox uses:
  `[weekdays] [[year-]month-day] [hour:minute[:second]]`, with lists, `..` ranges, `*` and `/`
  steps, a lone minute such as `*/15`, and the names `minutely`, `hourly`, `daily`, `weekly`,
  `monthly` and `yearly`. Proxmox has the last word. Jobs that start at the same time may run
  one after the other on a node, so spread the start times of many guests.
- **Storage.** An unknown storage, one without `backup` content, or one that is not available on
  the guest's node is refused by the live read of `infra plan` before anything is written, and
  reported by `infra doctor`. A storage declared in the same configuration with `backup` in its
  `content_types` is accepted at plan time. This check is not part of the offline validation,
  which `infra plan` runs without the API.
- **Own jobs.** The job ID is `infrafoundry-<vmid>` and its comment is
  `managed-by=infrafoundry env=<env> guest=<type>/<name>`. VMIDs are unique in a cluster, so
  environments cannot collide; the environment in the comment stops one environment from deleting
  another's jobs. The prefix is reserved: a damaged comment on the job of a declared guest is
  repaired, a prefixed job that is not recognised is left alone with a warning. The job has no
  `node`, so it follows a guest that migrates, covers only its guest, uses `compress=zstd` and
  is enabled. A hand edit of any of these is put back by the next apply.
- **Hand-made jobs.** For `backup: false`, the runner edits the jobs that cover all guests
  (`all=1`), disabled ones included, whose node is unset or is the guest's node. It sends only
  `exclude` (or `delete=exclude` when the list becomes empty), reads the job again just before
  each write and keeps the entries that others added. Nothing else of the job is changed.
- **Jobs that cannot be edited.** A job that names the guest in its `vmid` list, or covers it
  through a pool, is not edited: the plan and apply print a warning that names the job, and
  `backup: false` is not enforced for it.
- **Covered twice.** A guest with its own job that another enabled job also covers gets a
  warning, and is backed up twice.
- **Rebuild.** When Proxmox destroys a guest it removes the guest's ID from jobs. The apply
  works from the live state after Terraform, so a rebuilt guest gets its exclusion or job back in
  the same apply. `infra plan` cannot show this, because the entry still exists when it runs.
- **Removing the key.** The guest's own job is deleted. An exclusion is removed only when the last
  applied state row had `backup: false`; without a state row nothing is removed. The guest then
  returns to the hand-made jobs.
- **Destroy.** `infra destroy` runs after the guest is gone. It deletes the guest's own job if it
  still exists and removes leftover exclusions of IDs that are no longer in the cluster, so a
  later guest that reuses the ID is backed up. It never lists or deletes backups.
- **Scope.** A filtered run (`-p`, `--resource`) touches only the named guests and does not sweep
  own jobs of removed guests. `add_only` (drift and remediation) suppresses job deletes and
  exclusion removals. The runner makes no API call, for any provider or environment, unless a
  guest in scope or a recorded guest has a `backup` key. When one has, missing credentials or a
  failed read is an error: otherwise an unprotected guest would look protected.
- **Mount points.** The `backup` flag of a container `mount_point` is unchanged and unrelated:
  it decides whether that volume is part of the container's backup.
- **Blueprints.** `ontap-cluster` sets `backup` to `false` by default, so its simulator VMs stay
  out of hand-made jobs. After an upgrade, the next apply edits those jobs, which needs the token
  permission above; set the input to `null` to opt out. The other blueprints that create Proxmox
  VMs take a `backup` input with default `null`.
- **Drift.** `infra drift detect` reports a hand-edited own job and a missing exclusion next to
  corosync drift ([Drift detection](../guides/drift-detection.md#proxmox-guest-backups)).

Reading was checked against the live jobs of a Proxmox VE 9.2 cluster: the job list,
`prune-backups` and `included_volumes`. An `included_volumes` answer in another shape is a
warning, not an error.

Not verified on a real cluster, and so left for a live check: creating, changing and deleting a
job with the API token and the privilege that needs; that the API accepts the job ID format and
`compress=zstd` on a Proxmox Backup Server storage; a
destroy and rebuild of an excluded VM and of an excluded container in one apply, whose purge
behaviour is unchecked; what Proxmox does with an own job when its only guest is destroyed;
whether jobs with the same start time queue; and what Proxmox does with a running container on
a storage without snapshots in `snapshot` mode.

See [ADR-0060](../decisions/0060-proxmox-guest-backups-are-managed-by-a-direct-rest-runner-after-terraform.md) for the decision.

## Restarting guests after a DHCP renumber

When a Kea DHCPv4 subnet is renumbered and the new entry sets `restart_guests_on_renumber: true`, the apply reboots the running guests whose `net<N>` MAC held a lease on the old subnet (#2000, [ADR-0058](../decisions/0058-dhcp-clients-of-a-renumbered-subnet-are-listed-in-the-plan-and-moved-by-an-opt-in-guest-restart.md)). QEMU guests and containers are matched, stopped guests and templates are not. The API token needs `VM.Audit` (to read the guest configuration) and `VM.PowerMgmt` (to reboot). A guest that cannot be rebooted is reported and does not fail the apply. See [DHCP hosts on a renumbered subnet](../guides/renumbering.md#dhcp-hosts-on-a-renumbered-subnet).

## Provider CLI

The Proxmox provider ships two CLI subcommands under the top-level
`foundry provider` group.

### `foundry provider proxmox dump`

Capture a raw JSON snapshot of the cluster's API state. Intended for
cluster audit, drift debugging, and post-incident forensics — **not**
for generating InfraFoundry YAML (use `export` for that).

```bash
foundry provider proxmox dump --env prod --output pve-state.json
foundry provider proxmox dump --env prod --output pve-state.json --timeout 60
```

**Options:**

| Option | Description |
|--------|-------------|
| `-e`/`--env TEXT` | Environment name (required). |
| `-o`/`--output PATH` | Output JSON file (required). |
| `--timeout INT` | Per-request timeout in seconds (default: 20). |

**Behaviour:**

- Walks a curated endpoint list: cluster status/options/HA/firewall,
  access users/groups/roles, pools, storage (including per-storage
  detail), every node (`status`, `network`, `storage`, `disks/*`,
  `firewall/*`, `qemu`, `lxc`, `apt/versions`, `services`,
  `subscription`, ...), and the `config` + `pending` endpoints for each
  QEMU VM, plus `config` for each LXC container.
- Unwraps the PVE `{"data": ...}` envelope — stored payloads are the
  inner `data` values.
- Saves incrementally and atomically after each section. An
  interrupted dump leaves the JSON on disk valid, containing whatever
  completed before the interrupt.
- Per-call failures are captured inline instead of aborting the dump:
  `{"__timeout__": true, "path": "..."}` for timeouts,
  `{"__error__": "...", "path": "..."}` for other API errors.

### `foundry provider proxmox export`

Extract existing cluster resources (VMs, bridge networks, storage
backends) into InfraFoundry YAML. Useful when adopting an existing
cluster. Exported bridges are `network` resources: a record only, since that type has no
effect.

```bash
foundry provider proxmox export --env prod --output ./exported
foundry provider proxmox export --env prod --output ./exported --node pve01
foundry provider proxmox export --env prod --output ./exported --resource-type vm
```

**Options:**

| Option | Description |
|--------|-------------|
| `-e`/`--env TEXT` | Environment name (required). |
| `-o`/`--output DIR` | Output directory (created if missing, required). |
| `--node TEXT` | Export only from this node. |
| `--resource-type {vm,network,storage}` | Export only this resource type. |

**Output:** one YAML file per node per resource type
(`<node>-vms.yaml`, `<node>-networks.yaml`) plus a single
`storage.yaml` for cluster-wide storage.

!!! note "Dump vs Export"
    - **Dump** is lossless and captures everything the PVE API exposes
      (even settings InfraFoundry doesn't model). Use it for audit.
    - **Export** is opinionated: it produces InfraFoundry YAML you can
      place under `envs/{env}/proxmox/` and drive through `infra plan`
      / `infra apply`. Use it for migration.

## Install Target for Certificates

A VM can receive a Let's Encrypt certificate issued by the [ACME provider](acme.md): a `certificate` resource names it as its `target` with `provider: proxmox` and `resource: <vm name>`.

```yaml
target:
  provider: proxmox
  resource: app-01
  fullchain_path: /etc/ssl/infrafoundry/app.fullchain.pem
  key_path: /etc/ssl/infrafoundry/app.key
  reload: [systemctl, reload, caddy]
  verify: {port: 443, server_name: app.example.com}
```

The VM needs:

- an `ssh_host_key` block with its `address` and a public key pinned by `foundry secrets host-keys --env <env>` (see [Blueprint VM host keys](../decisions/0032-blueprint-vms-get-pre-generated-ssh-host-keys-that-scripts-pin.md));
- the package variables `ssh_user` (or a `user@` in `jumphost`) and, when the VM is not reachable from the workstation, `jumphost`.

The install reaches the VM through the jumphost with two nested, strict SSH connections. The first checks the jumphost against your `~/.ssh/known_hosts` (see [SSH Host Key Checking](../guides/ssh-host-key-checking.md)). The second runs from the jumphost, using the jumphost's agent keys, and checks the VM against the key pinned in the package's `secrets.yaml` (through `HostKeyAlias`, with a temporary mode 0600 file that is removed afterwards). Nothing falls back to an unchecked connection: a VM without a pinned key fails before any order is placed, with the `foundry secrets host-keys` hint. The certificate and key travel on standard input, never on a command line; the files, backup, reload and rollback behave as for a [host](host.md#install-target-for-certificates).

Verification fetches the served certificate through the jumphost with `openssl s_client`, so `openssl` must be installed on the jumphost.

### Proxmox node target

A Proxmox node itself (its web UI and API on port 8006) can receive a certificate too. Add `kind: node` and name the node; the install goes through the node API (`POST /nodes/{node}/certificates/custom`), not SSH, so the node needs no host key, jumphost or file paths.

```yaml
target:
  provider: proxmox
  kind: node
  resource: node1                 # the Proxmox node name
  address: node1.example.com      # optional: where to verify; defaults to verify.server_name
  verify: {server_name: node1.example.com}   # optional: the port defaults to 8006
```

- The node does not have to be declared as a resource; the name is checked against the cluster (`GET /nodes`) before anything is written.
- The API token in the environment's provider settings needs the `Sys.Modify` privilege on `/nodes/{node}`.
- The key goes only in the request body, never in Terraform state or in an error message.
- The installed certificate replaces the node's `pveproxy` certificate and restarts the proxy; verification then fetches the served certificate on port 8006.
- Each node of a cluster has its own certificate, so declare one `certificate` resource per node.

## Related

- ADR: [0005-provider-cli-extensibility](../decisions/0005-provider-cli-extensibility.md)
- CLI reference: [foundry provider proxmox ...](../usage/cli-reference.md)
