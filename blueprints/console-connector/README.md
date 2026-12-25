# NetApp Console agent (console-connector) Blueprint

Reusable blueprint that deploys the NetApp Console agent (formerly the BlueXP
Connector) on an Ubuntu 24.04 Proxmox VM, with an OPNsense DHCP reservation and
an `on_create` handler that installs Docker Engine and the agent.

**Scope is install plus optional registration.** Registering the agent can be
scripted (see [Scripted registration](#scripted-registration)); without the
service account inputs it is a manual browser step. An `ontap-cluster` package can add itself
through the agent (see [Add the ONTAP cluster](#add-the-ontap-cluster)).
Destroy removes the agent from the Console when the service account inputs are set
(see [Deregistration on destroy](#deregistration-on-destroy)).

Requirements come from
<https://docs.netapp.com/us-en/console-setup-admin/task-install-agent-on-prem.html>.

This blueprint clones from the `ubuntu-template` blueprint (default
`template_vmid: 900`). Its structure follows `blueprints/aiqum/`.

## Usage

```yaml
# envs/<env>/proxmox/<package>/infrafoundry.yml
name: console-connector
blueprint: console-connector

variables:
  vm_name: console-connector
  vmid: 223
  target_node: node1
  disk_storage: local-lvm
  ip_address: "192.0.2.51"
  dhcp_subnet: my-subnet
  console_agent_url_base: "http://web/applications/console-connector"
  console_agent_installer: "netapp-console-agent-<version>"
  console_agent_sha256: "<sha256sum of the installer>"
  # Or leave the three console_agent_* mirror inputs out and set the service account
  # inputs: the latest installer is then downloaded from the NetApp Console.
```

```bash
infra apply --env <env> --package console-connector
```

## Variables

### Required

| Variable | Description |
|---|---|
| `vm_name` | VM hostname (also DHCP hostname) |
| `vmid` | Proxmox VM ID |
| `target_node` | Proxmox host |
| `disk_storage` | Proxmox storage pool for the disk |
| `ip_address` | VM IP (assigned via DHCP reservation) |
| `dhcp_subnet` | OPNsense Kea subnet reference |

### Installer source (one of two)

The installer must be current: an agent installed from a stale installer cannot reach the
Console. Its registration fails with `access_denied / Unauthorized (401)`, which the agent's
`service-manager-2` log on the VM shows, at
`/opt/application/netapp/service-manager-2/logs/service-manager.log`. A mirrored
installer goes stale the same way, so refresh it when NetApp releases a new agent.

| Source | Inputs | Behavior |
|---|---|---|
| Mirror | all of `console_agent_url_base`, `console_agent_installer`, `console_agent_sha256` | The VM downloads `${console_agent_url_base}/${console_agent_installer}` and refuses to run a file whose SHA-256 differs from `console_agent_sha256` (`sha256sum <file>`). |
| Console download | `console_client_id`, `console_client_secret`, `console_admin_email`, none of the mirror inputs | `console-connector-post-terraform.sh` downloads the latest installer from the NetApp Console, verifies it and uploads only the verified file to the VM. |

The mirror wins when all three of its inputs are set. A partly set mirror fails and names the
missing inputs; with neither source complete the run fails and names what is missing. The check
runs at apply time, so none of these inputs is required at load time. `console_agent_signing_key_sha256` (see below) pins the key of the Console download.

#### Console download

On the host that runs the script (the InfraFoundry host, or the jumphost when `jumphost` is set,
since the whole script then runs there; it needs `openssl`, Python 3 and HTTPS access to
`api.bluexp.netapp.com`):

1. List the active `STANDARD_RESTRICTED_INSTALLER` releases and pick the highest `releaseVersion`.
2. `PATCH` the release with `SIGN_URL` to get a 24 h signed download URL. The URL is a
   credential: its query string is never printed or put on a command line.
3. Download the `.tar.gz` bundle without credentials. It holds the installer, its `.sha256`,
   `.md5` and `.sig`, and `installer_signing.crt`. Only the installer, `.sha256`, `.sig` and
   certificate are extracted, by name; the `.md5` is ignored. The files may sit in a top-level
   directory (named like the installer); directory entries are skipped.
4. Check the SHA-256 against the bundled `.sha256`, check that the signing certificate has the
   NetApp subject (`C=US, ST=California, L=Sunnyvale, O=NetApp, Inc, CN=NetApp, Inc`) and the
   Entrust code-signing issuer (`C=US, O=Entrust, Inc., CN=Entrust Code Signing CA - OVCS2`),
   and verify the signature with `openssl`. The default of `console_agent_signing_key_sha256`
   pins NetApp's current installer-signing key (the SHA-256 of its DER public key), and the
   subject and issuer check stays on as well. When NetApp rotates the key, verification fails
   closed with a message that names `console_agent_signing_key_sha256` and says the key may have
   been rotated. Set it to the new key fingerprint, measured from a bundle downloaded through the
   Console:
   `openssl x509 -in installer_signing.crt -noout -pubkey | openssl pkey -pubin -outform DER | sha256sum`.
   An empty value disables the pin.
5. Upload the installer to the VM. The VM checks the SHA-256 the host computed again before it
   runs the installer as root.

The release `checksum` the API lists is not the digest of the bundle and is not used. To check a
bundle by hand:

```bash
sha256sum -c netapp-console-agent-<version>.sha256
openssl x509 -in installer_signing.crt -noout -pubkey > signing.pub
openssl dgst -sha256 -verify signing.pub -signature netapp-console-agent-<version>.sig \
  netapp-console-agent-<version>
```

You can also download the installer yourself from the NetApp Console (Agents, deploy, On-premises)
and mirror it.

### Optional (blueprint defaults)

| Variable | Default | Description |
|---|---|---|
| `template_vmid` | `900` | Ubuntu 24.04 template VM ID |
| `template_node` | `node1` | Node hosting the template |
| `cores` | `8` | vCPU count (unverified sizing, see below) |
| `memory` | `32768` | Memory in MiB (unverified sizing, see below) |
| `balloon` | `0` | Minimum memory in MiB the host may shrink the VM to; `0` never shrinks it (see below) |
| `pve_host` | `""` | Address to SSH to `target_node` as root, used only when `balloon` is set. Empty: `target_node` |
| `disk_size` | `180` | Disk GiB: 120 for `/opt` plus 40 for `/var`, plus the OS and headroom (the install script checks the free space) |
| `bridge` | `vmbr0` | Network bridge |
| `vlan_tag` | `10` | VLAN tag. Empty: untagged, e.g. on an SDN vnet |
| `mac_address` | `""` | VM MAC (empty = Proxmox auto-assigns) |
| `jumphost` | `""` | SSH jumphost (`user@host`); empty = direct SSH |
| `ssh_user` | `ansible` | SSH user on the VM |
| `docker_version` | `27.5.1` | Docker Engine version, supported range 23.0.6 to 28.0.0 |
| `console_agent_install_args` | `""` | Extra installer flags, e.g. `--proxy <url> --cacert <file>` |
| `console_client_id` | `""` | Service account client ID; enables scripted registration |
| `console_client_secret` | `""` | Service account secret; put it in `secrets.yaml` (SOPS) |
| `console_admin_email` | `""` | Email of the Console user that administers the agent |
| `console_agent_signing_key_sha256` | `ada8718a7caedb42fabf69c2db84e60687c4787b68d08c03bb6416eb0c2470ab` | SHA-256 of the DER public key of the installer signing certificate; a Console download must be signed with that key. The default is NetApp's current key; empty disables the pin |
| `console_account_id` | `""` | Console organization ID; empty: the only account the service account sees |
| `console_company` | `""` | Company name sent at registration; empty: `vm_name` |
| `console_site` | `""` | Agent name shown in the Console (sent as the registration site); empty: `vm_name` |
| `cloud_init_snippets_storage` | `""` | Proxmox storage for the cloud-init snippet file; empty: provider default |
| `extra_tags` | `[]` | Additional Proxmox tags |
| `backup` | `null` | Backup of the VM: `null` leaves it to hand-made backup jobs, `false` keeps it out of jobs that cover all guests, a mapping with `storage` and `schedule` gives it a job of its own. See [Guest backups](../../docs/providers/proxmox.md#guest-backups) |

`docker_version` is the upstream version only (`27.5.1`). The install script
looks up the matching `5:<version>-...` string in `apt-cache madison docker-ce`
and fails with a clear error if the version is not in Docker's apt repository.

## Verified and unconfirmed facts

Verified against the NetApp page above:

- The component is the **Console agent**; Ubuntu 24.04 LTS with Docker Engine
  23.0.6 to 28.0.0 is supported (RHEL 8/9 with Podman also, not used here).
- `/opt` needs 120 GiB (`/opt/application/netapp`); `/var` needs 40 GiB
  (`/var/lib/docker`).
- The installer comes from the NetApp Console UI or the NetApp Support Site. Use
  the "online" installer, `netapp-console-agent-<version>`, run as root
  after `chmod +x`, with optional `--proxy <url> --cacert <file>`.
- The install fails when `http_proxy`/`https_proxy` are set. The install script
  unsets them.

**Not confirmed, verify on a live install:**

- CPU and RAM. 8 cores and 32 GB are the defaults but are not verified; override
  `cores` and `memory` as needed. The installer refuses to run below 13,312 MiB
  of guest MemTotal, so `memory` must be at least 14336.
- Ballooning. The guest fills its memory with page cache, which the host can
  only take back by shrinking the VM; a 14 GiB agent using about 2.5 GB was
  killed by the host's out-of-memory killer on a full node. Set `balloon` (for
  example 8192) to let the host shrink the VM toward that minimum under
  pressure. With `0` the VM keeps its balloon device and returns freed pages,
  but is never shrunk; this blueprint cannot remove the balloon device. The
  virtio balloon lowers the guest's MemTotal, which the installer checks. So
  when `balloon` is set, the setup script raises the VM's balloon minimum to
  `memory` on `target_node` and sets the live balloon target to `memory` directly
  (SSH as root to `pve_host`, or to `target_node` when that is empty, for example
  `pve1.example.com`), waits until MemTotal reaches
  the installer minimum, and restores `balloon` after the install, including
  when the install fails. See [Memory ballooning](../../docs/providers/proxmox.md#memory-ballooning).
- The idempotency markers (`/opt/application/netapp` present plus a running
  container). They live in one function, `console_agent_installed`, in
  `scripts/console-connector-install-remote.sh`.

## SSH host keys

The post-apply script checks the VM against a pinned SSH host key
(`StrictHostKeyChecking=yes`), not the first key it presents. InfraFoundry generates a key
pair for the VM, cloud-init installs it, and the public key reaches the script as
`ssh_known_hosts`. The agent certificate that registration pins is fetched over this
verified connection.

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

- The `ubuntu-template` blueprint applied (template `ubuntu-2404-template`, VM ID `900`).
- The installer: either the service account inputs (the latest installer is downloaded from the
  Console), or mirrored at `${console_agent_url_base}/${console_agent_installer}` on an internal
  web server. See [Installer source](#installer-source-one-of-two).
- SSH jumphost reachable from the InfraFoundry host, if `jumphost` is set.
- Outbound access from the VM, at least to `mysupport.netapp.com` and
  `signin.b2c.netapp.com`. The NetApp page lists the full set of endpoints;
  open them in the firewall or NAT in front of the VM. This README does not
  repeat the list.

## Automation Flow

```
infra apply --package console-connector
  +-- Terraform: clone the Ubuntu 24.04 template, resize disk
  +-- Terraform: cloud-init (ansible user, DHCP, qemu-agent, hostname)
  +-- Terraform: DHCP reservation on OPNsense
  +-- on_create: console-connector-post-terraform.sh
       +-- Phase 0: preflight (ssh-agent, SSH probe)
       +-- Phase 0b: no mirror: fetch and verify the latest installer from the Console
       +-- Phase 1: wait for SSH, then cloud-init
       +-- Phase 2: upload console-connector-install-remote.sh (and the fetched installer)
       +-- Phase 3: run it on the VM
       |    +-- skip when the agent is already installed
       |    +-- unset proxy variables, check free space on /opt and /var
       |    +-- install Docker Engine at docker_version (Docker apt repo, noble)
       |    +-- download and run the installer
       +-- Phase 4: wait for https://<ip>
       +-- Phase 5: register the agent (console-connector-register.py), or
                    print the manual registration steps

on destroy (after the VM is gone):
       +-- console-connector-register.py --remove deregisters the agent
```

The remote script runs on the VM (Ubuntu 24.04, `apt`), not on the jumphost; see
[blueprint script portability](../../docs/development/blueprint-script-portability.md).

## Scripted registration

Set `console_client_id`, `console_client_secret` and `console_admin_email` to
register the agent during `infra apply`. Set none of them to keep the manual
flow; setting only some fails with the missing names. When the agent has no
Console login yet, the script first runs the agent's own register step
(`setup-portal/register`), then registers the agent.

1. In the NetApp Console, create a service account with an admin role (for
   example Organization admin) and copy its client ID and secret.
2. Put `console_client_secret` (and `console_client_id`) under `variables:` in
   the package `secrets.yaml`, encrypted with SOPS.
3. Set `console_admin_email` in `infrafoundry.yml`. Set `console_account_id` when
   the service account sees more than one organization; otherwise registration
   fails and lists the choices.

The helper `scripts/console-connector-register.py` (stdlib only) runs where the
`on_create` script runs. With `jumphost` set, the framework runs that whole script on the
jumphost, so that host needs the Console access and `openssl`. It must reach `netapp-cloud-account.auth0.com`,
`api.bluexp.netapp.com` and the agent over HTTPS. It is idempotent: an agent
that already reports `isSetup` is left alone and no token is requested. Every
request to the agent, including the status checks, is certificate-pinned: Phase 5
reads the agent's certificate over SSH (`openssl` on the VM) and the helper trusts
exactly that certificate. The NetApp endpoints use normal verification. The
secret is read from the environment, never passed on a command line or printed. A `User is not associated as admin` error
means the service account lacks an admin role.

The name the Console lists for the agent (`agent.name` in `agents-mgmt/list-connectors`)
is the `site` field of the `setup-portal/init` body, which is `console_site`, or
`vm_name` when that is empty. There is no rename call, so a change takes effect only at
the next registration; already registered agents keep their name.

### Deregistration on destroy

With the three service account inputs set, `infra destroy` also removes the agent from
the Console. The `on_destroy` handler runs after the VM is gone, which matches NetApp's
UI procedure (stop the VM, then remove the inactive agent).

- It lists the Console's agents and deletes every one whose callback address host equals
  `ip_address`, so stale agents left by earlier rebuilds at that address go too.
- The agent's state is the nested `agent.status` of each listing entry (`active`, `inactive` or
  `pending`); the outer `status` reads "active" for every agent and is only a fallback. A
  `pending` agent (VM destroyed, not yet disconnected) and an `inactive` one are deleted
  directly.
- The Console still lists the agent as active right after its VM is destroyed and refuses to
  delete it then. An agent whose `agent.status` is active is waited on, re-reading the list every 15 s for
  up to 15 minutes, until it is inactive (#1966). One that leaves the list meanwhile counts as
  removed. Every agent is tried; the failures are reported together at the end, each naming
  the agent and pointing to Agents > Manage agents (a wait that runs out says the agent is
  still active).
- After a re-IP, when no agent matches the configured `ip_address`, it retries with the
  address recorded at deploy time (`deployed_inputs`, #1954) and removes only agents there
  that are not active (`pending` included), and never waits on one. An active agent at the old address is left alone and named in the
  output. If nothing is removed, the output names every address searched and a warning asks
  you to remove a stale agent under Agents > Manage agents. A deployment recorded before this
  change has no recorded address until one apply.
- Without the inputs it skips; with only some of them it fails.
- If the Console refuses, the destroy fails with a message naming the agent ID. A rerun
  will not retry, because the VM is already gone: remove the agent in the Console under
  Agents > Manage agents, or run the script with `INFRAFOUNDRY_PACKAGE_VARS` set and
  `--remove`.
- The `agents-mgmt` endpoints are undocumented; the Console web UI uses them. The DELETE
  with a service-account token is not yet verified live.
- Destroy the `ontap-cluster` packages that use the agent first, in a separate run: their
  Console removal goes through the agent.
- With `jumphost` set the handler still runs where the other Console calls run and must
  reach the NetApp endpoints.

## Manual steps

### Register the agent (without a service account)

1. Open `https://<ip_address>` in a browser.
2. Log in and choose your NetApp Console organization.
3. Name the system. Keep restricted mode disabled (unsupported on-premises).
4. Select *Let's start*.

### Add the ONTAP cluster

An `ontap-cluster` package adds itself to the Console through this agent when
its `console_client_id`, `console_client_secret` and `console_agent_id` (or
`console_agent_address`, this package's `ip_address`) inputs are set. See `example-config/envs/dev/proxmox/ontap-cluster/README.md`. For any
other cluster, add it in the NetApp Console through the registered agent.


## Notes

- The VM is also tagged with its reserved `ip_address` (#1699).
- Default tags are `ontap` and `console-connector`; add more with `extra_tags`.
- Events live in `blueprint.yaml`, because the shorthand `vms:` format does not
  extract per-resource events.
