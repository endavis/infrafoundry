---
title: "Lifecycle Hooks"
description: "Run custom scripts before and after plan, apply and destroy"
audience:
  - users
tags:
  - configuration
---

# Lifecycle Hooks

## Overview

Lifecycle hooks allow you to run custom scripts at specific points during infrastructure operations (plan, apply, destroy). Common use cases include:

- Removing cloud resources not managed by Terraform (e.g., Tailscale devices)
- Sending notifications to Slack/Teams on deployment
- Running smoke tests after apply
- Backing up state before destroy
- Pre-flight validation checks

## Audience and Prerequisites

- **Audience:** Operators who need custom automation around infrastructure lifecycle events
- **Prerequisites:** Basic shell scripting knowledge, access to the config repo

## When to Use This

- You need to run external cleanup scripts before destroying infrastructure
- You want to integrate with external systems (Tailscale, DNS providers, monitoring)
- You need custom validation or notification beyond built-in features
- You want per-resource customization of lifecycle behavior

## Hook Levels

Hooks can be defined at two levels:

1. **Environment-level:** In `settings.yaml`, runs for all operations in that environment
2. **Resource-level:** In resource configs, runs only for that specific resource

### Execution Order

```
Environment before_X → Resource before_X → [Operation] → Resource after_X → Environment after_X
```

## Quick Start

### Environment-Level Hooks

Add hooks to your environment's `settings.yaml`:

```yaml
# envs/prod/settings.yaml
name: prod

hooks:
  after_apply:
    - script: scripts/notify-slack.sh
      description: "Notify team of deployment"
      env:
        SLACK_WEBHOOK: "{{ secrets.slack.webhook }}"
      continue_on_error: true

  before_destroy:
    - script: scripts/backup-state.sh
      description: "Backup Terraform state before destroy"
```

### Resource-Level Hooks

Add hooks to specific resources:

```yaml
# envs/prod/oci/instances.yaml
instance:
  - name: k3s-control
    shape: VM.Standard.A1.Flex
    hooks:
      before_destroy:
        - script: scripts/cleanup-tailscale.sh
          description: "Remove Tailscale device"
          env:
            TAILSCALE_API_KEY: "{{ secrets.tailscale.api_key }}"
            HOSTNAME: k3s-control
    # ... rest of config
```

## Configuration Reference

### Hook Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `script` | string | required | Path to script, relative to environment directory |
| `description` | string | null | Human-readable description shown during execution |
| `env` | dict | {} | Environment variables to pass to the script |
| `continue_on_error` | bool | false | Whether to continue if script fails |
| `timeout` | int | 300 | Script timeout in seconds (1-14400, i.e. 4 hours; enforced by the script handler's config validation) |

### Supported Lifecycle Stages

| Stage | When it runs |
|-------|--------------|
| `before_plan` | Before generating Terraform/Ansible configs |
| `after_plan` | After successful plan operation |
| `before_apply` | Before applying infrastructure changes |
| `after_apply` | After successful apply operation |
| `before_destroy` | Before destroying infrastructure |
| `after_destroy` | After successful destroy operation. A resource-level hook also runs for each resource a failed destroy did delete (see [A destroy that fails partway](#a-destroy-that-fails-partway)) |

### Environment Variables

Scripts receive these environment variables automatically:

| Variable | Description |
|----------|-------------|
| `INFRAFOUNDRY_ENV` | Environment name (e.g., "prod") |
| `INFRAFOUNDRY_CONFIG_DIR` | Path to the environment directory (`<config>/envs/<env>`), not the repo root |
| `INFRAFOUNDRY_EVENT` | Lifecycle stage (e.g., "before_destroy") |
| `INFRAFOUNDRY_RESOURCE` | Resource name (resource-level hooks only) |
| `INFRAFOUNDRY_PROVIDER` | Provider name (resource-level hooks only) |

Plus any custom variables defined in the hook's `env` section.

### Secret Templating

Use `{{ secrets.file.key }}` syntax to inject secrets:

```yaml
hooks:
  after_apply:
    - script: scripts/notify.sh
      env:
        API_KEY: "{{ secrets.notifications.api_key }}"
        WEBHOOK: "{{ secrets.slack.webhook_url }}"
```

The path after `secrets.` is a dotted path into the environment's decrypted `secrets.yaml`
(`notifications.api_key` is the `api_key` key under `notifications`). A template may sit inside a
longer value (`"Bearer {{ secrets.api.token }}"`). A path that is not present, or an environment
that cannot be loaded, fails the handler with an error naming the `env` key and the path, never a
value; `continue_on_error` decides whether the run aborts. The script never receives the literal
template text or an empty string in its place.

Hooks (the `hooks:` entries above) resolve `{{ secrets.a.b }}` the same way. A path that is not in
`secrets.yaml`, or an environment that cannot be loaded, fails the hook with an error naming the
`env` key and the path, never a value, and the script does not run. `continue_on_error` on the hook
decides whether the operation stops, as for any failed hook. Older setups kept the value in a file
`envs/{env}/secrets/<file>.yaml` (`{{ secrets.<file>.<key> }}`). That lookup still works as a
fallback when `secrets.yaml` has no such path (`secrets.yaml` wins), logs a deprecation warning and
will be removed; move the value into `secrets.yaml`.

`secret://` is an alternative for a whole value (`secret://sops/<path>` reads the same
secrets with `/` in place of `.`). An `env` value that is a whole `secret://` URI is resolved when the handler runs:

```yaml
env:
  DEPLOY_TOKEN: "secret://sops/deploy/token"
  VAULT_PASSWORD: "secret://bitwarden/Deploy Account/password"
```

`sops` (the environment's decrypted secrets) is always available, and `bitwarden` when
the environment configures it. `secret://env/<VAR>` is not accepted here. A value that does not
resolve fails the handler, naming the `env` key and the URI, never a value, and `continue_on_error`
decides whether the run aborts. Resolved values go only into the script's environment; they are
not logged and not copied into `INFRAFOUNDRY_PACKAGE_VARS`, and a script that runs on a jumphost
does not receive the `env` block. The value is resolved at run time, so `bw` starts only when a
`secret://bitwarden/...` value is used.

A `webhook` handler resolves `secret://` the same way in its `url` and in each `headers` value
(whole values only), so a webhook URL or token need not sit in the config:

```yaml
- type: webhook
  url: "secret://sops/slack/webhook_url"
  headers:
    Authorization: "secret://sops/slack/token"
```

A value that does not resolve fails the handler with a reason naming `url` or the header name and
the URI, never a value, and no request is sent; `continue_on_error` decides whether the run
aborts. A resolved URL is never logged or put in an event record; any message that includes it
shows scheme and host only. Plain values are sent unchanged.

## Examples

### Tailscale Cleanup Before Destroy

!!! note
    A destroy already removes the tailnet device of every instance with a `tailscale:` OAuth block, and the offline devices listed in its `cleanup_devices`, so a hook is only needed for devices neither covers. See [Removing devices the instance hosts](../providers/tailscale.md#removing-devices-the-instance-hosts).

```yaml
# envs/prod/settings.yaml
hooks:
  before_destroy:
    - script: scripts/cleanup-tailscale.sh
      description: "Remove Tailscale devices from admin console"
      env:
        TAILSCALE_API_KEY: "{{ secrets.tailscale.api_key }}"
      timeout: 60
```

```bash
#!/bin/bash
# scripts/cleanup-tailscale.sh
# Remove Tailscale device when destroying VM

set -e

# INFRAFOUNDRY_RESOURCE is set for resource-level hooks
if [ -n "$INFRAFOUNDRY_RESOURCE" ]; then
    DEVICE_NAME="$INFRAFOUNDRY_RESOURCE"
else
    # For environment-level hooks, remove all devices in this environment
    DEVICE_NAME="*-${INFRAFOUNDRY_ENV}"
fi

echo "Removing Tailscale device: $DEVICE_NAME"

# Use Tailscale API to remove device
curl -s -X DELETE \
    -H "Authorization: Bearer $TAILSCALE_API_KEY" \
    "https://api.tailscale.com/api/v2/device/${DEVICE_NAME}"

echo "Device removed successfully"
```

### Slack Notification After Apply

```yaml
hooks:
  after_apply:
    - script: scripts/notify-slack.sh
      description: "Notify deployment channel"
      env:
        SLACK_WEBHOOK: "{{ secrets.slack.webhook }}"
        CHANNEL: "#deployments"
      continue_on_error: true  # Don't fail deploy if notification fails
```

```bash
#!/bin/bash
# scripts/notify-slack.sh

curl -s -X POST "$SLACK_WEBHOOK" \
    -H "Content-Type: application/json" \
    -d "{
        \"channel\": \"$CHANNEL\",
        \"text\": \"Deployment completed for $INFRAFOUNDRY_ENV\",
        \"username\": \"InfraFoundry\",
        \"icon_emoji\": \":rocket:\"
    }"
```

### Pre-Destroy State Backup

```yaml
hooks:
  before_destroy:
    - script: scripts/backup-state.sh
      description: "Backup Terraform state to S3"
      env:
        BACKUP_BUCKET: "{{ secrets.aws.backup_bucket }}"
      timeout: 120
```

### Per-Resource Hooks

For resources that need individual cleanup:

```yaml
# envs/prod/oci/instances.yaml
instance:
  - name: monitoring-server
    hooks:
      before_destroy:
        - script: scripts/deregister-monitoring.sh
          env:
            DATADOG_API_KEY: "{{ secrets.datadog.api_key }}"
            HOST_TAG: monitoring-server
      after_apply:
        - script: scripts/register-monitoring.sh
          env:
            DATADOG_API_KEY: "{{ secrets.datadog.api_key }}"
    # ... rest of instance config
```

## Error Handling

| Scenario | Behavior |
|----------|----------|
| Script not found | Operation fails (unless `continue_on_error: true`) |
| Script not executable | Operation fails (unless `continue_on_error: true`) |
| Script exits non-zero | Operation fails (unless `continue_on_error: true`) |
| Script times out | Operation fails (unless `continue_on_error: true`). The script's whole process group gets SIGTERM, then SIGKILL after 10 seconds. On a jumphost run a second ssh signals the remote process group, best effort. |
| Secret not found | Warning logged, empty string used |
| Permission denied or OS error starting the script | Operation fails (unless `continue_on_error: true`) |
| Python handler cannot be imported, function missing, or the function raises or returns a failed result | Operation fails (unless `continue_on_error: true`) |
| Webhook returns an HTTP error, cannot be reached, times out or fails otherwise | Operation fails (unless `continue_on_error: true`) |

Every failure of an `on_*` or lifecycle event handler follows `continue_on_error` the same way:
without it the workflow stops, and an `on_create` handler stays pending for the next apply. A
handler or webhook that is allowed to fail (a chat notification, a best-effort registration)
needs `continue_on_error: true`. A handler that cannot be built (unknown `type`, a missing `script`, `module` or `url`) follows the
same rule: `foundry infra apply` stops before it changes anything, naming the handler, unless the
handler sets `continue_on_error: true`, in which case it is skipped. The events `before_plan`,
`before_apply`, `before_destroy`, `drift_detected` and `policy_violation` are abortable, so a
failing handler on `drift_detected` or `policy_violation` stops the drift or policy check
that emitted the event, and so the command running it. A webhook error names the header, never its
value, and a header value containing a line break is rejected before the request is sent.
Notifiers in `health.notify` are not event handlers: a failed
notification is logged and never stops a run.

## A destroy that fails partway

`foundry infra destroy` records and cleans up each resource by what happened to it, so a failure
on one resource does not drop the cleanup of the others. A second destroy never finds a deleted
resource again, so its cleanup cannot wait for one.

- **Deleted** means the runner reported a delete outcome for the resource's primary object and
  no verifier (Terraform's state) finds any of its objects still present. A resource made of
  several Terraform objects is deleted only when all of them are gone; one "destroyed" outcome of
  a half-deleted resource does not count.
- **Recorded and cleaned:** a deleted resource is recorded as deleted and gets its `on_destroy`
  handlers (once, however many objects it had), its resource-level `after_destroy` hooks, the
  `known_hosts` removal, the tailnet device removal and the group `on_destroy` handlers, also when
  a later resource or provider fails.
- **Not deleted:** every other resource is recorded as failed.
- **Left on purpose:** with `infra destroy --allow-aiqum-leftover`, an AIQUM data source that AIQUM
  cannot finish deleting is recorded as failed and gets none of the cleanup above (it is not
  deleted). The destroy then goes on to the other providers and ends with a warning that names it.
- **Runners without per-resource outcomes** (the direct-API runners such as OPNsense): after a
  success all their resources count as deleted and get the cleanup; after a failure all count as
  failed, since nothing tells which were deleted.
- **A success whose outcomes do not cover a resource** records that resource as deleted (the
  runner succeeded, so nothing is left to delete) unless a verifier still finds it, and says so in
  the output. Such a resource gets no `on_destroy` handlers, `known_hosts` or tailnet cleanup,
  because it may never have existed.
- **Errors:** the command still fails with the original error first. A cleanup error is added as
  a note and does not stop the other cleanups. When only the cleanup fails, the command fails with
  that error. Either way, the providers that come after are not destroyed.
- **Environment hooks:** the environment-level `after_destroy` hooks and the `after_destroy`
  event run only after a destroy that succeeded as a whole, like `after_apply`, which never runs
  after a failed apply. `destroy_failed` fires instead. The resource-level `after_destroy` hooks
  differ because they belong to a resource that is gone and cannot be retried.
- **Handlers that cannot be built:** a `on_destroying`, `on_destroy` or destroy-event handler with
  a missing `script`, `module` or `url`, or an unknown `type`, stops `infra destroy` before
  anything is destroyed, naming the handler, unless it sets `continue_on_error: true` (then it is
  skipped). Handlers of events a destroy never fires do not block it.

## Validation

Test your hooks with a dry run:

```bash
# See what hooks would be executed
foundry infra plan --env prod --dry-run
```

Check script permissions:

```bash
# Ensure scripts are executable
chmod +x envs/prod/scripts/*.sh
```

## Related Documentation

- [Notifications Configuration](notifications.md) - Built-in event notifications
- [Secrets Management](per-environment-credentials.md) - Managing secrets for hooks
- [Architecture: Event System](../development/event-system.md) - Understanding lifecycle events
- [ADR-0011: Environment Lifecycle Hooks](../decisions/0011-environment-lifecycle-hooks.md)

## Troubleshooting

- **Symptom:** Hook not running. **Fix:** Verify script path is relative to environment directory, script is executable, and hook is defined for the correct lifecycle stage.

- **Symptom:** Secret not resolved. **Fix:** Check the dotted path exists in the environment's `secrets.yaml`. A hook whose secret does not resolve fails (it no longer runs with an empty value); the error names the `env` key and the path.

- **Symptom:** Script times out. **Fix:** Increase `timeout` value or optimize script. Default is 300 seconds, maximum is 14400 (4 hours).

- **Symptom:** Hook fails but operation continues. **Fix:** Remove `continue_on_error: true` if you want failures to stop the operation.

---

Last updated: 2025-01-26

---
[Back to Table of Contents](../index.md)
