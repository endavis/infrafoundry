---
title: "ESXi Provider"
description: "Manage resources on VMware ESXi hosts with the josenk/esxi Terraform provider"
audience:
  - users
tags:
  - providers
---

# ESXi Provider

The ESXi provider manages resources inside one or more VMware ESXi hosts using the [josenk/esxi](https://registry.terraform.io/providers/josenk/esxi/latest) Terraform provider.

## Supported Resources

| Type | Description |
|------|-------------|
| `vswitch` | Virtual switch with optional uplinks and MTU configuration |
| `portgroup` | Port group on a vswitch with VLAN and security settings |
| `vm` | Guest VM with OVF deployment, disk, and multi-NIC support |
| `ovf_deployment` | Deploy an OVA/OVF appliance via `ovftool` with network mapping |

## Prerequisites

### SSH Access

The ESXi provider validates connectivity via SSH (port 22) to each configured host. Ensure:

- SSH is enabled on the ESXi host(s)
- The configured user has sufficient privileges (typically `root`)
- Network connectivity exists between the InfraFoundry host and the ESXi hosts
- Each ESXi host's SSH host key is in your `~/.ssh/known_hosts` (OVF deployments, destroy and the exporter check host keys strictly); see [SSH Host Key Checking](../guides/ssh-host-key-checking.md)

### Terraform Provider

The provider uses `josenk/esxi ~> 1.10`. It is installed automatically by `terraform init`.

## Configuration

### Provider Settings

Add ESXi host settings to your environment's `settings.yaml`:

```yaml
name: prod

provider_settings:
  esxi:
    timeout: 30  # SSH timeout in seconds (optional, default: 30)
    hosts:
      esxi-01:
        hostname: "192.0.2.10"
        username: "root"
      esxi-02:
        hostname: "192.0.2.11"
        username: "root"
```

Each key under `hosts` is a logical host name used in resource configs. The `hostname` field is the actual SSH hostname or IP address.

`hostname` and `username` may be `secret://` URIs (see [Bitwarden / Vaultwarden secret backend](../configuration/secrets-vaultwarden.md)). A URI value is passed to Terraform as `TF_VAR_esxi_hostname_<alias>` / `TF_VAR_esxi_username_<alias>` and is not written to `terraform.tfvars`. Every configured host's hostname and username is also given to Terraform in those variables (the same values as in `terraform.tfvars`), because the `ovf_deployment` provisioners read them there.

### Providing Passwords

Passwords are **never written to disk**. Provide them via Terraform environment variables:

```bash
export TF_VAR_esxi_password_esxi_01="secret"
export TF_VAR_esxi_password_esxi_02="secret"
```

The variable name follows the pattern `TF_VAR_esxi_password_<alias>`, where `<alias>` is the host name with hyphens and dots replaced by underscores (e.g., `esxi-01` becomes `esxi_01`).

### Resource Files

Create resource configs under `envs/{env}/esxi/`:

```
envs/prod/esxi/
├── vswitches.yaml
├── portgroups.yaml
└── vms.yaml
```

## Resource Reference

### vswitch

```yaml
vswitch:
  - name: vSwitch1
    host: esxi-01
    uplink:
      - vmnic1
      - vmnic2
    mtu: 9000
    ports: 128
```

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Virtual switch name |
| `host` | Yes | Logical host name from `provider_settings.esxi.hosts` |
| `uplink` | No | List of physical NIC names to attach |
| `mtu` | No | Maximum transmission unit (default: 1500) |
| `ports` | No | Number of ports on the vswitch |

### portgroup

```yaml
portgroup:
  - name: prod-network
    host: esxi-01
    vswitch: vSwitch1
    vlan: 100
    promiscuous_mode: false
    mac_changes: false
    forged_transmits: false
```

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Port group name |
| `host` | Yes | Logical host name |
| `vswitch` | Yes | Name of the vswitch this port group belongs to (must exist on the same host) |
| `vlan` | No | VLAN ID (0 = no VLAN tagging) |
| `promiscuous_mode` | No | Allow promiscuous mode |
| `mac_changes` | No | Allow MAC address changes |
| `forged_transmits` | No | Allow forged transmits |

### vm

```yaml
vm:
  - name: web-server
    host: esxi-01
    ovf_source: "/vmfs/volumes/datastore1/templates/ubuntu.ova"
    disk_store: datastore1
    numvcpus: 4
    memsize: 8192
    power: "on"
    notes: "Production web server"
    guest_startup_timeout: 120
    guest_shutdown_timeout: 30
    network:
      - portgroup: prod-network
        nic_type: vmxnet3
      - portgroup: mgmt-network
        nic_type: vmxnet3
        mac_address: "00:50:56:XX:YY:ZZ"
    virtual_disks:
      - virtual_disk_id: "/vmfs/volumes/datastore1/web-server/data.vmdk"
        slot: "0:1"
```

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | VM display name |
| `host` | Yes | Logical host name |
| `ovf_source` | No | Path to OVF/OVA template for deployment |
| `disk_store` | No | Datastore for the VM |
| `numvcpus` | No | Number of virtual CPUs |
| `memsize` | No | Memory in MB |
| `power` | No | Power state: `on` or `off` |
| `notes` | No | Annotations/notes for the VM |
| `guest_startup_timeout` | No | Seconds to wait for guest startup |
| `guest_shutdown_timeout` | No | Seconds to wait for guest shutdown |
| `network` | No | List of network interfaces (see below) |
| `virtual_disks` | No | List of additional virtual disks (see below) |

**Network interface fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `portgroup` | No | Port group name (alias for `virtual_network`) |
| `virtual_network` | No | Virtual network name (default: `VM Network`) |
| `nic_type` | No | NIC type (e.g., `vmxnet3`, `e1000`) |
| `mac_address` | No | Static MAC address |

The `network` field accepts either a single dict or a list of dicts. A single dict is automatically normalized to a list.

**Virtual disk fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `virtual_disk_id` | Yes | Path to the VMDK file |
| `slot` | No | SCSI slot (default: `0:1`) |

### ovf_deployment

Use `ovf_deployment` when you need to deploy a pre-built OVA/OVF appliance (e.g., a vendor virtual appliance) using VMware `ovftool`. Unlike the `vm` resource, which creates VMs via the ESXi provider API, `ovf_deployment` invokes `ovftool` as a local-exec provisioner and supports explicit OVF network-to-portgroup mapping.

```yaml
ovf_deployment:
  - name: vcsa
    host: esxi-01
    ovf_source: "/path/to/vcsa.ova"
    disk_store: datastore1
    disk_mode: thin
    power: "on"
    overwrite: false
    notes: "vCenter Server Appliance"
    network_map:
      "Network 1": prod-network
      "Management Network": mgmt-network
```

**With static MAC addresses:**

```yaml
ovf_deployment:
  - name: ontap-node-01
    host: esxi-01
    ovf_source: "/path/to/vsim.ovf"
    disk_store: datastore1
    vm_name: ontap-node-01
    network_map:
      hostonly: PG-Cluster-esx-host01
      nat: PG-Management-esx-host01
    mac_map:
      nat: "02:00:00:0A:01:01"
    disk_mode: thin
    power: "on"
```

When `mac_map` is present, the deployment workflow changes:

1. The OVF is deployed with power **off** (regardless of the `power` setting)
2. The provisioner SSHes to the ESXi host and modifies the VMX file to set static MAC addresses
3. If `power` is `on`, a final provisioner powers on the VM

This enables pre-configuring DHCP reservations for deterministic MAC addresses before the VM boots.

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Deployment name (used as the VM name unless `vm_name` is set) |
| `host` | Yes | Logical host name from `provider_settings.esxi.hosts` |
| `ovf_source` | Yes | Local path to the OVA/OVF file |
| `disk_store` | Yes | Target datastore on the ESXi host |
| `network_map` | Yes | Dict mapping OVF network names to ESXi portgroup names |
| `vm_name` | No | Override the VM display name (defaults to `name`) |
| `disk_mode` | No | Disk provisioning mode: `thin`, `thick`, `eagerzeroedthick` (default: `thin`) |
| `power` | No | Power state after deployment: `on` or `off` (default: `on`) |
| `overwrite` | No | Overwrite an existing VM with the same name (default: `false`) |
| `notes` | No | Annotation/notes for the VM |
| `mac_map` | No | Dict mapping OVF network names to static MAC addresses. Keys must exist in `network_map`. MAC format: `XX:XX:XX:XX:XX:XX` (6 colon-separated hex pairs) |

**Prerequisites:**

- `ovftool` must be installed and available on the system PATH
- The OVA/OVF file must be accessible from the machine running Terraform

**Connection settings:**

The host's address, user and password are not part of the deployment, so they are not in the resource's `triggers_replace` (which holds `vm_name`, `ovf_source`, `host` and the MAC addresses). Every provisioner, the destroy one included, reads `TF_VAR_esxi_hostname_<alias>`, `TF_VAR_esxi_username_<alias>` and `TF_VAR_esxi_password_<alias>` from the environment of the Terraform process (a destroy provisioner cannot read Terraform variables). `<alias>` is derived from the resource's `host`. InfraFoundry sets the hostname and username; the password must be in your environment, as described under [Providing Passwords](#providing-passwords), for `plan`, `apply` and `destroy`. A missing value stops the provisioner with `missing environment variable <name>` before it contacts the host. Changing the host's address, user or password therefore plans no replacement.

The SSH steps pass the password to `sshpass` in its `SSHPASS` variable (`sshpass -e`), set for that one command and never on a command line. `ovftool` is the exception: its target is a `vi://user:password@host` URL, built in the shell from the environment with the login URL-encoded and passed as an argument. Run Terraform on a machine whose users you trust. `--noSSLVerify` is passed to `ovftool` as before.

Terraform does not run the destroy provisioner of a resource block that was removed from the configuration, so removing an `ovf_deployment` from the YAML removes it from the state and leaves the VM on the host; destroy it first (or delete the VM by hand).

**Upgrading deployments created by an earlier version:**

Earlier versions stored the hostname, username and password in `triggers_replace`. After the upgrade those keys are gone from the configuration, so `plan` shows every existing OVF deployment as replaced (`-/+`, with the three `esxi_*` keys removed). A replacement runs the destroy provisioner, which **powers off and deletes the VM**, and then deploys it again. To keep the VMs, remove the three keys from the state before the first plan, with the Terraform process stopped and nothing else using the state:

```bash
cd generated/<env>/terraform/esxi
terraform state pull > state-backup.json            # keep this backup
jq '.serial += 1
  | (.resources[] | select(.type == "terraform_data") | .instances[])
    |= (.attributes.triggers_replace.value |= del(.esxi_hostname, .esxi_username, .esxi_password)
        | .attributes.triggers_replace.type[1] |= del(.esxi_hostname, .esxi_username, .esxi_password)
        | .sensitive_attributes = [])' state-backup.json > state-new.json
terraform state push state-new.json
terraform plan                                       # expect: No changes
```

The `jq` filter touches every `terraform_data` resource of the provider's state; `ovf_deployment` is the only resource type of this provider that uses it. Delete both files afterwards: they hold the connection settings. Skipping the edit is safe only when you want the VMs rebuilt.

**Destroy behavior:**

The VM is always found by its exact name (the name in the VM's own `vim-cmd vmsvc/get.summary` record, compared as plain text, so spaces, brackets and regex characters in a name are safe). The same lookup is used to set MAC addresses, to power on and on `terraform destroy`, where the provisioner connects to the ESXi host via SSH, then powers off and destroys the VM. If no VM has that name, or more than one does, the provisioner stops with an error and touches no VM. A VM name must be a single line.

## Multi-Host Support

The ESXi provider supports managing resources across multiple ESXi hosts simultaneously. Each host gets its own Terraform provider alias, and resources are routed to the correct host based on the `host` field.

```yaml
# Resources can target different hosts
vswitch:
  - name: vSwitch1
    host: esxi-01
  - name: vSwitch1
    host: esxi-02

portgroup:
  - name: prod-net
    host: esxi-01
    vswitch: vSwitch1
  - name: prod-net
    host: esxi-02
    vswitch: vSwitch1
```

## Validation

The ESXi provider validates:

- **Connectivity**: SSH access to each configured host on port 22
- **Vswitch references**: Portgroups reference vswitches that exist on the same host
- **Portgroup references**: VMs reference portgroups that exist on the same host
- **OVF deployments**: Required fields (`host`, `ovf_source`, `disk_store`, `network_map`), non-empty network mappings, and `mac_map` key/format validation

```bash
foundry infra doctor --env prod
```

## Config Export

The ESXi provider includes an exporter that discovers existing resources via SSH:

```python
from infrafoundry.providers.esxi.exporter import EsxiConfigExporter

from infrafoundry.secrets.environment import with_resolved_provider_settings

resolved = with_resolved_provider_settings(env_config, "esxi")
exporter = EsxiConfigExporter(resolved.model_dump())
exports = exporter.export(host_filter="esxi-01", resource_filter="vm")
```

The exporter connects to ESXi hosts and runs `esxcli` and `vim-cmd` commands to discover vswitches, portgroups, and VMs, outputting InfraFoundry-compatible YAML.

## Usage

```bash
# Generate Terraform files
foundry infra plan --env prod

# Validate configuration and host connectivity
foundry infra doctor --env prod

# Apply infrastructure
foundry infra apply --env prod

# Destroy infrastructure
foundry infra destroy --env prod
```

## Generated Files

After `foundry infra plan`, the generated directory contains:

```
generated/prod/terraform/esxi/
├── provider.tf          # ESXi provider with per-host aliases
├── variables.tf         # Per-host credential variables (values passed via TF_VAR_* env vars)
├── vswitch.tf           # Virtual switch resources
├── portgroup.tf         # Port group resources
├── vm.tf                # Guest VM resources
├── ovf_deployment.tf    # OVF/OVA appliance deployments (if configured)
└── outputs.tf           # VM IPs, vswitch names, portgroup names
```

## Dependencies

Resources are created in dependency order:

```
vswitch → portgroup → vm
                    → ovf_deployment
```

Portgroups depend on vswitches. Both VMs and OVF deployments depend on vswitches and portgroups.
