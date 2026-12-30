"""Type definitions for runner operation results.

This module defines TypedDict classes for type-safe result handling
from runner operations. Using TypedDict provides IDE autocomplete and
mypy type checking while maintaining backward compatibility with existing
dict-based code.
"""

import json
from collections.abc import Mapping
from typing import Any, NotRequired, TypedDict

from infrafoundry.core.managed_set import ReleasedResource


class MovedDhcpClient(TypedDict):
    """A DHCP client whose subnet was deleted by a renumber (#2000, ADR-0058)."""

    mac: str
    """Client MAC, lowercase and colon-separated."""

    address: str
    """The address it held on the old subnet."""

    hostname: str
    """Its lease hostname, possibly empty. Sanitized and Rich-escaped at the source."""

    subnet: str
    """The old subnet CIDR."""

    new_subnet: str
    """The subnet that replaces it."""

    interface: str
    """The interface both subnets sit on; empty when the box does not return one (#2133)."""

    restart: bool
    """Whether the new subnet sets ``restart_guests_on_renumber``."""

    reserved: bool
    """Whether the MAC has a Kea reservation. Only reserved MACs are restarted: a lease
    is client-claimed, a reservation is operator-declared."""


class BaseResult(TypedDict):
    """Base result for all runner operations.

    All runner operations return at minimum a success flag.
    Additional fields are operation-specific.
    """

    success: bool
    """Whether the operation completed successfully."""

    exit_code: NotRequired[int]
    """Exit code from the underlying tool (if applicable)."""

    error: NotRequired[str]
    """Error message if operation failed."""

    output: NotRequired[str]
    """Raw output from the tool."""

    stderr: NotRequired[str]
    """Captured standard-error stream from the underlying tool."""

    skipped: NotRequired[bool]
    """True when the runner had nothing to run (e.g. no playbook or deploy file)."""

    resource_outcomes: NotRequired[list[Any]]
    """Per-resource outcomes of the operation, when the runner tracks them."""

    resource_outcomes_summary: NotRequired[list[dict[str, Any]]]
    """``resource_outcomes`` serialized to plain dicts."""


class PlanResult(BaseResult):
    """Result from plan operation.

    Plan operations generate an execution plan showing what changes
    would be made without actually applying them.
    """

    has_changes: NotRequired[bool]
    """Whether the plan detected any changes."""

    changes_summary: NotRequired[str]
    """Human-readable summary of planned changes."""

    plan_file: NotRequired[str]
    """Path to the saved plan file the runner wrote with ``plan_out`` (Terraform, #2083).

    Holds secret values in clear text: it lives in a private directory the run removes.
    """

    fingerprint: NotRequired[str]
    """Keyed digest of what an apply would write, set when ``plan_key`` was given (#2083).

    Two plans of the same state have the same fingerprint, whatever order the device
    returned its rows in. It is an HMAC, so it does not reveal the values it covers.
    """

    planned_deletes: NotRequired[list[dict[str, str]]]
    """Addresses the plan deletes or replaces, as ``ResourceOutcome`` dicts (#1771)."""

    prerequisites: NotRequired[list[str]]
    """Packages the runner must install on the target before its plan can be completed (#2143).

    The executor installs exactly these after the approval, through the runner's
    ``install_prerequisites``, then plans again and asks again.
    """


class ApplyResult(BaseResult):
    """Result from apply operation.

    Apply operations make actual changes to infrastructure.
    """

    resources_created: NotRequired[int]
    """Number of resources created."""

    resources_updated: NotRequired[int]
    """Number of resources updated."""

    resources_deleted: NotRequired[int]
    """Number of resources deleted."""

    released_resources: NotRequired[list[ReleasedResource]]
    """Managed resources that left the desired state and were removed from the box.

    The executor records each as a ``DELETED`` row so later runs stop treating it
    as managed (ADR-0018).
    """

    moved_dhcp_clients: NotRequired[list[MovedDhcpClient]]
    """Clients with an active lease on a subnet this apply renumbered (#2000)."""

    pending_reloads: NotRequired[list[str]]
    """Reloads (and the HA sync) a direct-API runner still owes after this apply (#2033).

    The executor records them in the state ledger; the next apply hands them back as the
    ``pending_reloads`` keyword and the runner runs them although the plan shows no change.
    """

    dhcp_lease_check: NotRequired[bool]
    """Set when the apply changed Kea DHCPv4 subnets or reservations (#2000)."""

    deferred_resources: NotRequired[list[str]]
    """Names the runner skipped because a prerequisite was not ready yet (#1378).

    Opt-in. The executor leaves them ``CREATING`` and fires no ``RESOURCE_CREATED`` for
    them, then gives the runner one retry after the aggregate ``RESOURCE_CREATED`` event.
    """

    deferred_retry: NotRequired[dict[str, Any]]
    """The executor's retry result of the ``deferred_resources``, stored by the executor."""


class LeftoverResource(TypedDict):
    """A resource a destroy left in place on purpose, because the user accepted it (#2097)."""

    name: str
    """What was left, for the report."""

    message: str
    """Why it was left and how to clean it up. Rich-escaped by the runner when printed."""


class DestroyResult(BaseResult):
    """Result from destroy operation.

    Destroy operations remove infrastructure resources.
    """

    resources_destroyed: NotRequired[int]
    """Number of resources destroyed."""

    pending_reloads: NotRequired[list[str]]
    """Work a direct-API runner still owes after this destroy (#2034).

    Same contract as ``ApplyResult.pending_reloads``: the orchestrator records it in the
    state ledger and hands it back on the next run.
    """

    leftover_resources: NotRequired[list[LeftoverResource]]
    """Resources this destroy left in place on purpose (#2097).

    The runner sets it only when the user accepted a leftover and the destroy went on. The
    orchestrator records each as failed, never deleted, and reports it at the end.
    """


def collect_leftovers(results: object) -> list[LeftoverResource]:
    """Collect the ``leftover_resources`` of a destroy result tree.

    Args:
        results: ``{provider: {tool: DestroyResult}}``; anything else yields nothing.

    Returns:
        Every leftover, in provider and tool order.
    """
    found: list[LeftoverResource] = []
    if not isinstance(results, dict):
        return found
    for tools in results.values():
        if not isinstance(tools, dict):
            continue
        for result in tools.values():
            if not isinstance(result, dict):
                continue
            leftovers = result.get("leftover_resources")
            if isinstance(leftovers, list):
                found.extend(item for item in leftovers if isinstance(item, dict))  # type: ignore[misc]
    return found


class DriftInfo(TypedDict):
    """Information about infrastructure drift.

    Drift detection compares actual infrastructure state against
    declared configuration to find discrepancies.
    """

    has_changes: bool
    """Whether drift was detected."""

    summary: str
    """Human-readable drift summary."""

    to_import: NotRequired[int]
    """Number of existing resources the plan would import into state."""

    to_add: NotRequired[int]
    """Number of resources the plan would create."""

    to_change: NotRequired[int]
    """Number of resources the plan would update in place."""

    to_destroy: NotRequired[int]
    """Number of resources the plan would destroy."""

    parsed: NotRequired[bool]
    """``False`` when the plan output could not be interpreted.

    ``has_changes`` is then ``False`` only because drift is unknown. Absent
    means the output was parsed.
    """

    raw_output: NotRequired[str]
    """The plan output the drift information was parsed from."""

    skipped: NotRequired[bool]
    """``True`` when a transient instance was offline and not checked (#1753).

    ``has_changes`` is then ``False`` only because nothing was checked.
    """


def drift_check_failed(info: Mapping[str, Any]) -> bool:
    """Return whether a drift result means the check failed, not that nothing drifted.

    A failed check (an exception, an unparsable plan, an unregistered provider) is
    ``parsed`` False with ``has_changes`` False. An offline transient instance
    (``skipped``) is not a failure: it was deliberately not checked (#1753).

    Args:
        info: One provider's drift result.

    Returns:
        ``True`` when the provider could not be checked and was not skipped on purpose.
    """
    return info.get("parsed") is False and not info.get("skipped") and not info.get("has_changes")


def failed_drift_info(summary: str, raw_output: str = "") -> DriftInfo:
    """Build the drift result of a check that failed, not of one that found no drift.

    Args:
        summary: Why the check failed.
        raw_output: The plan output, if any.

    Returns:
        A ``DriftInfo`` with no changes and ``parsed`` False.
    """
    return DriftInfo(
        has_changes=False,
        to_add=0,
        to_change=0,
        to_destroy=0,
        summary=summary,
        raw_output=raw_output,
        parsed=False,
    )


def drift_info_from_counts_plan(plan_result: Mapping[str, Any]) -> DriftInfo:
    """Parse the drift of a direct-API runner plan whose ``output`` is JSON counts.

    A failed plan or an output that is not a JSON object of counts is a failed
    check (``parsed`` False), never "no drift".

    Args:
        plan_result: The runner's plan result; ``output`` is
            ``{"create": n, "update": n, "delete": n}``.

    Returns:
        The drift information.
    """
    output = str(plan_result.get("output", "") or "")
    if not plan_result.get("success", False):
        return failed_drift_info(str(plan_result.get("error") or "plan failed"), output)
    try:
        counts = json.loads(output or "{}")
        if not isinstance(counts, dict):
            raise ValueError("plan output is not a JSON object")
        add, change, destroy = (int(counts.get(k, 0)) for k in ("create", "update", "delete"))
    except (ValueError, TypeError):
        return failed_drift_info("Unable to parse plan output", output)
    return DriftInfo(
        has_changes=bool(add or change or destroy),
        summary=str(plan_result.get("changes_summary", "No changes")),
        to_add=add,
        to_change=change,
        to_destroy=destroy,
    )


class ResourceIds(TypedDict):
    """Mapping of resource names to infrastructure IDs.

    Used by state-aware runners to track resource identifiers
    in the infrastructure provider's system.
    """

    # Dynamic keys - resource name -> ID
    # Example: {"vm1": "i-1234567890abcdef0", "vm2": "i-0987654321fedcba0"}
