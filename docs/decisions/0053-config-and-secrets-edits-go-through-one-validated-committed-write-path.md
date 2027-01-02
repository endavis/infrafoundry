---
title: "ADR-0053: Config and secrets edits go through one validated, committed write path"
description: Every config or secret edit goes through one core layer that validates offline, restores on failure, commits only that file and never pushes.
date: 2026-12-10
audience:
  - contributors
tags:
  - adr
---

# ADR-0053: Config and secrets edits go through one validated, committed write path

## Status
Accepted

## Context
Issue #1880 adds `foundry config set` and `foundry secrets set`. A planned web service (#1759) will edit the same config repo from a browser. If each front end wrote files its own way, the checks (path scope, file kind, validation, rollback, commit) would drift apart and the browser would get a write path of its own.

## Decision
- **One write path:** every edit to an environment's config or secrets goes through `ConfigEditor` in `core/config_edit`. The CLI is a thin caller, and the web service will call the same class.
- **Fixed sequence:** resolve the file inside `<envs>/<env>/` (no escape by `..`, absolute path or symlink); check the file kind (plain YAML for `config set`, SOPS for `secrets set`); check git (a repository and an untouched target file, unless `--no-commit`); save the file's bytes; write the one value; run offline validation of the whole environment; restore the saved bytes if validation or the commit fails; commit only that file; never push and never skip hooks.
- **No new dependency:** a plain YAML edit replaces only the target value's characters (a span edit on PyYAML's composed nodes), so comments, key order and quoting stay. The result is parsed and compared with the expected document, and any difference refuses the edit. Encrypted files change through the shared one-key `sops set` writer in `core/sops_edit.py`, so plaintext never touches disk.
- **Secrets:** the value is never an argument. It is read from a hidden prompt on a terminal or from stdin, stored as a string and never printed, logged or put in a commit message.
- **Offline validation:** `Orchestrator.validate_offline_errors(env)` clears the config cache, loads the environment and returns the providers' offline errors; a load failure is one error.
- **Backend references (#1882):** a `secret://` target is a second write target. It goes through `BackendSecretEditor` in `core/config_edit`, writes one field in the backend, creating a missing item only with `--create` (#2201), reads it back and compares, makes no commit (the backend's item history is the record) and runs no offline validation, because the config is unchanged.

- **Exception, key rotation (#2027):** `foundry secrets rotate` changes the recipients of many SOPS files and of `.sops.yaml` at once, not one value, so it does not use `ConfigEditor`. It keeps the same guarantees in its own path (`core/secrets/rotation.py`): it plans and refuses before any change, `sops rotate` re-encrypts each file to a staged copy that is checked first, the swap is atomic, any failure restores every file byte for byte, no decrypted value reaches disk, and it commits nothing.

## Rationale
One layer keeps the safety rules in one place, so a browser edit cannot skip validation or rollback. The result is always either "committed" or "unchanged". The span edit keeps hand-written config readable in diffs without adding ruamel.

## Related Issues
- Issue #1880: add config set and secrets set commands with validation and git commit
- Issue #1882: let secrets set write one field of a secret-backend reference
- Issue #1759: web service that will reuse the config-edit layer
- Issue #2027: make secrets rotate work with sops and age
- Issue #2201: let secrets set create a missing vault item

## Related Documentation
- [CLI reference: config set](../usage/cli-reference.md#config-set)
- [CLI reference: secrets set](../usage/cli-reference.md#secrets-set)
- [CLI reference: secrets rotate](../usage/cli-reference.md#secrets-rotate)
- [Secrets architecture: rotation](../architecture/secrets-architecture.md#secrets-rotation)
- [Vaultwarden / Bitwarden secrets: setting one field](../configuration/secrets-vaultwarden.md#setting-one-field-from-the-cli)
