---
title: "CLI Reference"
description: "The foundry command groups and their commands"
audience:
  - users
tags:
  - usage
---

# InfraFoundry CLI Reference

## Overview

The InfraFoundry CLI (`foundry`) organizes infrastructure management into a three-tier command hierarchy. Each command group owns a distinct domain, keeping concerns separated and making it clear where to look for a given operation.

## Command Domain Model

InfraFoundry commands are organized into six domain groups plus two top-level utilities:

| Domain | Command Group | Responsibility |
|--------|--------------|----------------|
| **System** | `foundry doctor` | Binary dependency checks (Terraform, Ansible, SOPS, Age) |
| **Shell** | `foundry completion` | Shell autocompletion setup |
| **Configuration** | `foundry config` | Config repo management: environments, schemas, diffs, health checks, blueprints, exports, migrations |
| **Infrastructure** | `foundry infra` | Day-2 operations: plan, apply, destroy, drift, rollback, security, testing, analysis |
| **State** | `foundry state` | State database management: init, backup, resources, backend migration, audit trail |
| **Secrets** | `foundry secrets` | SOPS/age secret lifecycle: init, encrypt, decrypt, rotate |
| **Policy** | `foundry policy` | Policy listing and enforcement |
| **Health** | `foundry health` | Read-only health checks: run them and show the recorded results |
| **Dependencies** | `foundry deps` | Blueprint requirements: check and install the Python packages and Ansible collections blueprints (and providers, for collections) declare |

**The three-tier doctor pattern** illustrates the hierarchy:

- `foundry doctor` -- checks system-level binary dependencies
- `foundry config doctor` -- checks config repo structure and health
- `foundry infra doctor --env <env>` -- validates against live provider APIs. Options: `-r/--resource`, `-p/--package`, `-P/--provider` (repeatable; limits validation, connectivity checks and the jumphost preflight to the named providers), `-v/--verbose`, `--format text|json`. `--package`, `--resource` and `--provider` are mutually exclusive; an unknown provider name fails with the list of available providers. Example: `foundry infra doctor --env <env> -P opnsense`

## Audience and Prerequisites

- **Audience:** Operators and CI systems running InfraFoundry workflows.
- **Prerequisites:** Config repo available (`--config-dir` or `INFRAFOUNDRY_CONFIG_REPO`), `foundry` installed via `uv`, and provider credentials/secrets configured.

## Quick Reference

**"I want to..."**

| Goal | Command |
|------|---------|
| Check if tools are installed | `foundry doctor` |
| Check config repo health | `foundry config doctor [--deep]` |
| Validate against provider APIs | `foundry infra doctor --env <env>` |
| List environments | `foundry config envs` |
| Compare two environments | `foundry config diff --env-a dev --env-b prod` |
| Show resolved config | `foundry config show --env <env>` |
| Create a new environment | `foundry config create <name>` |
| Set one config value | `foundry config set --env <env> <file> <key.path> <value>` |
| Set one secret value | `foundry secrets set --env <env> <file> <key.path>` or `secret://<backend>/<key>` |
| Create from a blueprint | `foundry config new create <blueprint> <dir>` |
| Export Proxmox config to YAML | `foundry provider proxmox export --env <env> --output <dir>` |
| Dump raw Proxmox API state | `foundry provider proxmox dump --env <env> --output <file>.json` |
| Install the vendor's latest GL.iNet firmware | `foundry provider openwrt upgrade --env <env> [--device <name>] [--yes] [--strict]` |
| Install the latest MikroTik RouterOS of the declared channel | `foundry provider mikrotik upgrade --env <env> [--yes]` |
| Upgrade OPNsense firewalls to a new major release | `foundry provider opnsense upgrade --env <env> --series <X.Y> [--firewall <name>] [--dry-run] [--no-snapshot] [--yes]` |
| Install the vendor's latest QNAP switch firmware | `foundry provider qnap upgrade --env <env> [--yes]` |
| Restore a restic backup into a Kubernetes workload's volume | `foundry provider kubernetes restore --env <env> --backup <name> [--snapshot <id>] [--dry-run] [--yes]` |
| Run a Kubernetes workload's restic backup once | `foundry provider kubernetes backup --env <env> --backup <name> [--cluster <c>] [--dry-run] [--yes]` |
| Show the state of the declared Let's Encrypt certificates | `foundry certs status --env <env>` |
| Issue and install Let's Encrypt certificates | `foundry certs issue --env <env> [NAME...] [--force] [--target-rebuilt]` |
| Renew Let's Encrypt certificates unattended | `foundry certs renew --env <env> [NAME...] [--dry-run]` |
| Generate JSON schemas for IDE | `foundry config schema export` |
| Migrate existing infra to config | `foundry config migrate --env <env> --provider opnsense --component <comp>` |
| Plan changes | `foundry infra plan --env <env> [--strict]` |
| Apply changes | `foundry infra apply --env <env> [--strict]` |
| Destroy infrastructure | `foundry infra destroy --env <env>` |
| Detect drift | `foundry infra drift detect --env <env> [--strict]` |
| Auto-remediate drift | `foundry infra drift remediate --env <env> --auto-approve` |
| View drift history | `foundry infra drift history` |
| Show deployment status | `foundry infra deployed --env <env>` |
| View deployment history | `foundry infra history --env <env>` |
| List packages in an environment | `foundry infra list --env <env>` |
| Move a package between envs | `foundry infra move-package --env <src> --package <pkg> --to-env <dst>` |
| Analyze dependencies | `foundry infra analyze dependencies --env <env>` |
| Analyze change impact | `foundry infra analyze impact --env <env> --resource <name>` |
| Visualize dependency graph | `foundry infra analyze graph --env <env> --format mermaid` |
| Rollback to previous deployment | `foundry infra rollback to <deployment-id>` |
| List rollback points | `foundry infra rollback list --env <env>` |
| Run security scan | `foundry infra security --env <env>` |
| Run infrastructure tests | `foundry infra test --env <env>` |
| Show infrastructure status | `foundry infra status --env <env>` |
| Reset a provider component | `foundry infra reset --env <env> --provider opnsense --component <comp>` |
| Manage deployment locks | `foundry infra unlock --list` |
| Back up unmanaged device configs | `foundry infra collect --env prod` |
| Initialize state database | `foundry state init` |
| List resources in state | `foundry state list --env <env>` |
| List tracked resources | `foundry state resources` |
| Backup state database | `foundry state backup` |
| Remove a stale environment from state | `foundry state prune --env <env>` |
| Remove one provider's rows from state | `foundry state prune --env <env> --provider <provider>` |
| Rename an environment in state | `foundry state rename-env --env <old> --to-env <new>` |
| Copy the state database to another backend | `foundry state copy-db --to <url>` |
| Restore deployed resources hidden by stale planned rows | `foundry state reconcile --env <env>` |
| Validate backend config | `foundry state backend validate --env <env>` |
| Migrate backend | `foundry state backend migrate --env <env>` |
| View audit trail | `foundry state audit list` |
| Export audit entries | `foundry state audit export --output <file>` |
| Verify audit integrity | `foundry state audit verify <entry-id>` |
| Initialize secrets | `foundry secrets init` |
| Encrypt a file | `foundry secrets encrypt <file>` |
| Decrypt a file | `foundry secrets decrypt <file>` |
| Rotate encryption keys | `foundry secrets rotate --env <env> --generate-new-key` |
| Record pinned VM SSH host keys | `foundry secrets host-keys --env <env>` |
| Move generated secrets from SOPS to the secret backend | `foundry secrets migrate --env <env>` |
| List policies | `foundry policy list` |
| Check blueprint requirements | `foundry deps check --env <env>` |
| Install blueprint requirements | `foundry deps sync --env <env>` |
| Run read-only health checks | `foundry health check --env <env>` |
| Show the recorded health results | `foundry health status --env <env>` |
| Install shell completion | `foundry completion bash` |

## Common Workflows

Each sequence below uses only flags that the command's `--help` lists. Replace `<env>` with your environment name.

### First deploy

```bash
foundry doctor                      # required tools are installed
foundry state init                  # create the state database
foundry secrets init                # create the age key
foundry config create <env>         # scaffold the environment
foundry infra doctor -e <env>       # validate against the provider APIs
foundry infra plan -e <env>         # generate and review
foundry infra apply -e <env>        # apply
```

### Change loop

Edit the YAML, then plan, apply and check what is deployed:

```bash
foundry infra plan -e <env>
foundry infra plan -e <env> -P opnsense     # one provider
foundry infra plan -e <env> -r web-01       # one resource by name
foundry infra plan -e <env> -p k3s-cluster  # one package
foundry infra apply -e <env>
foundry infra deployed -e <env>
```

`-P`, `-p` and `-r` are mutually exclusive in these commands, so use one of them per run.

`infra plan` and `infra apply` also take `--connect-address <provider-id>=<ip>` (repeatable), for example `--connect-address opnsense@fw-b=192.0.2.1`. It connects to a device being renumbered at its current address while the configuration already holds the new one, for this run only. Only OPNsense, MikroTik, AIQUM, ONTAP and QNAP honour it today. See [Renumbering Deployed Devices](../guides/renumbering.md).

### Drift

```bash
foundry infra drift detect -e <env>
foundry infra drift remediate -e <env> --dry-run
foundry infra drift remediate -e <env> --auto-approve --max-add 5 --max-change 3 --max-destroy 0
```

`remediate` needs `drift_remediation` in the environment's `settings.yaml`. See [Drift Detection](../guides/drift-detection.md) and [Drift Remediation](../guides/drift-remediation.md).

### Migrate existing infrastructure

For OPNsense, write YAML from the live box and apply it without deleting anything the YAML does not yet describe:

```bash
foundry config migrate -e <env> -p opnsense -c interfaces.vlans --dry-run
foundry config migrate -e <env> -p opnsense -c interfaces.vlans
foundry infra plan -e <env> --add-only
foundry infra apply -e <env> --add-only
```

See [OPNsense Provider](../providers/opnsense.md#migrating-an-existing-firewall).

### Roll back

```bash
foundry infra history -e <env>
foundry infra rollback list -e <env>
# in the configuration repository: git checkout <commit named by the command>
foundry infra rollback to <deployment-id>
```

`rollback to` takes the deployment ID as an argument. Check the configuration repository out at the commit that deployment was applied at first; the command refuses and names the commit otherwise. It then plans, asks for confirmation (unless you pass `--auto-approve`) and applies, holding the environment lock throughout. See [`infra rollback`](#infra-rollback).

## Global Options

```
foundry [OPTIONS] COMMAND [ARGS]...

Options:
  --version                              Show version and exit
  --debug                                Enable debug mode (full tracebacks)
  -c, --config-dir DIRECTORY             Path to config repo (overrides INFRAFOUNDRY_CONFIG_REPO)
  --strict-mode / --no-strict-mode       Fail on missing secrets/snippets
  --fail-on-missing-secrets / --allow-missing-secrets
  --fail-on-missing-snippets / --allow-missing-snippets
```

**Environment variables:** `INFRAFOUNDRY_CONFIG_REPO`, `INFRAFOUNDRY_STRICT_MODE`, `INFRAFOUNDRY_FAIL_ON_MISSING_SECRETS`, `INFRAFOUNDRY_FAIL_ON_MISSING_SNIPPETS`, `INFRAFOUNDRY_ALLOW_ENV_OVERRIDE`, `INFRAFOUNDRY_OUTPUT_DIR`.

`INFRAFOUNDRY_OUTPUT_DIR` is the root of the generated files (default `./generated`). Every command that reads or writes them honours it: the providers, `infra plan/apply/destroy`, `infra security`, `infra move-package`, `state backup --include-generated` and `state rename-env`. A relative value, and `~`, resolve once against the current directory. A worktree made by `doit worktree_create` links `generated/` to the main checkout's, so it needs no setting.

`INFRAFOUNDRY_ALLOW_ENV_OVERRIDE=1` lets `<PROVIDER>_<KEY>` env vars override the matching `provider_settings` key for one invocation, without editing `settings.yaml`. For example, `PROXMOX_API_URL` redirects a proxmox `infra plan`/`apply` to another endpoint, and a warning names the new endpoint. Without the gate, these env vars are ignored. Details and the OPNsense variables: [ADR-0014 §"Runtime credential resolution"](../decisions/0014-opnsense-direct-api-apply-mechanism.md#runtime-credential-resolution-741-2026-05-05).

## Top-Level Commands

### `foundry doctor`

Check system dependencies (Terraform, OpenTofu, Ansible, SOPS, Age).

```bash
foundry doctor                  # text output
foundry doctor --format json    # JSON for scripting
```

**Options:** `--format [text|json]`

### `foundry completion`

Install or remove shell completion.

```bash
foundry completion bash         # install for bash
foundry completion zsh          # install for zsh
foundry completion fish         # install for fish
foundry completion uninstall    # remove completion
```

---

## Config Group (`foundry config`)

Configuration repo management: environments, schemas, diffs, health, blueprints, exports, and migrations.

### `config doctor`

Check configuration repository health across every environment: repo structure, environments, state backend, SOPS keys (the key in use and its source), state/filesystem consistency, blueprint validation, and deprecated `secret://env_secrets/` references. It calls no provider API and changes nothing. For live checks of one environment use `infra doctor`; see [Which command when](validation.md#which-command-when).

```bash
foundry config doctor                 # basic health check
foundry config doctor --deep          # include per-environment resource counts
foundry config doctor --format json   # JSON output for CI
```

**Options:** `--format [text|json]`, `--deep`

A config file that still uses the deprecated `secret://env_secrets/` prefix gets one warning naming the file (relative to the config repo) and the number of references. Rename them to `secret://sops/`; the old prefix keeps working. SOPS-encrypted files are decrypted for the scan, a file that cannot be decrypted is skipped, and no value is ever printed. The warning does not change the exit code.

### `config envs`

List available environments with sync status (OK, FS-ONLY, DB-ONLY).

```bash
foundry config envs
foundry config envs --format json
```

**Options:** `--format [text|json]`

### `config diff`

Compare configurations between two environments.

```bash
foundry config diff --env-a dev --env-b prod
foundry config diff --env-a dev --env-b prod --provider proxmox
foundry config diff --env-a dev --env-b prod --verbose
```

**Options:** `--env-a TEXT` (required), `--env-b TEXT` (required), `-p/--provider TEXT`, `-v/--verbose`

### `config show`

Show resolved configuration for an environment after variable substitution.

```bash
foundry config show --env dev
foundry config show --env dev --provider proxmox
foundry config show --env dev --resource my-vm
foundry config show --env dev --format yaml
foundry config show --env dev --settings-only
```

**Options:** `-e/--env TEXT` (required), `-p/--provider TEXT`, `-t/--resource-type TEXT`, `-r/--resource TEXT`, `--format [table|yaml|json]`, `--settings-only`

### `config set`

Set one value in a plain YAML file of an environment, validate it and commit it. `FILE` is relative
to the environment directory (`envs/<env>/`), `KEY_PATH` is dotted (`vlans.0.mtu`) and `VALUE` is
parsed as YAML, so `3` is a number and `[a, b]` a list. Comments, key order and quoting stay as
they are. The same layer (`core/config_edit`, [ADR-0053](../decisions/0053-config-and-secrets-edits-go-through-one-validated-committed-write-path.md))
backs `secrets set` and the planned web service.

- It refuses a file outside the environment directory (`..`, an absolute path or a symlink out), a
  missing file, a non-YAML file and an encrypted file (use `secrets set`).
- Unless `--no-commit`, it refuses a directory that is not a git repository and a file with
  uncommitted changes, before writing anything.
- It changes the file, then validates the whole environment offline. If validation fails, the
  file is restored, the errors are printed and the command exits 1.
- It commits only that file, as `chore(<env>): set <key.path> in <file>`, and never pushes. If the
  commit fails, the file is restored.
- A missing last key is added next to its siblings; a missing intermediate key, a flow-style or
  empty parent and a multi-document file are refused.

```bash
foundry config set --env test network/vlans.yaml vlans.0.mtu 9000
foundry config set --env test settings.yaml defaults.enabled true --dry-run
foundry config set --env prod settings.yaml defaults.enabled true --no-commit
```

**Options:** `-e/--env TEXT` (required), `--no-commit`, `--dry-run` (prints the diff, writes nothing)

### `config create`

Create a new environment. Optionally scaffold from an existing environment.
SOPS-encrypted settings.yaml files are handled transparently.

```bash
foundry config create staging
foundry config create staging --from dev
foundry config create prod --from staging -d "Production environment"
```

**Options:** `--from TEXT`, `-d/--description TEXT`, `-f/--force`

### `config new`

Create infrastructure from blueprints.

```bash
foundry config new create basic-vm ./my-new-vm
```

**Subcommands:** `create <blueprint-name> <target-dir>`

### `config migrate`

Migrate existing infrastructure to InfraFoundry configuration by reading from provider APIs.

The set of valid `--provider` and `--component` values is determined at runtime from the [extractor registry](../development/implementing-providers.md#registering-extractors-for-config-migrate) — every component a provider registers becomes immediately reachable via this command, with no separate edit to the CLI.

```bash
# OPNsense direct-API components
foundry config migrate --env prod --provider opnsense --component interfaces.vlans
foundry config migrate --env prod --provider opnsense --component interface_assignments
foundry config migrate --env prod --provider opnsense --component nat_rules
foundry config migrate --env prod --provider opnsense --component gateways
foundry config migrate --env prod --provider opnsense --component static_routes
foundry config migrate --env prod --provider opnsense --component virtual_ips
foundry config migrate --env prod --provider opnsense --component unbound_host_alias
foundry config migrate --env prod --provider opnsense --component unbound_forward

# OPNsense DHCP migration
foundry config migrate --env prod --provider opnsense --component kea_dhcp
foundry config migrate --env prod --provider opnsense --component isc_to_kea
foundry config migrate --env prod --provider opnsense --component isc_to_kea -i lan -i wan
foundry config migrate --env prod --provider opnsense --component isc_to_kea --dry-run

# Also export legacy filter rules (read-only); see the Legacy Firewall Rule Migration guide
foundry config migrate --env prod --provider opnsense --component firewall.rules --include-legacy --dry-run
foundry config migrate --env prod --provider opnsense --component firewall.rules --include-legacy --allow-partial
foundry config migrate --env prod --provider opnsense --component firewall.nat --include-legacy --dry-run
```

**Options:** `-e/--env TEXT` (required), `-p/--provider TEXT` (required, validated at runtime against the registry), `-c/--component TEXT` (required, validated at runtime against the registry — for OPNsense: `gateways`, `interface_assignments`, `isc_to_kea`, `kea_dhcp`, `nat_rules`, `static_routes`, `unbound_forward`, `unbound_host_alias`, `virtual_ips`, `vlans`), `-i/--interfaces TEXT` (repeatable; currently consumed by `isc_to_kea` only), `-o/--output TEXT` (default: `envs/{env}/resources/migrated-{component}.yaml`), `--dry-run`, `--include-legacy` (`firewall.rules` and `firewall.nat` only; also exports legacy filter rules or legacy outbound NAT rules, see [Legacy Firewall Rule Migration](../guides/legacy-firewall-rule-migration.md)), `--allow-partial` (write the YAML even when some elements could not be exported)

> **Breaking change (#726):** Before #726, the component names were `kea/dhcp` and `isc-to-kea`. They are now `kea_dhcp` and `isc_to_kea` (Python-identifier form, matching the registry key). The hyphenated/slash forms are no longer accepted — there is no transparent alias. Update any scripts that pass these names.

### `config schema`

Export JSON schemas for IDE autocomplete.

```bash
foundry config schema export                    # export to .schemas/
foundry config schema export --output ./schemas # export to custom dir
foundry config schema list                      # list available schemas
foundry config schema show settings             # show a schema
foundry config schema show resources --format yaml
```

**Subcommands:** `export [--output PATH]`, `list`, `show <name> [--format json|yaml]`

Available schemas: `settings`, `resources`, `backend`, `hooks`, `resource`.

---

## Provider Group (`foundry provider`)

Provider-specific commands. Subcommands are registered dynamically by
each provider package's plugin entry point (see
[ADR 0005](../decisions/0005-provider-cli-extensibility.md)).

!!! warning "Breaking change"
    `foundry config export --provider proxmox` was removed. Use
    `foundry provider proxmox export` instead.

### `provider openwrt upgrade`

Install the vendor's latest firmware on the GL.iNet devices that have a
`glinet.firmware` resource. Holds the environment lock, checks each selected
device read-only, asks once, upgrades the devices one at a time keeping their
configuration, stops at the first failure and re-plans the upgraded devices. See
[GL.iNet firmware](../providers/openwrt.md#glinet-firmware).

```bash
foundry provider openwrt upgrade --env dev
foundry provider openwrt upgrade --env dev --device office --yes
```

**Options:** `-e/--env TEXT` (required), `--device TEXT` (needs a `devices:`
map), `-y/--yes` (do not ask before flashing), `--lock-timeout INTEGER`
(default: 0, fail fast), `--strict` (fail instead of skipping a [transient](../providers/openwrt.md#transient-devices)
device that is unreachable).

### `provider mikrotik upgrade`

Install the latest RouterOS of the channel a `system.package.update` resource
declares, then the RouterBOARD firmware when it lags. Holds the environment lock,
checks read-only, asks once, then installs and reboots (once or twice, each
interrupting traffic through the device) and re-plans. There is no `--device`:
MikroTik has one device per environment. See
[RouterOS and RouterBOARD Updates](../providers/mikrotik.md#routeros-and-routerboard-updates).

```bash
foundry provider mikrotik upgrade --env lab
foundry provider mikrotik upgrade --env lab --yes
```

**Options:** `-e/--env TEXT` (required), `-y/--yes` (do not ask before
upgrading), `--lock-timeout INTEGER` (default: 0, fail fast).

### `provider qnap upgrade`

Install the vendor's latest firmware on the QNAP switch a `firmware.update`
resource declares. Holds the environment lock, checks read-only, asks once, then
installs, waits for the reboot (which interrupts traffic through the switch),
verifies the version and re-plans. There is no `--device`: QNAP has one switch
per environment. See [The upgrade command](../providers/qnap.md#the-upgrade-command).

```bash
foundry provider qnap upgrade --env lab
foundry provider qnap upgrade --env lab --yes
```

**Options:** `-e/--env TEXT` (required), `-y/--yes` (do not ask before
upgrading), `--lock-timeout INTEGER` (default: 0, fail fast).

### `provider opnsense upgrade`

Upgrade the environment's OPNsense firewalls to a new major release. Holds the
environment lock, checks every firewall read-only and lists every reason to refuse.
After one confirmation it upgrades the firewalls one at a time, an HA backup before its
primary, taking a snapshot first. Each firewall reboots and its traffic is interrupted.
It stops at the first failure and names the snapshot to roll back to. See
[Major release upgrade](../providers/opnsense.md#major-release-upgrade).

```bash
foundry provider opnsense upgrade --env lab --series 26.7 --dry-run
foundry provider opnsense upgrade --env lab --series 26.7 --yes
```

**Options:** `-e/--env TEXT` (required), `--series TEXT` (required, for example
`26.7`), `--firewall TEXT` (only this firewall), `--dry-run` (check and report; exits 1
when anything is refused), `--no-snapshot` (upgrade without a snapshot),
`--timeout INTEGER` (default: 3600, seconds per firewall, reboots included),
`-y/--yes` (do not ask before upgrading), `--lock-timeout INTEGER` (default: 0, fail
fast).

### `provider kubernetes restore`

Restore a restic snapshot into the volume of a workload. The backup is a `cronjobs`
resource with a `restore:` block. Holds the environment lock. A short read-only Job
lists the snapshots; `--dry-run` stops there. Otherwise the command asks once, suspends
the backup CronJob, scales the workload to 0, **deletes the contents of the target
directory**, restores the snapshot with a Job and starts everything again. A failure
leaves the workload and the CronJob stopped and says so. With `restore.helm_release` the
live workload, claim and Secrets are checked first, also with `--dry-run`; see
[Workloads installed by a Helm chart](../providers/kubernetes.md#workloads-installed-by-a-helm-chart).
See
[Restoring a restic backup](../providers/kubernetes.md#restoring-a-restic-backup).

```bash
foundry provider kubernetes restore --env lab --backup app-backup --dry-run
foundry provider kubernetes restore --env lab --backup app-backup --snapshot a1b2c3d4 --yes
```

**Options:** `-e/--env TEXT` (required), `--backup TEXT` (required, the cronjobs
resource name), `--cluster TEXT` (when the backup exists on several clusters),
`--snapshot TEXT` (default: `latest`; an id or a unique prefix of at least four
characters), `--dry-run` (list the snapshots and change nothing else), `-y/--yes` (do
not ask before restoring), `--lock-timeout INTEGER` (default: 0, fail fast).

### `provider kubernetes backup`

Run a backup CronJob once and print the id of the snapshot it made. The backup is a
`cronjobs` resource with a `restore:` block. Holds the environment lock and reads no
secret store. A short read-only Job lists the snapshots; `--dry-run` stops there.
Otherwise the command asks once, creates a Job from the CronJob's job template, waits for
it and reports the new snapshot. With `restore.helm_release` the live workload, claim and
Secrets are checked first, also with `--dry-run`. The workload keeps running. A failure keeps the Job for
inspection and shows the last log lines. See
[Running a backup now](../providers/kubernetes.md#running-a-backup-now).

```bash
foundry provider kubernetes backup --env lab --backup app-backup --dry-run
foundry provider kubernetes backup --env lab --backup app-backup --yes
```

**Options:** `-e/--env TEXT` (required), `--backup TEXT` (required, the cronjobs
resource name), `--cluster TEXT` (when the backup exists on several clusters),
`--dry-run` (list the snapshots and change nothing else), `-y/--yes` (do not ask before
running the backup), `--lock-timeout INTEGER` (default: 0, fail fast).

### `provider proxmox dump`

Dump raw Proxmox cluster API state as a JSON snapshot. Captures
everything the PVE API returns for cluster, access, pools, storage, every
node, and every VM/container. Writes atomically and incrementally so an
interrupted dump leaves valid JSON on disk. Per-call failures are
captured inline as `{"__timeout__": true, "path": ...}` or
`{"__error__": "...", "path": ...}`.

```bash
foundry provider proxmox dump --env prod --output pve-state.json
foundry provider proxmox dump --env prod --output pve-state.json --timeout 60
```

**Options:** `-e/--env TEXT` (required), `-o/--output FILE` (required),
`--timeout INTEGER` (default: 20).

### `provider proxmox export`

Export existing Proxmox VMs, bridge networks, and storage pools to
InfraFoundry YAML. Useful when adopting an existing cluster.

```bash
foundry provider proxmox export --env prod --output ./exported
foundry provider proxmox export --env prod --output ./exported --node pve01
foundry provider proxmox export --env prod --output ./exported --resource-type vm
```

**Options:** `-e/--env TEXT` (required), `-o/--output DIRECTORY`
(required), `--node TEXT`, `--resource-type [vm|network|storage]`.

See [the Proxmox provider guide](../providers/proxmox.md) for the
dump-vs-export decision tree and credential setup.

---

## Infra Group (`foundry infra`)

Day-2 infrastructure operations: plan, apply, destroy, drift, rollback, security, testing, and analysis.

**Transient instances.** An instance marked `transient: true` (OpenWrt devices only) is skipped with a warning when it is unreachable, by `infra plan`, `infra apply`, `infra drift detect` and `provider openwrt upgrade`. Pass `--strict` to those commands to fail instead. See [Transient devices](../providers/openwrt.md#transient-devices).

### `infra doctor`

Validate one environment's configuration against the real systems: provider API connectivity, nodes, storage, networks, templates, resource IDs and MAC conflicts, plus secret sources and the jumphost preflight for a `--package` or `--resource` run. It changes nothing. To see what an apply would change use `infra plan`; see [Which command when](validation.md#which-command-when).

```bash
foundry infra doctor --env dev
foundry infra doctor --env dev --resource vm-01 --resource vm-02
foundry infra doctor --env prod --package k3s-cluster
foundry infra doctor --env dev --verbose
foundry infra doctor --env prod --package k3s-cluster --format json
```

**Options:** `-e/--env TEXT` (required), `-r/--resource TEXT` (repeatable), `-p/--package TEXT`, `-v/--verbose`, `--format [text|json]` (default `text`), `--device TEXT` (repeatable; one OpenWrt device, `openwrt` for the primary and `openwrt@<name>` for the others; mutually exclusive with `-p` and `-r`)

**Secret sources:** with `--package` or `--resource`, doctor also lists where each secret reference of the in-scope resources resolves from and exits 1 when one does not resolve. Values are never shown. With `--format json` the result is one JSON document on stdout and the text report goes to stderr. See [Secret Sources](validation.md#secret-sources).

Note: `--resource` and `--package` are mutually exclusive. They limit which resources are checked; for providers that support it (OPNsense), references still resolve against the whole environment, so a reservation may name a subnet from another package.

**Jumphost preflight (host keys):** the SSH hop to the jumphost checks its host key against your `known_hosts`, and a deployed VM is probed against the keys the package pinned in `ssh_known_hosts` (skipped, with a hint, when it pinned none).

**Jumphost preflight:** for every in-scope package that sets `jumphost`, doctor also checks the jumphost in one SSH session: SSH access, an ssh-agent with keys loaded, the package's public key among them (where the package declares one, as `ssh_public_key` or a VM's `ssh_keys`), the tools the scripts need (`rsync`, `bash`, `python3`, `ssh`, `scp`), a writable `/tmp`, each VM the scripts will reach (SSH if deployed; a route and an unused IP if not) and the `outputs:` destinations on the workstation. Any `FAIL` makes doctor exit 1. See [Validation — Jumphost preflight](validation.md#jumphost-preflight).

### `infra plan`

Show what an apply would change: run the offline validation, generate the Terraform/Ansible files for the environment and print each provider's change summary. It changes no infrastructure. Live config checks stay in `infra doctor`; see [Which command when](validation.md#which-command-when).

```bash
foundry infra plan --env dev
foundry infra plan --env dev --dry-run
foundry infra plan --env dev --resource vm-01 --resource vm-02
foundry infra plan --env dev --package ontap-cluster
foundry infra plan --env dev --provider opnsense
foundry infra plan --env dev --provider opnsense --provider proxmox
foundry infra plan --env dev --device office
foundry infra plan --env dev --enforce-policies
foundry infra plan --env dev --add-only
foundry infra plan --env dev --verbose
```

**Options:** `-e/--env TEXT` (required), `--dry-run`, `-r/--resource TEXT` (repeatable), `-p/--package TEXT`, `-P/--provider TEXT` (repeatable), `--enforce-policies`, `--add-only`, `-v/--verbose`, `--device TEXT` (repeatable; one OpenWrt device, `openwrt` for the primary and `openwrt@<name>` for the others; mutually exclusive with `-p` and `-r`)

**`--enforce-policies`:** Blocks on error-level violations. It also stops the run when a policy file could not be loaded or a policy has no evaluator, and warns when no policies are loaded at all; without the flag those cases only log a warning. See [Policy Configuration](../configuration/policy-configuration.md).

**`--add-only`:** Suppresses deletes of managed objects for direct-API runners that compute live-vs-desired diffs (currently `OPNsenseDirectRunner`). The runner never deletes objects InfraFoundry did not apply, with or without this flag; see [How deletes work: the managed set](../development/opnsense-resource-coverage.md#how-deletes-work-the-managed-set-1256). Other runners ignore the flag.

**`-P/--provider`:** Limit the operation to one or more providers. Cross-provider dependencies pointing at filtered-out providers are silently skipped for this run. Unknown provider names raise an error.

**`-v/--verbose`:** Print the full captured terraform plan diff for each provider in addition to the per-provider summary line. Without `--verbose`, `infra plan` always prints a single summary line per terraform-emitting provider (e.g. `terraform: 21 to add, 0 to change, 0 to destroy` or `terraform: No changes`) so the operator can confirm what would change without re-running with extra flags. For OPNsense direct-API resources the plan lists, below each type's count line, every resource it adds, updates or deletes and the changed fields of an update, with secret values never printed (see [Reading the plan](../providers/opnsense.md#reading-the-plan)); without `--verbose` at most 20 resources per action are listed, with it every one.

**Validation:** before any file is generated, each provider's offline validation runs. Warnings are printed; errors stop the plan with [IF-VALIDATION-007](../reference/errors.md#if-validation-007-configuration-validation-failed). Live checks stay in `infra doctor`. See [Validation during plan and apply](validation.md#validation-during-plan-and-apply).

**Orphans:** terraform state that no current package declares (for example after renaming a package) is listed in a warning. An unfiltered run destroys those resources; a filtered run leaves them in place. When a resource the run would create reuses the VM id of an orphan, the plan stops with [IF-VALIDATION-008](../reference/errors.md#if-validation-008-orphaned-resource-conflict) before terraform plans anything.

**Empty Terraform state:** when Terraform's state for a provider is empty while the state database lists active resources whose blocks the run would create, the plan stops for that provider with [IF-STATE-006](../reference/errors.md#if-state-006-terraform-state-empty) before terraform plans anything. Restore the state, or clear the records with `foundry state prune --env <env> --provider <id> --dry-run` and then `--force`. See [Empty Terraform State with Recorded Resources](../architecture/state-management.md#empty-terraform-state-with-recorded-resources).

Note: `--resource`, `--package`, and `--provider` are mutually exclusive.

### `infra apply`

Deploy infrastructure changes.

Without `--auto-approve` the command prints what it is about to apply, then plans and prints the plan (for OPNsense, each changed resource and field), and only then asks `Do you want to continue?`. The environment lock is held from the plan through the answer, which keeps other InfraFoundry runs out until the apply ends. What you approved is what is applied, or the run stops (see [What was approved is applied](#what-was-approved-is-applied)). Answering no, or pressing Ctrl-C or ending the input at the question, releases the lock and applies nothing: no handler runs and no run is left in progress. The question is always asked once the plan step has finished without an error; when nothing was planned (every provider skipped as offline) the output says so above it, and a refusal then still runs no hook and no handler. A type that waits for earlier changes (an OPNsense type deferred until the firmware update) is called out above the question. `--auto-approve` asks nothing.

```bash
foundry infra apply --env dev
foundry infra apply --env dev --auto-approve
foundry infra apply --env dev --package ontap-cluster --auto-approve
foundry infra apply --env dev --provider opnsense --auto-approve
foundry infra apply --env dev --parallel --max-workers 8
INFRAFOUNDRY_MAX_WORKERS=8 foundry infra apply --env dev --parallel
foundry infra apply --env dev --lock-timeout 300 --lock-ttl 1800
foundry infra apply --env dev --add-only
foundry infra apply --env dev --package cluster1 --run-handler cluster1-setup
```

**Options:** `-e/--env TEXT` (required), `--auto-approve`, `-r/--resource TEXT` (repeatable), `-p/--package TEXT`, `-P/--provider TEXT` (repeatable), `--enforce-policies`, `--run-handler TEXT` (repeatable; requires `-p`), `--parallel`, `--max-workers INTEGER` (default: CPU count; env `INFRAFOUNDRY_MAX_WORKERS`), `--lock-timeout INTEGER` (default: 0), `--lock-ttl INTEGER` (default: 600), `--add-only`, `--device TEXT` (repeatable; one OpenWrt device, `openwrt` for the primary and `openwrt@<name>` for the others; mutually exclusive with `-p` and `-r`)

**Validation:** apply plans first, so it runs the same offline provider validation as `infra plan` and stops on errors before it changes anything ([IF-VALIDATION-007](../reference/errors.md#if-validation-007-configuration-validation-failed); see [Validation during plan and apply](validation.md#validation-during-plan-and-apply)).

**`--enforce-policies`:** Same meaning as for `infra plan`: an error-level policy violation, a policy file that could not be loaded, or a policy without an evaluator stops the apply. The check runs in the plan step that starts every apply, so it comes before the `before_apply` hooks, the `BEFORE_APPLY` event, handlers and any change to a device. Without the flag, violations are not checked. `infra rollback` does not take it. See [Policy Configuration](../configuration/policy-configuration.md).

**Orphans:** apply plans first, so it stops on the same [IF-VALIDATION-008](../reference/errors.md#if-validation-008-orphaned-resource-conflict) refusal as `infra plan`.

**Empty Terraform state:** apply stops on the same [IF-STATE-006](../reference/errors.md#if-state-006-terraform-state-empty) refusal as `infra plan`, before terraform applies anything.

**`--parallel` failures:** When a provider fails, the batch that is running finishes, no later batch starts, the deployment is recorded as failed, and the command exits non-zero with an error naming every failed provider. Resources the finished batch applied stay recorded.

**`--max-workers`:** Only matters with `--parallel`. Precedence: the flag, then `INFRAFOUNDRY_MAX_WORKERS`, then `os.cpu_count()`, then 4. Must be at least 1.

**`--add-only`:** Same semantics as `infra plan --add-only` — suppresses deletes of managed objects missing from YAML during apply. Objects InfraFoundry did not apply are never deleted. Direct-API runners only.

**`-P/--provider`:** Same semantics as `infra plan --provider` — limit the operation to one or more providers. Mutually exclusive with `--package` and `--resource`.

**Lock options:** `--lock-timeout` sets how long to wait for an existing lock before failing. `--lock-ttl` sets how long the lock is valid before considered stale (auto-extended every `ttl / 3` while running).

**`--run-handler`:** Runs the named event handlers of the `-p/--package` package after the apply, whether or not anything changed. They get the context an apply gives them: the package's resolved variables (including `secret://` values), config-repo paths, the jumphost and the warnings file. Without `-p` the command exits with code 2.

- A bare name is looked up across the package's `on_create` and `on_update` handlers. When a name is declared under both, write `<event>:<name>` (for example `on_update:setup`). An unknown, ambiguous or unnamed handler, or one declared under another event, exits with code 2 before anything is changed, and the message lists the valid names.
- The handler's own `requires` does not gate the run, because you named it. The handler runs after the package's apply succeeded, so those resources exist.
- A forced run does not write to the `on_create` ledger. If the same apply also fires the handler, it runs twice.
- Without `--auto-approve` the heading shows `After the apply, runs handler(s): ...` before the plan, so it is on screen when the question is asked. `infra plan` and `infra destroy` do not take the option.

See [Running a package handler on demand](../development/event-system.md#running-a-package-handler-on-demand).

#### What was approved is applied

When you answered the question, the apply is held to the plan that was shown.

- **Terraform and OpenTofu** apply the plan file that was saved with the plan (`plan -out`). Terraform refuses it when its state changed since, and the run stops with a hint. The file holds secret values, so it lives in `<output dir>/<env>/.approved-plan/` with private modes, is never committed, and is removed after success, failure, a refusal and Ctrl-C.
- **Direct runners** (OPNsense, MikroTik, QNAP, ONTAP, AIQUM, OpenMediaVault, Proxmox corosync, OVA power and backup, OpenWrt) are planned again, read-only, just before their provider is applied and compared with the approved plan.
- **Configuration files** (`envs/<env>`, the top-level files of `envs/` and the blueprints) edited after the plan stop the run; saving a file without changing it, and editor swap files, do not.
- **A difference before anything was applied** stops the run before that provider's first write, shows the new plan and exits non-zero ([IF-RUNNER-005](../reference/errors.md#if-runner-005-plan-changed-since-approval)). Run the command again to review it.
- **A difference after an earlier provider was applied** may come from that apply, so the new plan is shown and the question is asked again. Answering no (or Ctrl-C) stops there: the providers already applied stay applied, the message names the applied and the not applied providers, the deployment is recorded as failed and the command exits 0.
- **A plan that lists `prerequisites`** (OpenWrt, when `install_ucode_modules` is on and ucode modules are missing) is verified like any other. Then exactly the approved packages are installed, the provider is planned again and the new plan is shown with a second question, because the real changes cannot be previewed before the packages exist. Answering no keeps the packages and applies nothing else. See [ucode modules](../providers/openwrt.md#ucode-modules).
- **`--auto-approve`** shows no plan, so nothing is checked: the run compares again and applies the current result.

| Not covered | Why |
| :--- | :--- |
| A device change between a direct runner's check and its write | The runner's `apply` computes its own diff, as before |
| AIQUM password changed only in an external secret backend during the question | The password is read from the secret store only when AIQUM is written |
| Host, Ansible, PyInfra, Pulumi and third-party runners without a fingerprint | They have no plan to compare |
| Hooks, handlers, owed reloads, the HA sync, the deferred-resource retry | They run outside the plan |
| OPNsense types that wait for the firmware update | They cannot be planned beforehand; the plan names them |
| `infra destroy`, `infra move-package`, `certs issue`, `certs renew` | They ask their own question or do not call the apply |

An answered run reads each direct device once more; for OpenWrt that is one more Ansible check pass.

### `infra destroy`

Tear down infrastructure.

```bash
foundry infra destroy --env dev --auto-approve
foundry infra destroy --env dev --package ontap-cluster
foundry infra destroy --env dev --resource vm-01
foundry infra destroy --env dev --provider opnsense --auto-approve
```

**Options:** `-e/--env TEXT` (required), `--auto-approve`, `-r/--resource TEXT` (repeatable), `-p/--package TEXT`, `-P/--provider TEXT` (repeatable), `--enforce-policies`, `--allow-aiqum-leftover`, `--lock-timeout INTEGER`, `--lock-ttl INTEGER`, `--device TEXT` (repeatable; one OpenWrt device, `openwrt` for the primary and `openwrt@<name>` for the others; mutually exclusive with `-p` and `-r`)

**`-P/--provider`:** Same semantics as `infra plan --provider` — limit the destroy to one or more providers. Mutually exclusive with `--package` and `--resource`.

**`--enforce-policies`:** Checks the resources the destroy is scoped to against the policies and stops on an error-level violation, before the `BEFORE_DESTROY` event, any hook, the confirmation prompt or any deletion. Policies describe how a declared resource must look (limits, names, tags, providers, regions), so a destroy that names a violating resource is blocked too; leave the flag off to remove such a resource. Without the flag, violations are not checked. See [Policy Configuration](../configuration/policy-configuration.md).

**`--allow-aiqum-leftover`:** When AIQUM cannot finish deleting a cluster data source (its cluster is down or unhealthy), leave that data source in AIQUM, report it and destroy the rest, instead of stopping with exit code 1. The leftover is recorded as failed, not deleted, gets no cleanup, and the command ends with a warning naming it instead of `Destroy complete!`; the exit code is 0. Connection, credential and settings errors still stop the destroy. Without the flag the error names the flag. See [AIQUM Provider](../providers/aiqum.md#destroying-a-cluster-that-is-already-unhealthy).

### `infra drift`

Detect and remediate infrastructure drift. This is a command group with three subcommands.

```bash
# Detect drift
foundry infra drift detect --env dev
foundry infra drift detect --env dev --device office

# Auto-remediate within configured thresholds
foundry infra drift remediate --env dev --auto-approve
foundry infra drift remediate --env dev --dry-run
foundry infra drift remediate --env dev --auto-approve --max-changes 10
foundry infra drift remediate --env dev --auto-approve --max-add 5 --max-change 3 --max-destroy 0

# View remediation history
foundry infra drift history
foundry infra drift history --env dev --limit 20
```

**Subcommands:**

- `detect` -- `-e/--env TEXT` (required), `--device TEXT` (repeatable; check only the named OpenWrt device(s), `-P openwrt` semantics as in `infra plan`)
- `remediate` -- `-e/--env TEXT` (required), `--auto-approve`, `--dry-run`, `--max-changes INTEGER`, `--max-add INTEGER`, `--max-change INTEGER`, `--max-destroy INTEGER`
- `history` -- `-e/--env TEXT`, `-n/--limit INTEGER` (default: 10)

### `infra deployed`

Show deployment status and resources for an environment.

```bash
foundry infra deployed --env prod
foundry infra deployed --env prod --format json
```

**Options:** `-e/--env TEXT` (required), `--format [text|json]`

### `infra history`

Show deployment history with optional filters.

```bash
foundry infra history --env prod
foundry infra history --env prod --command apply --status completed
foundry infra history --limit 20
foundry infra history --exclude-dry-runs --format json
```

**Options:** `-e/--env TEXT`, `-c/--command [plan|apply|destroy]`, `-s/--status [completed|failed|in_progress|planned]`, `-n/--limit INTEGER`, `--exclude-dry-runs`, `--format [text|json]`

### `infra list`

List configured packages in an environment (from YAML configuration).

```bash
foundry infra list --env dev
foundry infra list --env dev --format json
```

**Options:** `-e/--env TEXT` (required), `--format [text|json]`

### `infra move-package`

Move a package from one environment to another. Relocates the config directory, moves the package's Terraform state to the target and updates the InfraFoundry state database.

Only the package's own addresses move, whatever kind of state each side keeps. With local state on both sides the addresses go from the source state file into the target's, which keeps its own resources (or is created when it does not exist); every other address stays where it was in both environments, and each state file's previous content is kept as its `terraform.tfstate.backup`. An address the target state already holds stops the move before anything changes. When the state of a provider is in a remote backend on either side, the same happens through pulled copies: both states are pulled, `terraform state mv` runs on local copies, then the target state is pushed and after it the source state. The target location comes from the target environment's backend settings, derived per provider like `infra plan` does ([ADR-0025](../decisions/0025-remote-state-locations-are-derived-per-provider-when-several-share-an-environment.md)), so the credentials of both environments are loaded.

- Every init, pull and `state mv` runs before the first write; a failure there changes no state. A failed step raises and restores both states (local files byte for byte).
- Before each push the state is read again and the move stops when its serial or lineage changed. After each push it is read back and compared.
- If a step fails, the pushed states are put back (the original document, the current lineage, a newer serial; never `-force`), local files are restored, and the config directory is left where it was.
- A remote backend that is not initialised is refused: run `terraform init` for it first.
- `--dry-run` lists every address that would move, with the kind of state on each side, and changes nothing. A real move holds the locks of both environments, taken in name order, until it is done; it fails fast when either is held.
- Pulled state can hold secrets; it is never logged and is kept only in a temporary directory.
- When the package holds the last resource of a provider in the source environment, that provider leaves the source's set of backend providers, and the derived state locations of the remaining providers can change. Check `infra plan` of the source environment after the move.

```bash
foundry infra move-package --env dev --package my-app --to-env staging
foundry infra move-package --env dev --package my-app --to-env staging --create-env
foundry infra move-package --env dev --package my-app --to-env staging --dry-run
```

**Options:** `-e/--env TEXT` (required), `-p/--package TEXT` (required), `--to-env TEXT` (required), `--create-env`, `--dry-run`, `--lock-timeout INTEGER` (default: 0, fail fast)

### `infra analyze`

Analysis and visualization command group.

```bash
# Show dependency graph
foundry infra analyze dependencies --env prod --format mermaid > deps.mmd
foundry infra analyze dependencies --env prod --resource proxmox:vm-web-01

# Analyze change impact
foundry infra analyze impact --env prod --resource vm-database-01

# Generate visual topology
foundry infra analyze graph --env dev --format mermaid > graph.mmd
```

**Subcommands:**

- `dependencies` -- `-e/--env TEXT` (required), `-r/--resource TEXT`, `--format [list|mermaid]` (default: list)
- `impact` -- `-e/--env TEXT` (required), `-r/--resource TEXT` (required)
- `graph` -- `-e/--env TEXT` (required), `-f/--format [mermaid]`

### `infra rollback`

Rollback infrastructure to a previous deployment state. This is a command group with two subcommands.

```bash
# List available rollback points
foundry infra rollback list --env prod
foundry infra rollback list --env prod --limit 5

# Rollback to a specific deployment
foundry infra rollback to 42
foundry infra rollback to 42 --auto-approve
```

**Subcommands:**

- `list` -- `-e/--env TEXT` (required), `-l/--limit INTEGER`
- `to <deployment-id>` -- `--auto-approve`, `--lock-timeout INTEGER` (default 0, fail fast), `--lock-ttl INTEGER` (default 600)

`rollback to` does not take `--env`: the environment is the one the deployment was applied to, and that environment's credentials are loaded.

Order of events:

1. **Check the configuration.** Every deployment made by `infra apply` records the configuration repository's HEAD commit (shown as `Commit` in `rollback list`; empty when the environment had uncommitted changes, untracked files included, or the configuration is not in a git repository). The command refuses, before taking any lock or planning, when the checkout is at another commit, when `envs/<env>` has uncommitted changes (modified or staged files, or untracked files that git does not ignore), or when the checkout cannot be read. The message names the full commit and `git checkout <commit>`. InfraFoundry never checks the commit out itself. The message lists the offending files (a few, then "and N more") and says to commit, move or discard them. Git-ignored files and changes to other environments are not checked.
2. **Lock, plan.** The environment lock is taken (as `infra apply` does) and the plan is shown.
3. **Confirm.** After the plan, the command asks "Are you sure you want to rollback?". The configuration is checked again after the answer and before the apply.
4. **Apply** under the same lock. One deployment row records it, with the origin deployment in its metadata.

`--auto-approve` skips only the question in step 3. It does not skip the commit check, the plan or the lock.

A deployment without a recorded commit (one made before commits were recorded) cannot be checked. The command warns, shows the plan and always asks, even with `--auto-approve`; it is refused where nobody can be asked.

**Same guarantee as `infra apply`:** when the question was answered, the rollback applies the plan that was shown or stops, with the same exceptions (see [What was approved is applied](#what-was-approved-is-applied)): Terraform applies its saved plan, direct runners are planned again and compared, and an edit to the configuration (which matters most for a deployment without a recorded commit) stops the run. A no to a renewed question after an earlier provider was applied exits 0 without the completion message. A rollback with `--auto-approve` and a recorded commit asked nobody, so it is not checked.

The syntax is `foundry infra rollback to <deployment-id>`; there is no `--deployment-id` option.

### `infra security`

Scan infrastructure configurations for security issues using Checkov.

```bash
foundry infra security --env prod
foundry infra security --env dev --severity medium
foundry infra security --env staging --skip-check CKV_AWS_1 --skip-check CKV_AWS_2
foundry infra security --env prod --output json
```

**Options:** `-e/--env TEXT` (required), `-s/--severity [critical|high|medium|low|info]` (default: high), `--skip-check TEXT` (repeatable), `-o/--output [table|json]`, `--timeout INTEGER` (default: 300)

### `infra test`

Run infrastructure tests against configurations.

```bash
foundry infra test --env prod
foundry infra test --env dev --verbose
foundry infra test --env staging --test no_duplicate_names
foundry infra test --env prod --output json
```

**Options:** `-e/--env TEXT` (required), `-t/--test TEXT` (repeatable), `-o/--output [table|json]`, `-v/--verbose`

### `infra status`

Show infrastructure status for an environment.

```bash
foundry infra status --env prod
```

**Options:** `-e/--env TEXT` (required)

### `infra reset`

Reset (wipe) infrastructure components for a clean reapply. Currently supports OPNsense Kea components.

```bash
foundry infra reset --env prod --provider opnsense --component kea/dhcpv4
foundry infra reset --env prod --provider opnsense --component kea/dhcp --auto-approve
```

Holds the environment lock while it resets, so it cannot overlap an `apply` or `destroy`.

**Options:** `-e/--env TEXT` (required), `-p/--provider [opnsense]` (required), `-c/--component [kea/dhcpv4|kea/dhcpv6|kea/dhcp]` (required), `--auto-approve`, `--lock-timeout INTEGER` (default: 0, fail fast)

### `infra unlock`

Release or inspect deployment locks.

```bash
foundry infra unlock --list                    # list all locks
foundry infra unlock --env prod                # release expired lock
foundry infra unlock --env prod --force --yes  # force-release active lock
```

**Options:** `-e/--env TEXT` (required unless `--list`), `--force`, `--yes`, `--list`

A run releases only its own lock; `--force` is the one way to remove another holder's. The commands that take the lock are listed in [ADR-0002](../decisions/0002-state-locking.md).

Set `INFRAFOUNDRY_SKIP_LOCK=1` to bypass locking entirely (emergency use only).

### `infra collect`

Back up the configuration of unmanaged network devices (read-only). Secret-bearing exports are
SOPS-encrypted into the config repo. See [Device Config Collectors](../guides/device-config-collectors.md).

```bash
foundry infra collect --env home
foundry infra collect --env home -d ont-isp -d switch-core
```

**Options:** `-e/--env TEXT` (required), `-d/--device TEXT` (repeatable)

---

## State Group (`foundry state`)

State database management: initialization, backup, resource tracking, backend migration, and audit trail.

### `state init`

Initialize the InfraFoundry state database (SQLite by default).

```bash
foundry state init
```

### `state list`

List all resources in an environment from the state database.

```bash
foundry state list --env prod
foundry state list --env prod --provider proxmox --type vms
foundry state list --env prod --format json
```

**Options:** `-e/--env TEXT` (required), `-p/--provider TEXT`, `-t/--type TEXT`, `--format [text|json]`

### `state resources`

List tracked infrastructure resources from the state database.

```bash
foundry state resources
foundry state resources --env prod --state ACTIVE
foundry state resources --provider proxmox --type vm
```

**Options:** `-e/--env TEXT`, `-p/--provider TEXT`, `-t/--type TEXT`, `-s/--state [PLANNED|CREATING|ACTIVE|DELETING|DELETED|FAILED]`

### `state backup`

Create a timestamped backup of the state database. Optionally includes the `generated/` directory. An existing backup is never overwritten: if the name is taken, `-1`, `-2`, ... is appended. The command prints the name of each file it wrote.

The database is copied with SQLite's backup API from a read-only connection, so the copy is one consistent snapshot even while another process writes. A failed copy leaves no partial file behind.

The command exits 1 and writes nothing when there is nothing to back up: the state database file is missing, or the state backend is not a local SQLite file (for PostgreSQL, use `pg_dump`; see [Multiple Controllers](../guides/multiple-controllers.md)).

```bash
foundry state backup                                  # to <state db dir>/backups
foundry state backup --output-dir ./backups
foundry state backup --output-dir ./backups --include-generated
foundry state backup -o .                             # current directory
```

**Options:** `-o/--output-dir DIRECTORY`, `-g/--include-generated`

Without `--output-dir` the backup (and the `--include-generated` archive) goes to a `backups` directory next to the state database, created if missing. Pass `-o .` to write to the current directory, as earlier versions did by default.

**Restore.** There is no restore command; restoring is a file copy. Make sure no `foundry` command is running and no deployment lock is held, then:

1. Check the backup: `sqlite3 <backup>.db "PRAGMA integrity_check"` prints `ok`.
2. Move the current database aside, together with its `-wal` and `-shm` files if present, and copy the backup to the state database's path (`~/.infrafoundry/state.db` unless `INFRAFOUNDRY_STATE_CONNECTION` points elsewhere).
3. Run `foundry state list --env <env>` to confirm the restored state.
4. To restore the generated files, extract the archive next to where `generated/` lives: `tar -xzf infrafoundry_generated_<stamp>.tar.gz -C <parent of generated/>`. The archive's top-level directory is `generated`.

### `state prune`

Delete one environment's rows from the state database: resources, resource dependencies, deployments, deployment events, deployment locks and health check results. Use it for state-db-only environments reported by `config doctor`. The audit trail (`audit_entries`) is kept, and the prune is recorded in it as a `state_pruned` entry.

```bash
foundry state prune --env old-env --dry-run   # row counts per table, deletes nothing
foundry state prune --env old-env             # backs up, asks to confirm, deletes
foundry state prune --env old-env --yes --backup-dir ./backups
foundry state prune --env prod --provider opnsense@fw-b --dry-run   # one provider instance only
```

**Options:** `-e/--env TEXT` (required), `-P/--provider TEXT` (repeatable), `--dry-run`, `--force`, `--yes`, `--no-backup`, `--backup-dir DIRECTORY`

- With `--provider` only those providers' rows in the environment are removed: their resources, the dependencies touching them and the deployment events stamped with them (`extra_data.provider`) and their health check results (the `provider` column). The engine's crash rows (provider `*`) match no provider id and go only with a whole-environment prune. Deployments, locks, other providers and other environments are untouched. The dry run also lists each resource's provider, type and name.
- Provider ids match exactly. `opnsense@fw-b` removes only that instance's rows and `opnsense` only the primary's, never every instance.
- Without `--provider`, refuses an environment that still exists in the config repo unless `--force` is given (for a renamed environment).
- With `--provider`, that environment guard does not apply. Instead it refuses a provider the environment still configures (in `providers`, in `provider_settings` including declared instances, or by a YAML resource) unless `--force` is given. Remove the objects with `infra apply` first.
- Refuses an environment with an unexpired deployment lock; release it with `foundry infra unlock`. Once it starts writing, it holds the environment lock until it is done, so an `apply` cannot start in between.
- On SQLite it first copies the database (like `state backup`) and prints the path. The backup goes to `--backup-dir`, which defaults to a `backups` directory next to the state database (created if missing). An existing backup is never overwritten. If the backup fails nothing is deleted.
- On other backends no file backup is possible: back up with `pg_dump` and pass `--no-backup`.
- Everything is deleted in one transaction, so a failure leaves the database unchanged.

!!! note
    `state list --env <env>` reads the YAML config, not the state database. `config envs` and `config doctor` read the state database.

### `state prune-history`

Delete old history from the state database while keeping everything still in use. Nothing is deleted automatically; run it when the database or its queries get slow. A backup is taken first and the prune is recorded as a `state_history_pruned` audit entry.

```bash
foundry state prune-history --keep-days 90 --dry-run   # row counts per table, deletes nothing
foundry state prune-history --env prod --keep-days 90  # backs up, asks to confirm, deletes
foundry state prune-history --keep-days 90 --yes --vacuum
```

**Options:** `-e/--env TEXT` (default: every environment), `--keep-days INTEGER` (required), `--keep-rollback-points INTEGER` (default 10), `--include-audit`, `--dry-run`, `--yes` (alias `--auto-approve`), `--no-backup`, `--backup-dir DIRECTORY`, `--vacuum`

Only rows older than `--keep-days` are candidates, and these always stay:

- Resources: the newest row of each resource, its newest `ACTIVE` row, its newest `ACTIVE`/`DELETED` row (the managed set), its newest non-`planned` row with the `planned` rows after it (`state reconcile`), and the rows a kept resource depends on.
- Deployments: those that hold an environment lock, are still running or planned, or that a kept resource or ledger row points at; the newest `--keep-rollback-points` rollback points of each environment (so `infra rollback list` shows the same list up to that limit); the newest deployment of each environment and of each command kind. `infra rollback to <id>` of a deleted id fails with a message naming this command.
- Deployment events: the newest `on_create_pending`/`on_create_done` and `reload_pending`/`reload_done` row of each key, so no pending `on_create` or reload obligation is lost.
- Health results: per target the newest result and the newest non-`skipped` one, which decide whether a status change is notified.
- Audit entries: all of them, unless `--include-audit` is given. Each entry carries its own checksum and refers to no other, so deleting old ones leaves `state audit verify` valid for the rest. Export them first with `state audit export` if you may need them.

Other notes:

- Refuses to run while the environment (or, without `--env`, any environment) has an unexpired deployment lock. Once it starts writing, it holds the lock of every affected environment until the rows are deleted, so an `apply` cannot start in between.
- Backups behave as in [`state prune`](#state-prune), including `pg_dump` and `--no-backup` for non-SQLite backends. If the backup fails nothing is deleted.
- Everything is deleted in one transaction, in batches of ids, so a failure leaves the database unchanged.
- On SQLite the file keeps its size until `VACUUM` rewrites it. `--vacuum` runs it afterwards; it needs free disk space about the size of the database and blocks other writers meanwhile. On PostgreSQL autovacuum reuses the space.

### `state rename-env`

Rename an environment in the state database and move its `generated/<env>` directory, so a renamed config environment keeps its deployment history, tracked resources and rollback snapshots. It renames `resources`, `deployments`, `deployment_locks` and `health_check_results`, and rewrites the `environment` key inside each deployment's `rollback_data`, in one transaction. A `state_env_renamed` entry is written to the audit trail.

```bash
foundry state rename-env --env old-env --to-env new-env --dry-run   # counts and planned move
foundry state rename-env --env old-env --to-env new-env             # backs up, asks to confirm, renames
```

**Options:** `-e/--env TEXT` (required), `--to-env TEXT` (required), `--dry-run`, `--force`, `--yes`, `--no-backup`, `--backup-dir DIRECTORY`, `--no-move-generated`

- Refuses when the two names are equal, when the new name already has state rows (health check results count), or when the old name has none. Nothing is changed.
- Refuses unless the config repo already uses the new name (and no longer the old one); rename the config directory and the `name:` in its `settings.yaml` first, or pass `--force`.
- Refuses an environment with an unexpired deployment lock; release it with `foundry infra unlock`. Once it starts writing, it holds the environment lock until it is done, so an `apply` cannot start in between.
- Refuses when `generated/<new>` already exists or `generated/<old>` is missing (the root is `INFRAFOUNDRY_OUTPUT_DIR`, default `generated`), unless `--no-move-generated` is given.
- Backups behave as in [`state prune`](#state-prune), including `pg_dump` and `--no-backup` for non-SQLite backends.
- If the database is renamed but moving the directory fails, the command reports it, names the backup and prints the `mv` command to finish. The audit entry records the failure.
- Not renamed: `audit_entries` keeps the old name as history, and the free-form `extra_data` JSON on deployments and resources is left unchanged. Dependencies and deployment events link by id and need nothing.

Procedure: rename the config repo directory and `settings.yaml` name first, run with `--dry-run`, run for real, then check that `foundry infra plan --env <new>` shows no changes and `foundry config doctor` is clean.

### `state copy-db`

Copy the whole state database into another backend, normally SQLite to PostgreSQL, and verify it. The current database is only read, and the command never switches backends; it prints the `INFRAFOUNDRY_STATE_BACKEND` and `INFRAFOUNDRY_STATE_CONNECTION` lines to set (password masked). A `--to` URL without a password gets it from `INFRAFOUNDRY_STATE_PASSWORD_SECRET` when set; see [State Management](../architecture/state-management.md#password-from-a-sops-secret). Needs `infrafoundry[postgres]` for PostgreSQL; use `postgresql+psycopg://` URLs.

```bash
foundry state copy-db --to postgresql+psycopg://user:password@db.example.com:5432/infrafoundry --dry-run
foundry state copy-db --to postgresql+psycopg://user:password@db.example.com:5432/infrafoundry
```

**Options:** `--to TEXT` (required; or `INFRAFOUNDRY_STATE_COPY_TO`), `--dry-run`, `--force`, `--yes`

- All tables, including `audit_entries`, are copied with their ids in one transaction: the target ends up complete or untouched.
- Refuses a non-empty target unless `--force` is given, which empties it inside the same transaction.
- Refuses while any unexpired deployment lock exists, when the target is the current database, and when a value is too long for the PostgreSQL schema.
- Afterwards compares row counts per table and re-checks every audit entry on the target. Entries that already failed on the source are warnings.
- `--dry-run` prints per-table source and target row counts and writes nothing; a SQLite target file is not created.

See [Moving the State Database to PostgreSQL](../architecture/state-management.md#moving-the-state-database-to-postgresql).

### `state reconcile`

Restore deployed resources that a stale `PLANNED` row hides. Before #1417, `infra plan` appended a `PLANNED` row for every resource, so a deployed resource's newest row became `planned` and `infra deployed` stopped showing it as `active`.

```bash
foundry state reconcile --env prod --dry-run   # list the affected resources
foundry state reconcile --env prod             # confirm, then append active rows
foundry state reconcile --env prod --yes       # skip the confirmation
```

**Options:** `-e/--env TEXT` (required), `--dry-run`, `--yes`

- Selects each `(provider, resource_type, name)` whose newest non-`planned` row is `active` and that has `planned` rows newer than it. For each, one new `active` row is appended with the same `config`, `terraform_id` and `extra_data`.
- Left untouched: resources that were only ever planned, whose newest non-`planned` row is `deleted`, `error`, `creating`, `updating` or `deleting`, or that have no newer `planned` row.
- Nothing is deleted. The `resources` table is append-only, so the `planned` rows stay and `state resources --state PLANNED` still lists them. The managed set does not change.
- All new rows point at one `reconcile` deployment (visible in `infra history`), written in one transaction. A `state_reconciled` entry is added to the audit trail.
- No backup is taken, because no row is removed or changed.
- Refuses an environment with an unexpired deployment lock; release it with `foundry infra unlock`. Once it starts writing, it holds the environment lock until it is done, so an `apply` cannot start in between.
- Running it again finds nothing to do.

### `state backend`

Manage Terraform backend configuration.

```bash
# Validate backend configuration
foundry state backend validate --env prod

# Migrate state between backends
foundry state backend migrate --env prod --dry-run
foundry state backend migrate --env prod
foundry state backend migrate --env prod -P opnsense --auto-approve
```

**Subcommands:**

- `validate` -- `-e/--env TEXT` (required)
- `migrate` -- `-e/--env TEXT` (required), `--from [local|s3|gcs|azurerm|postgres|remote]`, `--to [local|s3|gcs|azurerm|postgres|remote]`, `-P/--provider TEXT` (repeatable), `--dry-run`, `--auto-approve`

!!! note
    `migrate` moves local state into the configured remote backend, one provider at a time, with a backup and a check afterwards; it stops at the first failure. Only local to remote is supported: `--to local` and a remote `--from` are refused. See [Migrating Local State to a Remote Backend](../architecture/state-management.md#migrating-local-state-to-a-remote-backend).

### `state audit`

View and export audit trail for compliance.

```bash
# List audit entries
foundry state audit list --env prod
foundry state audit list --user admin --since 2024-01-01
foundry state audit list --action apply_completed --limit 100

# Export for compliance reporting
foundry state audit export --output audit.json
foundry state audit export --format csv --output report.csv --env prod --since 2024-01-01

# Verify integrity
foundry state audit verify 123
```

**Subcommands:**

- `list` -- `-e/--env TEXT`, `-u/--user TEXT`, `-a/--action TEXT`, `--since TEXT`, `--until TEXT`, `-n/--limit INTEGER` (default: 50), `--format [text|json]`
- `export` -- `-o/--output FILE` (required), `-f/--format [json|csv]`, `-e/--env TEXT`, `-u/--user TEXT`, `-a/--action TEXT`, `--since TEXT`, `--until TEXT`
- `verify <entry-id>`

---

## Certs Group (`foundry certs`)

Per-device Let's Encrypt certificates declared as `certificate` resources of the [ACME provider](../providers/acme.md). The commands read the settings from `provider_settings.acme`.

### `certs status`

Show each declared certificate: its state (`not issued`, `valid`, `due`, `expired`, `not installed`, `invalid`), expiry and whether it is installed. Reads the encrypted store only; it contacts no CA, DNS host or device.

```bash
foundry certs status --env prod
```

**Options:** `-e/--env TEXT` (required)

### `certs issue`

Issue and install the certificates that are missing, due, issued for other names or another directory, or stored but not installed. Holds the environment lock, processes certificates one at a time and continues past a failure. A stored certificate that was never installed gets an install-only retry. Commit the config repo afterwards: the encrypted store changed.

```bash
foundry certs issue --env prod
foundry certs issue --env prod proxy-cert
foundry certs issue --env prod --force
foundry certs issue --env prod cluster1-cert --target-rebuilt
```

**Arguments:** `NAME...` (certificate names; all when omitted)

**Options:** `-e/--env TEXT` (required), `--force` (issue again even when current), `--target-rebuilt` (the target device was rebuilt: forget the recorded install and install with the configured trust; needs `NAME...`), `--lock-timeout INTEGER` (default: 0, fail fast)

**Exit codes:** `0` ok, `1` a certificate failed, `2` usage error, `75` the environment lock is held.

### `certs renew`

The unattended run for a systemd timer or cron. Processes the certificates that are due, never issued, declared differently from the stored one, or stored but not installed (an install-only retry). Unlike `issue` it has no `--force`, and when nothing is due it prints nothing, takes no lock and exits `0`. Without `--dry-run` it asks each target that can tell what the device serves (a GL.iNet router) once per certificate, and installs the stored certificate again when the device serves another one. `--dry-run` reports what would be done without taking the lock or contacting the CA, DNS host or target. See [Renewing unattended](../providers/acme.md#renewing-unattended) for timer units.

```bash
foundry certs renew --env prod
foundry certs renew --env prod --dry-run
```

**Arguments:** `NAME...` (certificate names; all when omitted)

**Options:** `-e/--env TEXT` (required), `--dry-run`, `--lock-timeout INTEGER` (default: 0, fail fast)

**Exit codes:** `0` ok, `1` a certificate failed (or, with `--dry-run`, a declaration is invalid), `2` usage error, `75` the environment lock is held.

---

## Secrets Group (`foundry secrets`)

SOPS/age secret lifecycle management.

### `secrets init`

Create an age key and a `.sops.yaml` that encrypts for it, both in the directory of the key file (`envs/` by default). An existing key is kept; when only `.sops.yaml` is missing, it is written for that key. An existing `.sops.yaml` is never changed: the command prints the public key to add to its rules.

```bash
foundry secrets init
foundry secrets init --key-file /path/to/age.key
```

**Options:** `--key-file TEXT`

### `secrets encrypt`

Encrypt a file with SOPS.

```bash
foundry secrets encrypt envs/dev/secrets.yaml
```

### `secrets decrypt`

Decrypt and display a SOPS-encrypted file.

```bash
foundry secrets decrypt envs/dev/secrets.yaml
```

### `secrets rotate`

Rotate an environment's SOPS files to a new age key. Every SOPS-encrypted file under `envs/<env>` (packages included, any format: YAML, JSON, dotenv, INI) is re-encrypted by `sops rotate`, which also creates a new data key. Plain files are left alone.

The old key is `envs/<env>/age.key`, else the file `SOPS_AGE_KEY_FILE` names. In the `.sops.yaml` rule that governs the files, only the old recipient is replaced by the new one; other recipients, other rules and comments stay. If that rule also governs files outside the environment, those are rotated too and listed as "outside the environment". The environments they belong to then need the new key as well: replace their `age.key`, or they can no longer decrypt those files.

```bash
foundry secrets rotate --env dev --generate-new-key
foundry secrets rotate --env prod --new-key-file /path/to/new_age.key
foundry secrets rotate --env dev --generate-new-key --files secrets.yaml --files 'packages/*/secrets.yaml'
foundry secrets rotate --env dev --generate-new-key --dry-run
```

**How it works:** the command plans first and refuses (creating nothing) if it cannot decide safely: no old key, a file listing neither the old nor the new key, several keys of the old key file in use. It then stages each re-encrypted file in a temporary directory, checks it (the new key decrypts it to the same content, the old key no longer does), backs up the originals, swaps the files and `.sops.yaml` in, and verifies the result. Any failure restores every file and `.sops.yaml` byte for byte. A file that already lists the new key and not the old one is skipped, so a failed or interrupted run can be repeated: the next run also finishes a `.sops.yaml` rule that was left on the old key.

The output, also with `--dry-run`, lists what still depends on the old key: files whose SOPS data could not be read (broken, unreadable or over 8 MiB), and `.sops.yaml` rules that still name it because they govern other files. The old key file is never deleted or overwritten, and nothing is committed.

`--generate-new-key` writes the key to `~/.infrafoundry/age-keys/<env>-<timestamp>.key` (mode 0600, directory 0700), outside the configuration repository; it refuses a location inside the repository. The key is removed again if the run fails and everything was restored.

`--files` globs are relative to the environment directory. Files left behind are listed as still encrypted for the old key, with the command that finishes the job.

**After a rotation:** make the new key the one the environment uses (copy it to `envs/<env>/age.key` after archiving the old one, or point `SOPS_AGE_KEY_FILE` at it), review and commit the changed files, test a decryption, and distribute the new key. The old key still decrypts the old git history, so after a key compromise the secrets themselves must be changed as well.

**Options:** `-e/--env TEXT` (required), `--new-key-file PATH`, `--generate-new-key`, `--files TEXT` (repeatable), `--no-verify` (skips the decrypt checks; the recipient checks always run), `--no-backup` (delete the backup after success), `--dry-run`

### `secrets host-keys`

Record the SSH host keys that blueprint scripts pin for the VMs and OCI instances they build
(see [SSH Host Keys](../configuration/infrastructure-packages.md#ssh-host-keys)). For each VM or
instance that sets `ssh_host_key`, it writes `variables.ssh_host_keys.<name>` into the package's SOPS
`secrets.yaml`, or, with `secret_store: bitwarden`, into the vault item
`<item_prefix><env>/ssh-host-key/<name>` (see
[Storing generated secrets](../configuration/secrets-vaultwarden.md#storing-generated-secrets)).
With a vault store two packages that declare the same resource name are refused:

- a VM that is not deployed gets a generated key pair, which cloud-init installs at first boot;
- a deployed VM is pinned: the key it presents now is recorded (scanned from the package's
  jumphost when one is set, otherwise from the local host; for OCI the tailnet name
  `<node>.<tailnet>`) and the VM is not changed;
- a VM with a recorded key is skipped, and a VM that is being created, deleted or in error is
  refused.

It also records the ed25519 host key of every OpenWrt device declared under
`provider_settings.openwrt` in the environment's `secrets.yaml`, under
`ssh_host_keys.openwrt.<device>` (`openwrt` for a flat configuration; with a vault store, the item
`<item_prefix><env>/ssh-host-key/openwrt/<device>`), scanned from this machine
(trust on first use). A recorded device is skipped unless named in `--regenerate`, `--dry-run`
prints `would pin`, `--package` skips devices, and an unreachable device prints `failed` and exits
non-zero (see [OpenWrt: SSH host keys](../providers/openwrt.md#ssh-host-keys)). Every scan runs
twice, a few seconds apart, and the key is recorded only when both agree; a device that is still
booting can present a temporary key, so a differing pair fails and is retried later.

It prints one line per VM with a fingerprint, never a key, and exits non-zero on a refusal or
error. A VM pinned while deployed records only its public key, so before rebuilding it,
destroy it, run `--regenerate <vm>`, then apply; `infra plan` and `infra apply` stop before
creating such a VM until then. Run it before the first apply and once after upgrading a package that now sets
`ssh_host_key`; until then `infra plan` fails.

```bash
foundry secrets host-keys --env dev
foundry secrets host-keys --env dev --dry-run
foundry secrets host-keys --env dev --package proxmox/aiqum
foundry secrets host-keys --env dev --package oci/k3s-cluster
foundry secrets host-keys --env dev --regenerate aiqum-01
foundry secrets host-keys --env dev --regenerate office   # re-pin an OpenWrt device
```

**Options:** `-e/--env TEXT` (required), `--package TEXT` (repeatable; package path or name), `--regenerate TEXT` (repeatable; replaces the key of a VM that is not deployed; for a VM pinned while deployed, run it after the destroy and before the rebuild; for an OpenWrt device, scans and replaces its key), `--dry-run`

### `secrets migrate`

Move the generated secrets still in SOPS into the secret backend selected by `secret_store` in
`settings.yaml`: package certificates (`variables.acme_certificates`) and VM host keys
(`variables.ssh_host_keys`), and the environment's ACME accounts (`acme.accounts`) and OpenWrt device
keys (`ssh_host_keys.openwrt`). Each vault item is written, read back and compared before its SOPS
entry is removed with `sops unset`. Nothing is reissued or regenerated, and values are never
printed. See
[Moving existing entries](../configuration/secrets-vaultwarden.md#moving-existing-entries).

- A vault item equal to the SOPS entry only has the SOPS entry removed, so a rerun is safe.
- A different vault item is a `conflict`: nothing changes for that entry.
- A name that two packages declare is `refused` for both.
- It fails with a message when `secret_store` is unset or `sops`.
- It exits non-zero on any `failed`, `conflict` or `refused` entry. Commit the config repo afterwards.

```bash
foundry secrets migrate --env prod --dry-run
foundry secrets migrate --env prod
```

**Options:** `-e/--env TEXT` (required), `--dry-run`

### `secrets set`

Set one string value in a SOPS-encrypted file of an environment, validate it and commit it. `FILE`
and `KEY_PATH` work as for [`config set`](#config-set), but the value is never an argument: it is
read from a hidden prompt (asked twice) on a terminal, or from stdin when piped, with one trailing
newline removed. It is stored as a string (`0123` and `true` stay strings), and it is never printed,
logged or put in a commit message. Only encrypted bytes reach the disk.

- It refuses a file that is not encrypted (use `config set`) and an empty value.
- The checks, rollback and commit are those of `config set`; the file's encrypted bytes are
  restored on a failure.
- `--dry-run` runs the checks without reading a value.

**Backend reference.** With `secret://<backend>/<key>` instead of `FILE KEY_PATH`, one field of an
item in a writable secret backend is set (today `bitwarden`; see
[Setting one field from the CLI](../configuration/secrets-vaultwarden.md#setting-one-field-from-the-cli)).
A `KEY_PATH` next to a `secret://` reference is a usage error, as is a missing `KEY_PATH` for a file.
The value is read as above. The command refuses an unconfigured or read-only backend (`env`,
`sops`, `file`) before reading a value, writes the one field, reads it back and compares it.
Nothing is committed: the config repository is unchanged and the backend's item history is the
record. A URI that no plain YAML file of the environment references prints a warning and is still
written. `--dry-run` reports whether the item and field exist and reads and writes no value.
`--no-commit` is accepted and ignored.

A missing item is refused unless `--create` is given. It then creates the item as a Login holding
the one field, in the configured organization and collection (see
[Creating a missing item](../configuration/secrets-vaultwarden.md#creating-a-missing-item)).
`--dry-run --create` says the item would be created. `--create` with `FILE KEY_PATH`, or on a
backend that cannot create items, is an error.

```bash
foundry secrets set --env test secrets.yaml variables.admin_password
printf '%s' "$TOKEN" | foundry secrets set --env test pkg/secrets.yaml variables.api_token
printf '%s' "$VALUE" | foundry secrets set --env test secret://bitwarden/app-db/password
printf '%s' "$VALUE" | foundry secrets set --env test secret://bitwarden/app/secret_key --create
```

**Options:** `-e/--env TEXT` (required), `--no-commit`, `--dry-run`, `--create`

---

## Policy Group (`foundry policy`)

### `policy list`

List available infrastructure policies.

```bash
foundry policy list
foundry policy list --env prod
```

**Options:** `-e/--env TEXT`

---

## Health Group (`foundry health`)

Read-only checks that record whether each provider instance is reachable and accepts its
credentials. Nothing is changed on any device. See [Health Checks](health-checks.md) for the
statuses, transient devices, locking and the JSON shape.

### `health check`

```bash
foundry health check --env prod
foundry health check --env prod --checks connectivity --json
foundry health check --env prod --due-only --unattended
```

**Options:** `-e/--env TEXT` (required), `--checks TEXT` (comma-separated, default all),
`--due-only` (run only the checks whose `health.checks.<name>.interval` has elapsed),
`--unattended` (fail at once instead of prompting for a passphrase or an unlock), `--json`.
Status changes go to the `health.notify` notifiers unless a `health.mute` rule applies. Exits 1
when a check fails or a notification could not be delivered, 2 for an unknown check name.

### `health status`

```bash
foundry health status --env prod
foundry health status --env prod --history 20 --json
```

**Options:** `-e/--env TEXT` (required), `--json`, `--history INTEGER` (at least 1). Reads the
state database only.

---

## Deps Group (`foundry deps`)

Blueprints declare the Python packages and Ansible collections they need in a `requirements:`
block; see [Configuration Blueprints — The `requirements:` Block](../configuration/blueprints.md#the-requirements-block).
Both commands cover the blueprints used by the packages in scope: the whole environment, narrowed
by `--package`, `--provider` or `--resource`, as in `infra plan`. With `--resource`, only the
blueprints whose packages declare a named resource are checked.

### `deps check`

Report each requirement, what is installed and which blueprints need it. Runs the same check as
the preflight in `infra plan`, `apply` and `destroy`. Exits 1 when any requirement is unmet.

```bash
foundry deps check --env prod
foundry deps check --env prod --package ontap-cluster
```

**Options:** `-e/--env TEXT` (required), `-p/--package TEXT`, `-P/--provider TEXT` (repeatable;
mutually exclusive with `--package`), `-r/--resource TEXT` (repeatable)

### `deps sync`

Install the unmet requirements, then check again. Python packages are installed with
`uv pip install --python <interpreter>` into the interpreter running `foundry`; Ansible
collections with `ansible-galaxy collection install --upgrade`, from the blueprint's
requirements file. Every tool is located before anything runs, so a missing `uv` or
`ansible-galaxy` changes nothing. A failed install is error `IF-PACKAGE-003`.

```bash
foundry deps sync --env prod --dry-run   # print the commands only
foundry deps sync --env prod
```

**Options:** `-e/--env TEXT` (required), `-p/--package TEXT`, `-P/--provider TEXT` (repeatable;
mutually exclusive with `--package`), `-r/--resource TEXT` (repeatable), `--dry-run`

`uv sync` removes packages that are not in `uv.lock`, including these, unless run with
`--inexact`. Re-run `deps sync` after it.

---

## Configuration Details

- **State:** InfraFoundry DB at `~/.infrafoundry/state.db` (unless overridden); Terraform state under `generated/{env}/terraform/{provider}`.
- **Generated artifacts:** `generated/{env}/{terraform|ansible}/{provider}`; always reproducible from YAML.

## Full Command Tree

```
foundry
+-- doctor [--format text|json]
+-- completion
|   +-- bash
|   +-- zsh
|   +-- fish
|   +-- uninstall
+-- config
|   +-- doctor [--format text|json] [--deep]
|   +-- envs [--format text|json]
|   +-- diff --env-a <env1> --env-b <env2> [-p provider] [-v]
|   +-- show -e <env> [-p provider] [-t type] [-r resource] [--format] [--settings-only]
|   +-- create <name> [--from <env>] [-d desc] [-f]
|   +-- new
|   |   +-- create <blueprint> <target-dir>
|   +-- migrate -e <env> -p <provider> -c <component> [-i interfaces] [--dry-run]
|   +-- schema
|       +-- export [-o path]
|       +-- list
|       +-- show <name> [--format json|yaml]
+-- provider
|   +-- <provider-name>        (discovered via infrafoundry.providers entry points)
|       +-- ...                (subcommands contributed by each provider)
|   +-- proxmox
|       +-- dump -e <env> -o <file.json> [--timeout <seconds>]
|       +-- export -e <env> -o <dir> [--node] [--resource-type]
+-- infra
|   +-- doctor -e <env> [-r resource] [-v]
|   +-- plan -e <env> [--dry-run] [-r resource] [-p package] [--enforce-policies]
|   +-- apply -e <env> [--auto-approve] [-r resource] [-p package] [--enforce-policies] [--parallel] [--max-workers] [--lock-timeout] [--lock-ttl]
|   +-- destroy -e <env> [--auto-approve] [-r resource] [-p package] [--enforce-policies] [--allow-aiqum-leftover] [--lock-timeout] [--lock-ttl]
|   +-- drift
|   |   +-- detect -e <env>
|   |   +-- remediate -e <env> [--auto-approve] [--dry-run] [--max-changes] [--max-add] [--max-change] [--max-destroy]
|   |   +-- history [-e env] [-n limit]
|   +-- deployed -e <env> [--format text|json]
|   +-- history [-e env] [-c command] [-s status] [-n limit] [--exclude-dry-runs] [--format text|json]
|   +-- list -e <env> [--format text|json]
|   +-- move-package -e <env> -p <package> --to-env <env> [--create-env] [--dry-run]
|   +-- analyze
|   |   +-- dependencies -e <env> [-r resource] [--format list|mermaid]
|   |   +-- impact -e <env> -r <resource>
|   |   +-- graph -e <env> [-f mermaid]
|   +-- rollback
|   |   +-- list -e <env> [-l limit]
|   |   +-- to <deployment-id> [--auto-approve]
|   +-- security -e <env> [-s severity] [--skip-check] [-o table|json] [--timeout]
|   +-- test -e <env> [-t test] [-o table|json] [-v]
|   +-- status -e <env>
|   +-- reset -e <env> -p <provider> -c <component> [--auto-approve]
|   +-- unlock [-e env] [--force] [--yes] [--list]
+-- state
|   +-- init
|   +-- list -e <env> [-p provider] [-t type] [--format text|json]
|   +-- resources [-e env] [-p provider] [-t type] [-s state]
|   +-- backup [-o dir] [-g]
|   +-- backend
|   |   +-- validate -e <env>
|   |   +-- migrate -e <env> [--from backend] [--to backend] [-P provider] [--dry-run] [--auto-approve]
|   +-- audit
|       +-- list [-e env] [-u user] [-a action] [--since] [--until] [-n limit] [--format text|json]
|       +-- export -o <file> [-f json|csv] [-e env] [-u user] [-a action] [--since] [--until]
|       +-- verify <entry-id>
+-- secrets
|   +-- init [--key-file]
|   +-- encrypt <file>
|   +-- decrypt <file>
|   +-- rotate -e <env> [--new-key-file | --generate-new-key] [--files] [--no-verify] [--no-backup] [--dry-run]
+-- policy
|   +-- list [-e env]
+-- deps
    +-- check -e <env> [-p package | -P provider]
    +-- sync -e <env> [-p package | -P provider] [--dry-run]
+-- health
    +-- check -e <env> [--checks names] [--json]
    +-- status -e <env> [--history N] [--json]
```

## Related Documentation

- [Configuration Guide](../configuration/overview.md)
- [Validation and Pre-Flight Checks](validation.md)
- [Policy Configuration Guide](../configuration/policy-configuration.md)
- [State Management](../architecture/state-management.md)
- [Per-Environment Credentials](../configuration/per-environment-credentials.md)

## Troubleshooting

- **Symptom:** Missing configs. **Fix:** Set `--config-dir` or `INFRAFOUNDRY_CONFIG_REPO`; ensure `envs/{env}` exists.
- **Symptom:** Commands fail due to missing secrets/snippets. **Fix:** Enable `--strict-mode` to surface early, or allow missing during development; ensure SOPS keys are available.
- **Symptom:** Unexpected resource lists. **Fix:** Use `foundry infra list` (YAML-defined packages) vs `foundry state resources` (state DB tracked resources) to differentiate declared vs tracked resources.
- **Symptom:** `config envs` shows FS-ONLY or DB-ONLY. **Fix:** Run `foundry config doctor --deep` for a detailed consistency report. FS-ONLY means the environment directory exists but is not tracked in the state database (run `foundry infra plan` to populate). DB-ONLY means the state database has records for an environment whose config directory has been removed.
- **Symptom:** Rollback refuses with "The configuration repository is at ... but deployment N was applied at ...". **Fix:** Run the `git checkout <commit>` the message names in the configuration repository, then run the rollback again. If it says there are uncommitted changes, commit or discard them. Deployments made before commits were recorded have no commit to check out; the command asks for confirmation instead.
- **Symptom:** Rollback fails with "deployment not found". **Fix:** Use `foundry infra history` or `foundry infra rollback list --env <env>` to verify deployment ID exists and has rollback data available.
- **Symptom:** State backup skips database file. **Fix:** Ensure using SQLite backend (default); PostgreSQL and other remote databases cannot be backed up via file copy.
- **Symptom:** `config diff` shows no differences but configs look different. **Fix:** Check if provider filtering is hiding changes; remove `--provider` flag to see all differences.
- **Symptom:** `infra analyze` shows unexpected results. **Fix:** Ensure resources are loaded from YAML; check `get_dependencies()` implementation in provider.
- **Symptom:** `infra reset` fails or doesn't clean properly. **Fix:** Verify provider and component names are correct; currently only supports OPNsense Kea components (kea/dhcpv4, kea/dhcpv6, kea/dhcp).
- **Symptom:** `provider proxmox export` or `provider proxmox dump` fails to connect. **Fix:** Verify environment credentials in `settings.yaml`; ensure the PVE API is reachable and the token has read permissions. For a slow cluster, increase `--timeout` on `dump`.

---

Last updated: 2026-04-13 GMT


---
[Back to Table of Contents](../index.md)
