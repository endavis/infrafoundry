---
title: "Configuration Guide"
description: "How environments, settings and resource files are laid out in YAML"
audience:
  - users
tags:
  - configuration
---

# InfraFoundry Configuration Guide

## Overview

InfraFoundry environments are defined entirely in YAML: `settings.yaml` for environment metadata/credentials and resource files organized by provider or service. Providers are auto-discovered from the resources you declare—no extra registration step required.

## Audience and Prerequisites

- **Audience:** Config repo maintainers and operators creating or updating environments.
- **Prereqs:** Config repo path (`--config-dir` or `INFRAFOUNDRY_CONFIG_REPO`), `sops`/`age` for secrets, `foundry` installed, and provider credentials.

## When to Use This

- Standing up new environments (dev/staging/prod) or services.
- Choosing between provider-centric and resource-centric layouts.
- Adding provider credentials, SSH settings, or shared variables.

## Quick Start

1. Create `envs/{env}/settings.yaml` with environment metadata, SSH (optional), and `provider_settings`.
2. Choose a layout:
   - Resource-centric: `envs/{env}/resources/*.yaml` (recommended for multi-provider services).
   - Provider-centric: `envs/{env}/{provider}/*.yaml`.
3. Encrypt secrets in `settings.yaml` with SOPS/age.
4. Validate and plan:
   ```bash
   foundry infra doctor --env dev
   foundry infra plan --env dev
   ```

## Configuration Details

- **Environment file:** `envs/{env}/settings.yaml`
  - Metadata: `name`, `description`, optional `variables`.
  - SSH: `ssh` (global) and `provider_ssh` (overrides).
  - Credentials/endpoints: `provider_settings` per provider.
- **Resource layouts:**
  - **Provider-centric:** `envs/{env}/{provider}/{resource_type}.yaml`; scalable to multiple files per type (e.g., `vm-web.yaml`, `vm-db.yaml`).
  - **Resource-centric:** `envs/{env}/resources/*.yaml` combining multiple providers per service/app.
  - Mixing both is supported; InfraFoundry groups by `provider` and `type`.
- **Generated artifacts:** Terraform vars land in `generated/{env}/terraform/{provider}/terraform.tfvars`; Ansible content under `generated/{env}/ansible/{provider}/`.
- **Secrets:** Keep sensitive values in `settings.yaml` and encrypt with SOPS/age. InfraFoundry decrypts during validate/plan/apply.

## Validation and Checks

- Run `foundry infra doctor --env <env>` for structure and type checks; add `--check-api --check-refs` to verify connectivity and referenced resources.
- Confirm provider discovery by checking per-provider sections in validation output.
- Inspect generated tfvars under `generated/{env}/terraform/{provider}/` to confirm SSH overrides and credentials.

## Examples

- **Minimal `settings.yaml`:**
  ```yaml
  name: dev
  description: Development environment
  ssh:
    user: your-username
    key_path: /path/to/ssh/key
  provider_settings:
    proxmox:
      api_url: https://pve01.example.com:8006
      api_token: your-api-token
      node: pve01
      storage: local-lvm
  ```
- **Provider-centric file (Proxmox VMs):**
  ```yaml
  # envs/dev/proxmox/vm.yaml
  vm:
    - name: web-server-01
      target_node: pve01
      clone: ubuntu-22-04-template
      cores: 2
      memory: 4096
  ```
- **Resource-centric service definition:**
  ```yaml
  # envs/prod/resources/web-server.yaml
  resources:
    - provider: proxmox
      type: vm
      name: web-server-01
      import_id: "node1/100"  # optional: import existing resource into Terraform state
      config:
        node: node1
        cores: 4
        memory: 8192
        network:
          bridge: vmbr0
          vlan: 10
    - provider: opnsense
      type: firewall_rule
      name: allow-web-80
      config:
        action: pass
        interface: LAN
        protocol: tcp
        destination_port: 80
        destination: web-server-01
  ```
  An entry carries its fields either under `config:` or bare, next to `name`, `provider` and
  `type`. A bare entry takes every key except `name`, `provider`, `type`, `import_id`, `events`
  and the instance selector key as its config. Mixing `config:` with other keys in one entry is
  an error that names the stray keys. Bare fields were silently dropped before; entries that
  carry them now apply them, so run `infra plan` once per environment after upgrading.
- **Secrets workflow:**
  ```bash
  foundry secrets init
  foundry secrets encrypt envs/dev/settings.yaml
  foundry secrets decrypt envs/dev/settings.yaml
  ```

## Related Documentation

- [YAML-Only Configuration](yaml-only-config.md)
- [Separate Config Repo](separate-config-repo.md)
- [SSH Authentication](../guides/ssh-authentication.md)
- [Per-Environment Credentials](per-environment-credentials.md)
- [Validation and Pre-Flight Checks](../usage/validation.md)

## Troubleshooting

- **Symptom:** Providers not detected. **Fix:** Ensure resource files include `provider` keys and live under `resources/` or provider directories.
- **Symptom:** SSH operations fail in Proxmox. **Fix:** Verify `ssh`/`provider_ssh` entries and key paths; rerun `foundry infra doctor --env <env>`.
- **Symptom:** Secrets not decrypted. **Fix:** Confirm SOPS/age keys are available and `settings.yaml` is encrypted with the expected rules.

---

Last updated: 2025-12-23 14:19 GMT


---
[Back to Table of Contents](../index.md)
