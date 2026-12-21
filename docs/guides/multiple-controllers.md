---
title: "Running InfraFoundry from More Than One Controller"
description: "Share Terraform state and the state database between controllers, keep keys per machine, and switch an existing installation over"
audience:
  - users
tags:
  - guides
---

# Running InfraFoundry from More Than One Controller

## Overview

A controller is a machine that runs `foundry` against your config repository. A second controller is useful as a break-glass machine for when the main one is down, or as a host for scheduled jobs such as drift detection or certificate renewal.

Out of the box, each controller keeps its state to itself:

- Terraform state sits under `generated/<env>/terraform/<provider>/` with the `local` backend.
- The InfraFoundry state database, environment locks included, is `~/.infrafoundry/state.db`.

Two controllers on those defaults each see only their own history. Nothing stops them from applying to the same environment at the same time. This guide moves the shared pieces to shared backends and leaves the rest on each controller.

## Audience and Prerequisites

- **Audience:** operators adding a second controller, or moving a single-controller installation to shared state.
- **Prerequisites:**
  - A remote Terraform backend with locking, such as an S3 bucket with `use_lockfile`, GCS, Azure Blob, PostgreSQL or Terraform Cloud.
  - A PostgreSQL server every controller can reach.
  - `infrafoundry[postgres]` installed on every controller.
  - The config repository in git.

## When to Use This

- You want a standby controller that can take over without restoring state by hand.
- Scheduled jobs run on a different machine from your interactive work.
- More than one person applies changes from their own machine.

## What Is Shared and What Stays per Controller

| Piece | Shared? | Where it lives | How to move it |
| :--- | :--- | :--- | :--- |
| Config repository (YAML, SOPS-encrypted secrets, `infrafoundry.env`) | Shared | git | Clone it on every controller |
| Terraform state | Shared | Remote backend set in `settings.yaml` | `foundry state backend migrate --env <env>` |
| State database: deployments, resources, history, audit trail, environment locks | Shared | PostgreSQL | `foundry state copy-db --to <url>` |
| SOPS age key (`secrets/age.key`, git-ignored) | Per controller | Each machine's copy of the config repo | Copy it over a secure channel |
| SSH keys and `known_hosts` | Per controller | `~/.ssh/` | Generate per machine, or copy |
| Per-controller provider identity (for example OCI user, fingerprint and key path) | Per controller | The controller's shell or `.envrc.local`, read through `secret://env/<VAR>` in `settings.yaml` | Set the variables on each machine |
| Secret-backend sessions (Vaultwarden, cloud CLI logins) | Per controller | The backend's own cache | Log in on each machine |
| Python environment and tool versions (Terraform/OpenTofu, Ansible, SOPS, age) | Per controller | The machine | Install the same versions; check with `foundry doctor` |
| `generated/` | Neither | The framework checkout | Nothing to move: it is rebuilt by `infra plan` |

Notes:

- **Settings travel with the config repo.** Put the state database settings in the config repo's `infrafoundry.env`:
  - `INFRAFOUNDRY_STATE_BACKEND`
  - `INFRAFOUNDRY_STATE_CONNECTION`, without the password
  - `INFRAFOUNDRY_STATE_PASSWORD_SECRET`

  Every controller then picks them up, with or without direnv. See [direnv Setup](../getting-started/direnv.md#per-config-settings-infrafoundryenv).
- **The password stays out of the environment.** `INFRAFOUNDRY_STATE_PASSWORD_SECRET` points at a SOPS-encrypted file in the config repo, so a controller needs only its age key to open the database. See [Password from a SOPS Secret](../architecture/state-management.md#password-from-a-sops-secret).
- **The age key is found the same way everywhere.** `foundry` defaults `SOPS_AGE_KEY_FILE` to the config repo's `secrets/age.key`, also under systemd, cron or `ssh`. `foundry config doctor` shows the key in use and its source. See [SOPS age key](../getting-started/direnv.md#sops-age-key) and [Age Key Management](age-key-management.md).
- **Settings files.** Backend settings for Terraform state are per environment, in `envs/<env>/settings.yaml`. See [Backend Configuration](../architecture/state-management.md#backend-configuration).

## Switching an Existing Installation

Run these steps on the controller that holds the current state, in this order. Do not start an apply on any controller until the last step passes.

1. **Back up.**

   ```bash
   foundry state backup --include-generated
   ```

   This copies the SQLite state database, and with `--include-generated` it also archives `generated/` (local Terraform state included).
2. **Move Terraform state to the remote backend, per environment.**
   1. Add the `backend:` block to `envs/<env>/settings.yaml`.
   2. Run:

      ```bash
      foundry state backend validate --env prod
      foundry state backend migrate --env prod --dry-run
      foundry state backend migrate --env prod
      ```

   The command backs up each provider's `terraform.tfstate` before it moves it, and checks the remote copy afterwards. See [Migrating Local State to a Remote Backend](../architecture/state-management.md#migrating-local-state-to-a-remote-backend).
3. **Copy the state database to PostgreSQL.** The copy is refused while any deployment lock is held.

   ```bash
   foundry state copy-db --to postgresql+psycopg://infrafoundry@db.example.com:5432/infrafoundry --dry-run
   foundry state copy-db --to postgresql+psycopg://infrafoundry@db.example.com:5432/infrafoundry
   ```

   With `INFRAFOUNDRY_STATE_PASSWORD_SECRET` set, the target URL needs no password. See [Moving the State Database to PostgreSQL](../architecture/state-management.md#moving-the-state-database-to-postgresql).
4. **Point the config repo at the shared database.** Add the three state settings to `infrafoundry.env`, commit and push.
5. **Set up each additional controller.**
   1. Clone the framework and the config repo.
   2. Install the Python environment and tools.
   3. Copy the age key to the config repo's `secrets/age.key`.
   4. Set up SSH keys and `known_hosts`.
   5. Run `foundry doctor` and `foundry config doctor`.
6. **Verify on every controller.**

   ```bash
   foundry config doctor                     # key source, applied infrafoundry.env keys, state backend
   foundry state resources --env prod        # reads the shared database
   foundry infra plan --env prod             # must show no changes
   ```

   `state resources` reads the database; `state list` reads only the YAML config, so it does not prove the connection. A plan that wants to create existing resources means that controller does not see the remote Terraform state. Stop and check its `backend.tf` and credentials before any apply.

Keep the old `~/.infrafoundry/state.db` and the backups until every controller has run a clean plan.

## Locks Across Controllers

Two locks protect a run, and both are shared once the state is:

- **Terraform backend lock.** The remote backend locks the `.tfstate` during plan and apply. A second controller's Terraform run cannot take the state while the lock is held. Run `foundry state backend validate --env <env>` to see whether locking is enabled.
- **InfraFoundry environment lock.** `infra apply` and `infra destroy` take a lock in the state database's `deployment_locks` table. With the database on PostgreSQL, every controller sees the same lock:
  - An apply on one controller makes an apply on another fail fast. Pass `--lock-timeout <seconds>` to wait instead.
  - `infra plan` takes no lock.
  - The lock records `user@host:pid`, so `foundry infra unlock --list` shows which controller holds it.
  - A crashed holder stops blocking others once the lock's TTL expires. A live run keeps its lock through the heartbeat.
  - `foundry infra unlock --env <env> --force` releases an active lock. Confirm first that the holder on the other machine is really gone.

On SQLite each controller has its own lock table, so these locks never cross machines. That is the main reason to share the database. Details: [State Locking](../architecture/state-management.md#state-locking).

## Security for an Additional Controller

A controller can decrypt every secret in the config repo and reach every managed device. Treat each one as being as sensitive as the secrets themselves:

- **Restrict network exposure.** Accept no inbound connections except SSH from known sources, preferably over a VPN or a private overlay network.
- **Encrypt the disk.** Encryption protects the age key, SSH keys, cached Terraform providers and `generated/` (rendered configs can hold decrypted values) if the machine is lost or disposed of.
- **Grant only the network access it needs.** Allow the state database, the Terraform backend, the git remote and the management interfaces of the devices it manages.
- **Give the database its own role.** Use a PostgreSQL role for InfraFoundry alone, with a password from SOPS (`INFRAFOUNDRY_STATE_PASSWORD_SECRET`), and allow connections from the controllers only.
- **Scope Terraform backend credentials** to the state bucket or container. Turn on versioning where the backend supports it.
- **Keep a break-glass controller current.** Pull the config repo and update tools on a schedule. A controller that is months behind can plan against an old config.
- **Give each controller its own API key** where the provider allows it (for example an OCI API key per controller), so one machine's key can be revoked alone.
- **Revoke access when a controller retires.** Remove its database access and backend credentials. If the age key may have leaked, rotate it with `foundry secrets rotate`, then change the secrets themselves: the old key still decrypts the old git history.

## Validation and Checks

- `foundry doctor` checks tool versions.
- `foundry config doctor` shows:
  - the keys applied from `infrafoundry.env`;
  - the SOPS age key and its source;
  - the state backend in use.
- `foundry state backend validate --env <env>` shows the backend and whether locking is enabled.
- `foundry infra unlock --list` lists held locks and their holders.
- `foundry infra plan --env <env>` shows no changes on each controller.

## Examples

`infrafoundry.env` in the config repo, shared by every controller:

```bash
INFRAFOUNDRY_STATE_BACKEND=postgresql
INFRAFOUNDRY_STATE_CONNECTION=postgresql+psycopg://infrafoundry@db.example.com:5432/infrafoundry
INFRAFOUNDRY_STATE_PASSWORD_SECRET=secrets/state.yaml#postgres.app_password
```

A shared `settings.yaml` that leaves per-controller identity to each machine, with the variables set in the controller's shell or `.envrc.local` (not in the shared `infrafoundry.env`):

```yaml
provider_settings:
  oci:
    user_ocid: secret://env/OCI_USER_OCID
    fingerprint: secret://env/OCI_FINGERPRINT
    private_key_path: secret://env/OCI_PRIVATE_KEY_PATH
```

```bash
export OCI_USER_OCID=ocid1.user.oc1..example
export OCI_FINGERPRINT=aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99
export OCI_PRIVATE_KEY_PATH=/path/to/oci_api_key.pem
```

A scheduled job on a controller without direnv:

```bash
INFRAFOUNDRY_CONFIG_REPO=/srv/infra-config foundry infra drift detect --env prod
```

The state database on PostgreSQL is backed up with the server's own tools, not `state backup`, which backs up only a SQLite file and exits 1 on any other backend:

```bash
pg_dump -h db.example.com -U infrafoundry infrafoundry > infrafoundry-state-$(date +%Y%m%d).sql
```

## Kubeconfig for a k3s Cluster on Another Controller

The `k3s-cluster` blueprint writes the cluster's kubeconfig on the controller that installed k3s. On another controller the file is missing, and the kubernetes provider falls back to `localhost`. A handler on `before_plan` and `before_apply` fetches it:

- **When it runs.** Only when the file at the kubeconfig path is missing, or `kubeconfig_refresh: true` is set. A present file is left alone and no SSH call is made.
- **How.** It reads the `k3s.yaml` kubeconfig from the server node over the pinned SSH channel (through the jump host on Proxmox, directly over the tailnet on OCI), points the server address at the node and installs the file with mode 0600.
- **Replace a stale copy.** Set `kubeconfig_refresh: true` in the package variables for one plan or apply, then set it back.
- **Prerequisites.** The controller needs the pinned host keys (`foundry secrets host-keys --env <env>`) and SSH access to the node as the `ansible` user.
- **Limits.** Scoped runs (`-P kubernetes`, `-p <kubernetes package>`, `-r`) skip the k3s package's handlers, so run one plan that includes the k3s package first. Before the cluster exists the fetch fails without stopping the run. On plan, the error on stderr is the only report.

See the [k3s-cluster blueprint README](https://github.com/endavis/infrafoundry/blob/main/blueprints/k3s-cluster/README.md).

## OpenWrt Device Host Keys

The `openwrt` provider checks each router's SSH host key strictly, and a new controller has none of them in its `known_hosts`, so `infra plan` fails with `Host key verification failed.`. Record the keys once from a controller that reaches the devices, and every controller with the config repo uses them:

```bash
foundry secrets host-keys --env dev
```

The keys are stored in `envs/<env>/secrets.yaml`, so the additional controller needs the age key like for any other secret. See [OpenWrt Provider: SSH host keys](../providers/openwrt.md#ssh-host-keys).

## Related Documentation

- [State Management](../architecture/state-management.md)
- [direnv Setup](../getting-started/direnv.md)
- [Separate Config Repo](../configuration/separate-config-repo.md)
- [Age Key Management](age-key-management.md)
- [SSH Host Key Checking](ssh-host-key-checking.md)

## Troubleshooting

- **Symptom:** a plan on the new controller stops with `[IF-STATE-006] Terraform State Empty`. **Fix:** the controller sees an empty Terraform state while the shared database lists the resources. It is not on the remote state; fix the backend as in the next item. Do not prune the records, they are correct; see [IF-STATE-006](../reference/errors.md#if-state-006-terraform-state-empty).
- **Symptom:** a plan on the new controller wants to create existing resources. **Fix:** the controller is not on the remote Terraform state. Check `envs/<env>/settings.yaml` and the backend credentials, then run `foundry state backend validate --env <env>`.
- **Symptom:** `StatePasswordSecretError` ("could not be decrypted"). **Fix:** the controller has no usable age key. Run `foundry config doctor` to see the key and its source, and copy the key to the config repo's `secrets/age.key`.
- **Symptom:** `state copy-db` refuses to run. **Fix:** a deployment lock is held in the source database. Check with `foundry infra unlock --list`.
- **Symptom:** an apply fails with a lock held by another host. **Fix:** another controller is applying. Wait, or pass `--lock-timeout`. Force-release only once the holder is gone.
- **Symptom:** a kubernetes plan fails with `dial tcp 127.0.0.1:80: connect: connection refused` on a controller that did not install the k3s cluster. **Fix:** the kubeconfig is missing there. Run a plan that includes the k3s package so the `k3s-kubeconfig-fetch` handler runs, or set `kubeconfig_refresh: true`; see [Kubeconfig for a k3s Cluster on Another Controller](#kubeconfig-for-a-k3s-cluster-on-another-controller).
