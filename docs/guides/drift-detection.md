---
title: "Drift Detection Guide"
description: "Find where deployed infrastructure differs from the declared configuration"
audience:
  - users
tags:
  - guides
---

# Drift Detection Guide

## Overview

Drift detection identifies discrepancies between your declared infrastructure configuration and the actual state of deployed resources. InfraFoundry provides automated drift detection to help maintain infrastructure consistency.

## Audience and Prerequisites

- **Audience:** DevOps engineers, platform teams, and infrastructure operators
- **Prerequisites:**
  - Familiarity with infrastructure as code concepts
  - Understanding of state management
  - A deployed environment to check for drift

## What is Infrastructure Drift?

Infrastructure drift occurs when the actual state of resources diverges from the declared configuration. Common causes include:

- **Manual Changes:** Direct modifications via web console or CLI
- **Auto-Scaling:** Dynamic resource creation/deletion
- **External Updates:** OS patches, security updates
- **Configuration Management:** Changes by other automation tools
- **Resource Dependencies:** Cascading changes from related resources

## Drift Detection Capabilities

InfraFoundry drift detection supports runners that implement the `DriftDetectable` protocol:

- ✅ **Terraform** - Full drift detection support via plan output parsing
- ✅ **Pulumi** - Drift detection via preview/refresh operations
- ✅ **Direct-API providers** - MikroTik, OPNsense and others compare the declared resources with the device through its API (see [below](#opnsense-and-the-other-direct-api-providers))
- ❌ **Ansible** - Not supported (Ansible is idempotent but doesn't track state)
- ❌ **PyInfra** - Not supported

## CLI Commands

### Detect Drift

```bash
# Detect drift in all providers for an environment
foundry infra drift detect --env dev

# Detect drift for a specific provider
foundry infra drift detect --env dev --provider proxmox

# Verbose output showing detailed changes
foundry infra drift detect --env dev --verbose

# Output results as JSON
foundry infra drift detect --env dev --format json
```

### View Drift Information

```bash
# Show drift summary for environment
foundry infra drift status --env dev

# Show drift for specific provider
foundry infra drift status --env dev --provider opnsense

# Show historical drift detection results
foundry infra drift history --env dev --limit 10
```

## Understanding Drift Results

### Drift Summary

When drift is detected, you'll see a summary like this:

```
Drift Detection Results for 'dev' environment:

Provider: proxmox-demolab (terraform)
  Status: DRIFT DETECTED
  Resources Added: 0
  Resources Changed: 2
  Resources Destroyed: 0
  Details:
    - vm-web-01: configuration changed (CPU count: 2 → 4)
    - vm-db-01: configuration changed (Memory: 4096MB → 8192MB)

Provider: opnsense-gateway (terraform)
  Status: NO DRIFT
  Resources: 12 unchanged
```

### Providers That Could Not Be Checked

A provider whose check failed (Terraform could not reach the API, the plan output could not be
parsed, the plan failed, the provider is not registered) is listed as `not checked` with its reason. The command
never prints "No drift detected" for it and exits with code 1, also when drift was found
elsewhere. An offline transient instance (`skipped`) is listed as `offline, not checked` and does
not change the exit code.

### Proxmox guest backups

Proxmox is not planned through Terraform in a drift check: its direct runners are. A provider can have several of them, and the check merges their results: the counts are added and the summaries of the runners that found changes are joined. If one runner's check fails, the result is `not checked` and the changes the other runners found are still reported. Besides corosync links, the backup runner (#2103) reports a job of a guest that a hand edit changed (schedule, storage, mode, retention, enabled, guests or comment) and a guest that is missing from a hand-made job's exclude list. The check is add-only: it never counts a job to delete or an exclusion to remove. It reads the jobs and writes nothing. See [Guest backups](../providers/proxmox.md#guest-backups). The same check includes `node_vlan`: it reports a declared interface that differs or is missing, and a refused plan counts as `not checked`. See [Node VLAN interfaces](../providers/proxmox.md#node-vlan-interfaces). It also includes `node_address`: a node whose hosts line, published address or certificate differs counts as one change. See [Node address](../providers/proxmox.md#node-address).

### OPNsense and the other direct-API providers

A provider managed by a direct runner (OPNsense, MikroTik and others) is not planned through Terraform. `infra drift detect` runs the runner's plan add-only and counts its changes ([ADR-0014](../decisions/0014-opnsense-direct-api-apply-mechanism.md), [ADR-0026](../decisions/0026-mikrotik-routeros-is-managed-natively-over-the-rest-api-by-a-direct-runner.md)). For OPNsense (#2029):

- **Reported:** a declared object that is missing on the firewall (`To Add`) or that differs from the YAML (`To Change`).
- **Not reported:** a live object the YAML does not declare, including a managed object whose YAML entry was removed. The check is add-only, so it never counts deletes; `infra plan` and `infra apply` show and remove those.
- **Read-only:** the check only reads. It creates nothing on the firewall, writes no state and fires no hooks. With `system.firmware` `update: true` it reads the cached firmware status instead of starting a firmware check, so a pending update appears only once the firewall has checked for updates. A cached "no update" may be old: the check never refreshes it. Run `infra plan` (it starts a firmware check) to refresh it.
- **Not checked, with the reason:** with `update: true`, a firewall that has no cached firmware check (it never ran one) or whose cached status reports an error cannot answer whether an update is pending. It is reported as `not checked`, never as no drift; run `infra plan` once, then check again. The same holds when a type the firewall cannot serve yet would wait for the firmware update that `infra apply` runs first: that firewall is `not checked` until the update is applied.
- **Not checked:** a firewall that cannot be reached, or a plan that fails for any component (for example a pending management address change that needs `--connect-address`), is reported as `not checked` with the reason and the command exits with code 1. It is never reported as no drift.
- **Plan details:** `infra plan` also lists the resources and fields it would change (#2080, [Reading the plan](../providers/opnsense.md#reading-the-plan)). Drift detection reads only the counts, which are the same as before, so the details are not part of the drift report. The runner prints them on every plan, including the add-only plan a drift check runs.
- **Several firewalls:** every firewall of the environment (`opnsense`, `opnsense@fw-b`, ADR-0024) is checked and listed under its own provider id; one that cannot be reached does not hide the others.
- **Always reported while set:** `update_password: true` on `hasync.settings` and `update_pre_auth_key: true` on `tailscale.auth` always count as a change, so the resource is reported on every check. Remove the flag once the value is written. `system.firmware` with `update: true` is reported while an update is pending, and `tailscale.auth` with `mint` while the node is not running.
- **Not compared:** Kea DHCPv4 subnet fields that count as unmanaged when the YAML leaves them out, listed in [Kea subnet fields left out of YAML](../providers/opnsense.md#kea-subnet-fields-left-out-of-yaml). An interface assignment's `enabled` flag when the firewall does not return it, and firewall rule categories when the category list cannot be read, are left out of that run's comparison.

`infra drift remediate` applies only the providers with drift, add-only, and its `--max-add`, `--max-change` and `--max-changes` limits count the adds and updates of all drifted firewalls together. It never updates firmware: with `system.firmware` `update: true` the run says the update is skipped, applies the rest of `system.firmware` (plugins and settings) and leaves the update to `infra apply`. A type the firewall cannot serve before that update fails with its normal error instead of waiting for the update. `infra apply` and `infra apply --add-only` behave as before.

### Drift Types

1. **Added Resources**: Resources exist in deployed state but not in configuration
   - Usually indicates manual creation or missing config

2. **Changed Resources**: Resources exist but with different properties
   - Most common type of drift
   - Can be intentional (manual scaling) or unintentional (configuration errors)

3. **Destroyed Resources**: Resources in configuration but not in deployed state
   - May indicate manual deletion or provisioning failures

## Configuration

### Enable Drift Detection

Configure drift detection in your environment settings:

```yaml
# envs/dev/settings.yaml
drift_detection:
  enabled: true
  check_on_plan: true          # Auto-detect drift during plan operations
  fail_on_drift: false          # Whether to fail if drift is detected
  ignore_resources: []          # Resources to exclude from drift checking
```

### Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `enabled` | bool | `true` | Enable drift detection |
| `check_on_plan` | bool | `true` | Automatically check for drift during plan operations |
| `fail_on_drift` | bool | `false` | Exit with error if drift is detected |
| `ignore_resources` | list | `[]` | Resource patterns to ignore (regex) |

### Ignoring Expected Drift

Some drift is expected and can be safely ignored:

```yaml
# envs/prod/settings.yaml
drift_detection:
  enabled: true
  ignore_resources:
    - "aws_autoscaling_group.*"      # Ignore auto-scaling changes
    - ".*_security_patch"             # Ignore automatic security patches
    - "aws_instance.*\.tags"          # Ignore tag changes
```

## Common Workflows

### Daily Drift Monitoring

Run drift detection on a schedule:

```bash
# Cron entry (daily at 9 AM)
0 9 * * * cd /path/to/infra && infra drift detect --env prod --notify
```

### Pre-Apply Drift Check

Always check for drift before applying changes:

```bash
# Check for drift
foundry infra drift detect --env prod

# If no drift, apply changes
foundry infra apply --env prod

# If drift exists, review and decide:
# Option 1: Accept drift and apply anyway
foundry infra apply --env prod --accept-drift

# Option 2: Remediate drift first
foundry infra drift remediate --env prod --auto-approve
foundry infra apply --env prod
```

### CI/CD Integration

Add drift detection to your CI/CD pipeline:

```yaml
# .gitlab-ci.yml
drift-check:
  stage: validate
  script:
    - infra drift detect --env $CI_ENVIRONMENT_NAME
    - infra drift status --env $CI_ENVIRONMENT_NAME --format json > drift-report.json
  artifacts:
    reports:
      drift: drift-report.json
  only:
    - schedules
```

## Troubleshooting

### Issue: "Provider does not support drift detection"

**Symptoms:**
- Error message when running drift detect
- Provider skipped during drift detection

**Cause:** Provider's runner doesn't implement the `DriftDetectable` protocol

**Solutions:**
1. Only Terraform, Pulumi and the direct-API runners (MikroTik, OPNsense and others) support drift detection
2. For Ansible/PyInfra, use manual comparison or state tracking
3. Consider implementing drift detection for custom runners

### Issue: "State file not found"

**Symptoms:**
- Error: "Cannot detect drift: no state file"
- Drift detection fails immediately

**Cause:** Provider has never been applied or state file is missing

**Solutions:**
1. Run `foundry infra apply --env <env>` first to create state
2. Verify state file exists in `generated/{env}/{runner}/{provider}/`
3. Check state backend configuration if using remote state

### Issue: "Terraform state is empty"

**Symptoms:**
- A provider is listed as `not checked` with the [IF-STATE-006](../reference/errors.md#if-state-006-terraform-state-empty) text

**Cause:** Terraform's state holds no resources, but the state database lists active resources of that provider. A plan would show every resource as new, so drift detection does not report it.

**Solutions:**
1. Restore Terraform's state (a `terraform.tfstate` backup or the previous remote state location)
2. If the resources are really gone, run `foundry state prune --env <env> --provider <id> --dry-run`, then with `--force`. `state reconcile` does not help

### Issue: False positive drift detected

**Symptoms:**
- Drift reported but configuration hasn't changed
- Same drift detected repeatedly

**Causes:**
- Dynamic resource properties (timestamps, auto-generated values)
- Computed fields that change on every read
- Time-based resources (expiration dates, etc.)

**Solutions:**
1. Add resources to `ignore_resources` list
2. Use lifecycle rules in provider configuration
3. Update configuration to match actual deployed state

### Issue: Drift not detected for manual changes

**Symptoms:**
- Manual changes made but drift detection shows no drift
- State seems out of sync

**Cause:** State hasn't been refreshed

**Solutions:**
```bash
# Force state refresh before drift detection
foundry infra drift detect --env dev --refresh

# Or manually refresh state first
foundry state list --env dev
foundry infra drift detect --env dev
```

## Best Practices

### 1. Regular Drift Checks

Run drift detection on a schedule:
- **Development:** Daily or before deployments
- **Staging:** Daily
- **Production:** Multiple times per day

### 2. Drift Alerts

Send drift detection to a webhook or ntfy topic by listing the event under `health.notify`:

```yaml
# envs/<env>/settings.yaml
health:
  notify:
    - name: ops
      type: webhook
      url: secret://sops/health/hook_url
      events:
        - drift_detected
        - after_apply
```

Automated drift remediation re-emits these events with an `automated` flag; the notifier skips those copies, so each drift or apply is sent once. See [Notifications](../configuration/notifications.md).

### 3. Drift Categories

Classify drift to prioritize response:
- **Critical:** Security groups, IAM policies, encryption settings
- **High:** Resource configurations, networking changes
- **Medium:** Tags, metadata, non-critical attributes
- **Low:** Expected drift (auto-scaling, patches)

### 4. Drift Review Process

1. **Detect** drift regularly
2. **Classify** drift by severity and impact
3. **Investigate** unexpected drift
4. **Remediate** or accept drift based on classification
5. **Document** accepted drift in `ignore_resources`

### 5. Prevent Drift

- Use IAM policies to restrict manual changes
- Enable CloudTrail/audit logging for tracking
- Use read-only credentials for drift detection
- Implement approval workflows for manual changes

## Integration with Drift Remediation

Drift detection is the first step in drift remediation:

```bash
# Step 1: Detect drift
foundry infra drift detect --env dev

# Step 2: Review drift
foundry infra drift status --env dev

# Step 3: Remediate if within thresholds
foundry infra drift remediate --env dev --auto-approve
```

See [Drift Remediation Guide](drift-remediation.md) for automated remediation.

## Related Documentation

- [Drift Remediation](drift-remediation.md) - Automated drift remediation
- [State Management](../architecture/state-management.md) - Understanding state tracking
- [Notifications](../configuration/notifications.md) - Setting up drift alerts through `health.notify`
- [Runner Protocols](../development/runner-protocol-quick-reference.md) - DriftDetectable protocol

---

**Last Updated:** 2025-12-29
