---
title: Architecture Decision Records
description: What an ADR is, the two numbering series, the ADR format, and how to create one with doit adr_create
audience:
  - contributors
  - ai-agents
tags:
  - adr
  - architecture
---

# Architecture Decision Records

This directory contains Architecture Decision Records (ADRs) for the project.

## What is an ADR?

An ADR documents an architectural decision: what was decided and why. The detailed discussion and specification lives in the GitHub Issue; the ADR provides a summary with links.

## Two Series

All ADRs live in this single directory, but they follow a two-series numbering convention:

| Series | Prefix | Scope |
|--------|--------|-------|
| **Template-meta** | `9XXX` | Decisions about the template itself — tooling choices, workflows, and conventions inherited by every downstream project. Created with `doit adr_create --template`. |
| **Project-level** | `0001+` | Decisions made by this repository's owner about this project. Created with `doit adr_create`. |

Downstream projects spawned from `pyproject-template` inherit the 9XXX template ADRs via the clone. A downstream project can keep, delete, or supersede any template ADR with its own 0001-series ADR.

## ADR Format

ADRs use a simplified format:

```markdown
---
title: "ADR-NNNN: Title"
description: One sentence that says what was decided.
date: YYYY-MM-DD
audience:
  - contributors
tags:
  - adr
---

# ADR-NNNN: Title

## Status
Accepted

## Decision
Brief summary of what was decided.

## Rationale
Why this decision was made.

## Related Issues
- Issue #XX: Description

## Related Documentation
- [Relevant Doc](../path/to/doc.md)
```

See [adr-template.md](adr-template.md) for the template.

The frontmatter is what [`docs/TABLE_OF_CONTENTS.md`](../TABLE_OF_CONTENTS.md) is generated from:
it lists each ADR by its `title` and `description`, under each `audience`. The `title` is quoted
because every ADR title holds a colon, which YAML otherwise reads as a key. `doit adr_create` fills in
the title and the date; the description is yours to write.

## Creating a New ADR

```bash
# Project-level ADR (0001-series) — interactive
doit adr_create --title="Your decision title"

# Project-level ADR — non-interactive
doit adr_create --title="Use Redis" --body="## Status\nAccepted\n..."
doit adr_create --title="Use Redis" --body-file=adr.md

# Template-meta ADR (9XXX-series) — add --template
doit adr_create --title="Use some tool" --template
doit adr_create --title="Use some tool" --template --body-file=adr.md
```

Use `--template` when the decision is about the template's own tooling, workflow, or conventions (something every downstream project will inherit). Use the default (project-level) for decisions specific to this project.

A body passed with `--body` or `--body-file` gets the template's frontmatter unless it starts with
its own. Either way, `doit adr_create` sets the title and fills in the date. If the description is still
the template's placeholder, `doit adr_create` says so; replace it before you commit, because `doit code_check`
fails on an ADR that keeps it.

`doit adr_create` also adds the ADR to the Index below and to the `mkdocs.yml` nav, or prints a reminder
naming the file it could not edit. The nav label is `ADR-NNNN <title>`; shorten it by hand if you like.

## When to Create an ADR

Create an ADR when:
- Introducing a new tool, framework, or library
- Changing development workflow or processes
- Making decisions that affect project architecture

The Issue contains the full discussion; the ADR summarizes the outcome.

## ADR Statuses

- **Accepted**: Decision is in effect
- **Deprecated**: No longer relevant (kept for history)
- **Superseded**: Replaced by a newer ADR

## Index

### Template-meta ADRs (9XXX)

| ADR | Title | Status |
|-----|-------|--------|
| [9001](9001-use-uv-for-package-management.md) | Use uv for package management | Accepted |
| [9002](9002-use-doit-for-task-automation.md) | Use doit for task automation | Accepted |
| [9003](9003-use-ruff-for-linting-and-formatting.md) | Use ruff for linting and formatting | Accepted |
| [9004](9004-auto-discover-doit-tasks.md) | Auto-discover doit tasks from modules | Accepted |
| [9005](9005-ai-agent-command-restrictions.md) | AI agent command restrictions via hooks | Accepted |
| [9006](9006-merge-gate-workflow.md) | Merge-gate workflow requiring ready-to-merge label | Accepted |
| [9007](9007-use-mypy-for-type-checking.md) | Use mypy for static type checking | Accepted |
| [9008](9008-pr-based-development-workflow.md) | PR-based development workflow | Accepted |
| [9009](9009-use-pre-commit-hooks-for-quality-gates.md) | Use pre-commit hooks for quality gates | Accepted |
| [9010](9010-use-conventional-commits-format.md) | Use conventional commits format | Accepted |
| [9011](9011-use-pytest-for-testing.md) | Use pytest for testing | Accepted |
| [9012](9012-use-mkdocs-with-material-theme-for-documentation.md) | Use mkdocs with Material theme for documentation | Accepted |
| [9013](9013-python-version-support-policy.md) | Python version support policy with bookend CI strategy | Accepted |
| [9014](9014-use-click-for-application-cli.md) | Use click for application CLI | Accepted |
| [9015](9015-install-tools-framework-archive-extraction-and-custom-urls.md) | install_tools framework: archive extraction and custom URLs | Accepted |
| [9016](9016-unify-adr-directories.md) | Unify ADR directories under docs/decisions | Accepted |
| [9017](9017-template-tooling-and-its-tests-are-template-owned.md) | Template tooling and its tests are template-owned | Accepted |
| [9018](9018-agentsmd-carries-only-shared-always-on-instructions.md) | AGENTS.md carries only shared, always-on instructions | Accepted |
| [9019](9019-the-dangerous-command-hook-is-a-guardrail-not-a-security-boundary.md) | The dangerous-command hook is a guardrail, not a security boundary | Accepted |
| [9020](9020-a-template-version-is-a-commit-sha.md) | A template version is a commit SHA | Accepted |
| [9021](9021-a-pr-may-target-the-unmerged-branch-it-builds-on.md) | A PR may target the unmerged branch it builds on | Accepted |
| [9022](9022-worktrees-live-in-worktrees-each-with-its-own-environment.md) | Worktrees live in worktrees/, each with its own environment | Accepted |
| [9023](9023-shared-workflow-skills-live-in-agents-skills-generated-for-claude.md) | Shared workflow skills live once in .agents/skills/ and are generated for Claude | Accepted |
| [9024](9024-one-implement-issue-skill-takes-an-issue-to-a-green-pr.md) | One implement-issue skill takes an issue to a green PR | Accepted |
| [9025](9025-delegated-agents-receive-github-data-from-the-host-and-run-without-network.md) | Delegated agents receive GitHub data from the host and run without network | Accepted |
| [9026](9026-doc-scanning-tests-honor-sync-excludetoml-and-discover-markdown-via-git.md) | Doc-scanning tests honor sync-exclude.toml and discover markdown via git | Accepted |
| [9027](9027-implement-issue-works-in-a-per-issue-worktree.md) | implement-issue works in a per-issue worktree | Accepted |
| [9028](9028-implement-issues-runs-issues-in-parallel-background-agents.md) | implement-issues runs issues in parallel background agents | Accepted |
| [9029](9029-implement-issue-host-plan-and-coder-checking-budget.md) | implement-issue host plan and Coder checking budget | Accepted |
| [9030](9030-cross-agent-roles-resolve-through-a-per-user-config.md) | Cross-agent roles resolve through a per-user config | Accepted |
| [9031](9031-a-project-adds-rebuildable-names-for-worktree-removal-in-pyprojecttoml.md) | A project adds rebuildable names for worktree removal in pyproject.toml | Accepted |
| [9032](9032-doit-test-divides-xdist-workers-among-the-users-live-test-runs.md) | doit code_test divides xdist workers among the user's live test runs | Accepted |
| [9033](9033-doit-task-names-lead-with-the-target-they-act-on.md) | doit task names lead with the target they act on | Accepted |
| [9034](9034-managed-repository-settings-live-in-one-versioned-file.md) | Managed repository settings live in one versioned file | Accepted |
| [9035](9035-the-recorded-template-commit-is-the-base-of-a-three-way-sync-check.md) | The recorded template commit is the base of a three-way sync check | Accepted |

### Project-level ADRs (0001+)

| ADR | Title | Status |
|-----|-------|--------|
| [0016](0016-direct-opnsense-nested-yaml-schema.md) | Direct-OPNsense nested YAML schema convention | Accepted |
| [0017](0017-blueprint-declared-requirements-with-a-preflight-check.md) | Blueprint-declared requirements with a preflight check | Accepted |
| [0018](0018-opnsense-direct-api-deletes-are-limited-to-the-managed-set.md) | OPNsense direct-API deletes are limited to the managed set | Accepted |
| [0019](0019-provider-sub-validators-share-one-validatecontext-contract.md) | Provider sub-validators share one validate(context) contract | Accepted |
| [0020](0020-wrap-the-official-tailscale-terraform-provider-for-tailnet-control-plane-management.md) | Wrap the official Tailscale Terraform provider for tailnet control-plane management | Accepted |
| [0021](0021-aws-provider-generates-hashicorpaws-terraform-with-credentials-from-the-standard-aws-chain.md) | AWS provider generates hashicorp/aws Terraform with credentials from the standard AWS chain | Accepted |
| [0022](0022-existing-hosts-are-configured-through-a-host-provider-and-runner-that-never-create-or-delete-the-machine.md) | Existing hosts are configured through a host provider and runner that never create or delete the machine | Accepted |
| [0023](0023-infra-plan-runs-providers-offline-validation-live-checks-stay-in-infra-doctor.md) | infra plan runs providers' offline validation; live checks stay in infra doctor | Accepted |
| [0024](0024-opnsense-firewalls-are-provider-instances-several-per-environment.md) | OPNsense firewalls are provider instances, several per environment | Accepted |
| [0025](0025-remote-state-locations-are-derived-per-provider-when-several-share-an-environment.md) | Remote state locations are derived per provider when several share an environment | Accepted |
| [0026](0026-mikrotik-routeros-is-managed-natively-over-the-rest-api-by-a-direct-runner.md) | MikroTik RouterOS is managed natively over the REST API by a direct runner | Accepted |
| [0027](0027-unmanaged-network-devices-are-backed-up-by-read-only-collectors.md) | Unmanaged network devices are backed up by read-only collectors | Accepted |
| [0028](0028-openwrt-devices-are-managed-through-generated-communityopenwrt-playbooks-with-ubus-apply-rollback.md) | OpenWrt devices are managed through generated community.openwrt playbooks with ubus apply-rollback | Accepted |
| [0029](0029-providers-consume-other-providers-terraform-outputs-through-outputs-references.md) | Providers consume other providers' Terraform outputs through outputs references | Accepted |
| [0030](0030-kubernetes-clusters-are-provider-instances-several-per-environment.md) | Kubernetes clusters are provider instances, several per environment | Accepted |
| [0031](0031-secret-references-resolve-from-the-owning-packages-secretsyaml-through-a-package-prefix.md) | Secret references resolve from the owning package's secrets.yaml through a package prefix | Accepted |
| [0032](0032-blueprint-vms-get-pre-generated-ssh-host-keys-that-scripts-pin.md) | Blueprint VMs get pre-generated SSH host keys that scripts pin | Accepted |
| [0033](0033-package-ssh-connections-check-host-keys-against-the-operators-known-hosts.md) | Package SSH connections check host keys against the operator's known_hosts | Accepted |
| [0034](0034-a-bitwarden-secret-backend-resolves-through-the-bw-cli-with-private-per-run-cli-state.md) | A bitwarden secret:// backend resolves through the bw CLI with private per-run CLI state | Accepted |
| [0035](0035-openwrt-devices-are-provider-instances-several-per-environment.md) | OpenWrt devices are provider instances, several per environment | Accepted |
| [0036](0036-glinet-firmware-is-upgraded-through-the-vendor-online-upgrade-by-a-provider-command.md) | GL.iNet firmware is upgraded through the vendor online upgrade by a provider command | Accepted |
| [0037](0037-mikrotik-routeros-is-upgraded-to-the-latest-release-of-a-channel-by-a-provider-command.md) | MikroTik RouterOS is upgraded to the latest release of a channel by a provider command | Accepted |
| [0038](0038-qnap-switches-are-managed-over-the-web-uis-json-api-with-firmware-upgraded-by-a-provider-command.md) | QNAP switches are managed over the web UI's JSON API, with firmware upgraded by a provider command | Accepted |
| [0039](0039-qnap-switch-vlans-and-lacp-groups-are-managed-by-the-direct-runner-with-a-full-list-membership-model-and-fail-closed-lock-out-checks.md) | QNAP switch VLANs and LACP groups are managed by the direct runner with a full-list membership model and fail-closed lock-out checks | Accepted |
| [0040](0040-per-device-lets-encrypt-certificates-are-issued-by-infrafoundry-over-acme-with-cloudflare-dns-01-and-installed-through-an-optional-provider-hook.md) | Per-device Let's Encrypt certificates are issued by InfraFoundry over ACME with Cloudflare DNS-01 and installed through an optional provider hook | Accepted |
| [0041](0041-device-web-uis-are-served-by-a-caddy-reverse-proxy-blueprint-whose-routes-generate-the-caddyfile-and-the-internal-dns-records.md) | Device web UIs are served by a Caddy reverse-proxy blueprint whose routes generate the Caddyfile and the internal DNS records | Accepted |
| [0042](0042-netapp-products-are-managed-by-sibling-native-providers-over-a-shared-pynetappfoundry-service-layer.md) | NetApp products are managed by sibling native providers over a shared pynetappfoundry service layer | Accepted |
| [0043](0043-a-runner-can-defer-resources-and-the-executor-retries-them-once-after-package-on-create.md) | A runner can defer resources and the executor retries them once after package on_create | Accepted |
| [0044](0044-glinet-tailscale-is-pinned-to-a-version-and-installed-by-apply-from-a-checksum-verified-build.md) | GL.iNet Tailscale is pinned to a version and installed by apply from a checksum-verified build | Accepted |
| [0045](0045-kubernetes-restic-backups-are-restored-by-a-provider-command-that-runs-jobs-in-the-cluster.md) | Kubernetes restic backups are restored by a provider command that runs Jobs in the cluster | Accepted |
| [0046](0046-transient-provider-instances-are-skipped-when-a-tcp-probe-finds-them-unreachable.md) | Transient provider instances are skipped when a TCP probe finds them unreachable | Accepted |
| [0047](0047-a-hosting-instance-lists-the-extra-tailnet-devices-removed-when-it-is-destroyed.md) | A hosting instance lists the extra tailnet devices removed when it is destroyed | Accepted |
| [0048](0048-state-database-moves-between-backends-by-a-core-copy-command.md) | State database moves between backends by a Core copy command | Accepted |
| [0049](0049-proxmox-corosync-links-are-managed-additively-by-a-direct-runner-that-edits-corosyncconf-over-ssh.md) | Proxmox corosync links are managed additively by a direct runner that edits corosync.conf over SSH | Accepted |
| [0050](0050-openwrt-device-ssh-host-keys-are-recorded-in-the-config-repo-with-explicit-trust-on-first-use.md) | OpenWrt device SSH host keys are recorded in the config repo with explicit trust on first use | Accepted |
| [0051](0051-generated-secrets-are-stored-in-a-secret-backend-one-vault-item-per-entry-selected-per-environment.md) | Generated secrets are stored in a secret backend, one vault item per entry, selected per environment | Accepted |
| [0052](0052-health-checks-are-read-only-checks-recorded-in-a-state-table.md) | Health checks are read-only checks recorded in a state table | Accepted |
| [0053](0053-config-and-secrets-edits-go-through-one-validated-committed-write-path.md) | Config and secrets edits go through one validated, committed write path | Accepted |
| [0054](0054-health-notifications-fire-on-transitions-derived-from-recorded-results.md) | Health notifications fire on transitions derived from recorded results | Accepted |
| [0055](0055-orchestration-events-notify-through-healthnotify-notifiers.md) | Orchestration events notify through health.notify notifiers | Accepted |
| [0056](0056-deployed-management-addresses-change-in-place-through-a-connect-address-cutover.md) | Deployed management addresses change in place through a connect-address cutover | Accepted |
| [0057](0057-ova-vm-power-state-is-reconciled-by-a-direct-rest-runner-before-terraform.md) | OVA VM power state is reconciled by a direct REST runner before Terraform | Accepted |
| [0058](0058-dhcp-clients-of-a-renumbered-subnet-are-listed-in-the-plan-and-moved-by-an-opt-in-guest-restart.md) | DHCP clients of a renumbered subnet are listed in the plan and moved by an opt-in guest restart | Accepted |
| [0059](0059-opnsense-major-release-upgrades-are-an-operator-command-that-snapshots-first.md) | OPNsense major release upgrades are an operator command that snapshots first | Accepted |
| [0060](0060-proxmox-guest-backups-are-managed-by-a-direct-rest-runner-after-terraform.md) | Proxmox guest backups are managed by a direct REST runner after Terraform | Accepted |
| [0061](0061-opnsense-runs-the-freebsd-software-watchdog-installed-over-ssh.md) | OPNsense runs the FreeBSD software watchdog, installed over SSH | Accepted |
| [0062](0062-openwrt-ucode-modules-are-installed-by-apply-from-the-devices-own-feeds-when-a-setting-allows-it.md) | OpenWrt ucode modules are installed by apply from the device's own feeds when a setting allows it | Accepted |
| [0063](0063-proxmox-storage-moves-unmount-around-terraform-with-a-runner-pair.md) | Proxmox storage moves unmount around Terraform with a runner pair | Accepted |
| [0064](0064-openmediavault-nfs-access-entries-are-managed-by-a-direct-json-rpc-runner.md) | OpenMediaVault NFS access entries are managed by a direct JSON-RPC runner | Accepted |
| [0065](0065-proxmox-node-vlan-interfaces-are-managed-by-a-direct-rest-runner-with-one-reload-per-node.md) | Proxmox node VLAN interfaces are managed by a direct REST runner with one reload per node | Accepted |
| [0066](0066-proxmox-node-addresses-are-managed-by-a-direct-runner-that-restarts-cluster-services-over-ssh.md) | Proxmox node addresses are managed by a direct runner that restarts cluster services over SSH | Accepted |
