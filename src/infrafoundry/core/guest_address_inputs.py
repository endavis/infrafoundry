"""Warn when a blueprint address input that is set only at first boot changes (#1928).

A blueprint ``inputs:`` entry marked ``guest_address`` feeds an address into a VM's first boot
(cloud-init network data, a console bootstrap, an installer answer file). Changing the value
afterwards leaves the guest on the old address, and the Proxmox IPv4 tag check cannot see it
because the address is not a tag. The value configured when the VM was created is recorded in the
resource row's ``extra_data`` at ``CREATING`` time; a later plan or apply compares it with the
configured value and warns. A new apply records the configured value again, so the warning stops
once the run that brings in the change has succeeded. See ADR-0056 and
``docs/guides/renumbering.md``.

Inputs marked ``recorded: true`` are recorded the same way, under ``recorded_inputs``, without
the plan warning. At destroy time the recorded values of both kinds are handed to the package's
handlers as ``package_variables["deployed_inputs"]``, so a handler can find what the package
created under an address that has since changed (#1954).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from rich.markup import escape

from infrafoundry.core.types import ResourceTrackingMetadata

if TYPE_CHECKING:
    from collections.abc import Iterable

    from rich.console import Console

    from infrafoundry.core.provider import ResourceConfig

_EMPTY = "(empty)"


@dataclass(frozen=True)
class GuestAddressInputChange:
    """One marked input whose configured value differs from the recorded one."""

    package: str
    input_name: str
    deployed: str
    configured: str
    in_place_provider: str | None


def _text(value: Any) -> str:
    """Return a value as the stripped string that is recorded and compared."""
    return "" if value is None else str(value).strip()


def guest_address_metadata(resource: ResourceConfig) -> ResourceTrackingMetadata | None:
    """Return the tracking metadata that records a VM's marked address inputs.

    Args:
        resource: The resource about to be tracked as ``CREATING``.

    Returns:
        Metadata holding the configured value of each marked input, or ``None`` when the
        resource has no marked inputs.
    """
    marked = resource.guest_address_inputs
    recorded = resource.recorded_inputs
    has_marked = isinstance(marked, dict) and bool(marked)
    has_recorded = isinstance(recorded, list) and bool(recorded)
    if not has_marked and not has_recorded:
        return None
    variables = resource.package_variables
    if not isinstance(variables, dict):
        variables = {}
    metadata: ResourceTrackingMetadata = {}
    if has_marked and isinstance(marked, dict):
        metadata["guest_addresses"] = {name: _text(variables.get(name)) for name in marked}
    if has_recorded and isinstance(recorded, list):
        metadata["recorded_inputs"] = {name: _text(variables.get(name)) for name in recorded}
    return metadata


def _package_key(resource: ResourceConfig) -> str:
    return resource.package_path or resource.package_name or resource.name


def _recorded_addresses(row: Any) -> dict[str, Any] | None:
    extra = getattr(row, "extra_data", None)
    if not isinstance(extra, dict):
        return None
    recorded = extra.get("guest_addresses")
    return recorded if isinstance(recorded, dict) else None


def deployed_inputs(
    resources: Iterable[ResourceConfig], managed_rows: Any
) -> dict[str, dict[str, str]]:
    """Collect the values recorded when each package was deployed (#1954).

    Args:
        resources: The provider's resources being destroyed.
        managed_rows: The managed state rows (``StateManager.get_managed_resources``).

    Returns:
        Package key mapped to the non-empty recorded ``guest_addresses`` and
        ``recorded_inputs`` of that package's rows; packages with none are left out.
    """
    if not isinstance(managed_rows, list):
        return {}
    rows = {
        (getattr(row, "resource_type", None), getattr(row, "name", None)): row
        for row in managed_rows
    }
    result: dict[str, dict[str, str]] = {}
    for resource in resources:
        row = rows.get((resource.type, resource.name))
        extra = getattr(row, "extra_data", None) if row is not None else None
        if not isinstance(extra, dict):
            continue
        for key in ("guest_addresses", "recorded_inputs"):
            recorded = extra.get(key)
            if not isinstance(recorded, dict):
                continue
            for name, value in recorded.items():
                text = _text(value)
                if text:
                    result.setdefault(_package_key(resource), {})[str(name)] = text
    return result


def with_deployed_inputs(
    resources: Iterable[ResourceConfig], managed_rows: Any
) -> list[ResourceConfig]:
    """Return copies of the resources whose package variables carry ``deployed_inputs``.

    Every resource of a package with recorded values gets the same dict, so the package's
    resources stay in one destroy group. Other resources are returned unchanged.

    Args:
        resources: The provider's resources being destroyed.
        managed_rows: The managed state rows read before any row is marked destroyed.

    Returns:
        The resources in their original order; the inputs are not mutated.
    """
    resource_list = list(resources)
    deployed = deployed_inputs(resource_list, managed_rows)
    if not deployed:
        return resource_list
    result: list[ResourceConfig] = []
    for resource in resource_list:
        values = deployed.get(_package_key(resource))
        if not values:
            result.append(resource)
            continue
        variables = dict(resource.package_variables or {})
        variables["deployed_inputs"] = dict(values)
        result.append(resource.model_copy(update={"package_variables": variables}))
    return result


def guest_address_input_changes(
    resources: Iterable[ResourceConfig], managed_rows: Any
) -> list[GuestAddressInputChange]:
    """Compare each VM's marked inputs with the values recorded at its last create.

    Args:
        resources: The provider's configured resources.
        managed_rows: The managed state rows (``StateManager.get_managed_resources``).

    Returns:
        One change per package and input; empty when nothing differs or no value was recorded.
    """
    if not isinstance(managed_rows, list):
        return []
    rows = {
        (getattr(row, "resource_type", None), getattr(row, "name", None)): row
        for row in managed_rows
    }
    changes: list[GuestAddressInputChange] = []
    seen: set[tuple[str, str]] = set()
    for resource in resources:
        marked = resource.guest_address_inputs
        if not isinstance(marked, dict) or not marked:
            continue
        row = rows.get((resource.type, resource.name))
        recorded = _recorded_addresses(row) if row is not None else None
        if recorded is None:
            continue
        package = _package_key(resource)
        variables = resource.package_variables or {}
        for input_name, in_place_provider in marked.items():
            if input_name not in recorded or (package, input_name) in seen:
                continue
            deployed = _text(recorded[input_name])
            configured = _text(variables.get(input_name))
            if not deployed or deployed == configured:
                continue
            seen.add((package, input_name))
            changes.append(
                GuestAddressInputChange(
                    package=package,
                    input_name=input_name,
                    deployed=deployed,
                    configured=configured,
                    in_place_provider=in_place_provider,
                )
            )
    return changes


def guest_address_input_warning(provider: str, changes: list[GuestAddressInputChange]) -> str:
    """Build the warning for marked inputs whose configured value differs from the deployed one."""
    lines = [
        f"Warning: {provider}: these blueprint addresses are set only at first boot; "
        "this run does not change them:"
    ]
    for change in changes:
        lines.append(
            f"  package {change.package}: {change.input_name} configured "
            f"{change.configured or _EMPTY} differs from the deployed {change.deployed}"
        )
        if change.in_place_provider:
            lines.append(
                f"    change it through {change.in_place_provider} with "
                f"--connect-address {change.in_place_provider}[@<instance>]=<old address>"
            )
        else:
            lines.append("    redeploy the VM (destroy and recreate) to apply it")
    lines.append(
        "The configured value is recorded when this apply succeeds, so later plans no longer "
        "report it. See docs/guides/renumbering.md."
    )
    return "\n".join(lines)


def report_guest_address_input_changes(
    console: Console,
    provider: str,
    resources: Iterable[ResourceConfig],
    managed_rows: Any,
) -> None:
    """Print the first-boot address warning, if any marked input changed.

    Args:
        console: Console to print to.
        provider: Provider name for the header.
        resources: The provider's configured resources.
        managed_rows: The managed state rows read before this run's rows were recorded.
    """
    resource_list = list(resources)
    if not any(isinstance(r.guest_address_inputs, dict) for r in resource_list):
        return
    changes = guest_address_input_changes(resource_list, managed_rows)
    if changes:
        message = guest_address_input_warning(provider, changes)
        console.print("[yellow]" + escape(message) + "[/yellow]")
