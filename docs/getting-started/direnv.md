---
title: "direnv Setup"
description: "Load InfraFoundry environment variables automatically with direnv"
audience:
  - users
tags:
  - getting-started
---

# direnv Setup for InfraFoundry

## Overview

`direnv` loads environment variables automatically based on the current directory, keeping InfraFoundry defaults and personal overrides in sync without manual exports.

## Audience and Prerequisites

- **Audience:** Local developers working on InfraFoundry or config repos.
- **Prereqs:** Shell access to install `direnv`, ability to edit shell init files, and the project root checked out.

## When to Use This

- You want project-scoped environment variables without editing your global shell profile.
- You need personal overrides (`.envrc.local`) that stay out of git.
- You want quick reloads after changing secrets or paths.

## Quick Start

1. Install `direnv`:
   - macOS: `brew install direnv`
   - Debian/Ubuntu: `sudo apt install direnv`
   - Others: follow https://direnv.net/docs/installation.html
2. Hook `direnv` into your shell (`~/.bashrc`, `~/.zshrc`, etc.):
   ```bash
   eval "$(direnv hook bash)"   # or zsh/fish equivalents
   ```
3. Allow the project and create personal overrides:
   ```bash
   cd /path/to/infrafoundry
   direnv allow
   cp docs/examples/.envrc.local.example .envrc.local
   # Edit .envrc.local with your credentials/preferences
   ```
4. Reload after edits:
   ```bash
   direnv reload
   ```

## Configuration Details

- **Files:**
  - `.envrc`: framework defaults (committed).
  - `.envrc.local`: this machine's settings (git-ignored).
  - `$INFRAFOUNDRY_CONFIG_REPO/infrafoundry.env`: settings for running InfraFoundry against that config repo (committed in the config repo).
  - `docs/examples/.envrc.local.example`: starter template.
- **Behavior:** Entering the repo loads `.envrc`, then `.envrc.local`, then the config repo's `infrafoundry.env`. Leaving the repo unloads them all. Credentials remain local.
- **Customizations:** Set `INFRAFOUNDRY_*`, provider credentials, Terraform/Ansible flags, or choose a Python version (`layout python python3.11`).

### Per-config settings: `infrafoundry.env`

Cloning a config repo should give everything needed to run InfraFoundry against it. Put the settings that belong to the config in an `infrafoundry.env` file at the config repo's root, and keep only machine settings in `.envrc.local`.

| File | Scope | Holds |
|------|-------|-------|
| `.envrc.local` | One machine, git-ignored | `INFRAFOUNDRY_CONFIG_REPO`, cache directories, personal tooling, and `SOPS_AGE_KEY_FILE` only for a key kept outside the config repo |
| `infrafoundry.env` | One config repo, committed | `INFRAFOUNDRY_STATE_BACKEND`, `INFRAFOUNDRY_STATE_CONNECTION` (no password), `INFRAFOUNDRY_STATE_PASSWORD_SECRET`, `INFRAFOUNDRY_LOG_LEVEL`, provider TLS flags such as `OPNSENSE_VERIFY_SSL`, `ANSIBLE_HOST_KEY_CHECKING` |

The file is data, not a script:

- Each line is `KEY=VALUE`. Keys use upper-case letters, digits and `_`. Lines starting with `#`, blank lines and anything else are skipped.
- Values are taken literally. Surrounding double quotes are removed, but `$VAR`, `$(...)` and backticks are never expanded or run, so a commit to the config repo cannot run code on your machine.
- **Never put secrets in it.** It is committed with the config repo.

**Precedence:** `.envrc.local` is read first, because it names the config repo. The loader then skips any key that is already set, so the order is:

1. `.envrc.local`
2. the shell you started from (a variable you exported before entering the directory)
3. `infrafoundry.env`
4. InfraFoundry's built-in defaults

A machine can override a config default by setting it in `.envrc.local`. If a value from `infrafoundry.env` does not take effect, check whether the same variable is already exported in your shell.

Example `infrafoundry.env`:

```bash
# Settings for running InfraFoundry against this config repo. No secrets here.
INFRAFOUNDRY_STATE_BACKEND=postgresql
INFRAFOUNDRY_STATE_CONNECTION=postgresql+psycopg://infrafoundry@db.example.com:5432/infrafoundry
INFRAFOUNDRY_STATE_PASSWORD_SECRET=secrets/state.yaml#postgres.app_password
INFRAFOUNDRY_LOG_LEVEL=INFO
OPNSENSE_VERIFY_SSL=false
```

`INFRAFOUNDRY_STATE_PASSWORD_SECRET` names only where the password lives (a SOPS file in the config repo and a key in it), never the password. See [State Management](../architecture/state-management.md#password-from-a-sops-secret). The path is relative to `INFRAFOUNDRY_CONFIG_REPO`, which `--config-dir` does not export; without it the current directory is used.

direnv watches the file, so editing it reloads the environment on the next prompt.

#### Runs without direnv

The CLI also reads `infrafoundry.env` itself, so `foundry` run by a systemd timer, cron, CI or `ssh host foundry ...` uses the same settings. It reads `<config repo>/infrafoundry.env` at startup, before any manager is created, once the config repo is known from `--config-dir` or `INFRAFOUNDRY_CONFIG_REPO`. With no config repo given, nothing is read.

- The same parsing rules apply as in the direnv loader, so both agree on the file's content. Keys are matched exactly as written, so a space before the key or before `=` makes the line invalid in both. The one difference: a file with Windows (CRLF) line endings works here, while the direnv loader keeps the trailing carriage return in each value, so use LF line endings.
- Only keys starting with `INFRAFOUNDRY_`, plus `ANSIBLE_HOST_KEY_CHECKING`, `OPNSENSE_VERIFY_SSL` and `SOPS_AGE_KEY_FILE`, are applied. Any other key logs a warning and is not applied, so the file cannot change unrelated tools.
- **Precedence:** CLI flag, then the process environment (including `.envrc.local`), then `infrafoundry.env`, then the built-in default. A variable already set is never overridden.
- `foundry config doctor` lists the keys applied from the file, the keys ignored, and warns when the active state database differs from the one the file names (passwords are masked).

### SOPS age key

After `infrafoundry.env`, `.envrc` sets `SOPS_AGE_KEY_FILE` to `$INFRAFOUNDRY_CONFIG_REPO/secrets/age.key` when the variable is unset and that file exists. Every directory that uses the config repo then finds the same key, with no path to copy between machines or repos.

- A value already set by `.envrc.local`, `infrafoundry.env` or your shell wins. Set it in `.envrc.local` only when this machine keeps the key outside the config repo.
- With no `secrets/age.key` in the config repo, nothing is set and behaviour is unchanged.
- The CLI applies the same default itself at startup, after reading `infrafoundry.env`, so `foundry` run without direnv (systemd, cron, CI, `ssh host foundry ...`) finds the same key.
- `infrafoundry.env` may set `SOPS_AGE_KEY_FILE`; that value wins over the default.
- The CLI still switches to an environment's own key (`envs/<env>/age.key`) when one exists.
- `foundry config doctor` reports the key in use and where it comes from: `SOPS_AGE_KEY_FILE`, the config repo default, or the SOPS default `~/.config/sops/age/keys.txt`.

## Validation and Checks

- Verify load status: `direnv status`.
- Inspect variables: `printenv | grep INFRAFOUNDRY`.
- If changes do not apply, re-run `direnv allow` or `direnv reload`.

## Examples

- **Sample `.envrc.local`:**
  ```bash
  export INFRAFOUNDRY_CONFIG_REPO=$HOME/my-infra-config
  export INFRAFOUNDRY_LOG_LEVEL=DEBUG
  export KUBECONFIG=$HOME/.kube/config
  layout python python3.11
  ```
- **Temporary disable/enable:**
  ```bash
  direnv deny
  direnv allow
  ```

## Related Documentation

- [Per-Environment Credentials](../configuration/per-environment-credentials.md)
- [Configuration Guide](../configuration/overview.md)
- [YAML-Only Configuration](../configuration/yaml-only-config.md)

## Troubleshooting

- **Symptom:** `.envrc.local` not applied. **Fix:** Ensure the file exists, run `direnv allow`, then `direnv reload`.
- **Symptom:** A value in `infrafoundry.env` is ignored. **Fix:** The same variable is already set by `.envrc.local` or your shell, and that wins. Check with `printenv NAME`, unset it or remove it from `.envrc.local`, then `direnv reload`. Also check that the key is upper-case and the line has no leading space.
- **Symptom:** Wrong Python version. **Fix:** Adjust `layout python ...` in `.envrc.local` and reload.
- **Symptom:** CI picks up direnv settings. **Fix:** Do not use direnv in CI; rely on CI env vars or `ci/setup-ci.sh`.

---

Last updated: 2025-12-23 14:19 GMT


---
[Back to Table of Contents](../index.md)
