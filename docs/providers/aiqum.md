---
title: "AIQUM Provider"
description: "Manage the cluster data sources of NetApp Active IQ Unified Manager over its REST API through pynetappfoundry, with a pinned certificate, a read-first plan, managed-set deletes and a retry for clusters that do not exist yet"
audience:
  - users
tags:
  - providers
---

# AIQUM Provider

The AIQUM provider manages the cluster data sources of one NetApp Active IQ Unified Manager (AIQUM) per environment over AIQUM's REST API. A data source is one ONTAP cluster that Unified Manager monitors. The provider reads AIQUM, compares it with your YAML and adds or deletes data sources. It does not generate Terraform: `infra plan` and `infra apply` talk to AIQUM directly, and `infra drift detect` reports out-of-band changes. The decisions and the rejected alternatives are in [ADR-0042](../decisions/0042-netapp-products-are-managed-by-sibling-native-providers-over-a-shared-pynetappfoundry-service-layer.md); the retry of data sources whose cluster does not exist yet is in [ADR-0043](../decisions/0043-a-runner-can-defer-resources-and-the-executor-retries-them-once-after-package-on-create.md).

`aiqum` is a sibling of the [ONTAP provider](ontap.md): it shares the service layer, the optional extra and the settings conventions. It does not install AIQUM; the [`aiqum` blueprint](https://github.com/endavis/infrafoundry/tree/main/blueprints/aiqum) does that.

## Install

The provider talks to AIQUM through [pynetappfoundry](https://github.com/endavis/pynetappfoundry), which is an optional extra:

```bash
pip install 'infrafoundry[netapp]'
```

Without the extra the provider still registers, and a run that needs AIQUM fails with a message that names the extra.

## Get the OpenAPI spec

pynetappfoundry validates against the AIQUM OpenAPI spec, which is not part of the package. InfraFoundry reads it from `<api_spec_dir>/aiqum/all.json`, by default `~/.infrafoundry/netapp/apis/aiqum/all.json`. Download it with pynetappfoundry's own command:

```bash
nf config download-spec --api aiqum
```

When it is missing, `infra doctor` and every run name the path and the exact download URL. InfraFoundry never downloads it for you.

## Settings

```yaml
provider_settings:
  aiqum:
    host: aiqum.example.com               # the Unified Manager address
    username: secret://sops/aiqum/username
    password: secret://sops/aiqum/password
    tls_fingerprint: "AB:CD:EF:..."       # SHA-256 of AIQUM's certificate
    # ca_bundle: certs/aiqum-https.pem    # validate the chain against this CA bundle instead
    # verify_ssl: true                    # or against the system CA store
    # timeout: 30
    # api_spec_dir: ~/.infrafoundry/netapp/apis
```

| Key | Meaning |
| :-- | :-- |
| `host` | Host name or address of AIQUM. No scheme, no path. |
| `username`, `password` | Must be `secret://` references; a plaintext value is rejected. The AIQUM admin, `umadmin` by default. |
| `tls_fingerprint` | SHA-256 of AIQUM's certificate, with or without `:` separators. Pins the certificate and skips chain validation. |
| `ca_bundle` | A CA bundle file; chain and host name are validated. A relative path starts at the config repository. |
| `verify_ssl` | `true` validates the chain against the system CA store. `false` with no pin is the unsafe opt-out, see below. |
| `timeout` | Seconds per request, 1-600, default 30. Adding a data source raises it to at least 180 s for that one call. |
| `api_spec_dir` | Directory that holds the spec, as `<api_spec_dir>/aiqum/all.json`. Default `~/.infrafoundry/netapp/apis`. |

Exactly one way to trust AIQUM is required: `tls_fingerprint`, `ca_bundle`, `verify_ssl: true` or the opt-out. A pin cannot be combined with `ca_bundle` or `verify_ssl: true`, and `ca_bundle` cannot be combined with `verify_ssl: false`.

Take the pin from AIQUM once, and compare it with the certificate you expect:

```bash
openssl s_client -connect aiqum.example.com:443 </dev/null 2>/dev/null \
  | openssl x509 -noout -fingerprint -sha256
```

**The opt-out.** `verify_ssl: false` with no pin pins whatever certificate AIQUM presents for that run only and never writes it anywhere. It protects nothing against an attacker who is already on the path at the first request, and the request that adds a data source carries the cluster password; use it only to get started.

**A mismatch.** When the certificate no longer matches the pin, the run fails with a message that says to re-pin `tls_fingerprint`. Nothing is sent before the check, so credentials do not reach the wrong host.

**Credentials.** The AIQUM credentials and the pin are held in memory for the run, and pynetappfoundry's own configuration directory is not used. A resource's password is a reference (below) that is resolved when the add is sent; it is never written to the state database, to a log, to an error message or to a result. The request body of the add is not logged.

## Resources

One resource type: `admin.datasources.cluster`, an ONTAP cluster as an AIQUM data source.

```yaml
resources:
  - name: cluster1-aiqum
    type: admin.datasources.cluster
    provider: aiqum
    config:
      address: 192.0.2.80                    # the cluster management address
      name: cluster1                         # optional: the name AIQUM shows
      username: admin                        # default admin; the ONTAP user AIQUM logs in as
      password: secret://sops/ontap/admin_password   # or package.<key>

  - name: old-cluster
    type: admin.datasources.cluster
    provider: aiqum
    config:
      address: 192.0.2.90
      absent: true                           # delete it
```

| Field | Meaning |
| :-- | :-- |
| `address` | Required. The cluster's management address or host name, without scheme, path or port. Part of the identity. |
| `name` | Optional. The name AIQUM shows for the data source. When set, an existing data source with this name also counts as a match. |
| `username` | The ONTAP user AIQUM logs in as. Default `admin`. |
| `password` | Required unless `absent`. A `secret://` reference or a `package.<key>` reference to the `secrets.yaml` of the package that defines the resource; a package value that is itself a `secret://` URI resolves to the secret behind it. Plaintext is rejected: resource config is written to the state database. |
| `port` | The cluster's HTTPS port. Default 443. |
| `absent` | `true` deletes the data source. It may carry only `address` and `name`. |

## Identity and deletes

A data source is matched by its normalized `address` (an IP address in canonical form, a host name in lower case), or by `name` when one is declared. Credentials are sent when the data source is added and never compared, because AIQUM does not return them.

- A healthy match is left alone.
- A match in `status: error` is replaced: it is deleted, AIQUM is waited on until the deletion has finished, then the data source is added.
- A match whose deletion is in progress is waited out (bounded, 15 minutes) before the add.
- A deletion that AIQUM reports as failed ends the wait early: the DELETE is retried once, and a second failure stops with AIQUM's status message and the advice to remove the data source in AIQUM by hand.
- An add answered with 409 counts as present.
- When AIQUM answers a DELETE with an error, the data sources are read back: one that is gone, or shows a deletion in progress, counts as removed.

Undeclared data sources are kept and listed in the plan as `unmanaged (kept)`. InfraFoundry deletes one it did not find in the YAML only when it applied that data source before and the YAML no longer declares it (the managed set, [ADR-0018](../decisions/0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)), or when you set `absent: true`. A filtered run (`--resource`) and a drift run only add, never delete.

`infra destroy` deletes the declared data sources that exist and waits until AIQUM has finished (AIQUM needs the cluster reachable to complete a deletion). `aiqum` is not in the default provider order, so destroy runs it before `proxmox`, while the cluster is still up.

### Destroying a cluster that is already unhealthy

When the cluster is down or unhealthy, AIQUM cannot finish deleting its data source, and `infra destroy` stops with exit code 1 before it reaches the VMs. Pass `--allow-aiqum-leftover` to leave that data source in AIQUM, report it, and destroy the rest:

```bash
foundry infra destroy --env <env> --allow-aiqum-leftover
```

What the flag tolerates (every one of these needs the data source to still be listed after AIQUM's last answer):

- the deletion failed again after the retry;
- the deletion is still running after the 15-minute wait;
- AIQUM answered the DELETE with an HTTP error other than 401 or 403.

Without the flag these stop the destroy as before, and the error names the flag. The flag never tolerates a settings, secret, spec or TLS error, a connection error, a failed listing, or HTTP 401 and 403, and it does not apply to `infra apply`: those still stop the run. It does nothing when no AIQUM data source is in scope; `--package`, `--provider` and `--resource` scope it as they scope the destroy.

What happens to the leftover:

- It is reported in yellow with the data source's AIQUM status, and the command ends with `Destroy finished, but N resource(s) were left behind` instead of `Destroy complete!`. The exit code is 0, because you accepted the leftover.
- Its state row goes from `DELETING` to `ERROR`, never `DELETED`, so it stays managed. It gets no `on_destroy` handlers and no `after_destroy` hooks.
- AIQUM keeps no state in InfraFoundry: the live AIQUM is the truth, so there is nothing else to clean.

Cleaning up afterwards:

- Delete the leftover in the AIQUM UI, then run `foundry infra destroy --env <env> --resource <name>` once to record it gone. Deleting in the UI may not work while the cluster is still down.
- Running `infra destroy` again retries the deletion, and needs the flag again while it is still stuck.
- Rebuilding the cluster at the same address: the leftover matches by address or name. In `error` or while being deleted, the create replaces it once the cluster answers (the create is deferred until then). In any other status it is treated as healthy and kept, so delete the leftover first.
- Removing the package from the YAML before clearing the leftover: the next full `infra apply` sends a DELETE without waiting, as before. Clear the leftover first.

## Ordering: a cluster that does not exist yet

Adding a data source needs the cluster to answer. On a cluster's first apply, the cluster is built by a package `on_create` handler, which fires after every provider has applied, so the cluster is not there when the `aiqum` runner first runs. The provider checks with a TCP connection to `address:port` (5 s) before it sends a create:

1. **First pass.** A create whose cluster does not answer is *deferred*: no write is sent, it is not counted as a change and it does not fail the apply. The plan lists it as "deferred until the cluster answers (retried after on_create)". Its state row stays `CREATING`.
2. **Retry.** After the aggregate `RESOURCE_CREATED` event, the executor re-runs the `aiqum` runner once, for only the deferred resources and add-only. The runner polls the cluster every 10 s for up to 300 s, then adds the data source. If AIQUM answers the create with an HTTP 5xx (it is busy or restarting), the runner retries that create every 10 s for up to another 300 s and prints a line for each wait. A create that returned 5xx may still have taken effect, so before each re-send the runner reads the data sources back: one that exists and is healthy ends the retry, and a duplicate is never created. A stale leftover of the failed create (error status, or a deletion running) is removed and waited out before the re-send. A read-back that fails with a 5xx is retried within the same budget, and a create is never re-sent without a successful read-back. A 4xx answer (bad credentials, a rejected request) and a connection error fail at once. Each deferred resource has its own retry budget, and a failed one does not stop the others. Only now does the resource become `ACTIVE` and fire its own `RESOURCE_CREATED`.
3. **Still not registered.** A resource still deferred or failed after the retry becomes a warning that names it; the deployment is not failed and `infra apply` exits 0. The warning is printed again as the last thing of the apply, after "Apply complete!", with the command to run: `foundry infra apply --env <env> -P aiqum`. That next apply adds the data source, because the plan comes from AIQUM, not from state. An error in the retry is a warning too.

The contract (`deferred_resources` in a runner's apply result and the executor's retry) is generic and described in [Implementing Custom Runners](../development/implementing-runners.md#deferred-resources). One limit: a retried create does not trigger package-level group handlers, so a resource that may be deferred must not be named in a package handler's `requires:`. The `ontap-cluster` blueprint's `on_create` requires only its two node VMs.

## Use from the ontap-cluster blueprint

The `ontap-cluster` blueprint declares its data source with `aiqum.yaml`, emitted when `aiqum_register` is `"true"`:

```yaml
# envs/<env>/proxmox/ontap-cluster/infrafoundry.yml
variables:
  aiqum_register: "true"
  aiqum_cluster_user: admin        # its password is ontap_password, a package secret
```

AIQUM's own connection is `provider_settings.aiqum` of the environment (above). The first apply adds the data source after the cluster exists; destroy removes it while the cluster is up. The password reference is `package.ontap_password`, never a plaintext value.

When you answer the question of `infra apply`, the plan is made again just before the writes and compared with the approved one (see [What was approved is applied](../usage/cli-reference.md#what-was-approved-is-applied)). One limit: AIQUM reads the password from the secret store only when it writes, so a password changed only in an external secret backend while the question waits is not detected; a change in a file under `envs/<env>` is.

### Migrating from the ontap-cluster script

The `ontap-aiqum-register.py` script and the `aiqum_admin_user`, `aiqum_admin_password`, `aiqum_ca_cert` and `aiqum_tls_insecure` inputs are removed (a breaking change). Setting the old `aiqum_address` input now fails the render with a pointer here. To migrate:

1. Add `provider_settings.aiqum` with `host` (the old `aiqum_address`), `username` and `password` as `secret://` references (the old `aiqum_admin_user` and `aiqum_admin_password`), and `ca_bundle` (the old `aiqum_ca_cert`, for example the PEM the `aiqum` blueprint exports to `envs/<env>/certs/aiqum-https.pem`) or `tls_fingerprint`.
2. Remove `aiqum_address`, `aiqum_admin_user`, `aiqum_admin_password`, `aiqum_ca_cert` and `aiqum_tls_insecure` from the package, and set `aiqum_register: "true"`.
3. Run `infra apply`. A data source the script already added is found by address or name and left alone.

Keep `aiqum_cluster_user` if you set it.

## Checks

`infra doctor` checks the settings, the secrets, the spec file and that AIQUM answers (it reports how many cluster data sources it lists). `infra plan` runs the schema and settings checks offline, then plans against the live AIQUM.

## Changing the address

`foundry infra plan|apply -e <env> --connect-address aiqum=192.0.2.10` connects to AIQUM at its current address while `provider_settings.aiqum.host` holds another one. The override covers every call of the run, and the plan prints a note while it is active.

AIQUM's REST API has no endpoint for the appliance's own network settings, so the address cannot be changed through InfraFoundry. Re-addressing AIQUM is a redeploy at the new address; then set `provider_settings.aiqum.host`.

With `ca_bundle` or `verify_ssl: true` and a DNS `host`, the certificate is checked against that configured host name instead of the override IP, so it need not carry the IP. A `tls_fingerprint` pin and an IP `host` work as before. See [Renumbering Deployed Devices](../guides/renumbering.md).

## What is not managed yet

Only cluster data sources. Other AIQUM objects (users, alerts, notification settings, the initial setup wizard) are not managed by this provider; the `aiqum` blueprint's setup script still does the initial setup.

## Verification status

The request paths and bodies are checked in unit tests against the real pynetappfoundry `AIQUMAPIClient`, with a small spec and no AIQUM. The unit tests also pin that the service sends each add once without retry (the manager re-sends after a 5xx, see Retry above), with a timeout of at least 180 s that is restored afterwards, that a 409 counts as present, and that no credential reaches the logs.

Verified against a lab AIQUM 9.18 with a two-node ONTAP lab cluster (#1378), with the AIQUM connection in `provider_settings.aiqum` and the data source declared by the `ontap-cluster` blueprint:

| Step | Result |
| :--- | :--- |
| `infra plan -P aiqum` with the source already present | No changes |
| `infra destroy -P aiqum` | The source was deleted, and destroy waited for AIQUM to finish (about a minute) |
| `infra plan -P aiqum` | `1 to create, 0 to delete` |
| `infra apply -P aiqum` | The source was added, and AIQUM started discovery |
| A second `infra apply -P aiqum` | `applied 0 step(s)`, with the source `normal` |

AIQUM publishes a Swagger 2.0 spec, which carries the POST body as a `body` parameter. pynetappfoundry's request-schema lookup reads only an OpenAPI 3 `requestBody`, so the add logs `_get_request_schema: no content for /admin/datasources/clusters:POST`. The request is still sent and succeeds.

Not yet verified live:

- the shape of AIQUM's error JSON (the provider reads `error.message` and falls back to the HTTP status);
- the replacement of a data source in `error`;
- `infra destroy --allow-aiqum-leftover` against a real unhealthy cluster (fakes only so far);
- the first-apply retry on a freshly built cluster.
