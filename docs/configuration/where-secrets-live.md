---
title: "Where secrets live"
description: "The two secret stores (SOPS files and Bitwarden/Vaultwarden), the secret:// pointers, where each kind of secret goes and how to change a value"
audience:
  - users
tags:
  - configuration
  - secrets
---

# Where secrets live

InfraFoundry keeps secrets in two stores and reaches them through `secret://` pointers. This page is the one place that explains the model. The pages linked from it keep the detail.

## The two stores

| Store | Holds | Versioned in git |
| :--- | :--- | :--- |
| **SOPS files** | Secrets that belong with the config: the environment's `secrets.yaml` and a package's own `secrets.yaml`, colocated with the package ([ADR-0031](../decisions/0031-secret-references-resolve-from-the-owning-packages-secretsyaml-through-a-package-prefix.md)). | Yes, encrypted with age, reviewed like any other change. |
| **Bitwarden / Vaultwarden** | Credentials that are shared, rotated or owned outside the config repo. | No. The vault keeps the item history ([ADR-0034](../decisions/0034-a-bitwarden-secret-backend-resolves-through-the-bw-cli-with-private-per-run-cli-state.md)). |

A secret has one home. Do not copy a value into both stores.

## The three pointers

| Pointer | Reads | Accepted |
| :--- | :--- | :--- |
| `secret://sops/<path>` | A dotted path in the environment's decrypted SOPS secrets, for example `secret://sops/app-db/password`. | Wherever a `secret://` value is accepted. |
| `secret://bitwarden/<item>/<field>` | One field of a vault item, for example `secret://bitwarden/app-db/password`. Needs a `secret_backends.bitwarden` block. See [Bitwarden / Vaultwarden](secrets-vaultwarden.md#addressing). | Wherever a `secret://` value is accepted. |
| `secret://env/<key>` | A process environment variable: `<key>` is uppercased and `/` becomes `_`, so `secret://env/app-db/password` reads `APP_DB_PASSWORD`. | Only where documented: [provider settings](settings-file-structure.md#secret-uris-in-provider-settings) and the vault's bootstrap credentials. |

`secret://env/` is the escape hatch for a value that exists only in the process environment, such as a CI job or an unattended run. It is rejected in the Terraform and Ansible bridges, package variables and config fields.

!!! note "Deprecated alias"
    `secret://env_secrets/<path>` is the older spelling of `secret://sops/<path>` ([#1884](https://github.com/endavis/infrafoundry/issues/1884)). `env_secrets` is now a deprecated alias of `sops` that still works, and `config doctor` warns where it is still used. Existing configs that use it keep working.

## Where does this secret go?

| I have... | Put it in | Point at it with |
| :--- | :--- | :--- |
| A device or API password that only InfraFoundry uses | SOPS (`secrets.yaml` of the environment, or of the package that owns it) | `secret://sops/<path>` |
| A token rotated outside InfraFoundry, or shared with other tools | The vault | `secret://bitwarden/<item>/<field>` |
| The vault's own login (client ID, client secret, master password) | SOPS, or the process environment | `secret://sops/<path>` or `secret://env/<key>` in the `secret_backends.bitwarden` block |
| A credential that exists only in CI or an unattended job | The process environment | `secret://env/<key>` in provider settings |
| Generated material: certificates, ACME accounts, SSH host keys | The store selected per environment by `secret_store.backend` (`sops` by default, or `bitwarden`) | Written and read by `foundry certs` and `foundry secrets host-keys`; you do not write a pointer ([ADR-0051](../decisions/0051-generated-secrets-are-stored-in-a-secret-backend-one-vault-item-per-entry-selected-per-environment.md)) |

See [Storing generated secrets](secrets-vaultwarden.md#storing-generated-secrets) for the `secret_store` setting and for moving existing entries.

## The bootstrap chain

The vault cannot hold the credentials that unlock it. The `secret_backends.bitwarden` block names where they come from, and only the `sops` and `env` pointers are accepted there:

```yaml
# envs/prod/settings.yaml
secret_backends:
  bitwarden:
    server: https://vault.example.com
    client_id: secret://sops/bitwarden/client_id
    client_secret: secret://sops/bitwarden/client_secret
    master_password: secret://sops/bitwarden/master_password
```

The chain is: age key, SOPS file, vault credentials, vault items. The master password is therefore never stored as plaintext. In CI, point the three settings at `secret://env/<key>` instead. The credentials are read only when the first `secret://bitwarden/...` value is resolved; a run that never resolves one never starts `bw`.

## Changing a value

| Kind of value | Command | Commit |
| :--- | :--- | :--- |
| A secret in a SOPS file | `foundry secrets set --env prod secrets.yaml variables.admin_password` | Commits only that file as `chore(prod): set ...`, never pushes. `--no-commit` leaves the file changed. |
| One field of a vault item | `printf '%s' "$VALUE" \| foundry secrets set --env prod secret://bitwarden/app-db/password` | Never commits: the config repo is unchanged and the vault's item history is the record. `--no-commit` is accepted and ignored. A missing item is refused unless `--create` is given. |
| A plain, unencrypted value | `foundry config set --env prod settings.yaml defaults.enabled true` | Commits only that file, never pushes. `--no-commit` leaves the file changed. |

All three validate the environment first. For the two file forms a failed validation restores the file, and a failed commit restores it too. The secret value is read from a hidden prompt or stdin, never from an argument, and is never printed. For the full options see [`config set`](../usage/cli-reference.md#config-set) and [`secrets set`](../usage/cli-reference.md#secrets-set); the design is [ADR-0053](../decisions/0053-config-and-secrets-edits-go-through-one-validated-committed-write-path.md).

## What is not supported

The AWS and Azure secret providers and the `file` backend were removed in [#1883](https://github.com/endavis/infrafoundry/issues/1883) because no configuration could select them. See [Removed providers](../architecture/secrets-architecture.md#removed-providers). Use SOPS files or `secret://bitwarden/...`.
