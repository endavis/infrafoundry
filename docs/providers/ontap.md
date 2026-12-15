---
title: "ONTAP Provider"
description: "Manage the data LIFs of a NetApp ONTAP cluster over its REST API through pynetappfoundry, with a pinned certificate, a plan against the live cluster, managed-set deletes and a lock-out refusal"
audience:
  - users
tags:
  - providers
---

# ONTAP Provider

The ONTAP provider manages the data LIFs (IP interfaces) of one NetApp ONTAP cluster per environment over the cluster's REST API. It reads the cluster, compares it with your YAML and creates, updates or deletes LIFs. It does not generate Terraform: `infra plan` and `infra apply` talk to the cluster directly, and `infra drift detect` reports out-of-band changes. The decisions and the rejected alternatives are in [ADR-0042](../decisions/0042-netapp-products-are-managed-by-sibling-native-providers-over-a-shared-pynetappfoundry-service-layer.md).

`ontap` is the first of a family of NetApp providers (`aiqum` is the [AIQUM provider](aiqum.md); `dii` and `console` follow) that share one service layer and one extra. Creating the cluster itself from the console stays with Ansible.

## Install

The provider talks to the cluster through [pynetappfoundry](https://github.com/endavis/pynetappfoundry), which is an optional extra:

```bash
pip install 'infrafoundry[netapp]'
```

Without the extra the provider still registers, and a run that needs the cluster fails with a message that names the extra.

## Get the OpenAPI spec

pynetappfoundry validates against the ONTAP OpenAPI spec (about 12 MB), which is not part of the package. InfraFoundry reads it from `<api_spec_dir>/ontap/all.json`, by default `~/.infrafoundry/netapp/apis/ontap/all.json`. The spec is the ONTAP spec file of the pynetappfoundry repository's example config, at the tag of the installed version. When it is missing, `infra doctor` and every run name the path and the exact download URL. The spec is not a secret, and InfraFoundry never downloads it for you.

## Settings

```yaml
provider_settings:
  ontap:
    host: cluster1.example.com            # the cluster management LIF
    username: secret://sops/ontap/username
    password: secret://sops/ontap/password
    tls_fingerprint: "AB:CD:EF:..."       # SHA-256 of the cluster's certificate
    # ca_bundle: certs/ca.pem             # validate the chain against this CA bundle instead
    # verify_ssl: true                    # or against the system CA store
    # timeout: 30
    # api_spec_dir: ~/.infrafoundry/netapp/apis
```

| Key | Meaning |
| :-- | :-- |
| `host` | Host name or address of the cluster management LIF. No scheme, no path. |
| `username`, `password` | Must be `secret://` references; a plaintext value is rejected. |
| `tls_fingerprint` | SHA-256 of the cluster's certificate, with or without `:` separators. Pins the certificate and skips chain validation. |
| `ca_bundle` | A CA bundle file; chain and host name are validated. A relative path starts at the config repository. |
| `verify_ssl` | `true` validates the chain against the system CA store. `false` with no pin is the unsafe opt-out, see below. |
| `timeout` | Seconds per request, 1-600, default 30. |
| `api_spec_dir` | Directory that holds the spec, as `<api_spec_dir>/ontap/all.json`. Default `~/.infrafoundry/netapp/apis`. |

Exactly one way to trust the cluster is required: `tls_fingerprint`, `ca_bundle`, `verify_ssl: true` or the opt-out. A pin cannot be combined with `ca_bundle` or `verify_ssl: true`, and `ca_bundle` cannot be combined with `verify_ssl: false`.

Take the pin from the cluster once, and compare it with the certificate you expect:

```bash
openssl s_client -connect cluster1.example.com:443 </dev/null 2>/dev/null \
  | openssl x509 -noout -fingerprint -sha256
```

**The opt-out.** `verify_ssl: false` with no pin pins whatever certificate the cluster presents for that run only, never writes it anywhere, and logs a warning on every run. It protects nothing against an attacker who is already on the path at the first request; use it only to get started.

**A mismatch.** When the certificate no longer matches the pin, the run fails with a message that says to re-pin `tls_fingerprint`. Nothing is sent before the check, so credentials do not reach the wrong host.

Credentials and the pin are held in memory for the run. pynetappfoundry's own configuration directory is not used, and nothing is written to disk.

## Resources

Five resource types: `network.ip.interface`, a data LIF in an SVM, `network.ip.management_interface`, a cluster or node management LIF (update only, see [Changing the management address](#changing-the-management-address)), `network.ip.route`, a static route (create and delete only), `cluster.ntp.server`, an external NTP server (create and delete only), and `protocols.nfs.export_policy.rule`, a rule of an existing NFS export policy (create, update in place and delete).

```yaml
resources:
  - name: nfs-a
    type: network.ip.interface
    provider: ontap
    config:
      svm: svm1
      address: 192.0.2.10
      netmask: 24                  # a prefix length or 255.255.255.0
      home_node: cluster1-01
      home_port: e0d
      protocols: [nfs, cifs]       # or service_policy: default-data-files
      auto_revert: true

  - name: old-lif
    type: network.ip.interface
    provider: ontap
    config:
      svm: svm1
      absent: true                 # delete it
```

| Field | Meaning |
| :-- | :-- |
| `svm` | Required. The SVM that owns the LIF. Part of the identity. |
| `name` | The LIF name. Defaults to the resource name. Part of the identity. |
| `address`, `netmask` | Required. `netmask` is compared as a prefix length, so `24` and `255.255.255.0` are equal. |
| `home_node`, `home_port` | Required. The home port is sent together with its node. |
| `service_policy` | The service policy, for example `default-data-files` or `default-data-blocks`. |
| `protocols` | A convenience for `service_policy`, see below. |
| `auto_revert` | Whether the LIF returns to its home port by itself. |
| `absent` | `true` deletes the LIF. It may carry only `svm` and `name`. |

**Protocols are a service policy.** ONTAP REST has no protocol field on an IP interface; since ONTAP 9.18 a service policy decides what a LIF serves. `protocols: [nfs, cifs]` means `service_policy: default-data-files`, and `[iscsi]` or `[nvme_tcp]` means `default-data-blocks`. Giving both keys, an unknown protocol, or a mix of file and block protocols is a schema error: declare a second LIF.

Only the fields you declare are compared. A field you leave out keeps whatever the cluster has.

A management LIF:

```yaml
resources:
  - name: cluster_mgmt
    type: network.ip.management_interface
    provider: ontap
    config:
      role: cluster                # cluster or node; ONTAP REST has no field for it
      address: 192.0.2.1
      netmask: 24

  - name: cluster1-01_mgmt1
    type: network.ip.management_interface
    provider: ontap
    config:
      role: node
      address: 192.0.2.11
      netmask: 24
```

`name` (default: the resource name) must match the LIF on the cluster. `role`, `address` and `netmask` are required, and at most one LIF has `role: cluster`.

A route:

```yaml
resources:
  - name: cluster-default
    type: network.ip.route
    provider: ontap
    config:                        # no svm: a cluster-scope route
      destination: 0.0.0.0/0
      gateway: 192.0.2.254

  - name: svm1-default
    type: network.ip.route
    provider: ontap
    config:
      svm: svm1
      destination: 0.0.0.0/0
      gateway: 198.51.100.254

  - name: old-default
    type: network.ip.route
    provider: ontap
    config:
      destination: 0.0.0.0/0
      gateway: 192.0.2.253
      absent: true                 # delete it
```

| Field | Meaning |
| :-- | :-- |
| `svm` | Optional. Omitted means a cluster-scope route. Part of the identity. |
| `destination` | Required. A network in CIDR form with no host bits set, such as `0.0.0.0/0`. Part of the identity. |
| `gateway` | Required. An address of the same family as `destination`. Part of the identity. |
| `absent` | `true` deletes the route. It carries only `svm`, `destination` and `gateway`. |

An NTP server:

```yaml
resources:
  - name: ntp-primary
    type: cluster.ntp.server
    provider: ontap
    config:
      server: 198.51.100.123

  - name: ntp-secondary
    type: cluster.ntp.server
    provider: ontap
    config:
      server: ntp.example.com

  - name: ntp-retired
    type: cluster.ntp.server
    provider: ontap
    config:
      server: 192.0.2.123
      absent: true                 # delete it
```

| Field | Meaning |
| :-- | :-- |
| `server` | Required. An IP address or a host name. An IP address is made canonical, a host name is lowercased and loses a trailing dot. This is the identity. |
| `absent` | `true` deletes the server. It carries only `server`. |

An NFS export-policy rule (the export policy must already exist):

```yaml
resources:
  - name: nfs-clients
    type: protocols.nfs.export_policy.rule
    provider: ontap
    config:
      svm: svm1
      policy: policy1
      clients: 198.51.100.0/24
      ro_rule: [sys]
      rw_rule: [sys]
      superuser: [sys]
      protocols: [nfs3]

  - name: nfs-clients-old
    type: protocols.nfs.export_policy.rule
    provider: ontap
    config:
      svm: svm1
      policy: policy1
      clients: 192.0.2.0/24
      absent: true                 # delete it
```

| Field | Meaning |
| :-- | :-- |
| `svm`, `policy` | Required. The export policy, by SVM and name. Part of the identity. |
| `clients` | Required. One client match or a list: an IP address, a CIDR, a host name, a `.domain` match or an `@netgroup`. Normalized, deduplicated and sorted. Part of the identity. |
| `ro_rule`, `rw_rule` | Required. Access-rule lists such as `sys`, `krb5` or `none` (a single string is accepted). Compared case-insensitively, as sets. |
| `superuser`, `protocols` | Optional lists. Only declared fields are compared and updated. |
| `absent` | `true` deletes the rule. It carries only `svm`, `policy` and `clients`. |

## Identity and deletes

A LIF is matched by (`svm`, `name`). Only SVM-scoped LIFs are considered for data LIFs, and moving a LIF to another SVM is a delete plus a create.

A route is matched by (scope, `destination`, `gateway`), where the scope is the `svm` or the cluster. Routes are created and deleted, never updated, so changing the gateway of a route is a create of the new route plus a delete of the old one. The managed-set and `absent: true` rules below apply to routes too.

An NTP server is matched by its normalized `server`. NTP servers are created and deleted, never updated, so changing a server address is a create of the new server plus a delete of the old one. The managed-set and `absent: true` rules below apply to them too. Undeclared servers are listed as `unmanaged (kept)` only when the YAML declares at least one NTP server.

An export-policy rule is matched by (`svm`, `policy`, `clients`); the rule index is not part of the identity, because ONTAP renumbers the indexes when a rule is deleted. A live rule is updated in place (only the declared fields that differ). Changing `clients` is a create of the new rule plus a delete of the old one. Undeclared rules are listed as `unmanaged (kept)` only inside the (`svm`, `policy`) pairs the YAML mentions. The order of rules within a policy is not managed: new rules are appended. The managed-set and `absent: true` rules below apply to them too.

Undeclared LIFs are kept and listed in the plan as `unmanaged (kept)`, but only for SVMs your YAML mentions. InfraFoundry deletes a LIF it did not find in the YAML only when it applied that LIF before and the YAML no longer declares it (the managed set, [ADR-0018](../decisions/0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)), or when you set `absent: true`. A filtered run (`--resource`) and a drift run only add and update, never delete.

Create is read-first: a LIF is created only when the plan, built from a read of the same run, did not find it. Writes wait for the cluster's job to finish, and a run stops at the first error and lists the steps that had completed.

## Refusals and warnings

- **Management LIF.** Updating or deleting the LIF whose live address is the `host` setting is refused before any write, because the change could cut the connection InfraFoundry runs over. If `host` cannot be resolved, a plan with an update or delete is refused too.
- **Management LIF, no `--connect-address`.** Changing the management LIF whose live address is the `host` setting is refused, and the message names `--connect-address ontap=<old>`.
- **Management LIF cutover.** With `--connect-address ontap=<old>` the only change allowed on the connection LIF is moving the cluster management LIF (`role: cluster`) to the address `host` resolves to. A node LIF carrying the connection, a cluster LIF moving anywhere else, or an override that moves nothing is refused.
- **Missing management LIF.** A declared management LIF that is not on the cluster is refused: InfraFoundry never creates them. Undeclared ones are ignored.
- **New subnet.** A management LIF moving outside its current subnet gets a warning, unless a declared cluster-scope `network.ip.route` has a gateway in the new subnet.
- **Cluster route lock-out.** Deleting a cluster-scope route is refused when no other cluster-scope route to the same destination would remain, live or created by the same plan. Declare the replacement in the same run.
- **Missing export policy.** A declared export-policy rule whose policy is not on the cluster is refused before any write: InfraFoundry does not create export policies.
- **Off the home port.** A declared LIF that is not on its home port gets a warning. ONTAP keeps it where it is until it is reverted.

## What is not managed yet

Data LIFs, the address of the management LIFs, static routes and NTP server addresses. The NTP version and authentication keys are not managed. The export policy itself and the other rule fields (`anonymous_user`, `allow_suid` and so on) are not managed. Broadcast domains, SVMs, volumes and the other ONTAP objects are not managed by this provider yet. Creating the cluster from the console stays with Ansible.

## Changing the management address

Declare the management LIFs with their new addresses, set `provider_settings.ontap.host` to the new cluster management address, and run with the old address:

```bash
foundry infra plan -e <env> --connect-address ontap=192.0.2.1
foundry infra apply -e <env> --connect-address ontap=192.0.2.1
```

The run connects at the old address and applies the data LIF steps, then the node management LIFs, then the route creates, then the cluster management LIF, then the route deletes, then the NTP servers (creates, then deletes), and the export-policy rules last (updates, creates, then deletes from the highest index down). ONTAP may drop the connection while the cluster LIF moves; the run treats that as possibly applied. It then releases the override and waits (up to three minutes) until the cluster lists the LIF at the new address, reached through the configured `host`. If it does not appear, the error says how to rerun.

While connecting by IP, a certificate installed by InfraFoundry or a `tls_fingerprint` pin works as usual. With `verify_ssl: true` or `ca_bundle` and a DNS `host`, the certificate is checked against that host name instead of the IP.

When the cluster moves to another subnet, declare the new routes (for example the cluster-scope default route through the new gateway) and the old ones with `absent: true`, or change the gateway of a route InfraFoundry applied. The route creates run after the node LIFs and before the cluster LIF, so the new default route exists when the controller is reached at the new address. The old routes are deleted only after the run reaches the cluster at the new address. Move a node management LIF into the new subnet in the same run, so the gateway of the cluster-scope route is already reachable. Export-policy rules run after the NTP steps, so the new client subnet is allowed before the old one is removed. NTP servers (`cluster.ntp.server`) run after the route deletes, at the new address: the cluster checks that a new server is reachable when it creates it, so it must already sit on the new subnet with its new routes. See [Renumbering Deployed Devices](../guides/renumbering.md).

## Install target for certificates

A `certificate` resource of the [ACME provider](acme.md) can target the cluster or one of its SVMs. InfraFoundry installs the leaf, key and intermediate chain over REST (`POST /api/security/certificates`), binds the certificate to the web service, checks that it is served, and then deletes the certificates it installed before. Install and renewal need `infrafoundry[netapp]` and the OpenAPI spec, like the rest of this provider.

```yaml
# envs/lab/acme/cluster/certificate.yaml
certificate:
  - name: cluster-cert
    names: [cluster1.example.com]
    target:
      provider: ontap
      kind: cluster                  # no resource: the cluster is provider_settings.ontap.host
      verify: {server_name: cluster1.example.com}   # port defaults to 443
  - name: svm-cert
    names: [svm1.example.com]
    target:
      provider: ontap
      kind: svm
      svm: svm1
      address: svm1-mgmt.example.com   # optional; defaults to the server name
```

- `kind` is required: `cluster` or `svm`. `resource` is rejected, and so are SSH, path and reload keys.
- `verify.server_name` defaults to the first plain name and is required when every name is a wildcard (for `svm`, `address` can stand in). It is the name the served certificate is checked against.
- **Names.** The certificate is stored as `infrafoundry-cluster-<sha12>` or `infrafoundry-svm-<svm>-<sha12>`, where `<sha12>` is the first 12 hex digits of the leaf's SHA-256. ONTAP needs a common name; InfraFoundry sends the subject's, or else the first DNS name.

**The chain.** ONTAP verifies the chain only within the install request, so the intermediates alone are refused. Before installing, InfraFoundry looks at the top of the chain. When it is not self-signed, the installer appends the self-signed root from the cluster's `server_ca` store whose subject is the top certificate's issuer and whose key verifies its signature. The same cluster-scope store is used for SVM targets. When no such root exists the install fails before anything changes, and the error names the missing issuer.

**Order.** The order is chosen so a failure cannot lock InfraFoundry out: install the certificate, bind it (`PATCH /api/cluster/web` or `/api/svm/svms/{svm.uuid}/web`), wait until the cluster answers on the new leaf, check what the management address serves, and only then delete the superseded certificates. Binding the cluster web service restarts it and drops the pinned session, so everything after the bind runs through a client pinned to the new leaf's SHA-256. If the check fails, the previous certificate is bound again and the new one deleted; if even that fails, the error names both certificates and says to restore a working one on the cluster console. A bind the cluster rejects deletes the new certificate. A bind that never takes effect within two minutes deletes it too, when the previous certificate is still in use.

**What is never deleted.** Only `type: server` certificates of the same scope that follow the name scheme above and are not bound are removed. Trust anchors (`server_ca`), certificates you installed yourself, other SVMs' certificates and the certificate that is bound are never touched.

**The client switch.** Once an installed, unexpired Let's Encrypt production certificate is recorded for a `cluster` target, every ONTAP client (plan, apply, doctor and the installer) validates the CA chain and that host name instead of `tls_fingerprint`, `ca_bundle` or `verify_ssl`. An `svm` certificate never changes the cluster client. A failed validation says to restore a working certificate on the console. After the device is rebuilt, see [Rebuilt target](acme.md#rebuilt-target).

**Staging.** A Let's Encrypt staging certificate cannot be installed on ONTAP: its roots are not in the cluster's trust store, so the install fails before anything changes (see the chain note above). A custom directory whose chain ends at a root the cluster trusts installs, but cannot pass CA validation of the client, so the client does not switch and a configured `tls_fingerprint` goes stale. After such an install the installer logs a warning: re-pin `tls_fingerprint` to the new certificate's SHA-256 fingerprint before the next plan or apply.

**SVM targets.** The SVM binding does not touch the cluster management TLS, and the installer waits for the REST job. The SVM's own management LIF must carry the `management_https` service for the served-certificate check to reach it; a lab cluster with no such LIF can exercise this path in unit tests only.

## Checks

`infra doctor` checks the settings, the secrets, the spec file, that the cluster answers (it reports the ONTAP version) and that the SVMs, nodes and ports your YAML names exist.

## Verification status

The request paths and bodies are checked in unit tests against the real pynetappfoundry objects, with a small spec and no cluster.

**Live-verified** on an ONTAP 9.18.1 two-node simulator (#1373):

- `infra doctor` connected through a pinned certificate.
- A plan over the existing data LIFs, declared as they were, was clean, and warned about a LIF off its home port.
- An `auto_revert` change planned as one update, and `infra apply` set it on the cluster.
- A second apply was a no-op, and `infra drift detect` reported no drift.

**Live-verified** certificate install on a `cluster` target, same simulator (#1684, #1720):

- A Let's Encrypt staging certificate was refused before anything was installed: its roots are not in the cluster's store.
- A production certificate was installed with the chain completed by the cluster's own ISRG Root X1, bound to the cluster web service, and served with a chain that validates against a public CA bundle.
- `infra doctor` then validated the CA chain and the certificate's name, with `tls_fingerprint` still pinned to the old certificate.

Not yet run live: the home port and node PATCH bodies, `absent` deletes, the pin-mismatch message, an `svm` certificate target and a renewal that replaces an installed certificate.
