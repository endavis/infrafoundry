"""Plan infrastructure changes command."""

from typing import Any

import click

from infrafoundry.core.config.host_key_scope import host_key_scope
from infrafoundry.core.connect_address import connect_addresses
from infrafoundry.core.orchestrator import Orchestrator

from ...decorators import with_orchestrator
from ...progress import OperationTimer
from ...utils import console
from ._firewall import (
    CLUSTER_HELP,
    CONNECT_ADDRESS_HELP,
    DEVICE_HELP,
    FIREWALL_HELP,
    expand_provider_filter,
    host_key_scope_for,
    resolve_connect_addresses,
)


@click.command()
@click.option("--env", "-e", required=True, help="Environment name (e.g., dev, prod)")
@click.option("--dry-run", is_flag=True, help="Show what would be done without doing it")
@click.option(
    "--resource",
    "-r",
    multiple=True,
    help="Specific resource name(s) to target (can be used multiple times)",
)
@click.option(
    "--package",
    "-p",
    "package_name",
    help="Target a specific package by name (mutually exclusive with -r and -P)",
)
@click.option(
    "--provider",
    "-P",
    "provider",
    multiple=True,
    help=(
        "Limit operation to specific provider(s) (can be used multiple times). "
        "Mutually exclusive with --package and --resource. Cross-provider "
        "dependencies pointing at filtered-out providers are silently skipped "
        "for this run."
    ),
)
@click.option(
    "--firewall",
    "firewall",
    multiple=True,
    help=FIREWALL_HELP,
)
@click.option(
    "--cluster",
    "cluster",
    multiple=True,
    help=CLUSTER_HELP,
)
@click.option(
    "--device",
    "device",
    multiple=True,
    help=DEVICE_HELP,
)
@click.option(
    "--connect-address",
    "connect_address",
    multiple=True,
    help=CONNECT_ADDRESS_HELP,
)
@click.option(
    "--enforce-policies",
    is_flag=True,
    help="Enforce policy checks (block on violations)",
)
@click.option(
    "--add-only",
    is_flag=True,
    help=(
        "Suppress deletes for live resources not in YAML. Useful for partial "
        "migrations where the YAML doesn't yet describe everything on the box. "
        "Currently honored by OPNsense direct-API resources only; other "
        "runners accept and ignore. Implied for OPNsense direct-API resources "
        "when --resource or --package filters the run."
    ),
)
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    help=(
        "Show full terraform plan diff in addition to the per-provider summary, and list "
        "every changed OPNsense resource and field (without it at most 20 resources per "
        "action are listed)."
    ),
)
@click.option(
    "--strict",
    is_flag=True,
    help="Fail instead of skipping a transient instance that is unreachable.",
)
@with_orchestrator("Plan failed")
def plan(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    dry_run: bool,
    resource: tuple[str, ...],
    package_name: str | None,
    provider: tuple[str, ...],
    firewall: tuple[str, ...],
    cluster: tuple[str, ...],
    device: tuple[str, ...],
    connect_address: tuple[str, ...],
    enforce_policies: bool,
    add_only: bool,
    verbose: bool,
    strict: bool,
) -> None:
    """Plan infrastructure changes."""
    if (
        sum(bool(x) for x in (package_name, resource, provider or firewall or cluster or device))
        > 1
    ):
        raise click.UsageError("--package, --resource, and --provider are mutually exclusive")

    with host_key_scope(
        host_key_scope_for(provider, firewall, cluster, device, package_name, resource)
    ):
        resource_filter: list[str] | None = None
        if package_name:
            resource_filter = orchestrator.config_manager.resolve_package_filter(env, package_name)
        elif resource:
            resource_filter = list(resource)

        provider_filter = expand_provider_filter(
            orchestrator, env, provider, firewall, clusters=cluster, devices=device
        )
        overrides = resolve_connect_addresses(orchestrator, env, connect_address)

        strict_option: dict[str, Any] = {"strict": True} if strict else {}
        with OperationTimer() as timer, connect_addresses(overrides):
            orchestrator.plan(
                env,
                dry_run=dry_run,
                resource_filter=resource_filter,
                enforce_policies=enforce_policies,
                package_filter=package_name,
                add_only=add_only,
                provider_filter=provider_filter,
                verbose=verbose,
                **strict_option,
            )

    if dry_run:
        console.info(f"Dry run complete. No files generated. ({timer.elapsed_str})")
    else:
        console.success(f"Plan generated successfully! ({timer.elapsed_str})")
        console.info("Generated files are in: generated/")
