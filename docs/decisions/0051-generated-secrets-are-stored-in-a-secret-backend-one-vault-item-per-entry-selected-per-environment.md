---
title: "ADR-0051: Generated secrets are stored in a secret backend, one vault item per entry, selected per environment"
description: secret_store in settings.yaml keeps generated certificates and ACME account keys as one vault item each instead of in SOPS files.
date: 2026-12-09
audience:
  - contributors
tags:
  - adr
---

# ADR-0051: Generated secrets are stored in a secret backend, one vault item per entry, selected per environment

## Status
Accepted

## Context
InfraFoundry generates secrets: certificates and ACME account keys (ADR-0040), and soon SSH host keys (ADR-0032). Every one was written into a SOPS `secrets.yaml` in the config repo, so an environment that keeps its secrets in a vault (ADR-0034) still needs SOPS, an age key and a config repo commit for them. The bitwarden backend was read-only (#1867).

## Decision
`secret_store` in an environment's `settings.yaml` selects where generated secrets are kept: `sops` (default, unchanged) or `bitwarden`.

- **One item per entry:** `<item_prefix><env>/acme-certificate/<name>` and `<item_prefix><env>/acme-account/<directory_id>`, a secure note whose custom fields hold the entry (`key_pem` hidden, lists JSON-encoded). An organization requires a collection, because an API-key user needs one to create organization items.
- **Write capability:** the bitwarden backend gains `write_item`, `read_items` and `set_secret` and a `supports_write` flag. `secret://` resolution stays read-only. Values reach `bw` only on stdin (`bw encode`, `bw create item`, `bw edit item`); every write is read back and compared, and a mismatch names the fields only.
- **Store interface:** `GeneratedSecretStore` has a SOPS implementation (the former logic of `CertificateService`) and a backend implementation. `CertificateService` writes the entry before it installs, so a failed write means no install.
- **Readers unchanged:** `ConfigManager` overlays the backend entries onto each certificate resource's `package_secrets` at load, with one `bw list items` call and only when a certificate resource exists. The backend entry wins and the SOPS entry is the fallback, so switching the setting reissues nothing. A backend failure raises and never reads as "never issued".
- **SSH host keys (#1868):** `foundry secrets host-keys` writes `<item_prefix><env>/ssh-host-key/<vm>` and `<item_prefix><env>/ssh-host-key/openwrt/<device>` through the same store (`ed25519_private` hidden). They are overlaid at load, not by the `ConfigManager` overlay used for certificates: `PackageLoader.load_package` derives `ssh_known_hosts`, the dropbear variable and the event `env:` values from the package secrets while it loads, so a later overlay would leave them stale. `ConfigManager` therefore injects a hook that the loader calls, only when a resource sets `ssh_host_key`, before it derives anything. The hook runs only for packages in the command's host-key scope (#1984): `infra plan`, `apply`, `destroy` and `doctor` set it from `-P`, `--firewall`, `--cluster`, `--device`, `-p` and `-r`, and `provider kubernetes restore` sets `kubernetes`. It stays eager within that scope because the values feed derived variables and events. The certificate overlay uses the same scope: it reads only the certificates covered by their package, name, provider (`acme`) or target provider, because target providers read the installed entry to choose their connect name; uncovered certificates keep their SOPS entries. OpenWrt device keys are overlaid onto a copy of the environment secrets when the device settings load. With a vault store, `host-keys` refuses resources whose names collide across packages, because items are keyed by name for the whole environment.
- **Scope:** certificates, ACME accounts and SSH host keys.
- **Migration (#1869):** `foundry secrets migrate` moves the entries still in SOPS into the vault. For each it writes the item with the writers' layout, reads it back, and only then runs `sops unset`. An equal vault item is only unset, a different one is a conflict that leaves SOPS alone, and a name in two packages is refused.
- **Other item creation (#2201):** `foundry secrets set --create` also creates items, as Logins holding a user-supplied value, but never under `item_prefix` (`<item_prefix><env>/` when the prefix does not end in `/`), so a hand-made item cannot be overlaid as a generated entry.

## Rationale
Keeping one item per entry lets each field be addressed by `secret://bitwarden/<item>/<field>` and edited alone. An overlay at load covers every reader (`certs status`, renewal planning, the MikroTik, OMV, ONTAP and GL.iNet installed-certificate lookups) with one change, where rewriting the config to `secret://` URIs would need a config repo commit and cannot express a nested record. Failing closed on a backend error prevents a silently missing entry from making `certs issue` order a certificate again. Reading back after the write guards against `bw` behavior that changes between versions.

## Related Issues
- Issue #1867: store generated certificates and ACME account keys in a secret backend
- Issue #1868: store generated SSH host keys in a secret backend
- Issue #1869: add a secrets migrate command
- Issue #1984: read package host keys from the secret store only when a command needs them
- Issue #2201: let secrets set create a missing vault item

## Related Documentation
- [Bitwarden / Vaultwarden secret backend: Storing generated secrets](../configuration/secrets-vaultwarden.md#storing-generated-secrets)
- [ACME provider: Where things are stored](../providers/acme.md#where-things-are-stored)
- [ADR-0034: A Bitwarden secret backend resolves through the bw CLI with private per-run CLI state](0034-a-bitwarden-secret-backend-resolves-through-the-bw-cli-with-private-per-run-cli-state.md)
- [ADR-0040: Per-device Let's Encrypt certificates are issued by InfraFoundry over ACME](0040-per-device-lets-encrypt-certificates-are-issued-by-infrafoundry-over-acme-with-cloudflare-dns-01-and-installed-through-an-optional-provider-hook.md)
