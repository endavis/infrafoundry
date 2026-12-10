---
title: "Settings File Structure"
description: "The fields of each environment's SOPS-encrypted settings.yaml"
audience:
  - users
tags:
  - configuration
---

# Settings File Structure

## Overview

Each environment uses a single SOPS-encrypted `settings.yaml` to define metadata, SSH defaults, provider credentials, and overrides. InfraFoundry renders Terraform/Ansible inputs from this YAML—no HCL required.

## Audience and Prerequisites

- **Audience:** Config repo maintainers defining environment settings and secrets.
- **Prereqs:** Config repo with `envs/{env}`, `sops` + `age` installed, and provider credentials for targeted platforms.

## When to Use This

- Creating or updating environment settings and credentials.
- Adding provider-specific SSH overrides or defaults.
- Auditing the required fields for `settings.yaml`.

## Quick Start

1. Create `envs/{env}/settings.yaml` and add metadata, SSH, and provider settings.
2. Encrypt with SOPS/age:
   ```bash
   sops --encrypt --in-place envs/dev/settings.yaml
   ```
3. Validate and plan:
   ```bash
   foundry infra doctor --env dev
   foundry infra plan --env dev
   ```

## Configuration Details

- **File location:** `envs/{env}/settings.yaml` (encrypted with SOPS/age).
- **Key sections:**
  - `name`, `description`, optional `variables` (for templates).
  - `providers` (list of provider names to enable for this environment).
  - `backend` (Terraform backend configuration for state management and locking).
  - `ssh` (global SSH defaults) and `provider_ssh` (per-provider overrides).
  - `provider_settings` per provider (credentials, endpoints, defaults).
- **Example structure:**
  ```yaml
  name: prod
  description: Production environment
  providers:
    - proxmox
    - opnsense
    - kubernetes
  variables:
    datacenter: dc1
    domain: example.com

  backend:
    type: s3
    s3:
      bucket: my-terraform-state
      key: prod/terraform.tfstate
      region: us-east-1
      dynamodb_table: terraform-locks
      encrypt: true

  ssh:
    user: automation
    key_path: /home/automation/.ssh/id_ed25519

  provider_ssh:
    proxmox:
      user: root
      key_path: /secure/keys/proxmox_ed25519
      port: 2222

  provider_settings:
    proxmox:
      api_url: https://pve01.example.com:8006
      api_token: pve-token-id=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
      node: pve01
      storage: local-zfs
    opnsense:
      api_url: https://fw.example.com
      api_key: xxxxxxxxxxxxxxxxxxxx
      api_secret: xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
      ssh_host: 192.0.2.250  # optional: only when sshd is not on the api_url host
      ssh_user: root            # optional, default root
    kubernetes:
      kubeconfig_path: ~/.kube/config
      namespace: infra
  ```
- **Schema hints:**
  - `provider_settings.opnsense` SSH keys (all optional): `ssh_host` (default: the `api_url` hostname), `ssh_user` (default `root`), `ssh_port` (default `22`), `ssh_key` (default: ssh-agent / `~/.ssh/config`). The interface-assignments controller install uses them (key auth only). `provider_ssh.opnsense` is not read by the installer. `OPNSENSE_SSH_HOST` applies only with `INFRAFOUNDRY_ALLOW_ENV_OVERRIDE=1`.
  - `provider_settings.opnsense` HA sync keys (optional): `ha_sync_after_apply` (`true` default, `false`, or `"always"`) and `ha_sync_timeout` (seconds, default `300`). After an apply or destroy, the provider syncs the config to the HA backup. See [HA Sync After Apply](../providers/opnsense.md#ha-sync-after-apply).
  - `provider_settings.opnsense` `firewalls` and `primary` (optional): manage several firewalls from one environment, each with its own credentials. See [Several firewalls per environment](../providers/opnsense.md#several-firewalls-per-environment).
  - `provider_settings.kubernetes` `clusters` and `primary` (optional): manage several clusters from one environment, each with its own `kubeconfig_path` and `context`. See [Several clusters per environment](../providers/kubernetes.md#several-clusters-per-environment).
  - `providers` (optional, list[str]): List of provider names to enable. If omitted, all registered providers are enabled.
  - `backend` (optional, dict): Terraform backend configuration for state management. Enables remote state storage and locking for team collaboration. See [State Management](../architecture/state-management.md#backend-configuration) for details.
    - `type` (required if backend specified): Backend type - `s3`, `gcs`, `azurerm`, `postgres`, `remote` (Terraform Cloud), or `local`
    - `bare_key_provider` (optional, str): When several providers of the environment render a remote backend, each gets its own state location; this provider keeps the configured one. Use a `{provider}` token in the location field to choose the location yourself. See [Several Providers in One Environment](../architecture/state-management.md#several-providers-in-one-environment).
    - Type-specific fields:
      - **S3:** `bucket` (required), `key`, `region` (required), `use_lockfile` (bool, default `false`; S3-native locking, Terraform 1.10+), `dynamodb_table` (legacy locking), `encrypt`, `kms_key_id`, `profile`, `role_arn`
      - **GCS:** `bucket` (required), `prefix`, `credentials`, `encryption_key`
      - **Azure:** `resource_group_name` (required), `storage_account_name` (required), `container_name` (required), `key`, `access_key`, `sas_token`, `use_azuread_auth`
      - **Postgres:** `conn_str` (required), `schema_name`, `skip_schema_creation`
      - **Terraform Cloud:** `organization` (required), `workspaces` (required), `hostname`, `token`
  - `iac_tool` (optional, `"terraform"` | `"opentofu"`, default: `"terraform"`): Select the IaC provisioning tool. Can also be set via the `INFRAFOUNDRY_IAC_TOOL` environment variable (env var takes precedence). See [OpenTofu Runner](../runners/opentofu.md) for details.
  - `runner_priorities` (optional, dict[str, int]): Override default runner execution priorities. See [Runner Execution Overview](../runners/overview.md) for details.
  - `provider_order` (optional, list[str]): Override the order in which providers run. Providers earlier in the list run first; unlisted providers run last; destroy reverses the order. See [Dependency and Execution Ordering](dependency-ordering.md#provider-order).
  - `ssh.user`/`key_path`/`port` (optional, defaults to current user and port 22).
  - `provider_ssh.<provider>` overrides global SSH.
  - `provider_settings.<provider>` holds credentials/endpoints; fields vary by provider.
    - **Proxmox authentication:** Supports two methods:
      - Single token: `api_token: "user@pve!tokenid=secret"`
      - Separate fields: `api_token_id: "user@pve!tokenid"` + `api_token_secret: "secret"`
- **Generated outputs:** Provider credentials are passed to Terraform as `TF_VAR_*` environment variables (no `.tfvars` files are generated). Ansible vars are populated automatically.

### Secret URIs in provider settings

A `provider_settings` value may be a `secret://` URI instead of a literal. [Where secrets live](where-secrets-live.md) explains which store a secret belongs in. `secret://sops/<path>` reads the decrypted SOPS secrets (`secret://env_secrets/<path>` is a deprecated alias that still works; `config doctor` warns about it), `secret://bitwarden/<item>/<field>` reads Vaultwarden (see [Vaultwarden Secrets](secrets-vaultwarden.md#where-provider-settings-resolve)) and `secret://env/<VAR>` reads the controller's environment. The last one keeps per-controller identity out of a shared `settings.yaml`:

```yaml
provider_settings:
  oci:
    user_ocid: secret://env/OCI_USER_OCID
    fingerprint: secret://env/OCI_FINGERPRINT
    private_key_path: secret://env/OCI_PRIVATE_KEY_PATH
    pass_phrase: secret://env/OCI_PASS_PHRASE
```

## Validation and Checks

- Run `foundry infra doctor --env <env>` to confirm structure and credentials.
- Inspect generated `.tf` files to verify provider configuration and variables:
  ```bash
  cat generated/dev/terraform/proxmox/variables.tf
  ```
- Credentials are passed as `TF_VAR_*` env vars at runtime (not written to disk).
- Ensure `settings.yaml` is encrypted and keys are git-ignored.

## Examples

- **Dev settings with minimal fields:**
  ```yaml
  name: dev
  description: Development environment
  provider_settings:
    proxmox:
      api_url: https://pve-dev.example.com:8006
      api_token: pve-dev-token
  ```
- **Selectively enable providers:**
  ```yaml
  name: prod
  description: Production environment - Proxmox only
  providers:
    - proxmox
  provider_settings:
    proxmox:
      api_url: https://pve-prod.example.com:8006
      api_token: pve-prod-token
  # Note: Only Proxmox provider will be loaded, even if opnsense/kubernetes
  # configs exist in the resources directory
  ```
- **Per-provider SSH override:**
  ```yaml
  provider_ssh:
    opnsense:
      user: opnsense-admin
      key_path: /secure/keys/opnsense_prod
      port: 22
  ```
- **Kubernetes settings:**
  ```yaml
  provider_settings:
    kubernetes:
      kubeconfig_path: ~/.kube/config
      namespace: platform
  ```
- **Proxmox dual authentication (separate token fields):**
  ```yaml
  provider_settings:
    proxmox:
      api_url: https://pve01.example.com:8006
      api_token_id: "automation@pve!infra-token"
      api_token_secret: "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
      node: pve01
      storage: local-zfs
  ```
- **S3 backend with DynamoDB locking:**
  ```yaml
  backend:
    type: s3
    s3:
      bucket: my-terraform-state
      key: prod/terraform.tfstate
      region: us-east-1
      dynamodb_table: terraform-locks
      encrypt: true
      kms_key_id: arn:aws:kms:us-east-1:123456789012:key/12345678-1234-1234-1234-123456789012
  ```
- **Google Cloud Storage backend:**
  ```yaml
  backend:
    type: gcs
    gcs:
      bucket: my-tf-state-bucket
      prefix: prod/terraform/state
      credentials: /path/to/service-account-key.json
  ```
- **Azure Blob Storage backend:**
  ```yaml
  backend:
    type: azurerm
    azurerm:
      resource_group_name: terraform-state-rg
      storage_account_name: tfstatestorage
      container_name: tfstate
      key: prod.terraform.tfstate
      use_azuread_auth: true
  ```
- **PostgreSQL backend:**
  ```yaml
  backend:
    type: postgres
    postgres:
      conn_str: postgres://tfstate:password@db.example.com:5432/terraform_backend
      schema_name: prod_state
  ```
- **Terraform Cloud backend:**
  ```yaml
  backend:
    type: remote
    remote:
      organization: my-organization
      workspaces:
        name: prod-infrastructure
      # For Terraform Enterprise:
      # hostname: terraform.example.com
  ```

## Related Documentation

- [Configuration Guide](overview.md)
- [YAML-Only Configuration](yaml-only-config.md)
- [Per-Environment Credentials](per-environment-credentials.md)
- [SSH Authentication](../guides/ssh-authentication.md)
- [State Management & Backend Configuration](../architecture/state-management.md#backend-configuration)

## Troubleshooting

- **Symptom:** Missing credential values at Terraform runtime. **Fix:** Ensure fields exist in `settings.yaml` under `provider_settings` and rerun `foundry infra plan`. Credentials are mapped to `TF_VAR_*` env vars via each provider's `_CREDENTIAL_ENV_MAPPING`.
- **Symptom:** SSH fails during Proxmox operations. **Fix:** Verify `ssh`/`provider_ssh` entries and key paths; re-validate with `--check-api`.
- **Symptom:** Secrets exposed in git. **Fix:** Encrypt `settings.yaml` with SOPS/age and confirm ignore rules include keys.
- **Symptom:** Provider not loading despite having resources defined. **Fix:** Check `providers` list in `settings.yaml`; if specified, only listed providers will be enabled.
- **Symptom:** Backend configuration validation fails. **Fix:** Run `foundry state backend validate --env <env>` for detailed error messages; ensure all required fields for the backend type are present (e.g., `bucket` and `region` for S3).
- **Symptom:** Terraform init fails with backend error. **Fix:** Verify backend resources exist (S3 bucket, DynamoDB table, GCS bucket, etc.); check credentials/permissions for accessing backend; confirm network connectivity to backend service.
- **Symptom:** No backend.tf generated. **Fix:** Ensure `backend` field exists in `settings.yaml`; local backend type does not generate backend.tf (this is expected behavior); verify backend type is not `local`.

---

Last updated: 2026-03-18


---
[Back to Table of Contents](../index.md)
