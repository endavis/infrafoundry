---
title: "State Management"
description: "How Terraform state, the InfraFoundry state database and generated configs are kept and isolated"
audience:
  - contributors
tags:
  - architecture
---

# State Management in InfraFoundry

## Overview

InfraFoundry manages three artifacts: Terraform state, the InfraFoundry state database, and generated configs. Keeping them isolated per environment/provider and backing them up correctly prevents cross-env drift and data loss.

## Audience and Prerequisites

- **Audience:** Operators and platform engineers running plan/apply across multiple environments.
- **Prereqs:** Access to config and generated directories, Terraform/Ansible CLIs for inspection, and (optionally) a PostgreSQL instance for shared InfraFoundry state.

## When to Use This

- Deciding between local vs remote Terraform state backends.
- Migrating InfraFoundry state from SQLite to PostgreSQL for multi-user teams.
- Running InfraFoundry from more than one controller; see [Multiple Controllers](../guides/multiple-controllers.md).
- Auditing, backing up, or restoring state artifacts.

## Quick Start

1. Use default local state for dev:
   ```bash
   foundry infra plan --env dev
   foundry infra apply --env dev
   ```
   Terraform state is in `generated/{env}/terraform/{provider}/.terraform/terraform.tfstate`; InfraFoundry state is `~/.infrafoundry/state.db`.
2. Configure remote backends (example S3 + DynamoDB locking):
   ```bash
   export INFRAFOUNDRY_TF_BACKEND=s3
   export INFRAFOUNDRY_TF_BACKEND_BUCKET=my-tf-state
   export INFRAFOUNDRY_TF_BACKEND_REGION=us-east-1
   export INFRAFOUNDRY_TF_BACKEND_DYNAMODB_TABLE=terraform-locks
   ```
3. Use PostgreSQL for InfraFoundry state (multi-user):
   ```bash
   export INFRAFOUNDRY_STATE_BACKEND=postgresql
   export INFRAFOUNDRY_STATE_CONNECTION=postgresql+psycopg://user:password@db.example.com:5432/infrafoundry
   ```
   Needs `infrafoundry[postgres]` (psycopg 3). To bring existing history along, see
   [Moving the State Database to PostgreSQL](#moving-the-state-database-to-postgresql).

## Configuration Details

- **Terraform state:**
  - Path: `generated/{env}/terraform/{provider}/.terraform/terraform.tfstate` (local backend).
  - Scope: per-environment, per-provider.
  - Backends: local (default) or remote (S3, GCS, Azure, PostgreSQL, Terraform Cloud). Configure via `backend` field in `settings.yaml`.
- **InfraFoundry state DB:**
  - Path: `~/.infrafoundry/state.db` (SQLite default).
  - Custom location: set `INFRAFOUNDRY_STATE_HOME=/custom/path` to override default state directory.
  - Scope: global across environments.
  - Backend: set `INFRAFOUNDRY_STATE_BACKEND=postgresql` and `INFRAFOUNDRY_STATE_CONNECTION=postgresql+psycopg://<user>:<password>@<host>:<port>/<database>` for team/shared use. Every command reads `INFRAFOUNDRY_STATE_CONNECTION` when it is set; install `infrafoundry[postgres]` first (a plain `postgresql://` URL needs psycopg2, which is not installed).
  - Connection pool (non-SQLite backends only; SQLite gets no pool arguments):
    `INFRAFOUNDRY_STATE_POOL_SIZE` (default `5`), `INFRAFOUNDRY_STATE_MAX_OVERFLOW` (default `10`)
    and `INFRAFOUNDRY_STATE_POOL_RECYCLE` in seconds (default `1800`). Connections are also
    pre-pinged before use. A non-integer or negative value logs a warning and uses the default.
  - Schema: created and upgraded at initialization. Missing tables come from `create_all`; missing
    indexes, including the composite `(environment, provider, name)` on `resources` and
    `(environment, started_at)` on `deployments`, are added to existing SQLite or PostgreSQL
    databases automatically. There is no migration tool, and old indexes are never dropped.
- **Generated configs:**
  - Path: `generated/{env}/{terraform|ansible}/{provider}/`.
  - Git-ignored, reproducible from YAML; clean up safely between runs if needed.
- **Environment isolation:** Each env has its own `generated/{env}` subtree to avoid cross-env collisions.
- **Locking:** Use remote backends with locking (e.g., S3 + DynamoDB) for concurrent access; local state is single-writer.

## Deployment and Resource Lifecycle

InfraFoundry tracks deployments and resources through well-defined state transitions:

### Deployment Status

**DeploymentStatus** - Tracks the overall status of a deployment operation:

| Status | Description | Transitions From |
|--------|-------------|-----------------|
| `PLANNED` | Deployment plan created, not yet started | Initial state |
| `IN_PROGRESS` | Deployment actively running | PLANNED |
| `COMPLETED` | Deployment finished successfully | IN_PROGRESS |
| `FAILED` | Deployment encountered errors | IN_PROGRESS |
| `ROLLED_BACK` | Deployment was rolled back to previous state | COMPLETED, FAILED |

**Typical flow:** `PLANNED` → `IN_PROGRESS` → `COMPLETED` or `FAILED` → (optionally) `ROLLED_BACK`

**Configuration commit.** `infra apply` stores the configuration repository's HEAD commit in the deployment's `commit_sha` (empty when `envs/<env>` has uncommitted changes, untracked files that git does not ignore included, or there is no git repository). `infra rollback to <id>` requires the configuration to be checked out at that commit. A rollback is recorded as one `apply` row, whose metadata carries `rollback: true` and `rollback_from: <id>`, so its status matches the apply that ran.

### Resource State

**ResourceState** - Tracks individual resource lifecycle:

| State | Description | Transitions From |
|-------|-------------|-----------------|
| `PLANNED` | Resource planned but not yet created | Initial state |
| `CREATING` | Resource actively being provisioned | PLANNED |
| `ACTIVE` | Resource successfully created and operational | CREATING, UPDATING |
| `UPDATING` | Resource being modified | ACTIVE |
| `DELETING` | Resource being destroyed | ACTIVE, ERROR |
| `DELETED` | Resource successfully removed | DELETING |
| `ERROR` | Resource operation failed | CREATING, UPDATING, DELETING |

**Typical flows:**
- **Creation:** `PLANNED` → `CREATING` → `ACTIVE`
- **Update:** `ACTIVE` → `UPDATING` → `ACTIVE`
- **Deletion:** `ACTIVE` → `DELETING` → `DELETED`
- **Failed deletion:** `ACTIVE` → `DELETING` → `ERROR` (the runner failed or the resource remained in state)
- **Error recovery:** Any state → `ERROR` → (manual intervention) → resumed state

### Querying State

```bash
# View deployment status and history
foundry infra history --env prod
foundry infra status --env dev

# View resource states from database
foundry state resources --env prod --state ACTIVE
foundry state resources --env prod --state ERROR
```

### Pruning Stale Environments

`config doctor` reports state-db-only environments (rows in the state database with no environment in the config repo). Remove one with `foundry state prune`:

```bash
foundry state prune --env old-env --dry-run   # row counts per table
foundry state prune --env old-env             # backup, confirm, delete
```

It deletes the environment's resources, dependencies, deployments, events, locks and health check results in one transaction (`StateManager.prune_environment`, [ADR-0007](../decisions/0007-repository-pattern-for-state.md)), keeps the audit trail, and records a `state_pruned` audit entry. With `--provider <id>` (repeatable) it removes only those providers' resources, the dependencies touching them and the deployment events stamped with them and their health check results (`StateManager.prune_providers`; the engine's `*` crash rows go only with a whole-environment prune); deployments and locks stay, and an instance id such as `opnsense@fw-b` matches only itself. See the [CLI reference](../usage/cli-reference.md#state-prune) for the guards and options.

### What Is Stored

A resource row holds the resource's configuration as `core/stored_config.py` builds it: a leaf
that holds a value from the owning package's `secrets.yaml` is stored as `<package-secret>`, and
the fields later runs read to find the object stay as they are. The rule and its limits are in
[What the State Database Stores](../configuration/infrastructure-packages.md#what-the-state-database-stores).
A deployment's rollback snapshot lists provider, type and name of each resource and no
configuration, because `infra rollback to` applies the checked-out configuration. Snapshots
written by earlier versions still hold a `config` per resource; `infra rollback list` and
`rollback to` read both. `state reconcile` copies the stored configuration unchanged, markers
included.

Rows written by earlier versions keep their content until the resource is applied again. To
clean them up:

1. Run a full `foundry infra apply --env <env>`, which appends new rows for the declared resources.
2. Preview with `foundry state prune-history --env <env> --keep-days 0 --keep-rollback-points 0 --dry-run`.
3. Run it again without `--dry-run`. Add `--vacuum` on SQLite.
4. Once the result is checked, remove the backup it made and any older backups of the database.

This also removes the environment's earlier history and rollback points. A row the prune must
keep is replaced only by a later apply of that resource.

### Limiting the History Kept

The state database only grows: resource rows, deployments, events, audit entries and health results are appended. `foundry state prune-history --keep-days 90 [--env prod] [--dry-run]` deletes old rows that nothing reads (`StateManager.prune_history`, [ADR-0007](../decisions/0007-repository-pattern-for-state.md)) and never runs by itself. It keeps the newest row of every resource and what the managed set, `state reconcile` and `infra deployed` read, deployments that hold a lock, run or back a rollback point, pending `on_create` and reload ledger rows, and the newest health result per target. The audit trail is kept unless `--include-audit` is given; its entries have per-entry checksums, so removing old ones does not break `state audit verify`. It holds the lock of every affected environment while it backs up and deletes, in one transaction. On SQLite, `--vacuum` shrinks the file afterwards. See the [CLI reference](../usage/cli-reference.md#state-prune-history) for the full list of what stays.

### Renaming an Environment

After renaming an environment in the config repo, carry its history over with `foundry state rename-env --env old-env --to-env new-env`. It updates the `environment` column of resources, deployments, locks and health check results, and the `environment` key in each deployment's rollback snapshot, in one transaction (`StateManager.rename_environment`, [ADR-0007](../decisions/0007-repository-pattern-for-state.md)), then moves `generated/old-env` and records a `state_env_renamed` audit entry. Audit entries keep the old name. See the [CLI reference](../usage/cli-reference.md#state-rename-env) for the guards and options.

### Moving the State Database to PostgreSQL

`foundry state copy-db --to <url>` copies every table of the current state database, with its
ids, into another backend (normally SQLite to PostgreSQL) and verifies the copy. The current
database is only read. The command never switches backends: it prints the variables to set.
Design: [ADR-0048](../decisions/0048-state-database-moves-between-backends-by-a-core-copy-command.md).

1. Install the driver: `pip install 'infrafoundry[postgres]'` (psycopg 3). Use `postgresql+psycopg://` URLs.
2. Create an empty database and a role for it. Set `timezone = 'UTC'` on the database or role:
   the models write timezone-aware UTC values into timezone-less columns, and a server in another
   time zone could store later rows in local time.
3. Preview: `foundry state copy-db --to postgresql+psycopg://user:password@db.example.com:5432/infrafoundry --dry-run`
   lists per-table row counts and any value too long for the PostgreSQL schema. To keep the
   password off the command line, set `INFRAFOUNDRY_STATE_COPY_TO` instead of `--to`.
4. Copy: the same command without `--dry-run`. The copy runs in one transaction, so the target
   ends up complete or untouched. A non-empty target is refused; `--force` empties it first,
   inside the same transaction.
5. Verification: row counts per table must match, and every audit entry is re-checked on the
   target. Entries that already failed on the source (for example without a checksum) are
   warnings; entries failing only on the target stop the command.
6. Switch by setting the printed `INFRAFOUNDRY_STATE_BACKEND` and `INFRAFOUNDRY_STATE_CONNECTION`
   (with the real password; output always masks it).

Locks: the command refuses while any unexpired deployment lock exists in the source. Source
tables the current models do not know are reported and skipped; columns missing in an older
source file are left to the target defaults.

### Password from a SOPS Secret

Keep the PostgreSQL password out of the URL and out of the environment:

```bash
export INFRAFOUNDRY_STATE_CONNECTION=postgresql+psycopg://infrafoundry@db.example.com:5432/infrafoundry
export INFRAFOUNDRY_STATE_PASSWORD_SECRET=secrets/state.yaml#postgres.app_password
```

- Format: `<path relative to the config repository>#<dotted.key>`. The file is SOPS-encrypted; the key is looked up in the decrypted data. An absolute path, `..` or a symlink leaving the config repository is refused.
- The config repository is `INFRAFOUNDRY_CONFIG_REPO`, else the current directory. `--config-dir` does not export that variable, so set it (or run from the config repository) when you rely on this setting.
- Decryption uses `SOPS_AGE_KEY_FILE`, which defaults to the config repository's `secrets/age.key` with or without direnv; see [Direnv](../getting-started/direnv.md#sops-age-key).
- Precedence: a password in the URL, then this secret, then libpq (`~/.pgpass`). SQLite and an unset setting change nothing.
- The password is held in memory only. It is never logged, printed or written to disk, and errors name the setting and reference, not the value or the provider's message.
- `foundry state copy-db --to <url>` applies the same setting to a target URL without a password.

### Reconciling Stale Planned Rows

Plans written before #1417 left `PLANNED` rows over deployed resources, so `infra deployed` showed them as `planned`. `foundry state reconcile --env prod` appends a fresh `ACTIVE` row for each such resource under one `reconcile` deployment, in one transaction (`StateManager.reconcile_planned`, [ADR-0007](../decisions/0007-repository-pattern-for-state.md)). It appends rather than deletes, keeping the `resources` table append-only ([ADR-0018](../decisions/0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md)), and records a `state_reconciled` audit entry. See the [CLI reference](../usage/cli-reference.md#state-reconcile) for the selection rule and options.

### Empty Terraform State with Recorded Resources

`infra plan` and `infra apply` compare the two states before Terraform plans anything. When `terraform state list` shows no resources (data sources do not count) while the state database holds `ACTIVE` rows of that provider whose `resource` blocks the generated `.tf` files declare, the run stops with [IF-STATE-006](../reference/errors.md#if-state-006-terraform-state-empty) for that provider (#2028). Otherwise the plan would propose to create everything again.

- A row counts only when its type maps to Terraform types, a declared block of such a type carries its name, and no `import` block targets that block. Resources managed without Terraform (direct-API providers, scaffolds without `resource` blocks) never count. A resource removed from the YAML is not counted either; the check misses a refusal rather than raise a false one.
- The check reuses the `state list` call the run already makes. `No state file was found!` from an empty remote state counts as empty. Any other `state list` failure means the state is unknown, and the run carries on as before.
- A filtered run counts only the filtered rows. `infra destroy` is never refused. `infra drift detect` reports the provider as not checked.
- A successful unfiltered apply records the rows it deleted (no block declares them any more) as `DELETED`, so a stale `ACTIVE` row does not refuse a later run.

To carry on, restore the state, or when the resources are really gone clear their records: `foundry state prune --env <env> --provider <id> --dry-run`, then the same with `--force`. `state reconcile` is not a way out: it appends `ACTIVE` rows. See [ADR-0025](../decisions/0025-remote-state-locations-are-derived-per-provider-when-several-share-an-environment.md) for the remote state locations that can move.

### Health Check Results

`foundry health check` appends its results to the `health_check_results` table: run id, environment, check, provider, resource, status, an `expected` flag, a scrubbed message and the check time. The table is append-only apart from `state prune-history`, and is created, with its index, by `StateManager.initialize()` on an existing SQLite or PostgreSQL database, so no migration tool is involved. `status` is a plain string rather than a database enum, so a new status never changes the schema. `state prune` deletes an environment's rows (or one provider's, matched exactly) and `state rename-env` rewrites their `environment` (#1874); `state prune-history` deletes old rows beyond the newest result per target; these are the only writes besides appending. See [Health Checks](../usage/health-checks.md) and [ADR-0052](../decisions/0052-health-checks-are-read-only-checks-recorded-in-a-state-table.md).

## Backend Configuration

InfraFoundry supports multiple Terraform backend types for state storage and locking. Configure backends per-environment in `settings.yaml` to enable team collaboration and state locking.

### Supported Backend Types

| Backend | Locking | Use Case | Configuration Complexity |
|---------|---------|----------|-------------------------|
| **Local** | ❌ No | Single-user, development | Simple (default) |
| **AWS S3** | ✅ Yes (lock file or DynamoDB) | Team collaboration, AWS environments | Medium |
| **Google Cloud Storage** | ✅ Yes (native) | Team collaboration, GCP environments | Medium |
| **Azure Blob Storage** | ✅ Yes (native) | Team collaboration, Azure environments | Medium |
| **PostgreSQL** | ✅ Yes (native) | Team collaboration, any environment | Medium |
| **Terraform Cloud** | ✅ Yes (native) | Team collaboration, managed service | Low |

### Backend Configuration Structure

Add the `backend` field to your environment's `settings.yaml`:

```yaml
# envs/prod/settings.yaml
backend:
  type: s3  # or gcs, azurerm, postgres, remote, local
  s3:       # Backend-specific configuration
    bucket: my-terraform-state
    key: prod/terraform.tfstate
    region: us-east-1
    use_lockfile: true  # S3 lock file (Terraform 1.10+)
    encrypt: true
```

### Backend-Specific Configuration

**AWS S3 Backend:**
```yaml
backend:
  type: s3
  s3:
    bucket: my-terraform-state           # Required
    key: terraform.tfstate                # Default: terraform.tfstate
    region: us-east-1                     # Required
    use_lockfile: true                    # Recommended: S3 lock file (Terraform 1.10+)
    dynamodb_table: terraform-locks       # Legacy; deprecated in Terraform, may be set with use_lockfile while migrating
    encrypt: true                         # Default: true
    kms_key_id: arn:aws:kms:...          # Optional
    profile: production                   # Optional
    role_arn: arn:aws:iam:...            # Optional
```

**Google Cloud Storage Backend:**
```yaml
backend:
  type: gcs
  gcs:
    bucket: my-tf-state-bucket           # Required
    prefix: terraform/state               # Default: terraform/state
    credentials: /path/to/key.json       # Optional (uses default credentials if omitted)
    encryption_key: base64-key           # Optional
```

**Azure Blob Storage Backend:**
```yaml
backend:
  type: azurerm
  azurerm:
    resource_group_name: my-rg           # Required
    storage_account_name: mystorageacct  # Required
    container_name: tfstate              # Required
    key: terraform.tfstate                # Default: terraform.tfstate
    access_key: secret-key               # Optional
    sas_token: sas-token                 # Optional
    use_azuread_auth: false              # Default: false
```

**PostgreSQL Backend:**
```yaml
backend:
  type: postgres
  postgres:
    conn_str: postgres://user:pass@db.example.com:5432/terraform  # Required
    schema_name: terraform_remote_state                            # Default: terraform_remote_state
    skip_schema_creation: false                                    # Default: false
```

**Terraform Cloud Backend:**
```yaml
backend:
  type: remote
  remote:
    organization: my-org                 # Required
    hostname: app.terraform.io           # Optional (for Terraform Enterprise)
    token: terraform-cloud-token         # Optional (can use TF_TOKEN_* env var)
    workspaces:
      name: prod-infrastructure          # Use 'name' for single workspace
      # OR
      prefix: prod-                      # Use 'prefix' for multiple workspaces
```

### Generated Backend Configuration

When backend is configured, InfraFoundry generates `backend.tf` for each provider:

```hcl
# generated/prod/terraform/proxmox/backend.tf
# Terraform Backend Configuration
# Generated by InfraFoundry
# Backend Type: s3
# State Locking: Enabled

terraform {
  backend "s3" {
    bucket         = "my-terraform-state"
    key            = "prod/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    use_lockfile   = true
  }
}
```

### Several Providers in One Environment

Backend settings are one per environment, but each provider renders its own `backend.tf`. To keep
their remote states apart, InfraFoundry derives the location per provider
([ADR-0025](../decisions/0025-remote-state-locations-are-derived-per-provider-when-several-share-an-environment.md)):

1. **One provider renders a backend:** the configured location is used as written.
2. **Two or more render one:** each gets its provider id (for example `opnsense@fw-b`) in the location.
3. **Pin:** `backend.bare_key_provider` names the one provider that keeps the configured location. It must be a provider with resources in the environment.
4. **Placeholder:** a `{provider}` token in the location field replaces the automatic rule, for single and multi-provider environments alike.
5. **Local backend:** untouched.

| Backend | Field | Automatic location for `opnsense@fw-b` |
| :--- | :--- | :--- |
| `s3`, `azurerm` | `key` | `infra/dev/terraform.tfstate` becomes `infra/dev/opnsense@fw-b/terraform.tfstate` |
| `gcs` | `prefix` | `infra/dev/` becomes `infra/dev/opnsense@fw-b` |
| `remote` | `workspaces.name` | `dev` becomes `dev-opnsense-fw-b` |
| `remote` | `workspaces.prefix` | `infra-` becomes `infra-opnsense-fw-b-` |
| `postgres` | `schema_name` | `tf` becomes `tf_opnsense_fw_b` |

The set of providers comes from the environment's configured resources, so `infra plan -P x` renders
the same location as a full plan. Adding a second provider therefore moves the first provider's
location. In any multi-provider environment set `bare_key_provider` or use `{provider}` for a stable
location.

Nothing moves existing state. The run warns once per provider, and only when that provider's working
directory (`generated/<env>/terraform/<provider>/`) already uses remote state at the configured
(bare) location, which the derived location would leave behind. A provider that still holds local
state, was never initialised or already sits at the derived location gets no warning;
`foundry state backend migrate` moves local state straight to the derived location (see
[Migrating Local State to a Remote Backend](#migrating-local-state-to-a-remote-backend)). To keep
state that is already remote, in order of effort:

1. Pin the provider with `bare_key_provider`. Nothing moves.
2. Write `{provider}` into the location field.
3. Move the state by hand: run `terraform init -migrate-state` in
   `generated/<env>/terraform/<provider>/` after `plan`.

```yaml
backend:
  type: s3
  bare_key_provider: opnsense
  s3:
    bucket: example-tfstate
    key: infra/dev/terraform.tfstate
    region: us-east-1
```

The reverse direction warns the same way. When a provider's recorded remote state sits at its
derived location but it now renders the bare one, because it became the only provider of the
environment that renders a backend (its siblings' last resources were removed or moved out with
`infra move-package`) or because `bare_key_provider` newly pins it, the warning names the location
the state sits at. Fix it by writing the `{provider}` form of the derived location into the
location field (for `s3` with a key of `infra/dev/terraform.tfstate`, that is
`infra/dev/{provider}/terraform.tfstate`), dropping `bare_key_provider` when it was the pin, or by
running `terraform init -migrate-state` in `generated/<env>/terraform/<provider>/` after `plan`.

Both warnings read the working directory's recorded backend, so a fresh checkout that was never
initialised gets none, in either direction.

### Migrating Local State to a Remote Backend

`plan`, `apply` and `destroy` refuse to continue when a provider directory has a `backend.tf` but its
Terraform working state is still local and holds resources: `terraform init` would leave that state
behind and the next apply would recreate everything. The error names the migrate command.

To move the state:

1. Add the `backend:` block to `settings.yaml`.
2. Preview: `foundry state backend migrate --env prod --dry-run` lists each provider, its local
   resource count and the remote location it goes to.
3. Run `foundry state backend migrate --env prod` (add `-P <provider>` to limit it, `--auto-approve`
   to skip the prompt). The environment lock is held while it runs.
4. Run `foundry infra plan --env prod`; it should show no changes.

For each provider the command renders `backend.tf` exactly as `infra plan` does, copies
`terraform.tfstate` to `terraform.tfstate.pre-migrate-<UTC timestamp>.backup`, runs
`terraform init -migrate-state -force-copy`, then checks that the remote lists the same resources as
the local file. Only after that check does it remove the local `terraform.tfstate`; the backup stays.
The run stops at the first failure and leaves the remaining providers untouched, with the local state
and the backup of the failed provider in place.

A provider is skipped as "no local state" only when its `terraform.tfstate` is missing or empty. A
state file that holds outputs but no resources is still migrated (with a resource count of 0), since
`terraform init` demands its migration too.

Only local to remote is supported. `--to local` is refused, and a provider already on a remote
backend is skipped; a move between remote locations stays a manual `terraform init -migrate-state`.

### Backend Reconfiguration

InfraFoundry automatically detects backend configuration changes and triggers reconfiguration:

1. **Change Detection:** Compares `backend.tf` with `.terraform/terraform.tfstate`
2. **Automatic Reconfiguration:** Runs `terraform init -reconfigure` when the backend type changes
   and no local state would be left behind
3. **Refusal:** When the local `terraform.tfstate` holds resources, `plan`, `apply` and `destroy`
   fail instead; migrate the state first (see above)

### State Locking

State locking happens at **two** layers in InfraFoundry. Both are needed for
correctness; one does not replace the other.

#### 1. Terraform backend locking

**Why Locking Matters:**
- Prevents concurrent modifications to infrastructure state
- Avoids race conditions in team environments
- Essential for CI/CD pipelines running parallel deployments

**Locking by Backend:**
- **S3:** set `use_lockfile: true` (Terraform 1.10+) or `dynamodb_table`; both may be set during migration; neither gives a warning, not an error
- **GCS, Azure, PostgreSQL, Terraform Cloud:** Built-in locking (no additional configuration)
- **Local:** No locking support (single-user only)

**Verifying Locking:**
```bash
# Backend validation shows locking status
foundry state backend validate --env prod

# Check generated backend.tf
cat generated/prod/terraform/proxmox/backend.tf
```

#### 2. InfraFoundry-level locking

Terraform backend locks only protect the `.tfstate` file. InfraFoundry's own
state DB, event log, and multi-runner workflow sit *outside* that lock, so
concurrent `foundry infra apply --env prod` runs can corrupt the deployment
history, duplicate resource tracking rows, and race on runner execution even
when the Terraform backend is locking correctly.

InfraFoundry therefore wraps every command that changes an environment's state or infrastructure in a second lock, stored in
the `deployment_locks` table in the state DB. The unique constraint on
`environment` is the atomic primitive - exactly one writer wins.

Key behavior:

- **`plan` is not locked.** Preview jobs never queue behind an apply.
- **Which commands lock.** `infra apply`, `destroy`, `rollback to` and `drift remediate` (through `apply`), `infra reset`, `infra move-package` (both environments, in name order; not with `--dry-run`), `state prune`, `state prune-history` (every affected environment), `state rename-env`, `state reconcile` and `state backend migrate` (not with `--dry-run`), `certs issue` and `certs renew`, and the `provider ... upgrade`, `provider kubernetes restore` and `provider kubernetes backup` commands. Read-only commands and commands that edit only the configuration repository (`secrets`, `config`) take none. The full table is in [ADR-0002](../decisions/0002-state-locking.md) (#2046).
- **One holder at a time.** Taking over an expired lock is one conditional update, so of two runs that find the same expired lock only one gets it. A run releases only the row it acquired: if its lock expired and another run took it over, the other run's lock is left alone and a warning is logged.
- **Rollback takes the same lock.** `foundry infra rollback to <id>` holds it from the plan through the confirmation to the apply, and accepts `--lock-timeout` and `--lock-ttl` (#2026).
- **Fail fast by default.** `foundry infra apply --env prod` rejects
  immediately if another run holds the lock. Pass `--lock-timeout <seconds>`
  to wait instead.
- **TTL-based stale recovery.** Locks carry an `expires_at` (default 10
  minutes, tunable via `--lock-ttl <seconds>`). A crashed run stops blocking
  new runs once its lock expires. Live runs are kept alive past the TTL by
  the heartbeat (see below).
- **Holder identity.** Each lock records `user@host:pid` in `locked_by` and a
  timestamp in `acquired_at`.
- **Event emission.** `LOCK_ACQUIRED`, `LOCK_RELEASED`, `LOCK_TIMEOUT`, and
  `LOCK_HEARTBEAT_FAILED` events flow through the existing `EventManager` for
  auditing and notifications.

##### Heartbeat

While `apply` or `destroy` is running, a background daemon thread
auto-extends the lock every `ttl / 3` seconds. With the default TTL of 600 s
the heartbeat fires every ~200 s, giving three chances to refresh before
expiry. This decouples "how long can an apply run" from "how long is a
crashed holder considered dead":

- Long applies (hours) keep their lock indefinitely while the process is
  alive — there is no need to guess a TTL upfront.
- Crashed holders free the lock within the TTL window instead of within an
  hour, so the next run recovers quickly.

If the heartbeat cannot extend the lock (DB hiccup, row taken over after a
previous expiry, etc.), it logs the failure and emits a
`LOCK_HEARTBEAT_FAILED` event, then **continues looping**. The in-flight
apply is deliberately **not** aborted — aborting on a transient DB failure
is strictly worse than letting the apply finish under a still-ticking TTL.

If you see `LOCK_HEARTBEAT_FAILED` events in your logs, investigate the
state DB connectivity. The apply itself is unaffected as long as it finishes
before the TTL elapses; if it does not, another process may take over the
stale row. There is no knob to disable or reconfigure the heartbeat — the
interval is always `ttl / 3`.

Managing locks from the CLI:

```bash
# List all currently held locks (shows active vs. expired)
foundry infra unlock --list

# Release an expired lock (safe — refuses active locks)
foundry infra unlock --env prod

# Force-release an active lock after confirming the holder is dead
foundry infra unlock --env prod --force           # prompts for confirmation
foundry infra unlock --env prod --force --yes     # skip the prompt (scripts)
```

Emergency escape hatch: set `INFRAFOUNDRY_SKIP_LOCK=1` to bypass locking
entirely. A loud warning is logged. Only use this when the state DB itself is
inaccessible — it defeats the correctness guarantee that this feature exists
to provide.

See [ADR-0002: State locking via deployment_locks table](../decisions/0002-state-locking.md)
for the full rationale and trade-offs.

## Validation and Checks

- **Filesystem / state DB consistency:**
  ```bash
  # List environments with sync status (OK, FS-ONLY, DB-ONLY)
  foundry config envs

  # Detailed consistency check (exits 1 on divergence)
  foundry config doctor --deep
  ```
  `FS-ONLY` means an environment directory exists on disk but has no state DB records. `DB-ONLY` means the state DB tracks an environment whose config directory is missing.
- Inspect Terraform state:
  ```bash
  cd generated/dev/terraform/proxmox
  terraform state list
  terraform state show proxmox_virtual_environment_vm.web_server_01
  ```
- Inspect InfraFoundry state/history:
  ```bash
  foundry infra history
  foundry infra history --env prod
  foundry infra status --env dev
  ```
- Verify backend configuration by ensuring state files/DB entries update after `foundry infra plan`/`foundry infra apply`.

## Examples

- **Local backup/restore:**
  ```bash
  tar -czf backup-$(date +%Y%m%d).tar.gz generated/ ~/.infrafoundry/state.db
  tar -xzf backup-20250108.tar.gz
  ```
- **PostgreSQL state backup:**
  ```bash
  pg_dump infrafoundry > infrafoundry-state-$(date +%Y%m%d).sql
  psql infrafoundry < infrafoundry-state-20250108.sql
  ```
- **Import existing resource into Terraform state:**
  The preferred approach is to add `import_id` to the resource definition in YAML.
  InfraFoundry generates Terraform `import` blocks automatically:
  ```yaml
  # Resource-centric example
  resources:
    - provider: proxmox
      type: vm
      name: web-server-01
      import_id: "node1/100"
      config:
        target_node: node1
  ```
  For manual imports (e.g., one-off operations), you can still use the CLI:
  ```bash
  cd generated/dev/terraform/proxmox
  terraform import proxmox_virtual_environment_vm.web_server_01 node1/100
  terraform state show proxmox_virtual_environment_vm.web_server_01
  ```
- **Configure S3 backend with lock-file locking:**
  ```yaml
  # envs/prod/settings.yaml
  backend:
    type: s3
    s3:
      bucket: my-terraform-state
      key: prod/terraform.tfstate
      region: us-east-1
      use_lockfile: true
      encrypt: true
  ```
  Then run `foundry infra plan --env prod` to generate backend.tf.

- **Migrate from local to S3 backend:**
  ```bash
  # 1. Add backend config to settings.yaml (as shown above)
  # 2. Run plan to generate backend.tf
  foundry infra plan --env prod

  # 3. Move the local state (plan refuses to run until then)
  foundry state backend migrate --env prod --dry-run
  foundry state backend migrate --env prod
  ```

- **Validate backend configuration:**
  ```bash
  # Check backend configuration and locking support
  foundry state backend validate --env prod

  # View generated backend.tf
  cat generated/prod/terraform/proxmox/backend.tf
  ```

- **Custom state directory location:**
  ```bash
  # Override default ~/.infrafoundry location
  export INFRAFOUNDRY_STATE_HOME=/mnt/shared/infrafoundry-state
  foundry state init
  # State will be created at /mnt/shared/infrafoundry-state/state.db

  # Useful for shared network storage or custom backup locations
  ```

## Related Documentation

- [Validation and Pre-Flight Checks](../usage/validation.md)
- [Configuration Guide](../configuration/overview.md)
- [Separate Config Repo](../configuration/separate-config-repo.md)
- [Multiple Controllers](../guides/multiple-controllers.md)
- [State Management Architecture](orchestrator-architecture.md)

## Troubleshooting

- **Symptom:** State collisions or locks. **Fix:** Use remote backend with locking (S3 + DynamoDB) and avoid sharing local state directories.
- **Symptom:** Missing history entries. **Fix:** Confirm InfraFoundry state backend is reachable (SQLite file present or PostgreSQL DSN correct); check `INFRAFOUNDRY_STATE_HOME` if using custom location.
- **Symptom:** Drift between YAML and deployed infra. **Fix:** Re-run `foundry infra plan --env <env>` and inspect generated configs and Terraform state; import existing resources if needed.
- **Symptom:** Permission errors on state paths. **Fix:** Check filesystem permissions for `generated/` and state database location (default `~/.infrafoundry/state.db` or custom via `INFRAFOUNDRY_STATE_HOME`); ensure CI containers persist writable paths.
- **Symptom:** State database not found after setting custom location. **Fix:** Ensure `INFRAFOUNDRY_STATE_HOME` is set in environment and directory exists with write permissions; run `foundry state init` to create state database in custom location.
- **Symptom:** Resources stuck in ERROR state. **Fix:** Review deployment logs to identify cause; manually fix underlying issue (network, credentials, provider API); re-run `foundry infra apply` to resume from ERROR state.
- **Symptom:** Deployment status shows IN_PROGRESS but no activity. **Fix:** Check if process was killed or terminated; deployment may need manual intervention to move to FAILED or COMPLETED state in database.
- **Symptom:** Backend configuration invalid error. **Fix:** Run `foundry state backend validate --env <env>` to check configuration; ensure all required fields for backend type are present in `settings.yaml`.
- **Symptom:** Terraform fails to initialize with backend error. **Fix:** Verify credentials for backend (AWS credentials for S3, GCP credentials for GCS, etc.); check network connectivity to backend service; ensure backend resources exist (S3 bucket, DynamoDB table, etc.).
- **Symptom:** State locking timeout. **Fix:** Check if another process holds the lock; verify DynamoDB table exists for S3 backend; ensure locking is supported for backend type; manually break lock if process crashed: `cd generated/{env}/terraform/{provider} && terraform force-unlock <lock-id>`.
- **Symptom:** Backend reconfiguration loop. **Fix:** Check if backend configuration in `settings.yaml` matches generated `backend.tf`; remove `.terraform/` directory and re-run `foundry infra plan --env <env>`; verify no conflicting backend configurations.
- **Symptom:** State migration fails between backends. **Fix:** Local to remote: `foundry state backend migrate --env <env>` (`--auto-approve` for non-interactive use); the local state is backed up first and the run stops at the first failure. Remote to remote stays a manual `terraform init -migrate-state`.

---

Last updated: 2025-12-27 15:15 GMT


---
[Back to Table of Contents](../index.md)
