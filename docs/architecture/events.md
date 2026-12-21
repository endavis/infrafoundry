---
title: "Event System Architecture"
description: "The synchronous publish-subscribe event system and the payloads its lifecycle events carry"
audience:
  - contributors
tags:
  - architecture
---

# Event System Architecture

## Overview

InfraFoundry implements a synchronous publish-subscribe event system for orchestration lifecycle management, enabling decoupled notifications, auditing, and extensibility throughout the infrastructure automation workflow.

## Design Goals

1. **Decoupling**: Separate event producers from consumers
2. **Extensibility**: Allow plugins and integrations to hook into workflows
3. **Observability**: Provide visibility into orchestration lifecycle
4. **Simplicity**: Lightweight, synchronous design for predictable execution

## Architecture

### Event Flow

```
┌─────────────┐
│  Provider   │
│ / Runner    │──┐
└─────────────┘  │
                 │ emit_event()
┌─────────────┐  │
│Orchestrator │──┤
└─────────────┘  │
                 │
┌─────────────┐  │        ┌──────────────┐
│CLI Commands │──┴───────>│EventManager  │
└─────────────┘           │ (singleton)  │
                          └──────┬───────┘
                                 │ dispatch
                                 │
                    ┌────────────┼────────────┐
                    │            │            │
                    v            v            v
              ┌──────────┐ ┌──────────┐ ┌──────────┐
              │Event     │ │State     │ │Audit     │
              │Notifier  │ │Manager   │ │Logger    │
              └──────────┘ └──────────┘ └──────────┘
```

### Core Components

#### EventManager

Central event dispatcher implementing pub-sub pattern.

**Responsibilities:**
- Register event subscribers
- Dispatch events to registered handlers
- Maintain subscription registry
- Ensure synchronous execution

**Key Methods:**
```python
def subscribe(event_type: EventType, handler: Callable[[Event], None]) -> None
def subscribe_all(handler: Callable[[Event], None]) -> None
def emit_event(event_type: EventType, environment: str, data: dict) -> None
```

#### Event

Data structure representing a single event occurrence.

**Structure:**
```python
@dataclass
class Event:
    event_type: EventType           # Type of event
    environment: str                # Environment context
    data: dict[str, Any]           # Event-specific payload
    timestamp: datetime             # When event occurred
```

#### EventType Enum

Categorized event types for different lifecycle phases and operations.

**Categories:**

1. **Lifecycle Events** - Orchestration workflow phases
   - `BEFORE_PLAN`, `AFTER_PLAN`, `PLAN_FAILED`
   - `BEFORE_APPLY`, `AFTER_APPLY`, `APPLY_FAILED`
   - `BEFORE_DESTROY`, `AFTER_DESTROY`, `DESTROY_FAILED`

2. **Resource Events** - Individual resource lifecycle
   - `RESOURCE_CREATED`
   - `RESOURCE_UPDATED`
   - `RESOURCE_DELETED`
   - `RESOURCE_FAILED` - Emitted per resource when an IaC apply fails; the resource's state row is set to `ERROR` (the previous `ACTIVE` row stays the managed record)

3. **Runner Events** - Runner lifecycle within a workflow *(deprecated)*
   - `RUNNER_STARTING` - Emitted before a runner executes *(deprecated, use resource lifecycle events)*
   - `RUNNER_COMPLETED` - Emitted after a runner finishes *(deprecated, use resource lifecycle events)*
   - `RUNNER_FAILED` - Emitted when a runner raises an exception

4. **Resource Lifecycle Events** - Per-resource outcome-based events *(primary pattern)*
   - `on_create` → `RESOURCE_CREATED` - Resource was newly created
   - `on_update` → `RESOURCE_UPDATED` - Resource was modified in place
   - `on_destroying` → `RESOURCE_DELETING` - Package's resources are about to be destroyed (package level only)
   - `on_destroy` → `RESOURCE_DELETED` - Resource was destroyed
   - Declared directly on resource definitions with `requires` for group dependencies
   - Fire based on actual Terraform/OpenTofu outcomes, not runner completion
   - Type-aware filtering via `get_terraform_resource_types()` prevents helper resources from firing events

5. **Drift Events** - Configuration drift detection
   - `DRIFT_DETECTED`
   - `DRIFT_REMEDIATION_STARTED`
   - `DRIFT_REMEDIATION_COMPLETED`
   - `DRIFT_REMEDIATION_FAILED`

6. **Policy Events** - Governance validation
   - `POLICY_CHECK_STARTED`
   - `POLICY_VIOLATION`
   - `POLICY_CHECK_PASSED`

7. **Certificate Events** - `foundry certs` (payloads never carry key material or a token)
   - `CERTIFICATE_ISSUED`, `CERTIFICATE_INSTALLED`, `CERTIFICATE_FAILED`

8. **Validation Events** - Configuration validation
   - `VALIDATION_STARTED`
   - `VALIDATION_COMPLETED`
   - `VALIDATION_FAILED`

## Event Consumers

### Built-in Consumers

#### EventNotifier

Forwards events to the `health.notify` notifiers (webhooks and ntfy topics) that opted in.

**Subscription:**
- Subscribes to the events a notifier can list under `events:` via `subscribe()`
- Resolves the notifiers of an environment once, on its first matching event
- Never raises: a delivery failure prints a warning

#### StateManager

Tracks state changes and resource lifecycle.

**Subscriptions:**
- `RESOURCE_CREATED`, `RESOURCE_UPDATED`, `RESOURCE_DELETED`
- `AFTER_APPLY`, `AFTER_DESTROY`

#### AuditLogger

Logs all events for compliance and debugging.

**Subscription:**
- `subscribe_all()` - Captures complete event history

### Custom Consumers

Plugins and extensions can subscribe to events:

```python
from infrafoundry.core.events import EventManager, EventType, Event

class CustomIntegration:
    def __init__(self, event_manager: EventManager):
        event_manager.subscribe(EventType.AFTER_APPLY, self.on_apply_complete)
        event_manager.subscribe(EventType.DRIFT_DETECTED, self.on_drift)

    def on_apply_complete(self, event: Event) -> None:
        # Custom logic after successful apply
        pass

    def on_drift(self, event: Event) -> None:
        # Custom drift handling
        pass
```

## Event Data Conventions

Each event type includes specific data fields:

### Lifecycle Events

```python
{
    "provider_name": "proxmox-demolab",
    "runner": "terraform",
    "deployment_id": "abc123",
    "duration_seconds": 45.2
}
```

### Resource Events

```python
{
    "resource_type": "vm",
    "resource_name": "web-01",
    "resource_id": "vm-101",
    "provider": "proxmox"
}
```

### Runner Events (Deprecated)

!!! warning "Deprecated"
    Runner events (`RUNNER_STARTING`, `RUNNER_COMPLETED`) are deprecated. Use resource
    lifecycle events (`on_create`, `on_update`, `on_destroy`) instead. Runner events
    continue to work but emit `DeprecationWarning` messages.

```python
# RUNNER_STARTING / RUNNER_COMPLETED
{
    "provider": "proxmox",
    "runner": "terraform",
    "success": True          # RUNNER_COMPLETED only
}

# RUNNER_FAILED
{
    "provider": "proxmox",
    "runner": "terraform",
    "error": "Command exited with code 1"
}
```

### Resource Lifecycle Events (Primary Pattern)

Resource lifecycle events fire based on the **actual outcome** of a Terraform apply
or destroy. They are declared directly on resource definitions and replace the
`RUNNER_COMPLETED` pattern.

```yaml
vm:
  - name: ontapcl-01
    cores: 4
    memory: 16384
    events:
      on_create:
        - type: script
          name: serial-setup
          script: scripts/ontap-serial-setup.sh
          timeout: 600
      on_update:
        - type: webhook
          url: "https://hooks.slack.com/..."
      on_destroy:
        - type: script
          name: cleanup
          script: scripts/ontap-cleanup.sh
```

Use `requires` to declare group dependencies:

```yaml
events:
  on_create:
    - type: script
      name: cluster-init
      script: scripts/cluster-init.sh
      requires:
        - ontap-node1
        - ontap-node2
```

The group semantics apply to `on_destroy` too: a handler with `requires` fires
once, after all required resources are destroyed, with its package's variables.
`on_destroying` (`RESOURCE_DELETING`) works the same way but fires once before any
Terraform destroy, while the resources still exist.
On apply, `on_create` emits one `RESOURCE_CREATED` per package-variables group
(not one merged event), so handlers never see another package's variables.

If an apply fails after terraform created a resource, its `on_create` handlers
have not run. InfraFoundry keeps that obligation as `on_create_pending` and
`on_create_done` rows in `deployment_events` and fires the handlers on the next
apply, so they are not lost. See
[When an apply fails](../configuration/infrastructure-packages.md#when-an-apply-fails).

### Drift Events

`DRIFT_DETECTED` carries the provider and the runner's `DriftInfo`:

```python
{
    "provider": "opnsense-gateway",
    "changes": {
        "has_changes": True,
        "to_add": 0,
        "to_change": 2,
        "to_destroy": 0,
        "summary": "2 to change",
        "raw_output": "...",
    },
}
```

`DRIFT_CHECK_COMPLETED` carries `drift_detected`, the per-provider `results` and
`not_checked`, the providers whose check failed (an exception, an unparsable plan, an
unregistered provider or a runner that cannot detect drift). An offline transient instance is
not in `not_checked`; its result carries `skipped`. A provider in `not_checked` has
`has_changes` False only because drift is unknown.

### Policy Events

```python
{
    "policy_name": "strict-naming",
    "violation_count": 3,
    "resources": ["vm-01", "vm-02", "vm-03"],
    "severity": "ERROR"
}
```

## Design Patterns

### Synchronous Execution

Events are dispatched synchronously to maintain predictable execution order:

```python
# Events execute in order, blocking until handlers complete
emit_event(EventType.BEFORE_APPLY, env="prod", data={...})
# ... apply operation ...
emit_event(EventType.AFTER_APPLY, env="prod", data={...})
```

**Benefits:**
- Predictable execution order
- Simple debugging and tracing
- No race conditions
- Easy testing

**Trade-offs:**
- Slow handlers block emission
- Not suitable for long-running operations

**Best Practice:** Keep handlers lightweight; offload heavy work to async tasks or queues.

### Error Handling

Event handlers should not raise exceptions:

```python
def safe_handler(event: Event) -> None:
    try:
        # Handler logic
        pass
    except Exception as e:
        logger.error(f"Handler failed: {e}")
        # Don't re-raise; don't block other handlers
```

### Event Bubbling

Events bubble up through architectural layers:

```
Runner (emit) → Provider (emit) → Orchestrator (emit) → EventManager
```

Each layer can emit its own events, enriching context as it goes.

## Integration Points

### CLI Commands

Commands emit events at key points:

```python
# infra apply command
event_manager.emit_event(EventType.BEFORE_APPLY, environment=env, data={...})
orchestrator.apply(environment=env)
event_manager.emit_event(EventType.AFTER_APPLY, environment=env, data={...})
```

### Runners

Runners emit resource-level events:

```python
class TerraformRunner:
    def apply(self, provider, auto_approve=True):
        # Parse terraform output
        for resource in created_resources:
            self.event_manager.emit_event(
                EventType.RESOURCE_CREATED,
                environment=provider.environment,
                data={"resource_name": resource.name}
            )
```

### Providers

Providers emit validation and configuration events:

```python
class ProxmoxProvider:
    def validate(self):
        self.event_manager.emit_event(
            EventType.VALIDATION_STARTED,
            environment=self.environment,
            data={"provider": self.name}
        )
```

## Testing

Event system supports testing via subscription inspection:

```python
def test_apply_emits_events():
    events_received = []

    def capture(event: Event):
        events_received.append(event)

    event_manager.subscribe_all(capture)
    orchestrator.apply(environment="test")

    assert any(e.event_type == EventType.BEFORE_APPLY for e in events_received)
    assert any(e.event_type == EventType.AFTER_APPLY for e in events_received)
```

## Performance Considerations

### Event Volume

Typical event counts per operation:

- **Plan**: 5-10 events (lifecycle + validation)
- **Apply**: 10-50 events (lifecycle + resources)
- **Drift Detection**: 3-15 events (detection + summary)

### Handler Performance

Recommended handler execution times:

- **Logging**: < 1ms
- **State updates**: < 10ms
- **Notifications**: < 100ms
- **Heavy operations**: Offload to background tasks

## Security Considerations

### Event Data Sanitization

Never include secrets in event data:

```python
# ❌ Bad
emit_event(EventType.RESOURCE_CREATED, data={
    "password": "secret123"  # Don't do this!
})

# ✅ Good
emit_event(EventType.RESOURCE_CREATED, data={
    "resource_name": "database",
    "has_credentials": True  # Indicate presence without exposing
})
```

### Handler Trust

All handlers run in-process with full access. Only register trusted handlers.

## Future Enhancements

Potential improvements:

1. **Async Events**: Support for asynchronous event processing
2. **Event Filtering**: More granular subscription filters
3. **Event Replay**: Replay historical events for debugging
4. **Event Persistence**: Durable event log for audit compliance
5. **Priority Handlers**: Execute critical handlers first
6. **Event Batching**: Group related events for efficiency

## Related Documentation

- [Event System Guide](../development/event-system.md) - Developer guide for using events
- [Orchestrator Architecture](orchestrator-architecture.md) - How orchestrator uses events
- [Notifications Configuration](../configuration/notifications.md) - Configuring event-driven notifications
- [State Management](state-management.md) - How state manager consumes events

## See Also

- [Design Principles](principles.md) - Guiding principles for event system design
- [Architectural Patterns](architectural-patterns.md) - Pub-sub and observer patterns

---

**Last Updated:** 2026-03-18
