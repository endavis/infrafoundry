---
title: "OpenMediaVault Provider"
description: "Manage NFS access and install Let's Encrypt certificates on an OpenMediaVault NAS through its web UI's JSON-RPC API"
audience:
  - users
tags:
  - providers
---

# OpenMediaVault Provider

The `omv` provider manages [NFS access entries](#nfs-access) (`nfs_share` resources) of existing shared folders. An environment without an `nfs_share` resource or managed entry is not contacted by `infra plan` or `infra apply`. `foundry certs` also uses the provider to install a [Let's Encrypt certificate](acme.md) on an OpenMediaVault NAS through the web UI's JSON-RPC endpoint (`POST /rpc.php`), the same API the web UI uses. The hook is described in [ADR-0040](../decisions/0040-per-device-lets-encrypt-certificates-are-issued-by-infrafoundry-over-acme-with-cloudflare-dns-01-and-installed-through-an-optional-provider-hook.md).

## Settings

One NAS per environment, under `provider_settings.omv` in `envs/<env>/settings.yaml`:

```yaml
provider_settings:
  omv:
    api_url: http://192.0.2.10
    username: secret://sops/omv/username
    password: secret://sops/omv/password
    allow_http: true          # first install only
```

| Key | Default | Meaning |
| :--- | :--- | :--- |
| `api_url` | required | The web UI's base URL. |
| `username`, `password` | required | `secret://` references. The user must be a member of the `openmediavault-admin` group: an SSH root password is not a web login. |
| `allow_http` | `false` | Allow an `http://` `api_url`. |
| `verify_ssl` | `true` | Check the NAS's certificate while no installed production certificate is known. |
| `timeout` | `10` | Seconds per RPC call (1-300). |
| `apply_timeout` | `180` | Seconds for `Config.applyChanges` (30-1800). |
| `https_port` | the port of an `https` `api_url`, else `443` | The web UI's TLS port. It must equal the web UI's `sslport`, or the install stops before it changes anything. |

A fresh OpenMediaVault web UI serves plain HTTP only, so the first install needs `api_url: http://...` with `allow_http: true`. The login and the private key then travel in plaintext: run it on a trusted network segment only. After the install, remove `allow_http` and switch `api_url` to `https://`.

Once the NAS holds an installed, unexpired Let's Encrypt production certificate, the client always uses `https://<host>:<https_port>` and validates the CA chain and the certificate's host name, whatever `api_url` and `verify_ssl` say. The key never travels over HTTP again. After the device is rebuilt, see [Rebuilt target](acme.md#rebuilt-target).

## NFS access

One `nfs_share` resource is one NFS access entry: one client of one shared folder. The shared folder must exist; InfraFoundry does not create it. The design is recorded in [ADR-0064](../decisions/0064-openmediavault-nfs-access-entries-are-managed-by-a-direct-json-rpc-runner.md).

```yaml
resources:
  - name: data-lan
    provider: omv
    type: nfs_share
    config:
      shared_folder: data
      client: 192.0.2.0/24
      options: rw
      extra_options: subtree_check,insecure
      comment: lab network                   # optional
```

| Field | Required | Meaning |
| :--- | :--- | :--- |
| `shared_folder` | yes | The shared folder's name. |
| `client` | yes | An IPv4 or IPv6 network or address. |
| `options` | yes | `ro` or `rw`. |
| `extra_options` | yes | Comma-separated `exports(5)` options without blanks. OpenMediaVault refuses an entry without any; its own default is `subtree_check,insecure`. An option added by hand shows in the plan. Order does not matter. `ro`, `rw`, `fsid`, a repeated option and contradicting pairs are rejected. |
| `comment` | no | Left as it is on the NAS when omitted. |

The identity of an entry is (`shared_folder`, `client`).

**Client forms.** The client must be written canonically: no host bits (`192.0.2.0/24`, not `192.0.2.9/24`), no netmask form, no `/32` or `/128`, compressed IPv6. Host names, `*` and netgroups are not supported in the configuration. Such entries on the NAS are listed in the plan as unmanaged and never changed.

**Adopting entries.** Declare an entry that already exists with the same folder, client and options and the plan is empty. An entry that differs is updated in place: it keeps its uuid, and so its `fsid`.

**Deletes.** Only entries InfraFoundry applied before are deleted when they leave the YAML, in a run without `--package` or `--resource`; see [the managed set](../development/opnsense-resource-coverage.md#how-deletes-work-the-managed-set-1256). `infra destroy` deletes the declared entries that exist. Shared folders are never touched.

**Changing `client` or `shared_folder`** creates the new entry and then deletes the old one in the same deploy, also in a `--package`, `--resource` or drift run. A drift run counts it as one create and one destroy. The old entry stays when another resource declares it.

**Renumbering a network** takes two steps: add a second resource for the new network and apply, move the clients and remount on each, then remove the first resource and apply.

**`fsid`.** Two entries of one folder have different `fsid`s, so a client that changes its source network gets another `fsid`. Its mounts then fail with "Stale file handle" (NFSv3 and NFSv4.2) until they are remounted.

**Connected clients.** The NAS does not report them. Every removal prints a warning; check before you apply. A mount that is still in use fails with "Stale file handle" afterwards.

### Deploys and pending changes

OpenMediaVault stores a change as pending until it is applied. A run with writes deploys once with `Config.applyChanges`, and the NFS server restarts, so clients may pause. On a test NAS with OpenMediaVault 8.11, clients that were writing over NFSv3 and NFSv4.2 paused for about 3 seconds and saw no errors.

- `infra plan` warns when the NAS holds pending changes.
- `infra apply` and `infra destroy` refuse before the first write when anything is pending and there is something to write. They also refuse when `nfs`, `avahi` or `fstab` is pending and there is nothing to write.
- A change someone else stores in the web UI between that check and the deploy is deployed too.
- InfraFoundry never reverts pending changes.

After a failed run, the error lists the writes that were stored and are still pending. Apply or revert them in the web UI, then run again. After an apply, the rerun adopts the entries; after a revert, it plans the same changes again. A replaced managed entry that is still there is deleted by the rerun.

## Install target for certificates

```yaml
resources:
  - name: nas-a-cert
    provider: acme
    type: certificate
    config:
      names: [nas-a.example.com]
      target:
        provider: omv
        force_ssl_only: false      # optional, default false
        verify:                    # optional
          port: 443
          server_name: nas-a.example.com
```

The target takes no `resource` or `device` key: the NAS comes from `provider_settings.omv`. `verify.server_name` defaults to the first name without a wildcard and is required when every name is a wildcard. `verify.port` defaults to the web UI's `sslport`.

The installer:

1. logs in and lists the certificates. Those whose comment is exactly `infrafoundry-acme` are the previous objects; none, one or several are fine. Other certificates are never touched;
2. creates a new certificate object marked `infrafoundry-acme`, sending the leaf plus the chain and the private key in the JSON body of `CertificateMgmt.set`, and takes its uuid from the response;
3. sets the web UI to the new certificate (`enablessl` on, `forcesslonly` from `force_ssl_only`, port and timeout kept);
4. runs `Config.applyChanges`. nginx restarts and may drop the session, which is expected;
5. checks that the NAS serves the new leaf and, for a production certificate, that a validating client can log in;
6. only after that succeeds, deletes every previous marked object (`CertificateMgmt.delete`) and runs `Config.applyChanges` again to remove their files. A failed delete is a warning naming the uuid and the install still succeeds. OpenMediaVault refuses to delete an object that is still referenced.

Every install, a renewal included, creates a new object instead of updating the old one in place. OpenMediaVault's nginx deploy restarts nginx only when the site file changes, and that file names the certificate by uuid: an in-place update writes the new file to disk but nginx keeps serving the old certificate. A new uuid changes the site file, so nginx restarts. After a successful install exactly one InfraFoundry certificate object remains.

Errors carry only OpenMediaVault's `error.message`, never its trace, the key or the credentials.

## Caveats

- `Config.applyChanges` deploys every pending OpenMediaVault change, not only this one. Apply or revert other pending changes first.
- A failure before the apply leaves pending changes: revert them from the pending-changes banner in the web UI.
- There is no automatic rollback after the apply. A failed served check names the certificate object and the previous `enablessl` and `sslcertificateref`; restore them in the web UI (System > Workbench). The previous marked objects are kept in that case, and the message names the new uuid.
- With `force_ssl_only: true`, plain HTTP redirects to HTTPS once the certificate is set.
- `foundry certs renew` asks the NAS with one TLS handshake whether it still serves the installed certificate, and installs it again when it does not.
