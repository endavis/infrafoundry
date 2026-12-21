---
title: "Infrastructure Packages"
description: "Bundle resource templates, variables and event handlers into one deployable package"
audience:
  - users
tags:
  - configuration
---

# Infrastructure Packages

## Overview

Infrastructure packages are self-contained directories that bundle resource templates,
variables, and event handlers into a single deployable unit. Instead of scattering
configuration across `settings.yaml`, provider resource files, and scripts directories,
a package keeps everything together.

Packages can be placed in two locations:

- **Provider-scoped:** Under a provider directory (`envs/{env}/{provider}/{package}/`)
- **Env-root:** Directly under the environment directory (`envs/{env}/{package}/`)

## Directory Structure

### Provider-scoped packages

A provider-scoped package is a subdirectory of a provider directory containing an
`infrafoundry.yml` manifest file. The provider is inferred from the parent directory:

```
envs/dev/
  settings.yaml
  proxmox/
    vm.yaml                    # Regular provider resources (deprecated)
    ontap-cluster/             # Infrastructure package
      infrafoundry.yml         # Package manifest
      secrets.yaml             # Per-package secrets (SOPS-encrypted)
      vm.yaml                  # Resource template (Jinja2)
      network.yaml             # Resource template (Jinja2)
      scripts/
        cluster-setup.sh       # Event handler script
      roles/
        ontap-config/          # Ansible role (excluded from scanning)
```

### Env-root packages

An env-root package sits directly under the environment directory rather than under
a provider. Because there is no parent provider directory to infer from, env-root
packages **must** declare a `provider` field in their manifest:

```
envs/dev/
  settings.yaml
  ontap-cluster/               # Env-root package
    infrafoundry.yml           # Must include provider field
    vm.yaml
    network.yaml
  proxmox/                     # Provider directory (no infrafoundry.yml)
    vm.yaml
```

Env-root packages are discovered during resource loading and are skipped by provider
discovery so they are not mistaken for provider directories.

## Package Manifest (`infrafoundry.yml`)

The manifest declares the package name, variables, resource templates, and event handlers.

```yaml
name: ontap-cluster
description: NetApp ONTAP cluster lab deployment

variables:
  cluster_name: lab-ontap
  node_count: 2
  mgmt_network: VLAN100
  data_network: VLAN200

resources:
  - vm.yaml
  - network.yaml

events:
  AFTER_APPLY:
    - type: script
      script: scripts/cluster-setup.sh
      timeout: 300
      resources:
        - lab-ontap-node1
        - lab-ontap-node2
```

Handlers with a `resources` list only fire when those resources are targeted by
the `-r` CLI filter. Omit `resources` to fire on every invocation. See the
[Resource-Scoped Event Handlers](../development/event-system.md#resource-scoped-event-handlers)
section for details.

### Fields

| Field | Type | Required | Description |
|:------|:-----|:---------|:------------|
| `name` | string | Yes | Package identifier |
| `description` | string | No | Human-readable description |
| `provider` | string | Env-root: Yes, Provider-scoped: No | Target provider name. Required for env-root packages; optional override for provider-scoped packages. |
| `firewall` | string | No | Default OPNsense firewall (provider instance) for the package's `opnsense` resources. See [Several firewalls per environment](../providers/opnsense.md#several-firewalls-per-environment). |
| `cluster` | string | No | Default Kubernetes cluster (provider instance) for the package's `kubernetes` resources, blueprint resources included. See [Several clusters per environment](../providers/kubernetes.md#several-clusters-per-environment). |
| `variables` | dict | No | Key-value pairs for template rendering |
| `resources` | list[string] | No | Resource template files to render and load |
| `events` | dict | No | Event handlers (same format as `settings.yaml` events) |

## Resource Templates

Resource files listed in `resources` are Jinja2 templates rendered with the manifest's
`variables` before being parsed as YAML. This means users only edit `infrafoundry.yml`
to configure the package.

### Example Template (`vm.yaml`)

```yaml
vm:
  - name: {{ cluster_name }}-node1
    cores: 4
    memory: 16384
    network:
      - bridge: {{ mgmt_network }}
      - bridge: {{ data_network }}

  - name: {{ cluster_name }}-node2
    cores: 4
    memory: 16384
    network:
      - bridge: {{ mgmt_network }}
      - bridge: {{ data_network }}
```

With the manifest variables above, this renders to:

```yaml
vm:
  - name: lab-ontap-node1
    cores: 4
    memory: 16384
    network:
      - bridge: VLAN100
      - bridge: VLAN200
  - name: lab-ontap-node2
    # ...
```

### Template Rules

- Templates use [Jinja2](https://jinja.palletsprojects.com/) syntax
- **StrictUndefined** is enforced: referencing an undefined variable raises an error
- After rendering, the result must be valid YAML
- Resource type is derived from the filename (same as regular provider resources)
- Both singular (`vm`) and plural (`vms`) keys are supported

### Built-in Template Variables

In addition to user-defined variables from `infrafoundry.yml`, the following
variables are automatically injected into the Jinja2 rendering context:

| Variable   | Type   | Description |
|:-----------|:-------|:------------|
| `provider` | string | The effective provider name for the package (e.g., `proxmox`, `oci`). Determined from the manifest's `provider` field or the parent directory name. |

The `provider` variable is available in both resource templates and event
handler configurations. If a user-defined variable named `provider` already
exists in the manifest's `variables`, the user value takes precedence.

**Usage in templates:**

```yaml
vm:
  - name: {{ cluster_name }}-node1
    description: "Deployed on {{ provider }}"
```

Or with conditionals for multi-provider blueprints (using the resource-centric
format so each branch can declare its own resource type):

```yaml
resources:
{% if provider == "proxmox" %}
  - provider: proxmox
    type: vm
    name: {{ vm_name }}-node
{% elif provider == "oci" %}
  - provider: oci
    type: instance
    name: {{ vm_name }}-node
{% endif %}
```

### Custom Filters

InfraFoundry registers the following custom Jinja2 filters for use in resource
templates. All filters are available in both package resource templates and
blueprint validation.

| Filter | Input | Output | Description |
|:-------|:------|:-------|:------------|
| `generate_mac` | string | `02:xx:xx:xx:xx:xx` | Deterministic locally-administered MAC from a string (SHA-256 based). |
| `to_mib` | number (GB) | int (MiB) | Convert gigabytes to mebibytes (e.g., `8` -> `8192`). |
| `to_gib` | number (MiB) | float (GiB) | Convert mebibytes to gibibytes (e.g., `8192` -> `8.0`). |
| `to_gb` | number (MiB) | float (GiB) | Alias for `to_gib`. |
| `bool_to_tf` | any | `"true"` / `"false"` | Convert a value to a Terraform boolean string. |
| `cidr_ip` | CIDR string | string | Extract IP from CIDR notation (e.g., `"192.0.2.1/24"` -> `"192.0.2.1"`). |
| `cidr_prefix` | CIDR string | string | Extract prefix length from CIDR notation (e.g., `"192.0.2.1/24"` -> `"24"`). |
| `required` | any, message | the input value | Return the value if truthy, otherwise fail the render with `message` (an `InvalidConfigurationError`). Use it inside a gated resource file so an input is demanded only where it is used, e.g. `{{ dns_domain \| required('dns_domain must be set') }}`. |

**Usage in templates:**

```yaml
vm:
  - name: {{ cluster_name }}-node1
    cores: {{ server_cores }}
    memory: {{ server_memory_gb | to_mib }}
    network:
      - bridge: {{ mgmt_network }}
        macaddr: {{ cluster_name ~ "-node1" | generate_mac }}
        ip: {{ mgmt_cidr | cidr_ip }}
    start_on_create: {{ auto_start | bool_to_tf }}
```

## Per-Package Secrets

Packages can include a `secrets.yaml` file alongside the manifest. This file holds
sensitive variables (passwords, API tokens, etc.) that should not be stored in
plaintext in `infrafoundry.yml`.

### How It Works

1. Place a `secrets.yaml` file in the package directory next to `infrafoundry.yml`
2. Encrypt it with SOPS: `sops --encrypt --in-place secrets.yaml`
3. During loading, InfraFoundry automatically detects SOPS encryption and decrypts
4. Variables under the `variables` key are merged into the manifest variables
5. Secret variables **override** same-named variables from `infrafoundry.yml`

### Format

```yaml
# secrets.yaml (encrypt with SOPS before committing)
variables:
  ontap_password: "my-secret-password"
  api_token: "tok-abc123"
```

### Merge Behavior

- Variables from `secrets.yaml` are merged into the manifest's `variables` dict
- If a key exists in both `infrafoundry.yml` and `secrets.yaml`, the secret value wins
- Templates can reference secret variables the same way as regular variables
- If `secrets.yaml` is absent, the package loads normally with no changes
- A variable may be a whole `secret://<backend>/<key>` URI; script handlers receive it resolved. See [Package variables](secrets-vaultwarden.md#package-variables)

### Example

**`infrafoundry.yml`:**
```yaml
name: ontap-cluster
variables:
  cluster_name: lab-ontap
  ontap_password: "changeme"    # safe default, overridden by secrets

resources:
  - vm.yaml
```

**`secrets.yaml`** (SOPS-encrypted at rest):
```yaml
variables:
  ontap_password: "real-secret-from-vault"
```

After merging, templates see `ontap_password` as `"real-secret-from-vault"`.

### Package Secret References

Package secret variables are Jinja variables, so rendering one into a plain field writes
it in clear text into the generated `.tf` files. To keep a secret out of those files,
point a secret-backed field at the package's `secrets.yaml` with the reserved `package.`
prefix:

```yaml
# <pkg>/infrafoundry.yml resources
- provider: kubernetes
  type: secrets
  name: app-admin
  config:
    string_data_secrets:
      ADMIN_TOKEN: package.admin_token   # from <pkg>/secrets.yaml `variables:`
      OTHER: shared.some_key             # unprefixed: env secrets.yaml, unchanged
```

- **Fields:** `terraform_secrets` (any provider), and for Kubernetes `string_data_secrets`,
  `data_secrets` and Helm `set_sensitive[*].value_secret`.
- **Scope:** a `package.<key>` reference resolves against the `variables:` of the
  `secrets.yaml` in the package that defines the resource, and nothing else. It never
  falls back to the env secrets file and never reaches another package. Only the raw
  `secrets.yaml` values count, not manifest variables or defaults. `package` is a reserved
  prefix, so a top-level env secrets key named `package` cannot be referenced.
  Unprefixed and `outputs.` references behave as before.
- **`secret://` values:** a value in the package's `secrets.yaml` may itself be a
  `secret://<backend>/<key>` URI. The reference resolves to the secret behind it, through
  the environment's configured backends. The offline validation
  reports a URI whose backend is not configured. The value is read when Terraform runs, in
  a plan or an apply; a URI that cannot be resolved then fails naming the reference and
  URI, never a value.
- **Checking:** `foundry infra doctor --env <env> -p <package>` lists where each reference
  resolves from and fails on one that does not. See
  [Secret Sources](../usage/validation.md#secret-sources).
- **Transport:** the value reaches Terraform as a sensitive variable set through
  `TF_VAR_*` at apply. It is never written to a generated file or logged.
- **Variable name:** `package_<slug>_<key>`, where the slug is the package directory
  relative to `envs/<env>`, lowercased with non-alphanumerics replaced by `_`. For example
  `package.admin_token` in `kubernetes/example-app` becomes
  `package_kubernetes_example_app_admin_token`, so two packages using the same key get
  distinct variables. If two different sources produce the same name, generation fails.
- **Errors:** `infra plan` reports an error naming the resource, the reference and the
  package (never a value) when the key is missing, the package has no `secrets.yaml`, the
  key is empty, or the resource does not come from a package.

See [ADR-0031](../decisions/0031-secret-references-resolve-from-the-owning-packages-secretsyaml-through-a-package-prefix.md).

### SSH Host Keys

A VM built by a blueprint generates its SSH host key on first boot, so a script that connects
to it has nothing to check the VM against. InfraFoundry instead generates an ed25519 host key
pair per VM ahead of time, installs it through cloud-init, and the blueprint scripts verify the
VM against the pinned public key (`StrictHostKeyChecking=yes`).

- **Opt-in:** a Proxmox `vm` resource or an OCI `instance` resource with a `tailscale:` block
  sets `ssh_host_key: {address: "<address the scripts use>"}`. The `aiqum`,
  `console-connector`, `openwrt-vm` and `k3s-cluster` (Proxmox and OCI) blueprints do. A Proxmox VM with a
  `tailscale:` block, an OCI instance without one, or cloud-init snippets or parts that
  already set `ssh_keys`, cannot use it. On OCI the address is `<node>.<tailnet>` and the key
  travels in an extra `text/cloud-config` part of the Tailscale module.
- **Format:** `ssh_host_key.format` is `openssh` (default, installed by cloud-init) or `dropbear`
  (#1650, for a guest without cloud-init such as `openwrt-vm`). A `dropbear` key is installed
  by the blueprint's serial-console bootstrap and never reaches Terraform; the package gets the
  derived variable `ssh_host_keys_dropbear`, a scalar of `;`-separated `<name>=<hex>` entries.
- **Reserved secret:** `variables.ssh_host_keys.<resource-name>.{ed25519_private, ed25519_public}`
  in the package's `secrets.yaml`. The loader keeps `ssh_host_keys` out of the merged
  variables, so the private key never reaches script env, `INFRAFOUNDRY_PACKAGE_VARS` or
  templates.
- **Derived variable:** `ssh_known_hosts`, a string of `;`-separated lines
  `<name>,<address> ssh-ed25519 <key>`, built from the public keys. It is empty until the keys
  are recorded. Scripts split it on `;` into a private `known_hosts` file.
- **Recording the keys:** run `foundry secrets host-keys --env <env>` before the first apply,
  and once after upgrading a package that now sets `ssh_host_key`. It generates a pair for a VM
  that does not exist yet, and pins a deployed VM by recording the key it presents now (no VM
  change). See [`secrets host-keys`](../usage/cli-reference.md#secrets-host-keys). Until it has
  run, `infra plan` fails with an error that names the command. A VM pinned while deployed has
  only its public key, so to rebuild it, destroy it, run `--regenerate <vm>`, then apply;
  `infra plan` and `infra apply` stop with an error naming that command if it was skipped. A VM
  with a generated pair is expected to keep its key across rebuilds.
- **Delivery:** the private key reaches the VM through a sensitive Terraform variable
  (`TF_VAR_*`) in the cloud-init user data. See
  [Secrets Architecture: SSH host keys](../architecture/secrets-architecture.md#ssh-host-keys)
  for where it travels and how each place is protected, including the Terraform state.

See [ADR-0032](../decisions/0032-blueprint-vms-get-pre-generated-ssh-host-keys-that-scripts-pin.md).

### Best Practices

- Keep only sensitive values in `secrets.yaml`; put everything else in `infrafoundry.yml`
- Always encrypt `secrets.yaml` with SOPS before committing
- Add a `secrets.yaml.example` file with placeholder values for documentation
- Use `.gitignore` or `.sops.yaml` rules to prevent accidental plaintext commits

### What the State Database Stores

Each apply, plan and destroy records the resource's configuration in a state database row, and
`infra deployed` and the managed set read it back. A leaf of that configuration that holds a
value from the package's `secrets.yaml` is stored as the marker `<package-secret>` instead.
Generation and the runners still get the real values.

- A leaf that equals a secret value or contains one (also JSON-escaped, URL-encoded, spread over
  indented lines or inside base64 text) is replaced as a whole.
- A secret that references another variable (`{{ other }}`) is matched in its resolved form.
- Fields that later runs read or parse strictly stay as they are, for example `name`,
  `description`, `subnet`, `hw_address`, `address`, `role` and `protocol`. The full list is
  `KEPT_FIELDS` in `core/stored_config.py`. Only a secret-named field nested in one is replaced.
- In a secret-named field (`password`, `token`, `key`, `username`, `stringData`, and so on) every
  value counts. Elsewhere only values of 8 or more characters count, and addresses, networks,
  MAC addresses, bare URLs without credentials, `secret://` references and numbers stay.

Limits: a hash or another one-way transform of a value is not recognized. A value placed in a
kept field stays there. A short value outside a secret-named field stays. Blueprint inputs marked
`recorded: true` are stored as entered, because later runs need the exact value. Keep only
sensitive values in `secrets.yaml`, and prefer `package.<key>` references where a field supports
them. See [What Is Stored](../architecture/state-management.md#what-is-stored) for the rows
written before this change.

#### Warning for a short secret value

`infra plan` and `infra doctor` warn when a short value from `secrets.yaml` (fewer than 8
characters) sits in a field that is stored as it is. The warning names the package, the variable,
the resource and the field path, once for each such field. It never shows the value or its length,
and it is a warning only: it does not block a plan or an apply. To clear it, use a longer value, or
a `package.<key>` reference where the field supports one.

What is reported, and what is not:

- Only a string field whose whole content equals the value (whitespace stripped). A short value
  inside a longer string is not reported, because ordinary text contains short values by chance.
- Values of 8 or more characters never warn: they are replaced wherever they appear.
- Secret-named fields never warn: they are replaced whatever the length.
- Fields in `KEPT_FIELDS` (identity fields such as `name` or `address`) never warn, because short
  values there are normal.
- Values under 4 characters (`MIN_WARN_LENGTH` in `core/stored_config.py`) and numbers, in the
  secret or in the field, are not reported. Empty values, booleans, `secret://` references,
  addresses, networks, MAC addresses and bare URLs are not reported either.

The check walks the configuration with the same code as the stored row
(`short_value_uses` in `core/stored_config.py`), so the two cannot disagree. `infra doctor` lists
it under `packages`, and it counts as a warning there, not as a failure.

## Script Environment Variables

When package event handlers run scripts, the `ScriptHandler` sets the following
environment variables for the script to consume:

| Variable | Description |
|:---------|:-----------|
| `INFRAFOUNDRY_VAR_<KEY>` | Individual package variable (key uppercased, e.g., `INFRAFOUNDRY_VAR_CLUSTER_NAME`) |
| `INFRAFOUNDRY_PACKAGE_VARS` | JSON dict of all merged package variables (manifest + secrets.yaml) |
| `INFRAFOUNDRY_VAR_ssh_host_keys_dropbear` | The pinned host key of each `format: dropbear` VM as `<name>=<hex>`, `;`-separated. A private key: set only for a package that opts in, never log it (see [Secrets Architecture: SSH host keys](../architecture/secrets-architecture.md#ssh-host-keys)) |
| `INFRAFOUNDRY_VAR_ssh_known_hosts` | Pinned VM host keys, `;`-separated known_hosts lines, when a resource sets `ssh_host_key` (see [SSH Host Keys](#ssh-host-keys)) |
| `INFRAFOUNDRY_ENV` | Environment name |
| `INFRAFOUNDRY_PROVIDER` | Provider name |
| `INFRAFOUNDRY_PACKAGE` | Package name |
| `INFRAFOUNDRY_CONFIG_DIR` | Path to the environment directory (`<config>/envs/<env>`), not the repo root |

Scripts should read configuration from these environment variables rather than
re-parsing `infrafoundry.yml` or `secrets.yaml` directly:

```bash
#!/bin/bash
# Read individual variables
echo "Cluster: $INFRAFOUNDRY_VAR_CLUSTER_NAME"
echo "Password available: ${INFRAFOUNDRY_VAR_ONTAP_PASSWORD:+yes}"

# Or parse the full JSON
echo "$INFRAFOUNDRY_PACKAGE_VARS" | jq '.cluster_name'
```

!!! note "Jumphost reexec"
    When a package's merged variables include a non-empty `jumphost` key,
    `ScriptHandler` transparently rsyncs the script (and, for blueprint scripts, the whole blueprint directory) to the
    jumphost and runs the script there over SSH. See
    [Event System: Jumphost Reexec](../development/event-system.md#jumphost-reexec)
    for the full mechanics, prerequisites, and environment variables.

## Package Events

Events declared in the manifest follow the same format as
[environment events](../development/event-system.md) in `settings.yaml`.
The key difference is that **script paths are automatically rewritten**
to be relative to the environment directory.

For example, if a package at `envs/dev/proxmox/ontap-cluster/` declares:

```yaml
events:
  AFTER_APPLY:
    - type: script
      script: scripts/cluster-setup.sh
```

The script path is rewritten to `proxmox/ontap-cluster/scripts/cluster-setup.sh`,
which ScriptHandler resolves as `envs/dev/proxmox/ontap-cluster/scripts/cluster-setup.sh`.

Non-script handlers (webhook, python) are passed through unchanged.

To run one of a package's `on_create` or `on_update` handlers again without recreating
anything, use `foundry infra apply -p <package> --run-handler <name>`; see
[Running a package handler on demand](../development/event-system.md#running-a-package-handler-on-demand).

### Scope

A package's handlers run only when the operation's scope includes the package.
With `-r node-a`, the handlers of `pkg-a` run only if `node-a` is one of `pkg-a`'s
resources. With `-P aws`, they run only if `pkg-a` uses the `aws` provider. With
`-p pkg-a`, only `pkg-a`'s handlers run. Whole-environment operations run every
package's handlers, and environment-level events from `settings.yaml` are never
scoped this way. A handler's own `resources` or `requires` filter keeps its meaning.

Package `before_plan`, `before_apply` and `before_destroy` handlers are registered before the
event fires, so they run for whole-environment operations too. If resource loading fails, the
operation emits its `*_failed` event without the `before_*` event.

For cleanup that needs the package's resources still running and its variables, use a
package `on_destroying` handler instead: it fires once per package group, after the
destroy is confirmed and before any Terraform destroy (see
[Event System](../development/event-system.md#event-keys)).

## Package Discovery

Packages are discovered automatically during resource loading from two locations:

### Provider-scoped discovery

1. Only **direct subdirectories** of provider directories are scanned (no recursion)
2. A subdirectory is a package if it contains `infrafoundry.yml`
3. The following directory names are **excluded** from scanning:
   `roles`, `tasks`, `handlers`, `defaults`, `vars`, `meta`, `files`, `templates`, `scripts`
4. Packages are loaded in alphabetical order by directory name

### Env-root discovery

1. Direct subdirectories of `envs/{env}/` are scanned for `infrafoundry.yml`
2. Directories named `resources` or `secrets` are excluded, along with the standard
   exclusion list above
3. Directories containing `infrafoundry.yml` are **skipped** during provider discovery
   so they are not mistaken for provider directories
4. Env-root packages must declare a `provider` field in the manifest

## Loose Resource Deprecation

!!! warning "Deprecated"
    Loose resource files (YAML files not inside a package directory) are deprecated.
    They will continue to work but emit `DeprecationWarning` messages. Migrate them
    to packages with an `infrafoundry.yml` manifest.

## Loading Order

Package resources are loaded after regular provider resources. Package events
are registered with the event bus after all resources (from all providers) have
been loaded. This means:

1. Regular resources from `*.yaml` files in provider directories
2. Provider-scoped package resources from subdirectories with `infrafoundry.yml`
3. Env-root package resources from `envs/{env}/{package}/infrafoundry.yml`
4. Resource-centric resources from `resources/*.yaml`
5. Package events registered with the event bus

## Resource-Level Events

Resources can declare lifecycle event handlers directly in their definition.
Unlike package-level events (which fire on runner lifecycle), resource-level
events fire based on **what actually happened** to the resource during apply:

| Event Key | Fires When |
|:----------|:-----------|
| `on_create` | Resource was newly created (terraform `+ create`) |
| `on_update` | Resource was modified in place (terraform `~ update`) |
| `on_destroy` | Resource is being destroyed (terraform `- destroy`) |

A package-level `on_destroy` handler with `requires` runs once, after every
required resource has been destroyed (after terraform destroy, so the resources
are already gone), with its package's variables in `INFRAFOUNDRY_PACKAGE_VARS`.

On apply, a package-level `on_create` handler with `requires` likewise gets only
its own package's variables: created resources are grouped by package variables
and one event is emitted per group. An env-level handler without `requires`
fires once per group rather than once per apply.

### Declaring events on a resource

Add an `events` key to a resource definition inside a package resource template:

```yaml
vm:
  - name: {{ cluster_name }}-node1
    cores: 4
    memory: 16384
    events:
      on_create:
        - type: script
          name: serial-setup
          script: scripts/ontap-serial-setup.sh
          timeout: 600
      on_destroy:
        - type: script
          name: cleanup
          script: scripts/ontap-cleanup.sh
```

Or in a resource-centric YAML file:

```yaml
resources:
  - provider: proxmox
    type: vm
    name: ontapcl-01
    config:
      vmid: 220
      target_node: node1
    events:
      on_create:
        - type: script
          name: configure-node
          script: scripts/configure.sh
          timeout: 300
```

### Handler types

Resource-level events support the same handler types as package-level events:

| Type | Description |
|:-----|:-----------|
| `script` | Run a shell script |
| `webhook` | Send an HTTP webhook |
| `python` | Call a Python callable |

### Script path rewriting

Script and playbook paths in resource-level events are rewritten the same way
as package-level event paths. A path like `scripts/setup.sh` in a package at
`envs/dev/proxmox/ontap-cluster/` becomes
`proxmox/ontap-cluster/scripts/setup.sh`.

### Why resource-level events?

- **Idempotent:** Handlers only fire when the resource outcome matches (e.g.,
  `on_create` fires after the resource is created, not on every apply; if the
  apply fails first, the next apply fires it, see
  [When an apply fails](#when-an-apply-fails))
- **No blocking:** Eliminates the problem where `RUNNER_COMPLETED` handlers
  block subsequent providers
- **Self-contained:** The resource carries its config, provider, and lifecycle
  events -- no cross-referencing by name
- **Portable:** Move or rename a resource and its events move with it

### When an apply fails

Terraform can create a resource and then fail the apply, for example on a later
resource. The next apply then sees no `create` outcome for it. To keep
`on_create` handlers from being lost, InfraFoundry records an `on_create`
obligation in the state database as soon as terraform reports the create, before
it checks the apply result, and marks it done once the handlers ran.

- On the next apply, a resource whose `on_create` handlers did not finish fires
  them before its `on_update` handlers, as long as it is still in scope
  (not removed from the config and not excluded by a resource filter).
- Any handler failure (script missing or failing, Python import or exception,
  webhook error) leaves the obligation pending, unless the handler sets
  `continue_on_error: true`; then the failure counts as done.
- Package-level handlers (those with `requires`) fire on the aggregate event,
  which now includes resources still pending from a failed apply. `apply_serial`
  and `apply_parallel` both record and retry these.
- All handlers of the event run again together, so write `on_create` handlers to
  be idempotent.

The obligations are `deployment_events` rows (`on_create_pending`,
`on_create_done`); there is no schema change and no CLI output for them.

### Deprecation of runner lifecycle events

The `RUNNER_STARTING` and `RUNNER_COMPLETED` events are deprecated in favor of
resource-level events. They continue to work but emit `DeprecationWarning`
messages. Migrate to resource-level `on_create`, `on_update`, and `on_destroy`
events for new configurations.

## Renaming a Package

Resource names and VM ids that derive from package variables change when a package is renamed, so terraform sees new resources and keeps the old ones in state. Run `foundry infra destroy --env <env> -p <old>` before renaming. Otherwise `infra plan` warns about the leftover resources, and refuses with [IF-VALIDATION-008](../reference/errors.md#if-validation-008-orphaned-resource-conflict) when a new resource reuses a VM id they still hold.

## Duplicate Detection

Resource names must be unique within a provider. If a package resource has the
same name as a regular resource or another package's resource, a `ValueError`
is raised during `get_all_resources_all_providers()`.

## Full Example

```
envs/dev/
  settings.yaml
  proxmox/
    ontap-cluster/
      infrafoundry.yml
      secrets.yaml               # SOPS-encrypted secrets (optional)
      secrets.yaml.example       # Placeholder for documentation
      vm.yaml
      scripts/
        cluster-setup.sh
        cluster-teardown.sh
      roles/
        ontap-config/
          tasks/
            main.yml
```

**`infrafoundry.yml`:**
```yaml
name: ontap-cluster
description: NetApp ONTAP cluster for lab environment

variables:
  cluster_name: lab-ontap
  node_count: 2
  mgmt_network: VLAN100

resources:
  - vm.yaml
```

**`vm.yaml`** (using resource lifecycle events — the recommended pattern):
```yaml
vm:
  - name: {{ cluster_name }}-node1
    cores: 4
    memory: 16384
    network:
      - bridge: {{ mgmt_network }}
    events:
      on_create:
        - type: script
          name: cluster-setup
          script: scripts/cluster-setup.sh
          timeout: 300
          requires:
            - {{ cluster_name }}-node1
            - {{ cluster_name }}-node2
      on_destroy:
        - type: script
          name: cluster-teardown
          script: scripts/cluster-teardown.sh
          # Runs after terraform destroy; the resource is already gone.
  - name: {{ cluster_name }}-node2
    cores: 4
    memory: 16384
    network:
      - bridge: {{ mgmt_network }}
```
