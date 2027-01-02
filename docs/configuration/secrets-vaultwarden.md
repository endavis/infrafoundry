---
title: "Bitwarden / Vaultwarden secret backend"
description: "Resolve secret://bitwarden/... values from a Bitwarden or Vaultwarden vault through the bw CLI"
audience:
  - users
tags:
  - configuration
---

# Bitwarden / Vaultwarden secret backend

For which secrets belong in the vault and which in SOPS files, see [Where secrets live](where-secrets-live.md). This page is the vault reference.

The `bitwarden` backend resolves `secret://bitwarden/<item>/<field>` from a Bitwarden or Vaultwarden vault. That resolution is read-only; writing is a separate path ([setting one field](#setting-one-field-from-the-cli) and the generated-secret store). It works wherever `secret://sops/...` works: provider settings, OPNsense component configs, collector devices, the `env:` block of script handlers and whole-value package variables (both resolved when the handler runs, see [below](#package-variables)), the Terraform and Ansible secret bridges, and whole-value URIs in a Proxmox VM's `cloud_init_extra` (see [below](#using-vault-values-in-terraform_secrets-and-host-tailscale-auth)). The design is recorded in [ADR-0034](../decisions/0034-a-bitwarden-secret-backend-resolves-through-the-bw-cli-with-private-per-run-cli-state.md).

## Prerequisites

1. **Bitwarden CLI (`bw`)** on the machine running InfraFoundry. It is an npm package or a standalone binary, not a Python dependency. See the [Bitwarden CLI help](https://bitwarden.com/help/cli/).
2. **A dedicated automation account** on the vault, limited to one collection. Create an API key for it (client ID and client secret) and note its master password.

## Configuration

Add a `secret_backends.bitwarden` block to the environment's `settings.yaml`:

```yaml
secret_backends:
  bitwarden:
    server: https://vault.example.com   # required, https only
    organization: Example Org           # optional: name or UUID
    collection: Automation              # optional: name or UUID
    # Where the bootstrap credentials come from (these are the defaults):
    client_id: secret://env/bw_clientid
    client_secret: secret://env/bw_clientsecret
    master_password: secret://env/bw_password
    # Optional: absolute path of the persisted device id (a leading ~ is expanded):
    # device_id_file: ~/.infrafoundry/bw/example/app-id
```

Then use it like any other `secret://` value:

```yaml
provider_settings:
  mikrotik:
    api_url: https://192.0.2.1
    username: secret://bitwarden/Router Admin/username
    password: secret://bitwarden/Router Admin/password
```

### Where provider settings resolve

Provider settings resolve for every provider, wherever the provider reads them: the API clients, the Terraform environment variables and the live validators. The values are resolved in memory when they are read, never when the environment config loads, so `bw` starts only when a `secret://bitwarden/...` value is actually used.

- The offline validation that `infra plan` and `infra apply` run first, plus validators that only check a setting is present, check a settings URI offline: its shape and that its backend is configured. No vault is contacted.
- The runner's plan that follows reads live state, so it resolves the settings it needs. A bitwarden URI queries the vault there. `infra plan --dry-run` runs no runner.
- `infra doctor` runs live checks against the provider APIs, so it resolves the settings first. A bitwarden URI queries the vault there.
- The Terraform environment variable builder resolves only the settings keys it maps to a variable.
- For a provider with instances (OPNsense `firewalls:`, Kubernetes `clusters:`), only the shared top-level keys and the checked instance's entry are resolved. A URI that cannot be resolved is reported once per instance, labelled with the instance name, and never fails a sibling instance.

Provider settings also accept `secret://env/<VAR>`, which reads the controller's own environment. The name is uppercased and `/` becomes `_`, so `secret://env/oci/user_ocid` reads `OCI_USER_OCID`. A variable that is not set fails with the URI and the variable name, never a value; the offline checks report it the same way (skipped when presence is not checked). Only provider settings and the vault's bootstrap credentials accept `env`; the bridges and config fields do not (see [Where secrets live](where-secrets-live.md#the-three-pointers)).

### Credential sources

`client_id`, `client_secret` and `master_password` are `secret://` URIs. Only two backends are accepted, so a credential can never point back into the vault:

- `secret://env/<key>` reads an environment variable. With the empty prefix the defaults map to `BW_CLIENTID`, `BW_CLIENTSECRET` and `BW_PASSWORD`.
- `secret://sops/<path>` reads the environment's decrypted SOPS secrets, for example `secret://sops/bitwarden/master_password`.

The credentials are read only when the first `secret://bitwarden/...` value is resolved. A run that never resolves one never starts `bw` and needs none of them.

## Addressing

`secret://bitwarden/<item>/<field>` is split on the **last** `/`, so an item name may contain `/` but a field name may not.

- `<item>` is an item ID (UUID, fetched with `bw get item`) or an exact item name. A name is looked up with `bw list items --search`, then filtered for an **exact** match, because `--search` is fuzzy. No match is an error. Several items with the same name is an error that names the count; use the item ID instead.
- `organization` and `collection` limit the lookup. An item fetched by ID outside the scope is treated as not found.

| Field | Value |
| :--- | :--- |
| `username` | the login username |
| `password` | the login password |
| `notes` | the notes |
| `uri` | the first login URI |
| `totp` | the current one-time code (`bw get totp`), not the seed |
| `private_key` | an SSH Key item's private key (`sshKey.privateKey`), an OpenSSH PEM without a trailing newline |
| `public_key` | an SSH Key item's public key line (`sshKey.publicKey`) |
| `fingerprint` | an SSH Key item's fingerprint (`sshKey.keyFingerprint`) |
| anything else | the custom field with that exact name |

The three SSH key names read the item's `sshKey`. On an SSH Key item a custom field with the same name is an error, never a silent pick. On any other item they fall back to a custom field of that name, and an item with neither is an error that names the item and the field. Built-in names win over a custom field of the same name. A missing field, a custom field name used twice and an empty value are all errors; none of them includes a value.

## Setting one field from the CLI

`foundry secrets set --env <env> secret://bitwarden/<item>/<field>` writes one field of an item. The value comes from a hidden prompt or stdin, never an argument. Without `--create` the item must exist, so a mistyped name creates nothing. `secret://` resolution itself stays read-only.

- `username`, `password` and `uri` need a login on the item. `uri` replaces the first login URI and keeps its match setting, or adds one when the item has none; its other URIs are left alone.
- `notes` sets the item notes.
- Any other name is a custom field. An existing text or hidden field keeps its type; a new one is added hidden. A boolean or linked field, a name used twice and an ambiguous item are refused.
- `totp` and the SSH key fields (`private_key`, `public_key`, `fingerprint`) are refused.

The item is read back and compared after the write. Nothing is committed; use `--dry-run` to see whether the item and field exist.

### Creating a missing item

```bash
printf '%s' "$VALUE" | foundry secrets set --env prod secret://bitwarden/app/secret_key --create
```

With `--create`, a missing item is created as a Login holding the one field, so `username`, `password`, `uri`, `notes` and custom fields can all be set on it afterwards, in any order. On an existing item `--create` changes nothing: only the named field is written. `--dry-run --create` reports that the item would be created and writes nothing. If the read-back fails after a create, the error says the item was created; nothing is deleted, and a rerun edits that item.

Where the item is created depends on the configured scope:

| `organization` | `collection` | Result |
| :--- | :--- | :--- |
| set | set | Created there. |
| set | not set | Refused: a collection is required. |
| not set | set | Refused: a collection belongs to an organization, and the item would not be found in scope afterwards. |
| not set | not set | Created in the automation account's own vault. |

Nothing is created for an ambiguous name, a refused field, an item named by UUID (a UUID is read as an item ID, so such an item could never be read back), or a name under the generated-secret store's prefix. That prefix applies when [`secret_store.backend`](where-secrets-live.md) is `bitwarden`: it is `item_prefix` when that ends in `/`, otherwise `<item_prefix><env>/`. Existing items under it can still be edited.

## How the session works

- **Private state.** Each InfraFoundry process creates a private `0700` directory and passes it to every `bw` call as `BITWARDENCLI_APPDATA_DIR`. Your own `bw` login, server setting and `BW_SESSION` are never read, changed or logged out, and inherited `BW_*` variables are removed from the `bw` environment. The cost is a fresh login per process.
- **One persisted device id.** The one piece of state that outlives a run is the `bw` device id (`global_applicationId_appId` in `data.json`), so the server sees one device instead of sending a new-device email per run. It is kept in `$INFRAFOUNDRY_STATE_HOME/bw/<hash>/app-id` (default `~/.infrafoundry/bw/<hash>/app-id`), one file per server URL, in `0700` directories with a `0600` file, and written into each fresh `data.json` before `login`. Accounts on the same server share one id, like one real `bw` install. Set `device_id_file` to use another absolute path. No token, key or API secret is persisted. A missing, unreadable, symlinked, group/world-writable or non-UUID file is ignored and `bw` keeps its own id.
- **One session per process.** The steps `bw config server`, `bw status`, `bw login --apikey`, `bw unlock`, `bw sync` run once. Later lookups in the same process reuse the session.
- **Empty unlock.** `bw unlock --raw` occasionally exits 0 with no session key, leaving the vault locked. The backend then pauses 2 seconds, runs `bw sync` while still locked, and unlocks again, up to 3 unlock attempts in total. Login is never repeated, because extra logins count towards the server's rate limit.
- **Lookups are cached per session.** Each item is fetched once per process, so several fields of one item, and repeated reads of the same URI, cost one `bw` call. A not-found answer is cached too. `bw` failures and ambiguous names are not cached, so the next lookup retries. `totp` is fetched each time. The cache is held in memory only, never logged or written to disk, and is cleared at close or exit. A vault edit made mid-run is not seen until the next run.
- **Teardown.** At exit `bw lock` and `bw logout` run and the private directory is removed (the device id file stays). A process killed with `SIGKILL` leaves its `0700` directory (`infrafoundry-bw-*` in the temporary directory) behind; delete it by hand.
- **Credentials stay out of argv.** They are passed through the environment of the one command that needs them (`login` gets the client ID and secret, `unlock` gets the master password through `--passwordenv`).
- **Server check.** `server` must be `https://`. After `bw config server`, the backend reads `bw status` and fails if the server did not take.

!!! note "Verified against bw"
    A live test with `bw` 2026.10.1 against a self-hosted Vaultwarden, scoped to one organization collection, resolved `username`, `password` and a custom field by exact item name, and reported a missing field and a missing item as errors. An SSH Key item came back from `bw` 2025.12.1 against Vaultwarden as `type: 5` with an `sshKey` holding exactly `privateKey`, `publicKey` and `keyFingerprint`. The `uri`, `notes` and `totp` fields and lookup by item ID follow the Bitwarden documentation and are covered by the unit tests only.

## Using vault values in `terraform_secrets` and host Tailscale auth

A Proxmox VM's `cloud_init_extra` string value that is wholly a `secret://` URI (optionally followed by a newline) is bound through `terraform_secrets` and resolved at apply, so a public key can come from a vault. See [Proxmox cloud-init user-data](../providers/proxmox.md#cloud-init-user-data).

`terraform_secrets` entries (including the Kubernetes `string_data_secrets`, `data_secrets` and `value_secret` fields), the host `tailscale.auth` refs and the destroy-time tailnet cleanup also accept `secret://<backend>/<key>`.

A reference is classified in this order, and the first match wins:

1. A value starting with `secret://` is always a URI. A malformed one such as `secret://bitwarden` is an error, never a dotted lookup.
2. `outputs.` ([ADR-0029](../decisions/0029-providers-consume-other-providers-terraform-outputs-through-outputs-references.md))
3. `package.` ([ADR-0031](../decisions/0031-secret-references-resolve-from-the-owning-packages-secretsyaml-through-a-package-prefix.md))
4. An unprefixed dotted path into the environment's `secrets.yaml`

Only `sops` and (when configured) `bitwarden` are allowed in these bridges; `env` and `file` are not.

The Terraform variable is named `secret_<backend>_<slug(key)>`, where the slug lowercases the key and turns each run of non-alphanumeric characters into `_`. `secret://bitwarden/Router Admin/password` becomes `secret_bitwarden_router_admin_password`, declared `sensitive` and passed as `TF_VAR_*`. Two URIs that give the same name fail with a message naming only the references.

Plan-time validation and `infra doctor` stay offline. A `sops` URI is checked against the decrypted secrets. A `bitwarden` URI is checked only for shape and a configured backend, and `infra doctor` lists it as apply time. The vault is queried when Terraform runs, for a plan as well as an apply, and only when such a reference is present. A `data_secrets` value must already be base64, as with SOPS secrets; that is not checked for a URI at plan time.

## Package variables

A package variable (in `infrafoundry.yml` or the package's `secrets.yaml`) that is wholly a `secret://<backend>/<key>` URI resolves when a script handler runs. The script gets the resolved value in `INFRAFOUNDRY_VAR_<key>` and in `INFRAFOUNDRY_PACKAGE_VARS`, and a jumphost run gets it in the JSON sent over stdin. Only `sops` (its deprecated alias `env_secrets` also works) and (when configured) `bitwarden` are allowed, never `env`. The vault is queried only when a handler runs with such a variable.

- Resource templates render the URI unchanged and never the resolved value, so no vault value is written to `generated/`. Use the variable only in fields that accept a whole URI: `terraform_secrets`, a Proxmox VM's `cloud_init_extra`, handler `env:` and component configs.
- A URI embedded in a longer string, or nested in a list or dict variable, is not resolved. Plan-time validation warns when a URI variable is used inside a larger string of a resource config.
- Plan-time validation stays offline: it checks the URI shape, the configured backend and `sops` presence, and never contacts the vault.
- Variables the framework reads itself (`jumphost`, `ssh_public_key`, certificate install settings) are not resolved.

## Storing generated secrets

InfraFoundry generates some secrets itself: the certificates and ACME account keys of `foundry certs` (see [ACME provider](../providers/acme.md#where-things-are-stored)). By default they go to SOPS files in the config repo. With `secret_store` set, an environment keeps them in the vault instead:

```yaml
# envs/prod/settings.yaml
secret_store:
  backend: bitwarden        # sops (default) or bitwarden
  item_prefix: infrafoundry/  # default; letters, digits, _ . / -
secret_backends:
  bitwarden:
    server: https://vault.example.com
    organization: Example Org
    collection: Automation   # required when organization is set: an API-key user needs a collection to create organization items
```

`backend: bitwarden` requires the `secret_backends.bitwarden` block.

- **Items:** one secure note per entry, `<item_prefix><env>/acme-certificate/<name>` (for example `infrafoundry/prod/acme-certificate/proxy`) and `<item_prefix><env>/acme-account/<directory>`. The entry is stored as custom fields: `key_pem` is hidden, `names` and `installed_names` are JSON lists, the rest is text. Each field is also addressable as `secret://bitwarden/infrafoundry/prod/acme-certificate/proxy/sha256`.
- **Writes:** values reach `bw` only on stdin (`bw encode`, then `bw create item` or `bw edit item`), never on a command line, in a log or in an error. After each write the item is read back and compared field by field; a difference fails the certificate before it is installed, naming the fields only.
- **Reads:** at load, the environment's entries are read with one `bw list items --search` call and overlaid onto each certificate's stored entry. The vault entry wins and the SOPS entry is the fallback, so switching the setting reissues nothing. A vault failure stops the command with an error rather than treating the certificate as never issued. An environment with no certificate resource never contacts the vault.
- **SSH host keys:** `foundry secrets host-keys` writes through the same store. A VM or instance key goes to `<item_prefix><env>/ssh-host-key/<vm>` (for example `infrafoundry/prod/ssh-host-key/vm-01`), an OpenWrt device key to `<item_prefix><env>/ssh-host-key/openwrt/<device>` (for example `infrafoundry/prod/ssh-host-key/openwrt/office`). The fields are `ed25519_public` (text) and, for a generated key, `ed25519_private` (hidden). The command prints fingerprints only, and a failed write prints `failed` and records nothing.
- **When host keys are read:** a package's keys are overlaid while the package loads, before `ssh_known_hosts` and the dropbear variable are derived, so every value built from them carries the vault key. OpenWrt device keys are overlaid when the device settings load. Both read the vault first and fall back to SOPS, and only an environment with a resource that sets `ssh_host_key`, or with OpenWrt devices, contacts the vault. A vault failure stops the command. With `-P`, `--firewall`, `--cluster`, `--device`, `-p` or `-r`, `infra plan`, `apply`, `destroy` and `doctor` read the vault keys only for the packages in that scope, and `provider kubernetes restore` reads none, so those commands run while the vault is unreachable. Certificate entries are scoped the same way: a scoped command overlays only the certificates whose package, name, provider (`acme`) or target provider (for example `mikrotik`) the scope covers, and the others keep their SOPS entries.
- **Same names:** vault host keys are keyed by resource name across the whole environment, while SOPS keeps them per package. With a vault store `host-keys` refuses candidates whose names collide instead of overwriting a key.
- **Nothing to commit:** `foundry certs issue` and `renew` report that the entry is in the vault instead of asking you to commit the config repo.

### Moving existing entries

`foundry secrets migrate --env <env>` moves every generated secret still in SOPS into the vault, without reissuing or regenerating anything. It covers the package `variables.acme_certificates` and `variables.ssh_host_keys` entries and the environment's `acme.accounts` and `ssh_host_keys.openwrt` entries, and writes each one with the same item layout and field encoding the issuing and `host-keys` commands use.

1. Set `secret_store` as above. Until you migrate, SOPS entries keep working through the fallback.
2. Run `foundry secrets migrate --env <env> --dry-run`. It decrypts the SOPS files and reads the vault, and prints `would move`, `would remove (already in vault)`, `conflict` or `refused` for each entry. It writes nothing and makes no `sops` call other than the decrypt.
3. Run `foundry secrets migrate --env <env>`.
4. Commit the config repo: the moved entries are gone from the `secrets.yaml` files.

For each entry the order is: write the vault item, read it back and compare it, then remove the SOPS entry with `sops unset`. A failure at any step prints `failed` and leaves the SOPS entry in place, and the command exits non-zero. If the item was written but `sops unset` failed, run the command again: an item equal to the SOPS entry is not written again, only the SOPS entry is removed.

- **Different item already in the vault:** the entry is reported as `conflict` and nothing changes, because the SOPS copy may be the correct one. Compare the two and delete one by hand.
- **Same name in two packages:** vault items are keyed by name for the whole environment, so such an entry is refused for every package that has it. Nothing is written or removed for it.
- **Malformed entries** (an account without `key_pem`, a host key without `ed25519_public`) are skipped and reported. An invalid name is refused.
- **Output:** one line per entry with its kind, name and file. Values are never printed.

## Security notes

- The master password is needed to decrypt the vault. Keep it in a masked CI variable or in SOPS, never in `settings.yaml` (see [the bootstrap chain](where-secrets-live.md#the-bootstrap-chain)).
- Exceptions and logs carry at most the `bw` subcommand, the item or field reference and a reason. `bw` stderr is discarded, because a failed request makes it print a stack trace.
- Resolved values reach providers in memory. For Terraform they travel as `TF_VAR_*` and are never written to generated `.tf` files; a value still lands in the Terraform state, as with any secret.
- `secret://bitwarden/...` resolution is read-only. There are two writers. The generated-secret store creates and edits items under its own prefix and nowhere else. `foundry secrets set` edits one field of an item, and creates an item only with `--create`, outside the store's prefix.

## Migrating from `VaultwardenProvider`

`VaultwardenProvider` (`infrafoundry.core.secrets.providers.vaultwarden`) and its `SecretManager(provider=...)` use are removed. It was unused by the framework itself and could write to the vault. Replace programmatic `load_secret("item")` calls with `secret://bitwarden/<item>/<field>` references, and `BW_SERVER` with `secret_backends.bitwarden.server`.

## Troubleshooting

- **"Bitwarden CLI (bw) not found on PATH"**: install `bw` and make sure it is on `PATH`.
- **"bitwarden 'master_password' could not be resolved"**: the credential URI points at an unset variable or a missing SOPS key. The message names the setting and the URI, not a value.
- **"bw login failed (exit 1)"** or similar: the message names the failing subcommand only. Run the command by hand against a scratch `BITWARDENCLI_APPDATA_DIR` to see `bw`'s own output.
- **"bw unlock returned no session key after 3 attempts (vault state: …)"**: every unlock attempt came back empty. The message gives the vault state from `bw status` (`unauthenticated`, `locked`, `unlocked` or `unknown`) and the exit code of any failed retry sync, never a value. If it persists, check the master password.
- **"bw login failed (exit 1)" after many runs in a short time**: a self-hosted server can rate-limit API-key logins, and each run logs in once. Wait a few minutes before running again.
- **"matched 0 entries" for organization or collection**: the name is not exact, or the account cannot see it. Use the UUID.
- **"is ambiguous"**: two items share the name; use the item ID.
