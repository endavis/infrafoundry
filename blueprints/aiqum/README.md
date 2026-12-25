# AIQUM (Active IQ Unified Manager) Blueprint

Reusable blueprint that deploys NetApp Active IQ Unified Manager on a Rocky 9
Proxmox VM, configures an OPNsense DHCP reservation, and runs a multi-phase
post-deploy event handler that installs the AIQUM RPM, completes the First
Experience Wizard via REST API, and adds an ONTAP cluster as a monitored
datasource.

This blueprint clones from the `rocky9-template` blueprint. See
`blueprints/rocky9-template/README.md` for the upstream template, and
`blueprints/ontap-cluster/blueprint.yaml` for the canonical multi-file blueprint
structure.

## Usage

A package consumes this blueprint with a thin manifest that supplies only the
per-instance values:

```yaml
# envs/<env>/proxmox/<package>/infrafoundry.yml
name: aiqum
description: "NetApp Active IQ Unified Manager"
blueprint: aiqum

variables:
  vm_name: aiqum
  vmid: 222
  target_node: node1
  disk_storage: local-lvm
  ip_address: "198.51.100.50"
  dhcp_subnet: my-subnet
  # ... secrets and per-environment URLs (see below)
```

Then:

```bash
infra apply --env <env> --package aiqum
```

## Variables

### Required (must be set in the consuming package)

| Variable | Description | Example |
|---|---|---|
| `vm_name` | VM hostname (also DHCP hostname) | `aiqum` |
| `vmid` | Proxmox VM ID | `222` |
| `target_node` | Proxmox host | `node1` |
| `disk_storage` | Proxmox storage pool for the disk | `local-lvm` |
| `ip_address` | VM IP (assigned via DHCP reservation) | `198.51.100.50` |
| `dhcp_subnet` | OPNsense Kea subnet reference | `opt1-servers` |
| `aiqum_admin_password` | AIQUM admin password (replaces default `admin`) | (secret) |
| `aiqum_admin_email` | Admin email for notifications | `admin@example.com` |
| `aiqum_url_base` | Base URL hosting the AIQUM RPM and the two helper scripts; `https` preferred, `http` is allowed because the checksums below cover the content | `https://web.example.com/aiqum` |
| `aiqum_rpm_sha256` | SHA-256 of `netapp-um-9.18-el9.x86_64.rpm` | (64 hex characters) |
| `aiqum_pre_install_check_sha256` | SHA-256 of `pre_install_check.sh` | (64 hex characters) |
| `aiqum_install7zip_sha256` | SHA-256 of `install7zip.sh` | (64 hex characters) |
| `jumphost` | SSH jumphost for VM access during install | `ansible@host` |
| `smtp_server` | SMTP relay server | `smtp.example.com` |
| `smtp_user` | SMTP auth username | `aiqum` |
| `smtp_password` | SMTP auth password | (secret) |
| `ontap_cluster_ip` | ONTAP cluster management IP | `192.0.2.220` |
| `ontap_admin_password` | ONTAP admin password | (secret) |
| `aiqum_alert_email` | Email address for alert notifications (empty = skip) | `alerts@example.com` |

### Optional (blueprint defaults)

| Variable | Default | Description |
|---|---|---|
| `template_vmid` | `901` | Rocky 9 cloud-init template VM ID |
| `cores` | `4` | vCPU count |
| `memory` | `12288` | Memory in MiB (AIQUM minimum) |
| `balloon` | `0` | Minimum memory in MiB the host may shrink the VM to; `0` never shrinks it (see Notes) |
| `disk_size` | `150` | Disk size in GiB (AIQUM minimum) |
| `bridge` | `vmbr0` | Network bridge |
| `vlan_tag` | `10` | VLAN tag for the VM NIC. Empty: untagged, e.g. on an SDN vnet |
| `mac_address` | `""` | VM MAC (empty = Proxmox auto-assigns) |
| `aiqum_continue_on_pre_install_failure` | `false` | `true`: a failed `pre_install_check.sh` is reported and the installation goes on; `false`: it stops (see [Verified downloads](#verified-downloads)) |
| `aiqum_admin_user` | `umadmin` | AIQUM admin username |
| `aiqum_cert_export` | `""` | Path to write the PEM of the HTTPS certificate AIQUM serves, relative to the config repo root (`envs/<env>/certs/aiqum-https.pem`); an absolute or `~` path must lie under the config repo. Empty: no export (see [Keeping AIQUM in step with ontap-cluster](#keeping-aiqum-in-step-with-ontap-cluster)) |
| `smtp_port` | `587` | SMTP port |
| `ontap_admin_user` | `admin` | ONTAP admin username |
| `ontap_cert_fingerprint` | `""` | SHA-256 fingerprint of the ONTAP management certificate. Enables the Step 5 DNS pre-check (see [ONTAP must resolve the AIQUM hostname](#ontap-must-resolve-the-aiqum-hostname)) |
| `publish_dns` | `false` | Create an OPNsense Unbound host override for the VM (see Publishing DNS) |
| `dns_domain` | `""` | Domain for the override; required when `publish_dns` is true |
| `cloud_init_snippets_storage` | `""` | Proxmox storage for the cloud-init snippet file; empty: provider default |
| `extra_tags` | `[]` | Additional Proxmox tags to append |
| `backup` | `null` | Backup of the VM: `null` leaves it to hand-made backup jobs, `false` keeps it out of jobs that cover all guests, a mapping with `storage` and `schedule` gives it a job of its own. See [Guest backups](../../docs/providers/proxmox.md#guest-backups) |

## Verified downloads

The checksum variables are required: a package that used this blueprint before must add the
three of them. Get each value from the files you host at `aiqum_url_base`:

```bash
sha256sum netapp-um-9.18-el9.x86_64.rpm pre_install_check.sh install7zip.sh
```

On the VM, `aiqum-install-remote.sh` downloads with `curl -f`, to a temporary name
(`<file>.part`), and renames the file only after its SHA-256 matches. Nothing is run or
installed before that.

- An HTTP error, a partial file or a file that does not match deletes the temporary file and
  fetches it once more; after the second failure the install stops with a message naming the file.
- A complete, matching RPM left in `/tmp/aiqum-install/` by an earlier run is used again; one
  that does not match is deleted and fetched again.
- The EPEL and MySQL repository packages are fetched over `https` (`curl -f`, renamed after
  success). No checksum is published for them in a form the script checks, and none is made up.
  `yum` does not check the signature of a local RPM file unless `localpkg_gpgcheck` is enabled
  on the VM, so for these two files the protection is the `https` connection.
- A failed `pre_install_check.sh` stops the installation. Set
  `aiqum_continue_on_pre_install_failure: true` to install anyway; the failure is still printed.

The setup wizard (`aiqum-initial-setup.py`) connects to AIQUM only after checking the
certificate it serves. After Phase 4 regenerated the certificates, the post-terraform script
reads that certificate on the VM over the pinned SSH channel and hands it to the wizard, which
trusts exactly that certificate. The certificate is self-signed and named after the short host
name while the wizard may connect by address, so the host name is not compared; any other
certificate fails the connection. There is no fallback to an unverified connection.

## Publishing DNS

With `publish_dns: true` (and `dns_domain` set) the blueprint also emits an
`unbound.host_overrides` resource named `<vm_name>-dns` on OPNsense, mapping
`<vm_name>.<dns_domain>` to `ip_address`. The default is off and emits nothing;
`publish_dns: true` without `dns_domain` fails the load with an error naming
the input.

- Clients must reach this OPNsense box's Unbound directly, or through an
  `unbound.forwards` entry for `dns_domain` on the resolver they do use (see
  #1168).
- Turning `publish_dns` off later may leave the last override on the box
  (#1252); remove it by hand if it matters.

## ONTAP must resolve the AIQUM hostname

When AIQUM adds a cluster it tells ONTAP to open a cluster-agent connection back to
`wss://<hostname>:56443`, where `<hostname>` is the bare VM hostname (`vm_name`). ONTAP
resolves that name with its own DNS servers. If it cannot, the add fails with an HTTP 500
whose message talks about clock skew or the EMS destination limit. That message is
misleading: the cause is name resolution (#1168).

Before adding the cluster, Step 5 of `aiqum-initial-setup.py` reads ONTAP's DNS servers and
search domains (`GET /api/name-services/dns`) and asks each server for `<vm_name>` and
`<vm_name>.<domain>` for every ONTAP search domain. The outcomes:

| Outcome | Meaning | What Step 5 does |
|---------|---------|------------------|
| OK | A server returned `ip_address` for one of the names | Adds the cluster |
| ERROR | The servers answered but never with `ip_address` | Prints the fix and skips the cluster add; setup continues with Step 6 and still exits 0 |
| WARNING (inconclusive) | No `vm_name` input, `ontap_cert_fingerprint` unset, ONTAP presented a different certificate (both fingerprints are printed), ONTAP REST unreadable, no DNS servers configured, or no DNS server answered | Prints the reason and adds the cluster anyway |

The pre-check sends the ONTAP admin credentials only to a certificate whose SHA-256
fingerprint matches `ontap_cert_fingerprint`. With the variable unset, ONTAP is not
contacted and the check is reported as inconclusive. Read the fingerprint with:

```bash
openssl s_client -connect <ontap_cluster_ip>:443 </dev/null 2>/dev/null \
  | openssl x509 -noout -fingerprint -sha256
```

The value may be given with or without colons, in either case, and with or without the
`sha256 Fingerprint=` prefix. Update it when the ONTAP certificate is renewed.

To fix an ERROR, publish a DNS record for the hostname on a DNS server ONTAP uses: set
`publish_dns: true` and `dns_domain` on the aiqum package (see
[Publishing DNS](#publishing-dns)), and make sure ONTAP's DNS search domain covers
`dns_domain` so the bare hostname resolves. The `ontap-cluster` package's
`dns_domain` (ONTAP's search domain) and `dns_publish_domain` (the domain it publishes its
own names under, defaulting to `dns_domain`) are the ONTAP-side inputs to keep consistent
with it. Then re-run the package or add the cluster to AIQUM by hand.

## SSH host keys

The post-apply script checks the VM against a pinned SSH host key
(`StrictHostKeyChecking=yes`), not the first key it presents. InfraFoundry generates a key
pair for the VM, cloud-init installs it, and the public key reaches the script as
`ssh_known_hosts`.

- Run `foundry secrets host-keys --env <env>` before the first apply, and once after
  upgrading to a version that pins host keys. `infra plan` fails until it has run.
- A new VM gets a generated key. A VM that already exists is pinned: the key it presents now
  is recorded and the VM is not changed.
- A VM pinned while it already existed has only its public key recorded, so before rebuilding
  it, destroy it, run `foundry secrets host-keys --env <env> --regenerate <vm_name>`, then
  apply. `infra plan` and `infra apply` stop before creating it otherwise. A VM whose key was
  generated keeps that key across a rebuild.
- `Host key verification failed` from the script means the VM does not present the recorded
  key, for example after a rebuild without `--regenerate`.

See [Infrastructure Packages: SSH Host Keys](../../docs/configuration/infrastructure-packages.md#ssh-host-keys)
and [ADR-0032](../../docs/decisions/0032-blueprint-vms-get-pre-generated-ssh-host-keys-that-scripts-pin.md).

## Prerequisites

- The `rocky9-template` blueprint applied (provides VM ID `901` to clone from)
- AIQUM RPM and install scripts hosted at `${aiqum_url_base}/`, with their SHA-256 values in
  `aiqum_rpm_sha256`, `aiqum_pre_install_check_sha256` and `aiqum_install7zip_sha256`
  (see [Verified downloads](#verified-downloads)):
  - `netapp-um-9.18-el9.x86_64.rpm` (~1.9 GB)
  - `pre_install_check.sh`
  - `install7zip.sh`
- SSH jumphost reachable from the InfraFoundry host
- ONTAP cluster running and reachable (for the cluster-add step)
- Optional: `ontap_cert_fingerprint`, to enable the DNS pre-check
- ONTAP's DNS servers resolve the AIQUM hostname to `ip_address` (see
  [ONTAP must resolve the AIQUM hostname](#ontap-must-resolve-the-aiqum-hostname))

## Automation Flow

```
infra apply --package aiqum
  |
  +-- Terraform: Clone Rocky 9 template, resize disk to 150G
  +-- Terraform: Upload cloud-init user-data (ansible user, DHCP, qemu-agent)
  +-- Terraform: Create DHCP reservation on OPNsense
  |
  +-- on_create (resource: <vm_name>):
       |
       +-- aiqum-post-terraform.sh
            |
            +-- Phase 1: Wait for VM SSH (via ansible jumphost)
            +-- Phase 2: Upload and run aiqum-install-remote.sh on VM
            |    +-- Install wget, unzip
            |    +-- Configure EPEL + MySQL 8.4 repos (https)
            |    +-- Install 7-Zip (checksum-verified install7zip.sh)
            |    +-- Configure firewall (all AIQUM ports)
            |    +-- Download AIQUM RPM from aiqum_url_base (~1.9GB), verify its SHA-256
            |    +-- Run pre_install_check.sh (a failure stops, unless told to continue)
            |    +-- Install AIQUM RPM + 225 dependencies
            +-- Phase 3: Wait for AIQUM web UI
            +-- Phase 4: Regenerate certificates (FQDN-based)
            +-- Phase 4b: Read the HTTPS certificate over SSH; export it if aiqum_cert_export is set
            +-- Phase 5: Run aiqum-initial-setup.py (FEW wizard), trusting that certificate
                 +-- Step 1: Configure email + SMTP
                 +-- Step 2: Enable AutoSupport
                 +-- Step 3: Change admin password
                 +-- Step 4: Enable API Gateway
                 +-- Step 5: Check ONTAP resolves the AIQUM hostname, then add the
                 |           ONTAP cluster (skipped if the check fails; waits up to
                 |           180 s; a failure or timeout is reported and setup continues)
                 +-- Step 6: Mark setup complete
                 +-- Step 7: Create default alert policy (if aiqum_alert_email set)
                 +-- Step 8: Send test alert email (if alert created)
```

## Keeping AIQUM in step with ontap-cluster

Step 5 adds only the cluster present when AIQUM is installed. To keep AIQUM in step with
cluster rebuilds and destroys, the `ontap-cluster` blueprint declares its data source as a
resource of the native `aiqum` provider ([AIQUM provider](../../docs/providers/aiqum.md)).
Two things are needed:

1. In the environment, `provider_settings.aiqum`: `host` (this VM's address), `username` and
   `password` as `secret://` references (the AIQUM admin, default `umadmin`), and how to trust
   AIQUM (`tls_fingerprint`, or `ca_bundle` with the exported PEM below).
2. On the `ontap-cluster` package, `aiqum_register: "true"` (and `aiqum_cluster_user`, default
   `admin`; its password is `ontap_password`, a package secret).

The first apply registers the cluster in the same run: the provider defers the add until the
cluster's setup (package `on_create`) has finished, then the executor retries it. Destroy removes
the data source while the cluster is still up and waits for AIQUM to finish. A data source in
`error` is deleted and re-added, and a pending deletion is waited out (bounded, 15 minutes).
Setting the removed `aiqum_address` input on `ontap-cluster` fails with a migration message.

To have the `aiqum` package produce a PEM that trusts it, set `aiqum_cert_export` to a path
relative to the config repo root, for example `envs/<env>/certs/aiqum-https.pem`, and use the same
string for `provider_settings.aiqum.ca_bundle`, which is read the same way. Absolute paths under
the config repo (for example `/srv/config/envs/<env>/certs/aiqum-https.pem`) keep working. An
absolute or `~` path outside the config repo fails before the install, for a local run and with
`jumphost` alike, because the framework checks it on the operator host before it runs the script.

After Phase 4, once the web UI is back, Phase 4b reads the certificate AIQUM serves on the VM over the pinned SSH session and compares
it with the one served at `<ip_address>:443` from the host running the script. Only when
the two match does it write the PEM (atomically, mode 0644). A mismatch fails the setup and
names both fingerprints. With `jumphost` set, the script runs on the jumphost, so the framework
copies the file back to the same path after the run succeeds. That copy is not atomic and a
failure is only a warning, so a stale file would then fail the provider with an untrusted
certificate error. Every AIQUM rebuild generates a new certificate and rewrites that
file, so it changes in the config repo each time.

The directory that holds the certificate (for example `envs/<env>/certs/`) must already exist
in the config repo. The output is declared with `create_parent: false`, so if the directory is
missing the apply fails before the install instead of writing the certificate to a recreated
stale path, which is what happens when the config repo has moved.

Entries left behind by a destroy done before this existed must be removed once by hand:

```bash
# AIQUM: list the data sources, then delete the stale one by its key
curl -sk -u umadmin:<password> https://<aiqum>/api/admin/datasources/clusters
curl -sk -u umadmin:<password> -X DELETE https://<aiqum>/api/admin/datasources/clusters/<key>

# NetApp Console: delete the stale on-prem working environment (bearer token and agent ID)
curl -s -X DELETE -H "Authorization: Bearer <token>" -H "x-agent-id: <agent-id>" \
  https://api.bluexp.netapp.com/occm/api/onprem/working-environments/<publicId>
```

## Firewall Ports

AIQUM requires these ports open (configured automatically by the install script):

| Port | Purpose |
|---|---|
| 443 | Web UI and REST API |
| 9443 | Cluster agent communication (AMQP/websocket) |
| 80 | HTTP redirect |
| 8080 | Internal services |
| 56072, 56080, 56443 | Acquisition unit communication |

## Post-Deploy Access

After a successful deploy:
- **Web UI**: `https://<ip_address>/`
- **Username**: value of `aiqum_admin_user` (default: `umadmin`)
- **Password**: value of `aiqum_admin_password`

## Notes

- VM hardware (`cores`, `memory`, `disk_size`) is set to AIQUM minimum
  recommendations and is rarely overridden.
- `balloon` lets an overcommitted Proxmox node reclaim the guest's page cache by
  shrinking the VM toward that minimum under memory pressure. AIQUM's
  recommended minimum is 12 GiB, so a lower `balloon` trades AIQUM performance
  for host stability; the install scripts do not check memory. With `0` the VM
  keeps its balloon device (it returns freed pages to the host) but is never
  shrunk. See [Memory ballooning](../../docs/providers/proxmox.md#memory-ballooning).
- The VM is also tagged with its reserved `ip_address` (#1699).
- The default tags (`ontap`, `aiqum`) and `cloud_init_snippets` are recipe-level
  metadata baked into the blueprint. Additional tags can be appended via `extra_tags`.
- Events live at the top of `blueprint.yaml` (not embedded in `vm.yaml`)
  because the shorthand `vms:` format does not extract per-resource events.
- See `blueprints/ontap-cluster/` for the canonical structure reference for
  multi-file blueprints with cross-provider resources, top-level events,
  and scripts.
