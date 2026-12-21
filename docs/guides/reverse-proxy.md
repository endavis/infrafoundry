---
title: "Reverse Proxy for Device Web UIs"
description: "Serve device web UIs under your own domain with a trusted certificate through the reverse-proxy blueprint"
audience:
  - users
tags:
  - guides
  - blueprints
---

# Reverse Proxy for Device Web UIs

## Overview

The `reverse-proxy` blueprint runs [Caddy](https://caddyserver.com/) on one Proxmox VM and serves each device web UI at `<name>.<dns_domain>` with a Let's Encrypt certificate issued by InfraFoundry ([ACME provider](../providers/acme.md)). One `routes` list generates everything:

- an OPNsense Unbound host override per route, pointing at the proxy;
- the Caddyfile on the VM, with automatic HTTPS off;
- the certificate declaration, installed on the VM for Caddy.

The decision is recorded in [ADR-0041](../decisions/0041-device-web-uis-are-served-by-a-caddy-reverse-proxy-blueprint-whose-routes-generate-the-caddyfile-and-the-internal-dns-records.md).

## Routes

```yaml
variables:
  dns_domain: example.com
  routes:
    - name: nas
      backend: "https://192.0.2.20:443"
      insecure: true
    - name: switch
      backend: "https://192.0.2.21"
      host_header: upstream
      allow_from: ["192.0.2.0/24", "100.64.0.0/10"]
  allowed_networks: []
  certificate_names: ["*.example.com"]
```

| Key | Meaning |
| --- | --- |
| `name` | A DNS label; the route is served at `<name>.<dns_domain>`. Unique per package. |
| `backend` | `http(s)://host[:port]`, without a path. |
| `insecure` | `true` skips verification of the backend's certificate (self-signed UIs). Only for `https` backends. Default `false`. |
| `trusted_ca` | Path of a PEM CA certificate file kept in the package (relative, no `..`, at most 64 KiB, no private key). Caddy verifies the backend's certificate against it. Only for `https` backends; exclusive with `insecure`. |
| `tls_server_name` | The name Caddy verifies the backend's certificate for, when the backend is reached by an address the certificate does not carry. Only for `https` backends. |
| `host_header` | Empty passes the client's `Host` through. `upstream` sends the backend's own host and port. Any other value is sent literally. |
| `allow_from` | CIDRs allowed to reach the route. Empty falls back to `allowed_networks`; when both are empty there is no restriction. |

Every value is validated before it reaches the Caddyfile; an invalid route fails the step with the route named. The VM has at least 2 vCPUs: the blueprint refuses `cores` below 2.

Some UIs check the `Host` header or redirect to their own address. Set `host_header: upstream` (or a literal) for those, and, when the backend serves a certificate from a private CA, `trusted_ca: pve-root-ca.pem` (the CA file sits in the package next to the config). Prefer `trusted_ca` over `insecure: true`, which skips verification and is for backends with no stable CA. A backend that can get a Let's Encrypt certificate itself needs neither.

Each `trusted_ca` file is installed on the VM as `<cert_dir>/backend-ca-<route>.pem` and rendered with Caddy's `tls_trusted_ca_certs` directive. That is the Caddy 2.6 name; later versions are believed to keep it as a deprecated alias, but this is inference and has not been measured. The `caddy validate` the VM runs rejects an unsupported directive before any reload, and a failed validate restores the previous CA files.

## Deploying

The order matters on the first deployment:

1. `foundry secrets host-keys --env <env>` pins the VM's SSH host key.
2. `foundry infra apply --env <env>` creates the VM and the DNS records, installs Caddy and the certificate directory. The Caddyfile step warns that the certificate files are missing; it is retried on the next apply.
3. `foundry certs issue --env <env>` issues the certificate and installs it on the VM. Its verify step on port 443 fails on this first run, which is expected.
4. `foundry infra apply --env <env>` again writes the Caddyfile and reloads Caddy.
5. `foundry certs issue --env <env>` once more. The install-only retry verifies the certificate and records it as installed.

The first verify fails because Caddy has no site configuration until the certificate files exist, so nothing listens on port 443 with the certificate yet.

!!! note "Decision (#1700)"
    The blueprint does not avoid the extra round. The handler validates the Caddyfile with `caddy validate` before reloading, and a configuration that references missing certificate files fails validation, so the Caddyfile is only written once the files exist. Writing a placeholder or self-signed configuration first would change the blueprint's behaviour and is left to a separate issue.

### SSH agent

The proxy VM is reached through the host in the `jumphost` setting, using the SSH agent. When that key has a passphrase, load it into the agent (`ssh-add`) before every apply and before unattended `foundry certs renew` runs. Renewals fail when the agent holds no key. The apply script can use a dedicated automation key instead (see the [blueprint README](https://github.com/endavis/infrafoundry/blob/main/blueprints/reverse-proxy/README.md#automation-key)); renewals still use the agent. On an existing Proxmox VM, adding the automation key changes its user-data and the plan replaces the VM, so expect downtime and reinstall certificates afterwards (see the [warning in the README](https://github.com/endavis/infrafoundry/blob/main/blueprints/reverse-proxy/README.md#automation-key)).

After that, every apply renders the Caddyfile again, validates it with `caddy validate`, and reloads Caddy only when it changed. A file that fails validation leaves the running configuration alone. Renewals (`foundry certs renew`) reload Caddy through the certificate's own `reload`, and need the jump-host key in the SSH agent (see above).

## Certificates

`certificate_names` declares an acme `certificate` for the proxy VM (see [Install Target for Certificates](../providers/proxmox.md#install-target-for-certificates)). The acme provider and its settings must be configured for the environment ([ACME provider](../providers/acme.md)). Leave `certificate_names` empty to deploy without a certificate resource.

## DNS

Each route adds an Unbound host override in the environment's OPNsense, resolving `<name>.<dns_domain>` to the proxy. No public record is created. Clients on a tailnet need a split-DNS route for the domain to the internal resolver. Manage that route with a [`dns_split_nameservers`](../providers/tailscale.md#dns_split_nameservers) resource.

## Firewall

The proxy must be reachable on TCP 443 from the networks that use it. Add a rule to the firewall package, for example:

```yaml
firewall:
  rules:
    - action: pass
      interface: <tailscale-interface-key>   # the interface key of your tailnet network
      protocol: TCP
      source_net: "100.64.0.0/10"
      destination_net: "192.0.2.70/32"       # the proxy VM
      destination_port: "443"
      description: "tailnet to reverse proxy"
```

## What `infra plan` shows

`infra plan` does not connect to the proxy VM, so it cannot show a difference in the Caddyfile there. A route change still shows in the plan: adding or removing a route adds or removes a host override, and the override's description carries a summary of the route (backend, `insecure`, `trusted_ca` path, `tls_server_name`, `host_header`, allowed networks), so a changed backend or option is an in-place update of that override. A change to the contents of the `trusted_ca` file does not show in the plan (only its path does); it is installed at apply time. The Caddyfile itself is validated at apply time.

## Trade-offs

One proxy is a single point of failure for the names it serves. Direct access to each device by its address keeps working.

## Related

- [Blueprints](../configuration/blueprints.md)
- [ACME provider](../providers/acme.md)
- [Proxmox provider](../providers/proxmox.md#install-target-for-certificates)
- [SSH Host Key Checking](ssh-host-key-checking.md)
