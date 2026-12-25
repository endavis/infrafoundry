# reverse-proxy Blueprint

Runs Caddy on one Proxmox VM (Ubuntu template) and serves device web UIs at
`<name>.<dns_domain>` with a Let's Encrypt certificate issued by InfraFoundry. One `routes`
list generates the OPNsense DNS host overrides, the Caddyfile and the handler input.
Automatic HTTPS is off; the certificate is installed on the VM by the acme provider.

User guide: [docs/guides/reverse-proxy.md](../../docs/guides/reverse-proxy.md).

## Usage

```yaml
# envs/<env>/proxmox/reverse-proxy/infrafoundry.yml
name: reverse-proxy
blueprint: reverse-proxy

variables:
  vm_name: reverse-proxy
  vmid: 225
  target_node: node1
  disk_storage: local-lvm
  ip_address: "192.0.2.70"
  dhcp_subnet: my-subnet
  dns_domain: example.com
  routes:
    - name: nas
      backend: "https://192.0.2.20:443"
      insecure: true
  certificate_names: ["*.example.com"]
  jumphost: "ansible@jump.example.com"
```

## Variables

| Variable | Default | Description |
| --- | --- | --- |
| `vm_name`, `vmid`, `target_node`, `disk_storage`, `ip_address`, `dhcp_subnet` | required | VM placement and the DHCP reservation |
| `dns_domain` | required | Domain the routes are served under |
| `routes` | `[]` | The route list, see below |
| `allowed_networks` | `[]` | CIDRs allowed on every route without its own `allow_from` |
| `certificate_names` | `[]` | Names of the certificate; empty creates no certificate resource |
| `certificate_key_type` | `ec-p256` | `ec-p256` or `rsa-2048` |
| `cert_dir` | `/etc/ssl/infrafoundry` | Where `proxy.fullchain.pem` and `proxy.key` go on the VM |
| `template_vmid`, `template_node` | `900`, `node1` | Ubuntu template to clone |
| `cores`, `memory`, `disk_size` | `2`, `1024`, `32` | VM size; `cores` must be at least 2; `disk_size` must be at least the template's disk (Proxmox cannot shrink a disk) |
| `bridge`, `vlan_tag`, `mac_address` | `vmbr0`, `10`, empty | Network |
| `jumphost`, `ssh_user` | empty, `ansible` | SSH access |
| `automation_ssh_key`, `automation_ssh_public_key` | empty | Optional dedicated key for the apply script, see [SSH access](#ssh-agent); the private key is a `secret://` URI and the public key is a line or a `secret://` URI; both are set together |
| `extra_tags`, `cloud_init_snippets_storage`, `balloon` | | Optional VM settings |
| `backup` | `null` | Backup of the VM: `null` leaves it to hand-made backup jobs, `false` keeps it out of jobs that cover all guests, a mapping with `storage` and `schedule` gives it a job of its own. See [Guest backups](../../docs/providers/proxmox.md#guest-backups) |

### Route schema

| Key | Description |
| --- | --- |
| `name` | DNS label; the FQDN is `<name>.<dns_domain>` |
| `backend` | `http(s)://host[:port]` |
| `insecure` | `true` skips backend certificate verification (https only), default `false` |
| `trusted_ca` | Path of a PEM CA certificate file in the package (relative, no `..`, max 64 KiB, no private key); Caddy verifies the https backend against it. Exclusive with `insecure` |
| `tls_server_name` | Name Caddy verifies the backend certificate for (https only), for backends reached by IP |
| `host_header` | empty: client `Host` passes through; `upstream`: the backend's own; other: literal |
| `allow_from` | CIDR list; empty falls back to `allowed_networks`; both empty: unrestricted |

UIs that check the `Host` header or redirect to their own address need `host_header: upstream`
or a literal value. For backends with a private CA prefer `trusted_ca` (keep the CA file in the
package, e.g. `trusted_ca: pve-root-ca.pem`); use `insecure` only where the backend has no stable
CA. A backend that can obtain a Let's Encrypt certificate itself needs neither.

`trusted_ca` files are installed on the VM as `<cert_dir>/backend-ca-<name>.pem` and the route
renders `tls_trusted_ca_certs`. That is the Caddy 2.6 directive name; later versions are
believed to keep it as a deprecated alias, but this is inference, not measured. The
`caddy validate` on the VM rejects an unsupported directive before any reload. `infra plan`
shows a changed `trusted_ca` path, not a change to the file's contents; the handler runs on
every apply, so a content change still reaches the VM.

## What gets created

- a Proxmox VM (tag `reverse-proxy`, plus its reserved `ip_address` as a tag) and an OPNsense Kea DHCP reservation;
- one Unbound host override per route (`<vm_name>-<route>`), whose description summarizes the route;
- an acme `certificate` (`<vm_name>-cert`) targeting the VM, when `certificate_names` is set;
- an `after_apply` handler (`reverse-proxy-config`) that renders the Caddyfile, validates it on
  the VM and reloads Caddy only when it changed.

## First deployment

The first deployment needs two applies and two `certs issue` runs, in this order:

1. `foundry secrets host-keys --env <env>`
2. `foundry infra apply --env <env>` (VM, DNS, Caddy; the handler warns that the certificate files are missing)
3. `foundry certs issue --env <env>` (the certificate is issued and installed; its verify step on port 443 fails on this first run, which is expected)
4. `foundry infra apply --env <env>` (writes the Caddyfile, reloads Caddy)
5. `foundry certs issue --env <env>` again (the install-only retry verifies the certificate and records it as installed)

The first verify fails because Caddy has no site configuration until the certificate files
exist: the handler skips the Caddyfile while they are missing, so nothing listens on port 443
with the certificate. Step 4 writes the Caddyfile, and step 5 then verifies successfully.

**Decision (#1700):** the blueprint does not avoid the extra round. The handler validates the
Caddyfile with `caddy validate` before reloading, and a configuration that references missing
certificate files fails validation, so the Caddyfile is only written once the files exist.
Writing a placeholder or self-signed configuration first would change the blueprint's
behaviour and is left to a separate issue.

### SSH agent

By default the proxy VM is reached through the host in the `jumphost` setting, using the SSH
agent. When that key has a passphrase, load it into the agent (`ssh-add`) before every apply and
before unattended `foundry certs renew` runs. Renewals fail when the agent holds no key.

### Automation key

The apply script can use its own key instead, so an apply needs no human to unlock the agent:

1. Create an unencrypted key: `ssh-keygen -t ed25519 -N '' -f automation_key`.
2. Store the private key in Bitwarden or `secrets.yaml` and set `automation_ssh_key` to its
   `secret://` URI (`secret://sops/...` or `secret://bitwarden/<item>/<field>`). Set
   `automation_ssh_public_key` to the public key line.

   Alternatively generate the key as an SSH Key item in Bitwarden or Vaultwarden and set
   `automation_ssh_key: secret://bitwarden/<item>/private_key` and
   `automation_ssh_public_key: secret://bitwarden/<item>/public_key`. The public key reaches
   cloud-init at apply and the script at run time.
3. Apply. A new VM gets the public key from cloud-init (appended to `authorized_keys` of
   `ssh_user`). For a VM built before the key existed, read the warning below first.

!!! warning "Adding the key to an existing Proxmox VM replaces it"
    Setting `automation_ssh_public_key` adds `cloud_init_extra` to the VM, which changes its
    rendered user-data snippet. The Proxmox VM references that snippet, so `foundry infra plan`
    shows the VM being replaced (destroyed and recreated), not updated in place (#1840). Check
    the plan before you apply and expect downtime: the proxy is down until the apply script runs
    again on the new VM. Then run `foundry certs status --env <env>` and
    `foundry certs issue --env <env>` to reinstall any certificate that is not installed.

    The script's one-time fallback, installing the public key through your loaded SSH agent when
    the VM refuses the key, only helps when the VM is not replaced, for example a VM that keeps
    its disk. Do not rely on it to avoid the replacement.

How it works: the handler resolves the URI into the script's environment only. The script loads
the key over stdin into a private `ssh-agent` (a socket in a temporary directory, killed and
removed on exit), then drops it from its variables. The key is never written to disk, logged or
passed on a command line, and never reaches the jumphost: with a `jumphost`, the VM hop runs
from the controller through a `ProxyCommand` (strict host key checking on your own
`known_hosts`), and the pinned VM host key is checked locally. Nothing is staged on the jumphost.

Trade-off: whoever can run an apply on the controller can unlock this key without a human, so
keep its VM account's rights minimal and the secret store restricted. `foundry certs renew`
still uses your SSH agent, not this key.

## Caddy version

Caddy comes from the distribution package on the VM. The directives used (`auto_https off`,
`tls`, `reverse_proxy` with `transport http`, `header_up`, a `remote_ip` matcher, `abort`)
are checked by `caddy validate` on the VM before each reload; the installed version is not
pinned by the blueprint.
