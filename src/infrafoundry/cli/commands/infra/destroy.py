"""Destroy infrastructure command."""

import logging
from typing import Any

import click

from infrafoundry.core.config.host_key_scope import host_key_scope
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.result_types import collect_leftovers

from ...decorators import with_orchestrator
from ...progress import OperationTimer
from ...utils import console
from ._firewall import (
    CLUSTER_HELP,
    DEVICE_HELP,
    FIREWALL_HELP,
    expand_provider_filter,
    host_key_scope_for,
)

logger = logging.getLogger(__name__)


@click.command()
@click.option("--env", "-e", required=True, help="Environment name")
@click.option("--auto-approve", is_flag=True, help="Skip confirmation prompts")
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
    "--lock-timeout",
    type=int,
    default=0,
    help="Seconds to wait for the environment lock before failing (0 = fail fast).",
)
@click.option(
    "--lock-ttl",
    type=int,
    default=600,
    help=(
        "Lock TTL in seconds. The lock is auto-extended while the process "
        "runs; this only governs stale-lock recovery after a crash "
        "(default: 600)."
    ),
)
@click.option(
    "--enforce-policies",
    is_flag=True,
    help="Enforce policy checks (block on error-level violations of the resources to destroy)",
)
@click.option(
    "--allow-aiqum-leftover",
    is_flag=True,
    help=(
        "Leave a data source AIQUM cannot finish deleting (for example, its cluster is down) "
        "in AIQUM, report it and destroy the rest, instead of stopping"
    ),
)
@with_orchestrator("Destroy failed")
def destroy(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    auto_approve: bool,
    resource: tuple[str, ...],
    package_name: str | None,
    provider: tuple[str, ...],
    firewall: tuple[str, ...],
    cluster: tuple[str, ...],
    device: tuple[str, ...],
    lock_timeout: int,
    lock_ttl: int,
    enforce_policies: bool,
    allow_aiqum_leftover: bool = False,
) -> None:
    """Destroy infrastructure."""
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

        if not auto_approve:
            if package_name:
                resource_desc = f" (package: {package_name})"
            elif resource:
                resource_desc = f" (resources: {', '.join(resource)})"
            elif provider or firewall or cluster or device:
                resource_desc = f" (providers: {', '.join(provider_filter or [])})"
            else:
                resource_desc = ""
            console.warning(
                f"About to DESTROY infrastructure for environment: {env}{resource_desc}"
            )
            console.warning("This will permanently remove resources from your infrastructure.")
            if allow_aiqum_leftover:
                console.warning(
                    "An AIQUM data source that AIQUM cannot finish deleting will be left in "
                    "AIQUM, and the destroy will go on."
                )
            _print_tailnet_preview(orchestrator, env, resource_filter, provider_filter)

            if not click.confirm("Are you sure you want to destroy?", default=False):
                console.warning("Destroy cancelled.")
                return

            # User confirmed, so pass auto_approve=True to Terraform
            auto_approve = True

        extra: dict[str, Any] = {"enforce_policies": True} if enforce_policies else {}
        if allow_aiqum_leftover:
            extra["allow_aiqum_leftover"] = True
        with OperationTimer() as timer:
            results = orchestrator.destroy(
                env,
                auto_approve=auto_approve,
                resource_filter=resource_filter,
                package_filter=package_name,
                lock_timeout=lock_timeout,
                lock_ttl=lock_ttl,
                provider_filter=provider_filter,
                **extra,
            )
    leftovers = collect_leftovers(results)
    if leftovers:
        names = ", ".join(item["name"] for item in leftovers)
        console.warning(
            f"Destroy finished, but {len(leftovers)} resource(s) were left behind: {names} "
            f"(see above) ({timer.elapsed_str})"
        )
        return
    console.success(f"Destroy complete! ({timer.elapsed_str})")


def _print_tailnet_preview(
    orchestrator: Any,
    env: str,
    resource_filter: list[str] | None,
    provider_filter: list[str] | None,
) -> None:
    """List the tailnet devices the destroy would remove; best effort, never blocks (#1776)."""
    try:
        lines = orchestrator.preview_destroy_tailnet_cleanup(env, resource_filter, provider_filter)
        if not isinstance(lines, list):
            return
        for line in lines:
            console.info(str(line))
    except Exception:
        logger.debug("Tailnet preview failed", exc_info=True)
