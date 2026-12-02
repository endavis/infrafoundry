---
title: "ADR-0043: A runner can defer resources and the executor retries them once after package on_create"
description: A direct-API runner reports resources it deferred in its apply result and the executor retries them once, after the aggregate create event, without firing package on_create twice.
date: 2026-12-02
audience:
  - contributors
tags:
  - adr
---

# ADR-0043: A runner can defer resources and the executor retries them once after package on_create

## Status

Accepted

## Context

The native `aiqum` provider ([ADR-0042](0042-netapp-products-are-managed-by-sibling-native-providers-over-a-shared-pynetappfoundry-service-layer.md), issue #1378) adds an ONTAP cluster to Active IQ Unified Manager as a data source. AIQUM can add it only once the cluster answers. The `ontap-cluster` blueprint builds the cluster in a package `on_create` handler, and that fires after every provider has applied, so on a cluster's first apply the `aiqum` runner runs before the cluster exists. The script it replaces ran inside the `on_create` handler, after cluster setup, and registered the cluster in the same apply.

The maintainer decided that the first deploy must register the data source within the same apply, and that the mechanism must not be specific to AIQUM.

## Decision

1. **Runner contract (additive, opt-in).** An apply result may carry `deferred_resources: list[str]`: the resource names the runner skipped because a prerequisite was not ready. A deferred resource is neither a change nor a failure, and the runner sends no write for it. A result without the key behaves exactly as before.
2. **One retry, after the aggregate event.** In `apply_serial` and `apply_parallel`, after the aggregate `RESOURCE_CREATED` event, the executor makes one serial pass over the providers whose results carry `deferred_resources`, in forward execution order. It re-runs only the runner that reported them, for only those names, with `add_only=True` and `retry_deferred=True` passed to that runner's `apply`. No retry runs when the aggregate event aborts.
3. **State and events.** A deferred name stays at its `CREATING` row and gets no resource-scoped `RESOURCE_CREATED` in the first pass. Only the retry promotes it to `ACTIVE` and fires that event, once. A name still deferred after the retry stays `CREATING` and is named in a warning; the next apply plans it again.
4. **No second `on_create`.** The retry records no package-level `on_create` obligation and never re-emits the aggregate event, so the package handler that built the cluster does not run twice. Consequence: a retried create does not trigger package-level group handlers (`requires:`), and they will not fire on a later apply either, so a resource a runner may defer must not be named in a package handler's `requires:`.
5. **A retry never fails the deployment.** An error in the retry (an `InfraFoundryError` or any other exception) is recorded as `{"error": ...}` and printed as a warning that names the provider and the resources. The result of the retry is stored next to the first-pass result of the same runner, as `results[provider][tool]["deferred_retry"]`; the `AFTER_APPLY` payload carries both keys unchanged.
6. **Bounded wait inside the runner.** With `retry_deferred=True` the `aiqum` manager polls its reachability probe for each deferred create every 10 s, up to 300 s, before it defers again. The first pass does not wait.

## Rationale

- **Run the add inside the `on_create` script, as before:** rejected. It keeps a script that holds credentials and a copy of the AIQUM client, and it is the opposite of the native provider the issue asks for.
- **A second `infra apply`:** rejected by the maintainer. A first deploy must converge in one run.
- **A provider-ordering or dependency feature that runs `aiqum` after package `on_create`:** rejected. `on_create` is an event handler, not a provider, and ordering a provider after events would change the executor's model for every provider.
- **Make the executor retry every failed runner:** rejected. A retry is safe only for a runner that says it deferred and that sends no write for those names; the key is opt-in and per resource.

## Related Issues

- [#1378](https://github.com/endavis/infrafoundry/issues/1378) native aiqum provider backed by pynetappfoundry

## Related Documentation

- [AIQUM provider](../providers/aiqum.md#ordering-a-cluster-that-does-not-exist-yet)
- [Implementing Custom Runners: deferred resources](../development/implementing-runners.md#deferred-resources)
- [ADR-0042](0042-netapp-products-are-managed-by-sibling-native-providers-over-a-shared-pynetappfoundry-service-layer.md) NetApp provider family
